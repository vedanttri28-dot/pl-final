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

import os
import shutil
import threading
import time
from datetime import datetime

import pandas as pd
import streamlit as st

HERE = os.path.dirname(os.path.abspath(__file__))
BACKUP_DIR = os.path.join(HERE, "backups")
DEFAULT_REPO = "vedanttri28-dot/pl-final"
LIVE = HERE.replace(os.sep, "/").startswith("/mount/")          # Streamlit's servers: the disk is wiped on every restart
UNSAVED = {}                                                    # {what: how to send it}: on this disk, not on GitHub yet
_RETRY = threading.Lock()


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
    shutil.copy2(data_file(), dst)
    return dst


class PublicRepo(RuntimeError):
    pass


def tries(fn, n=3):
    """GitHub drops a request now and then: ask again before calling it a failure."""
    for i in range(n):
        try:
            return fn()
        except PublicRepo:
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
    except PublicRepo:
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
    if private and repo.private is not True:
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


def save_text(rel_path: str, text: str, message: str, merge=None):
    """Write a small text file next to the app (e.g. assets/feeds.json) and,
    when GitHub is configured, commit it so it survives a Cloud restart.
    merge(GitHub's bytes, ours): for a log two people add to; without it the newer save stands."""
    out = []
    full = os.path.join(HERE, rel_path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as fh:
        fh.write(text)
    out.append(("ok", f"Saved {rel_path} locally."))
    cfg = github_config()
    if cfg:
        try:
            rel = rel_path.replace(os.sep, "/")

            def go():
                with open(full, "rb") as fh:                    # as it is when sent: a retry must not bring back an older version
                    return commit_files({rel: (None, fh.read().replace(b"\r\n", b"\n"))}, message, merge={rel: merge or (lambda _t, ours: ours)})
            send(rel, go)
            out.append(("ok", f"Committed {rel_path} to {cfg['repo']}."))
        except Exception as e:  # noqa: BLE001
            out.append(("err", f"Not on GitHub yet: {e} The app keeps trying; do not reboot until the red message is gone."))
    elif LIVE:
        out.append(("err", "Not saved for good: the app has no GITHUB_TOKEN secret, so this is gone at the next restart."))
    return out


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


def save(df: pd.DataFrame, message: str):
    """Back up, write locally, then commit to GitHub if configured.

    Returns a list of (level, text) for the UI.
    """
    out = []
    bk = _backup()
    df.to_csv(data_file(), index=False, encoding="utf-8-sig")
    out.append(("ok", f"Local file updated · backup at backups/{os.path.basename(bk)}"))
    cfg = github_config()
    if cfg:
        try:
            send(cfg["path"], lambda t=df.to_csv(index=False): _commit(cfg, t, message))
            out.append(("ok", f"Committed to {cfg['repo']}:{cfg['path']} — "
                              "Streamlit Cloud will redeploy in about a minute."))
        except Exception as e:  # noqa: BLE001 — shown to the user verbatim
            out.append(("err", str(e)))
    else:
        out.append(("info", "No GITHUB_TOKEN configured: saved locally only."))
    st.cache_data.clear()
    return out
