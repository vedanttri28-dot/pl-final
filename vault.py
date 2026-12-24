"""The vault: a second, private GitHub repository, so nothing a person adds on the live app is lost when Streamlit restarts.

Streamlit wipes the live server's disk on every restart. Public houses' months go to the app's own repository (desk.publish). That one can
be read by anyone, so everything else goes here:

    originals/<month>/<where>/<file>   every uploaded file exactly as it came, stored before the app does anything with it
    waiting/<house>/<file>             uploads still being imported: a restart in the middle finishes them (resume)
    state/<path in the app>            private files the app works from (the call log, PMS and AIF holdings), put back at start (restore)

Only the live app uses it: on a computer the disk is already permanent. Secrets: VAULT_REPO (default <owner>/pl-dashboard-vault) and
VAULT_TOKEN (default GITHUB_TOKEN). It is never written to unless GitHub says, at that moment, that the repository is private."""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from datetime import datetime

import datastore as DS

HERE = os.path.dirname(os.path.abspath(__file__))
_LOCK = threading.RLock()
_S = dict(at=0.0, why="not checked yet", branch="main", restored=False, waiting={})


class NotKept(RuntimeError):
    pass


def _cfg():
    tok = DS._secret("VAULT_TOKEN") or DS._secret("GITHUB_TOKEN")
    if not tok:
        return None
    owner = DS._secret("GITHUB_REPO", DS.DEFAULT_REPO).split("/")[0]
    return dict(token=tok, repo=DS._secret("VAULT_REPO") or f"{owner}/pl-dashboard-vault", branch=_S["branch"])


def _open():
    from github import Github
    cfg = _cfg()
    if not cfg:
        raise NotKept("the app has no GITHUB_TOKEN secret")
    try:
        repo = Github(cfg["token"]).get_repo(cfg["repo"])
    except Exception as e:  # noqa: BLE001
        raise NotKept(f"{cfg['repo']} does not exist on GitHub, or the app's key cannot open it (HTTP {getattr(e, 'status', '?')})") from e
    if repo.private is not True:
        raise NotKept(f"{cfg['repo']} is public: it must be private")
    if not repo.permissions.push:
        raise NotKept(f"the app's key may read {cfg['repo']} but not write to it")
    _S["branch"] = repo.default_branch or "main"
    return repo


def why_not():
    """'' when files can be kept, else the reason. Asked again at most once a minute."""
    with _LOCK:
        if time.time() - _S["at"] > 60:
            _S["at"] = time.time()
            try:
                repo = _open()
                if not _S["restored"]:
                    _restore(repo)
                _S["why"] = ""
            except NotKept as e:
                _S["why"] = str(e)
            except Exception as e:  # noqa: BLE001
                _S["why"] = f"GitHub did not answer ({type(e).__name__})"
        return _S["why"]


def _put(files, message):
    """files: {path in the vault: bytes, or None to remove it}. One commit, all or nothing."""
    ours = lambda _theirs, mine: mine
    return DS.commit_files({p: (None, b) for p, b in files.items()}, message, private=True, merge={p: ours for p in files}, cfg=_cfg())


def _restore(repo):
    """Once per server start: private files missing from this disk come back; one that differs here is newer (this server is the only writer)."""
    import base64
    try:
        head = repo.get_git_commit(repo.get_git_ref(f"heads/{_S['branch']}").object.sha)
    except Exception as e:  # noqa: BLE001
        if getattr(e, "status", None) not in (404, 409):
            raise
        repo.create_file("README.md", "vault: start", "Private files of the PL Capital Dashboard. Written by the app (vault.py).\n")
        _S["restored"] = True                                          # a new, empty repository
        return
    tree, newer = repo.get_git_tree(head.tree.sha, recursive=True), {}
    if getattr(tree, "truncated", False):
        raise NotKept("the vault has too many files to list")
    get = lambda t: base64.b64decode(repo.get_git_blob(t.sha).content)
    for t in tree.tree:
        if t.type != "blob":
            continue
        top, _, rel = t.path.partition("/")
        if top == "state":
            full = os.path.normpath(os.path.join(HERE, rel))
            if not full.startswith(HERE + os.sep):
                continue
            if os.path.exists(full):
                with open(full, "rb") as f:
                    b = f.read()
                if DS.blob_sha(b) != t.sha:
                    newer[t.path] = b
                continue
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full + ".tmp", "wb") as f:
                f.write(get(t))
            os.replace(full + ".tmp", full)
        elif top == "waiting" and "/" in rel:
            _S["waiting"].setdefault(rel.split("/")[0], []).append((t.path, get(t)))
    if newer:
        _put(newer, "state: newer on the server")
    _S["restored"] = True


def start():
    """First thing on every page. After a restart it puts the private files back and finishes imports the restart cut off."""
    if not DS.LIVE or _S["restored"] and not _S["waiting"]:
        return
    if why_not():
        return
    with _LOCK:
        left, _S["waiting"] = _S["waiting"], {}
    if left:
        import desk as DK
        for house, files in left.items():
            _put({p: None for p, _ in files}, f"waiting: resume {house}")          # off the list first: a file that crashes the app is tried once
            DK.add_sheets(house, [(os.path.basename(p).split("_", 1)[1], b) for p, b in files])


def _name(name, data):
    return f"{hashlib.sha256(data).hexdigest()[:10]}_{re.sub(r'[^A-Za-z0-9._ -]+', '_', os.path.basename(str(name)))[-90:]}"


def keep(where, files, need=False, wait=False):
    """Store uploaded files, exactly as they came, before anything reads them. need: raise if that is not possible. wait: finish the
    import after a restart. Returns what release() takes."""
    if not DS.LIVE:
        return []
    why = why_not()
    if not why:
        put = {f"originals/{datetime.now():%Y-%m}/{where}/{_name(n, b)}": b for n, b in files}
        held = {f"waiting/{where}/{_name(n, b)}": b for n, b in files} if wait else {}
        try:
            DS.tries(lambda: _put({**put, **held}, f"upload: {where}"))
            return list(held)
        except Exception as e:  # noqa: BLE001
            why = str(e)
    if need:
        raise NotKept(f"Not added, because it could not be stored safely: {why}. Nothing changed; keep the file and try again.")
    return []


def release(held):
    """The import is finished (or refused): nothing to resume. The original stays."""
    if held:
        try:
            DS.send(held[0], lambda: _put({p: None for p in held}, "waiting: done"))
        except Exception:  # noqa: BLE001
            pass                                                       # queued: send() goes on trying


def state(rels, what, after=None):
    """Keep private files the app works from. Raises if it could not now; send() then goes on trying."""
    why = why_not()
    if why:
        raise NotKept(why)

    def go():
        files = {}
        for r in rels:
            p = os.path.join(HERE, r)
            if os.path.exists(p):
                with open(p, "rb") as f:
                    files[f"state/{r}"] = f.read()
        out = _put(files, f"state: {what}")
        if after:
            after()
        return out
    return DS.send("private " + rels[0], go)


def banner():
    """On every page of the live app, only while something is not safe yet."""
    if not DS.LIVE:
        return
    import streamlit as st
    if DS.github_config() is None:
        st.error("Nothing added here can be saved for good: the app has no GITHUB_TOKEN secret. Uploads are refused until it does.")
    elif DS.UNSAVED:
        st.error(f"Do not reboot yet: {len(DS.UNSAVED)} change(s) have not reached GitHub ({', '.join(list(DS.UNSAVED)[:3])}). "
                 "The app tries again every minute, and this message goes when they are safe.")
