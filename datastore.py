"""Where the holdings file lives, and how a change is saved.

Two places, always in this order:

1. Locally. The current icici_data.csv is copied to backups/ with a
   timestamp, then overwritten. On a laptop that is the permanent copy and
   the backup is the undo. On Streamlit Cloud the container's disk is wiped
   on restart, so the local write only makes this session see the change.

2. GitHub, when a token is configured (st.secrets["GITHUB_TOKEN"]). The file
   is committed to the repo the app is deployed from, which is what makes a
   change survive on Streamlit Cloud. Cloud redeploys after the commit,
   which takes about a minute.

Two people saving at once: each save says which version it was made from, and
join() puts both people's changes together. The same fund and month changed by
both is refused with a message. Every save leaves a receipt (receipt()).

Note: pipeline.py commits to master_data.csv, a file this app never reads.
This module commits icici_data.csv itself, the file engine.load_holdings()
loads, so a saved change is the change the app shows.

Secrets (all optional except the token):
    GITHUB_TOKEN   personal access token with contents:write on the repo
    GITHUB_REPO    "owner/name"            default: pipeline.REPO_NAME
    GITHUB_BRANCH  default "main"
    GITHUB_PATH    default "icici_data.csv"
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import threading
import time
import uuid
from collections import Counter
from datetime import datetime

import pandas as pd
import streamlit as st

HERE = os.path.dirname(os.path.abspath(__file__))
BACKUP_DIR = os.path.join(HERE, "backups")
DEFAULT_REPO = "vedanttri28-dot/pl-final"
LIVE = HERE.replace(os.sep, "/").startswith("/mount/")          # Streamlit's servers: the disk is wiped on every restart
UNSAVED = {}                                                    # {what: how to send it}: on this disk, not on GitHub yet
_RETRY = threading.Lock()
ALONE = threading.RLock()                                    # read, change and save under this: two people on one server take turns
_BASE, _LAST = {}, {}                                         # {file: the version GitHub is known to have, while a save waits}; {file: its last receipt}
EVENTS = "logs/saves.jsonl"                                   # receipts on a computer; the live app keeps them in the vault


def _secret(name, default=None):
    try:
        return st.secrets.get(name, default)
    except Exception:          # no secrets.toml at all
        return default


def data_file():
    """The holdings file of the house this session is in: icici_data.csv or sbi_data.csv. Never the other one."""
    import provider_ctx as PC
    return PC.info()["data"]


def github_config():
    tok = _secret("GITHUB_TOKEN")
    if not tok:
        return None
    return dict(token=tok, repo=_secret("GITHUB_REPO", DEFAULT_REPO),
                branch=_secret("GITHUB_BRANCH", "main"),
                path=os.path.basename(data_file()) if os.path.basename(data_file()) != "icici_data.csv"
                else _secret("GITHUB_PATH", "icici_data.csv"))


def read_raw():
    """The holdings file exactly as stored: every cell a string, blanks kept."""
    return pd.read_csv(data_file(), dtype=str, keep_default_na=False,
                       encoding="utf-8-sig")


def _backup():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stem = os.path.splitext(os.path.basename(data_file()))[0]
    dst = os.path.join(BACKUP_DIR, f"{stem}_{datetime.now():%Y%m%d_%H%M%S}.csv")
    if os.path.exists(dst):                                                     # two saves in one second
        dst = dst[:-4] + f"_{uuid.uuid4().hex[:4]}.csv"
    shutil.copy2(data_file(), dst)
    return dst


class PublicRepo(RuntimeError):
    pass


def tries(fn, n=3):
    """GitHub drops a request now and then: ask again before calling it a failure."""
    for i in range(n):
        try:
            return fn()
        except (PublicRepo, Clash):
            raise
        except Exception:
            if i == n - 1:
                raise
            time.sleep(1 + 2 * i)


def send(what, fn):
    """Run one save. If it fails it is not forgotten: it is tried every minute until it works, and vault.banner() says so on every page."""
    try:
        out = tries(fn)
        UNSAVED.pop(what, None)
        return out
    except (PublicRepo, Clash):
        raise
    except Exception:
        UNSAVED[what] = fn
        threading.Thread(target=_resend, name="resend", daemon=True).start()
        raise


def _resend():
    if not _RETRY.acquire(blocking=False):
        return                                                  # one is already at it
    try:
        while UNSAVED:
            time.sleep(60)
            for what, fn in list(UNSAVED.items()):
                try:
                    fn()
                    if UNSAVED.get(what) is fn:
                        del UNSAVED[what]
                except Exception:  # noqa: BLE001
                    pass
    finally:
        _RETRY.release()


def _commit(cfg, csv_text, message, private=False):
    """private=True: the text names people or clients, so it is written only if GitHub says, now, that the repository is private."""
    from github import Github, GithubException  # imported lazily: optional dep
    repo = Github(cfg["token"]).get_repo(cfg["repo"])
    if private and repo.private is not True:
        raise PublicRepo("The GitHub repository is public, so this was not sent there.")
    folder = "/".join(cfg["path"].split("/")[:-1])
    # The sha comes from the directory listing: it has no size limit, while
    # fetching a >1 MB file as JSON does. A stale sha makes GitHub refuse the
    # write, which is the protection against two people saving at once.
    sha = None
    try:
        listing = repo.get_contents(folder, ref=cfg["branch"])
    except GithubException as e:
        if e.status != 404:          # 404: folder not in the repo yet
            raise RuntimeError(f"GitHub read failed (HTTP {e.status}).") from e
        listing = []
    for item in (listing if isinstance(listing, list) else [listing]):
        if item.path == cfg["path"]:
            sha = item.sha
    try:
        if sha:
            repo.update_file(cfg["path"], message, csv_text, sha, branch=cfg["branch"])
        else:
            repo.create_file(cfg["path"], message, csv_text, branch=cfg["branch"])
    except GithubException as e:
        raise RuntimeError(f"GitHub refused the write (HTTP {e.status}). If it mentions "
                           f"the sha, someone else saved first: reload and try again.") from e


def blob_sha(data: bytes):
    """What git calls these bytes."""
    import hashlib
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def commit_files(files, message, private=False, merge=None, cfg=None):
    """Several files in one commit, all or none. files: {path in the repo: (bytes before, bytes now)}; before is None for a new file, now is None to remove it.
    A file that changed on GitHub since 'before' is never overwritten: merge[path](GitHub's bytes, ours) joins the two, and without
    one the whole commit is refused. Returns None when no token is set, False when GitHub already has all of it, else True."""
    cfg = cfg or github_config()
    if not cfg:
        return None
    from github import Github, GithubException, InputGitTreeElement
    import base64
    repo = Github(cfg["token"]).get_repo(cfg["repo"])
    if (private or any(map(_hidden, files))) and repo.private is not True:
        raise PublicRepo("The GitHub repository is public, so this was not sent there.")
    for attempt in range(3):
        ref = repo.get_git_ref(f"heads/{cfg['branch']}")
        head = repo.get_git_commit(ref.object.sha)
        there = {t.path: t.sha for t in repo.get_git_tree(head.tree.sha, recursive=True).tree if t.type == "blob"}
        parts = []
        for path, (old, new) in files.items():
            sha = there.get(path)
            if new is None:
                if sha:
                    parts.append(InputGitTreeElement(path, "100644", "blob", sha=None))
                continue
            if sha == blob_sha(new):
                continue
            if sha is not None and (old is None or sha != blob_sha(old)):
                if path not in (merge or {}):
                    raise RuntimeError(f"{path} was changed on GitHub by someone else since this page loaded it. Reboot the app and add the file again.")
                new = merge[path](base64.b64decode(repo.get_git_blob(sha).content), new)
            blob = repo.create_git_blob(base64.b64encode(new).decode(), "base64")
            parts.append(InputGitTreeElement(path, "100644", "blob", sha=blob.sha))
        if not parts:
            return False
        commit = repo.create_git_commit(message, repo.create_git_tree(parts, head.tree), [head])
        try:
            ref.edit(commit.sha, force=False)
            return True
        except GithubException as e:                  # someone saved in between: look again, never force
            if e.status != 422 or attempt == 2:
                raise RuntimeError(f"GitHub refused the save (HTTP {e.status}).") from e


class Clash(RuntimeError):
    """Two people changed the same rows: nothing is written, and a person decides."""


BOM = b"\xef\xbb\xbf"


def _clean(b):
    """The bytes git would hold: no BOM, one kind of line end."""
    return b.removeprefix(BOM).replace(b"\r\n", b"\n")


def _hidden(rel):
    """Holdings of a PMS or AIF and PL's own ratings and calls: they must never reach the public repository, whichever page changed them."""
    import desk as DK
    m = re.fullmatch(r"([a-z0-9]+)_(data|hybrid)\.csv", rel)
    return rel in DK.PL_OWN or bool(m and DK._private(m[1]))


def _table(b):
    return pd.read_csv(io.BytesIO(b), dtype=str, keep_default_na=False, encoding="utf-8-sig")


def _books(cols, rows, base):
    """{(fund, month): the rows added or taken away there since base}. Two people may not change the same book at the same time."""
    f, d, out = cols.index("Fund"), cols.index("Date"), {}
    was, now = Counter(base), Counter(rows)
    for sign, rest in (("-", was - now), ("+", now - was)):
        for r, n in rest.items():
            day = pd.to_datetime(r[d], format="mixed", dayfirst=True, errors="coerce")
            out.setdefault((r[f], "no date" if pd.isna(day) else f"{day:%Y-%m}"), Counter())[(sign, r)] += n
    return out


def _join(base, theirs, ours):
    """Lists: what we added and took away since base, done to theirs. Nothing of theirs is dropped unless we took exactly that away."""
    gone, new = Counter(base) - Counter(ours), Counter(ours) - Counter(base)
    out = []
    for x in theirs:
        if gone[x] > 0:
            gone[x] -= 1
        else:
            out.append(x)
    new = new - (Counter(out) - Counter(base))                                 # both added the same thing: once is enough
    add = []
    for x in ours:
        if new[x] > 0:
            new[x] -= 1
            add.append(x)
    return add + out if add and ours[0] == add[0] and base and ours[-1] == base[-1] else out + add          # newest first stays newest first


def join(rel, base, theirs, ours, books=False):
    """Three versions of a file, as bytes: the one this person started from, the one there now, and theirs with this person's changes. Returns the
    file with both people's changes. books=True (holdings): refuse with Clash when both changed the same fund and month."""
    if _clean(theirs) == _clean(base):
        return ours
    if rel.endswith(".json"):
        b, t, o = (json.loads(x.decode("utf-8-sig")) for x in (base, theirs, ours))
        if not all(isinstance(x, list) for x in (b, t, o)):
            raise Clash(f"{rel} was changed by someone else in the meantime.")
        B, T, O = ([json.dumps(v, sort_keys=True, ensure_ascii=False) for v in x] for x in (b, t, o))
        keep = {json.dumps(v, sort_keys=True, ensure_ascii=False): v for x in (b, t, o) for v in x}
        return json.dumps([keep[x] for x in _join(B, T, O)], indent=1, ensure_ascii=False).encode()
    try:
        b, t, o = _table(base), _table(theirs), _table(ours)
        rows = [list(x.itertuples(index=False, name=None)) for x in (b, t, o)]
        same = list(b.columns) == list(t.columns) == list(o.columns)
    except (ValueError, pd.errors.ParserError):
        same = False
    if not same:
        if books:
            raise Clash("The columns of the holdings file changed in the meantime.")
        L = [_clean(x).decode("utf-8").splitlines() for x in (base, theirs, ours)]
        return ("\n".join(_join(*L)) + "\n").encode()
    if books:
        a, z = (_books(list(b.columns), r, rows[0]) for r in rows[1:])
        both = sorted(k for k in a if k in z and a[k] != z[k])
        if both:
            raise Clash("Someone else changed " + ", ".join(f"{f} ({m})" for f, m in both[:3]) + (f" and {len(both) - 3} more" if len(both) > 3 else "") + " while you were working on it. "
                        "Nothing was overwritten. The page now shows their version: look at it, and save yours again if it is still right.")
    return pd.DataFrame(_join(*rows), columns=list(o.columns), dtype=str).to_csv(index=False, lineterminator="\n").encode()


def last_wins(_base, _theirs, ours):
    """For a file that is replaced as a whole. The one before stays in the list of saved changes and can be put back."""
    return ours


def _store(rel, ours, base, message, books=False, merge=None, action="save"):
    """One change to one public file: disk, then GitHub, then its receipt. base: the version it was made from, None when that is not known.
    Returns (what to say, what is on disk now). The change waits in UNSAVED when GitHub is away, and still joins whatever came in between."""
    full, how = os.path.join(HERE, rel), merge or (lambda b, t, o: join(rel, b, t, o, books))
    with ALONE:
        disk = _read(full)
        if base is not None and disk is not None and _clean(disk) != _clean(base):
            try:
                ours = how(base, disk, ours)                                   # saved by another session on this server since the page was drawn
            except Clash:
                _aside(rel, ours)
                raise
        mark = BOM if disk and disk.startswith(BOM) else b""                    # Excel needs it on a computer; GitHub's copy goes without
        _put_file(full, mark + _clean(ours))
        ev = receipt(action, rel, message)
        if _hidden(rel):
            if not LIVE:
                _written(ev, disk and _clean(disk), _clean(ours))
                return [("ok", f"Saved on this computer only: this file is private. Receipt {ev['event_id'][:8]}.")], ours
            import vault as V
            try:
                V.state([rel], message)
            except Exception as e:  # noqa: BLE001
                return [("err", f"Not stored for good yet: {e} The app keeps trying; do not reboot until the red message is gone.")], ours
            _written(ev, disk and _clean(disk), _clean(ours))
            return [("ok", f"Saved for good in the private vault by {ev['actor']}. Receipt {ev['event_id'][:8]}.")], ours
        cfg = github_config()
        if not cfg and LIVE:
            return [("err", "Not saved for good: the app has no GITHUB_TOKEN secret, so this is gone at the next restart.")], ours
        if not cfg:
            _written(ev, disk and _clean(disk), _clean(ours))
            return [("ok", f"Saved on this computer, {ev['at_ist'][11:19]}. Receipt {ev['event_id'][:8]}.")], ours
        if base is not None:
            _BASE.setdefault(rel, _clean(disk if disk is not None else base))  # what GitHub is known to have; stays the oldest one while saves wait
        got = {}

        def go():
            with ALONE:
                got.clear()
                mine, start = _clean(_read(full)), _BASE.get(rel)              # as it is when sent: a retry must not bring back an older version

                def mix(theirs, _):
                    got["was"] = theirs
                    out = mine if start is None else _clean(how(start, _clean(theirs), mine))
                    got["now"] = out
                    return out
                sent = commit_files({rel: (start, mine)}, message, merge={rel: mix}, cfg=dict(cfg, path=rel))
                now = got.get("now", mine)
                if now != mine:
                    _put_file(full, mark + now)                                # GitHub had more: this server shows it too
                _BASE.pop(rel, None)
                _written(ev, got.get("was", start), now)
                return sent
        try:
            send(rel, go)
        except Clash:
            UNSAVED.pop(rel, None)
            _BASE.pop(rel, None)
            _aside(rel, _read(full))
            theirs = got.get("was", disk)
            if theirs is not None:
                _put_file(full, mark + _clean(theirs))
            raise
        except Exception as e:  # noqa: BLE001
            return [("err", f"Not on GitHub yet: {e} The app keeps trying; do not reboot until the red message is gone.")], ours
        return [("ok", f"Saved for good at {pd.Timestamp.now(tz='Asia/Kolkata'):%H:%M:%S} by {ev['actor']}, on GitHub ({cfg['repo']}). Receipt {ev['event_id'][:8]}.")], _read(full)


def _read(full):
    if not os.path.exists(full):
        return None
    with open(full, "rb") as fh:
        return fh.read()


def _put_file(full, data):
    """All of it or none: a power cut cannot leave half a file."""
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full + ".tmp", "wb") as fh:
        fh.write(data)
    for i in range(60):
        try:
            return os.replace(full + ".tmp", full)
        except PermissionError:                                                # Windows: somebody is reading the file at this moment
            if i == 59:
                raise
            threading.Event().wait(.05)


