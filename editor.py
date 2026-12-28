"""Who may change things. Opening the app and looking at it needs no sign-in: everybody with the link sees every page but My calls.

Secrets (Streamlit, Settings, Secrets), never in a file here. Every password is one person's own, at least 8 characters:
    DESK_PASSWORD = "..."          the owner signs in as Desk: everything, also My calls, the list of saved changes and undo
    [editors]                      fetch, upload, download and correct; every change carries their name
    "Name" = "their password"
With none of them set the live app is read only. In a browser on the computer it runs on, nothing is asked."""
from __future__ import annotations

import hmac
import threading
import time
from collections import deque

import streamlit as st

import datastore as DS

OWNER, SHORT, HERE = "Desk", 8, "this computer"
KEEP = ("_editor", "_results_seen", "last_stock", "_val_q")                                                            # session keys that outlive a switch of fund house
_LOCK, _WRONG, _SAVES = threading.Lock(), {}, {}
TRIES, WAIT = 10, 300                                                          # wrong passwords for one name, in how many seconds
NO = "That name and password do not match."


def people():
    """{name: (password, role)}. A password that is too short does not open anything; a name in both lists is an editor."""
    out = {}
    for role in ("viewers", "editors"):
        try:
            got = dict(DS._secret(role) or {})
        except (TypeError, ValueError):
            got = {}
        out.update({str(k).strip(): (str(v), role[:-1]) for k, v in got.items() if len(str(v)) >= SHORT and str(k).strip().lower() not in ("", OWNER.lower(), HERE)})
    pw = DS._secret("DESK_PASSWORD")
    if pw and len(str(pw)) >= SHORT:
        out[OWNER] = (str(pw), "owner")
    return out


def _page():
    """Is a page being drawn for somebody, or is this a background job?"""
    from streamlit.runtime.scriptrunner import get_script_run_ctx
    return get_script_run_ctx(suppress_warning=True) is not None


def _address():
    """Where the browser is. Streamlit says None for localhost; a blank means it does not know, and that is not localhost."""
    return st.context.ip_address


def _at_home():
    """The app runs on this very computer and the browser is on it too."""
    return not DS.LIVE and (not _page() or _address() is None)


def _who():
    """(name, role) of the person signed in here, ('', '') for nobody. Somebody taken out of the secrets, or whose password changed, is out at once."""
    if _at_home():
        return HERE, "owner"
    if not _page():
        return "", ""
    n, pw = st.session_state.get("_editor") or ("", "")
    has = people().get(n)
    return (n, has[1]) if has and hmac.compare_digest(has[0].encode(), pw.encode()) else ("", "")


def person():
    """Whoever is signed in, a viewer too."""
    return _who()[0]


def name():
    """The person signed in here when they may change things, '' for a viewer or nobody."""
    n, role = _who()
    return n if role in ("editor", "owner") else ""


def owner():
    return _who()[1] == "owner"


def enter(who, password):
    """'' when the two match, else what to say. The same words for a wrong name and a wrong password, so names cannot be found out by trying."""
    now, who = time.time(), str(who).strip().lower()
    all_ = people()
    n = next((k for k in all_ if k.lower() == who), None)
    with _LOCK:
        for k in [k for k, q in _WRONG.items() if now - q[-1] > WAIT]:
            del _WRONG[k]
        q = _WRONG.get(who, ())
        if len(q) >= TRIES:
            return "Too many wrong passwords for this name. Try again in five minutes."
        right = hmac.compare_digest((all_[n][0] if n else "\0").encode(), str(password).strip().encode())
        if not (n and right):
            _WRONG.setdefault(who, deque(maxlen=TRIES)).append(now)
            return NO
        _WRONG.pop(who, None)
    st.session_state["_editor"] = (n, all_[n][0])
    return ""


NO_CSV = """<style>[data-testid="stDataFrame"] button[aria-label*="ownload"], [data-testid="stElementToolbar"] button[aria-label*="ownload"] { display:none !important; }</style>"""


def sign_out(key):
    """For the people named in the secrets only: the way in to make changes, and the way out. With none set, or on the computer the app runs on, nothing."""
    n = person()
    if n and n != HERE and st.button(f"Sign out {n}", key=key):
        st.session_state.clear()
        st.rerun()
    if not n and people():
        with st.popover("Make changes"):
            _form(key, "door")


def _form(key, field, scope="app"):
    with st.form(f"{key}_in", border=False):
        who = st.text_input("Your name", key=f"{field}_name")
        pw = st.text_input("Password", type="password", key=f"{field}_pw")
        if st.form_submit_button("Sign in", type="primary", width="stretch"):
            say = enter(who, pw) if who.strip() and pw else "Type your name and your password."
            if not say:
                st.rerun(scope=scope)
            st.error(say)


def door(what):
    """Inside a window: True for an editor. Anybody else gets the sign-in right there, and the window goes on after it."""
    if name():
        return True
    if person():
        st.info(f"{person()} can look but not change things. Sign out at the bottom of the page and sign in as an editor to {what}.")
    elif people():
        st.write(f"Sign in to {what}. The owner's name is {OWNER}.")
        _form("window", "window", scope="fragment")
    else:
        st.info(f"No password is set on the live app yet, so nobody can {what}. In Streamlit open this app's Settings, then Secrets, and add this line above any "
                "[section], with your own password of at least 8 characters. Save, come back here and sign in as Desk.")
        st.code('DESK_PASSWORD = "your password here"', language="toml")
    return False


def download(*a, on=None, **kw):
    """st.download_button for an editor; a visitor gets nothing. on: the column it goes in."""
    return bool(name()) and (on or st).download_button(*a, **kw)


def gate(what):
    """True when this person may change things. Viewers have no button that leads here; one who gets here anyway is told why not."""
    if name():
        return True
    st.info(f"To {what} on the live app, sign in under Make changes. The owner sets the names and passwords in Streamlit, Settings, Secrets.")
    return False


def barred():
    """A page asks for a change and the person on it is not an editor. A job without a page was started by somebody who passed."""
    return _page() and not name()


def must():
    """For what cannot be taken back: stops there when the person on the page is not an editor."""
    if barred():
        raise PermissionError("only an editor can do this")


def refused():
    """Why a save from this page is not taken, or ''. datastore asks before every write, so a button without a gate still changes nothing.
    A background job has no page: it was started by somebody who passed."""
    if _at_home() or not _page():
        return ""
    n = name()
    if not n:
        return "Not saved: only an editor can change things."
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
