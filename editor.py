"""Who may change things on the live app. Looking is open to everyone with the link; adding, editing and deleting need a code.

Secrets (Streamlit, Settings, Secrets), never in a file here:
    DESK_PASSWORD = "..."          the owner: everything, also My calls, the list of saved changes and undo
    [editors]                      one line a person: may add and correct, and every change carries their name
    "Name" = "their own code"      at least 8 characters
On a computer nothing is asked. With neither set, the live app is read only."""
from __future__ import annotations

import hmac
import threading
import time
from collections import deque

import streamlit as st

import datastore as DS

OWNER, SHORT = "Desk", 8
_LOCK, _WRONG, _SAVES = threading.Lock(), deque(), {}


def codes():
    e = DS._secret("editors")
    try:
        out = {str(k): str(v) for k, v in dict(e or {}).items() if len(str(v)) >= SHORT and str(k) != OWNER}
    except (TypeError, ValueError):
        out = {}
    pw = DS._secret("DESK_PASSWORD")
    return {**out, OWNER: str(pw)} if pw else out


def _page():
    """Is a page being drawn for somebody, or is this a background job?"""
    from streamlit.runtime.scriptrunner import get_script_run_ctx
    return get_script_run_ctx(suppress_warning=True) is not None


def name():
    """The person signed in here, '' for a reader. A person whose code was taken out of the secrets, or changed, is out at once."""
    if not DS.LIVE:
        return "this computer"
    if not _page():
        return ""
    n, code = st.session_state.get("_editor") or ("", "")
    return n if n and codes().get(n) == code else ""


def owner():
    return name() in (OWNER, "this computer")


def enter(code):
    """'' when the code is right, else what to say. After 10 wrong codes in 5 minutes everybody waits: codes cannot be guessed by trying."""
    now = time.time()
    with _LOCK:
        while _WRONG and now - _WRONG[0] > 300:
            _WRONG.popleft()
        if len(_WRONG) >= 10:
            return "Too many wrong codes. Try again in five minutes."
        hit = [n for n, c in codes().items() if hmac.compare_digest(c.encode(), str(code).strip().encode())]
        if not hit:
            _WRONG.append(now)
            return "That code is not right."
    n = OWNER if OWNER in hit else hit[0]
    st.session_state["_editor"] = (n, codes()[n])
    if n == OWNER:
        st.session_state["desk_open"] = True                                   # My calls asks for the same password
    return ""


def gate(what, key, dialog=False):
    """True when this person may change things; else the place to type the code is drawn and it is False. dialog=True keeps the dialog it is in open."""
    if name():
        return True
    if not codes():
        st.info(f"To {what}, a code is needed, and none is set up yet. The owner adds DESK_PASSWORD or [editors] to the app's secrets in Streamlit (editor.py says how).")
        return False
    with st.form(f"ed_{key}", border=False):
        a, b = st.columns([3, 1], vertical_alignment="bottom")
        got = a.text_input(f"Your code, to {what}", type="password", key=f"ed_{key}_code", placeholder="Looking needs no code")
        if b.form_submit_button("Sign in", width="stretch") and got:
            say = enter(got)
            if not say:
                st.rerun(scope="fragment" if dialog else "app")
            st.error(say)
    return False


@st.dialog("Sign in to change something")
def ask(what):
    if gate(what, "dialog", True):
        st.rerun()


def refused():
    """Why a save from this page is not taken, or ''. datastore asks before every write, so a button without a gate still changes nothing.
    A background job has no page: it was started by somebody who passed."""
    if not DS.LIVE:
        return ""
    if not _page():
        return ""
    n = name()
    if not n:
        return "Not saved: sign in with your code first."
    now = time.time()
    with _LOCK:
        q = _SAVES.setdefault(n, deque())
        while q and now - q[0][0] > 600:
            q.popleft()
        me = threading.get_ident()
        if q and q[-1][1] == me:                                               # one click can write several files: it counts once
            return ""
        if len(q) >= 60:
            return "Not saved: 60 saves in ten minutes. Try again in a few minutes."
        q.append((now, me))
    return ""