def _aside(rel, mine):
    """A refused version is kept too: in backups/ on a computer, in the private vault on the live app."""
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        with open(os.path.join(BACKUP_DIR, f"refused_{datetime.now():%Y%m%d_%H%M%S}_{os.path.basename(rel)}"), "wb") as fh:
            fh.write(mine)
        if LIVE:
            import vault as V
            V.keep("refused", [(os.path.basename(rel), mine)])
    except Exception:  # noqa: BLE001
        pass


def receipt(action, rel, note, by=""):
    """The record of one change. It is made before the first try, so a save tried again keeps its number. The contents themselves stay in git: before
    and after are the names git gives them. No file here states when a portfolio was published, so that is 'pending' and never guessed."""
    import editor
    now, last = pd.Timestamp.now(tz="UTC"), _LAST.get(rel)
    ev = dict(event_id=str(uuid.uuid4()), schema_version=1, at_utc=now.isoformat(timespec="seconds"), at_ist=now.tz_convert("Asia/Kolkata").isoformat(timespec="seconds"),
              actor=by or editor.name() or "background job", source="live app" if LIVE else "computer", action=action, path=rel, note=note, parent_event_id=last,
              disclosure_date=None, disclosure="pending: not stated in the file")
    _LAST[rel] = ev["event_id"]
    return ev


