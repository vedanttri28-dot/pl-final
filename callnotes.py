"""Management credibility on the stock view: how management answers on its newest call beside its own usual, and what it stopped saying.

Counts of words in public call transcripts, from assets/call_notes.csv and call_findings.csv (scripts/export_research.py). A lead for a question, not a score."""
from __future__ import annotations

import os

import pandas as pd
import streamlit as st

import season as S
import who as H

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
SAY = {"Stopped giving a figure": "May have stopped giving a figure", "Moved a target": "Seems to have moved a target", "Changed how a target is measured": "May have changed how a target is measured",
       "Leaves out a figure its peers give": "May leave out a figure its peers give"}


@st.cache_data(show_spinner=False, max_entries=1)
def _read(stamp):
    return tuple(pd.read_csv(os.path.join(HERE, f), keep_default_na=False, dtype=str) for f in ("call_notes.csv", "call_findings.csv"))


def read(symbol):
    """(measures, findings) of one NSE symbol; both empty when no call of it has been read."""
    ps = [os.path.join(HERE, f) for f in ("call_notes.csv", "call_findings.csv")]
    if not symbol or not all(map(os.path.exists, ps)):
        return pd.DataFrame(), pd.DataFrame()
    return tuple(t[t["symbol"].map(S.norm) == S.norm(symbol)] for t in _read(tuple(map(os.path.getmtime, ps))))


def what(t):
    a, _, b = t.partition(":")
    return SAY.get(a, a) + (f":{b}" if b else "")


def section(company):
    """One closed line on the page until somebody opens it."""
    m, f = read(S.symbols().get(company))
    with st.expander("Management credibility: how it answers on calls" + ("" if len(m) else " · no call read"), expanded=False):
        if m.empty:
            H.html('<p class="mu">No earnings call of this company has been read yet, so nothing can be said.</p>')
            return
        a = m.iloc[0]
        st.dataframe(pd.DataFrame({"On the call": m["measure"], a["call"]: m["value"], "Its own usual": m["usual"].replace("", "too few calls"), "Unusual for it": m["odd"].map({"1": "yes", "0": ""})}), hide_index=True, width="stretch")
        for r in f.itertuples():
            link = f' · <a href="{H._esc(r.url)}" target="_blank" rel="noopener">transcript</a>' if r.url.startswith("https://") else ""
            H.html(f'<p class="wh-n"><b>{H._esc(what(r.what))}</b> ({H._esc(r.before)} to {H._esc(r.now)}){link}<br><span class="mu">Before: “{H._esc(r.said_before)}”<br>Now: “{H._esc(r.said_now)}”</span></p>')
        H.html(f'<p class="mu wh-n">Words counted in {a["calls"]} call transcripts. Found by fixed rules and not checked by a person, and some will be wrong: read the transcript before raising one. '
               "Too few targets can yet be matched with filed results to say how often management meets them.</p>")
