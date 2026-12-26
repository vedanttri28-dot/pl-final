"""Who may open the app, and who may change things in it. Nobody sees anything before signing in.

Secrets (Streamlit, Settings, Secrets), never in a file here. Every password is one person's own, at least 8 characters:
    DESK_PASSWORD = "..."          the owner signs in as Desk: everything, also the list of saved changes and undo
    [editors]                      look, fetch, upload, download and correct; every change carries their name
    "Name" = "their password"
    [viewers]                      look only
    "Name" = "their password"
With none of them set the live app stays shut. In a browser on the computer it runs on, nothing is asked; from any other computer it is."""
from __future__ import annotations

import hmac
import threading
import time
from collections import deque

import streamlit as st

import datastore as DS

OWNER, SHORT, HERE = "Desk", 8, "this computer"
KEEP = ("_editor",)                                                            # session keys that outlive a switch of fund house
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


def door():
    """The first thing on every page: a person who is not signed in gets this form and nothing below it runs."""
    if person():
        return
    from ui import theme as T
    st.markdown('<style>[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] { display:none; }'
                ' .stApp .pl-brand { display:block; font-size:1.5rem; margin:12vh 0 14px; } [data-testid="stFormSubmitButton"] button * { color:#fff !important; }</style>', unsafe_allow_html=True)
    with st.columns([1, 1.2, 1])[1]:
        st.markdown(T.BRAND, unsafe_allow_html=True)
        if not people():
            st.error("This app is shut: no passwords are set yet. The owner adds them in Streamlit, under Settings, Secrets (SAVING.md says how).")
            st.stop()
        with st.form("door", border=True):
            st.markdown("**Sign in**")
            who = st.text_input("Your name", key="door_name")
            pw = st.text_input("Password", type="password", key="door_pw")
            if st.form_submit_button("Sign in", type="primary", width="stretch"):
                say = enter(who, pw) if who.strip() and pw else "Type your name and your password."
                if not say:
                    st.rerun()
                st.error(say)
        st.caption("For PL Capital's sales desk. No name or password yet? Ask the person who runs this app.")
    st.stop()


NO_CSV = """<style>[data-testid="stDataFrame"] button[aria-label*="ownload"], [data-testid="stElementToolbar"] button[aria-label*="ownload"] { display:none !important; }</style>"""


def sign_out(key):
    """Who is signed in, and the way out. Nothing on the computer the app runs on."""
    n, role = _who()
    if n and n != HERE and st.button(f"Sign out {n}", key=key, help={"viewer": "You can look at everything here", "editor": "You can also fetch, upload, download and correct"}.get(role)):
        st.session_state.clear()
        st.rerun()


def download(*a, on=None, **kw):
    """st.download_button for an editor; a viewer gets nothing. on: the column it goes in."""
    return bool(name()) and (on or st).download_button(*a, **kw)


def gate(what):
    """True when this person may change things. Viewers have no button that leads here; one who gets here anyway is told why not."""
    if name():
        return True
    st.info(f"Your sign-in is for looking. To {what}, ask the person who runs this app to make you an editor.")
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