def _written(ev, before, after, home=None, wait=False):
    """Adds the finished record to the list. It never stops a save: on the live app it goes to the private vault and is tried again if that is away."""
    ev = dict(ev, before=blob_sha(before) if before is not None else None, after=blob_sha(after), sha256=hashlib.sha256(after).hexdigest())
    try:
        if LIVE:
            import vault as V
            V.event(ev, wait)
        else:
            f = os.path.join(home or HERE, EVENTS)
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
    except OSError:
        pass


def save_text(rel_path: str, text: str, message: str, merge=None, action="save", base: str | None = None):
    """Write a small text file next to the app (e.g. assets/feeds.json) and, when GitHub is configured, commit it so it survives a Cloud restart.
    What someone else saved in between is kept (join). base: the text this person started from, when they had it open for a while. merge: last_wins for a file replaced as a whole, or merge(GitHub's bytes, ours) for a log."""
    import editor
    no = editor.refused()
    if no:
        return [("err", no)]
    rel, ours = rel_path.replace(os.sep, "/"), text.replace("\r\n", "\n").encode("utf-8")
    disk = _read(os.path.join(HERE, rel)) if base is None else base.replace("\r\n", "\n").encode("utf-8")
    if base is not None and _clean(disk) == ours:
        return [("info", "Nothing was changed, so nothing was saved.")]
    base = None if disk is not None and _clean(disk) == ours else disk          # a job writes the file first and then asks to send it: no older version known
    how = merge if merge in (None, last_wins) else (lambda _b, theirs, mine: merge(theirs, mine))
    if base is None:
        how = how or last_wins
    try:
        return _store(rel, ours, base, message, merge=how, action=action)[0]
    except Clash as e:
        return [("err", str(e))]


def save_private(rel_path: str, text: str, message: str):
    """save_text for a file that must never be public: a dated copy of the old one first, then the disk, then GitHub only if it is private."""
    full = os.path.join(HERE, rel_path)
    if os.path.exists(full):
        os.makedirs(BACKUP_DIR, exist_ok=True)
        stem, ext = os.path.splitext(os.path.basename(full))
        shutil.copy2(full, os.path.join(BACKUP_DIR, f"{stem}_{datetime.now():%Y%m%d}{ext}"))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    if LIVE:
        import vault as V
        try:
            V.state([rel_path.replace(os.sep, "/")], message)
            return [("ok", "Saved, and stored in the private vault.")]
        except Exception as e:  # noqa: BLE001
            return [("err", f"Not stored yet: {e}. Download a copy, and do not reboot until the red message is gone.")]
    cfg = github_config()
    if not cfg:
        return [("ok", "Saved on this computer only.")]
    try:
        _commit(dict(cfg, path=rel_path.replace(os.sep, "/")), text, message, private=True)
        return [("ok", "Saved, and backed up to your private repository.")]
    except PublicRepo as e:
        return [("warn", f"Saved here, but not backed up: {e} Download a copy to be safe.")]
    except Exception as e:  # noqa: BLE001
        return [("err", f"Saved here, but the backup failed: {e}")]


def save(df: pd.DataFrame, message: str, base: pd.DataFrame | None = None, action="save"):
    """Back up, write locally, then commit to GitHub if configured. base: the holdings as they were when this person started, so that what
    others saved since is kept. The same fund and month changed by two people is refused, never overwritten.

    Returns a list of (level, text) for the UI.
    """
    import editor
    no = editor.refused()
    if no:
        return [("err", no)]
    with ALONE:
        bk = _backup()
    rel, csv = os.path.basename(data_file()), lambda d: d.to_csv(index=False, lineterminator="\n").encode("utf-8")
    try:
        out, now = _store(rel, csv(df), csv(base if base is not None else read_raw()), message, books=True, action=action)
    except Clash as e:
        st.cache_data.clear()
        return [("err", str(e))]
    if github_config():
        out.append(("info", "The live app shows it to everyone within about a minute."))
    else:
        out.append(("info", f"Backup of the file before: backups/{os.path.basename(bk)}"))
    st.cache_data.clear()
    return out
