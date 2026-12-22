"""One search box for fund houses, fund managers and funds, across every house on the dashboard.

Streamlit's selectbox narrows its list on every keystroke, so each option's label carries the names people actually
type: "IPru" finds ICICI Prudential Life, "Taher" finds Taher Badshah at Invesco, "flexi" finds Invesco Flexi Cap.
Picking an option opens that house, and for a manager or fund its Manager X-Ray, through the app's own deep links
(?provider=…&page=xray&entity=manager|fund&id=…).
"""
from __future__ import annotations

import os
import re

import pandas as pd
import streamlit as st

import provider_ctx as PC

NO_MANAGER = " · manager not parsed"   # providers/invesco_holdings.py: a fund whose managers are not read yet

# what people call each house; the label carries all of them so typing any one finds it
ALIASES = {
    "icici": ["ICICI Prudential Life Insurance", "ICICI Pru Life", "IPru Life", "IPru", "ICICI Life", "ICICI Prudential"],
    "sbi": ["SBI Life Insurance", "SBI Life", "State Bank Life"],
    "invesco": ["Invesco Mutual Fund", "Invesco MF", "Invesco India", "Invesco AMC"],
}
from providers.amc_registry import AMCS as _AMCS  # noqa: E402
for _id, _c in _AMCS.items():
    ALIASES.setdefault(_id, [_c["house"], *_c["aliases"]])
# houses not on the dashboard yet: findable, so nobody mistakes SBI MF for SBI Life, but not openable
PENDING = {
    "SBI Mutual Fund": ["SBI MF", "SBI Funds Management", "SBI AMC"],
    "ICICI Prudential Mutual Fund": ["ICICI Pru MF", "ICICI Prudential AMC", "IPru MF", "ICICI MF"],
    "HDFC Mutual Fund": ["HDFC MF", "HDFC AMC"],
    "HDFC Life": ["HDFC Life Insurance"],
    "Nippon India Mutual Fund": ["Nippon MF", "Nippon India", "Reliance MF"],
    "Kotak Mahindra Mutual Fund": ["Kotak MF", "Kotak AMC"],
    "Axis Mutual Fund": ["Axis MF", "Axis AMC"],
    "Mirae Asset Mutual Fund": ["Mirae MF", "Mirae Asset"],
    "Aditya Birla Sun Life Mutual Fund": ["ABSL MF", "Aditya Birla MF", "Birla Sun Life MF"],
    "UTI Mutual Fund": ["UTI MF", "UTI AMC"],
    "Tata Mutual Fund": ["Tata MF", "Tata AMC"],
}
_HERE = os.path.dirname(os.path.abspath(__file__))
for _id, _c in _AMCS.items():                       # registered but no data yet (a site that blocks download)
    if not os.path.exists(os.path.join(_HERE, f"{_id}_data.csv")):
        PENDING.setdefault(_c["house"], _c["aliases"])
PENDING = {k: v for k, v in PENDING.items()
           if k not in {c["house"] for i, c in _AMCS.items() if os.path.exists(os.path.join(_HERE, f"{i}_data.csv"))}}
PENDING_WHY = {"HDFC Mutual Fund": "hdfcfund.com refuses automated requests (HTTP 403)",
               "HDFC Life": "not onboarded yet",
               **{c["house"]: f"{c.get('why', 'its site blocks automatic download')}: put any holdings file in inbox/{i}/"
                  for i, c in _AMCS.items() if c.get("inbox_only")}}


def _mtimes():
    return tuple(os.path.getmtime(v["data"]) if os.path.exists(v["data"]) else 0 for v in PC.PROVIDERS.values())


@st.cache_data(show_spinner=False)
def _index(_mt):
    """[(label, kind, house, entity, id)] for every house, current manager and fund."""
    out = []
    for key, info in PC.PROVIDERS.items():
        names = ALIASES.get(key, [info["name"]])
        out.append((f"House · {names[0]} — {', '.join(names[1:])} ({info.get('kind', '')})", "house", key, None, None))
        try:
            d = pd.read_csv(info["data"], encoding="utf-8-sig", usecols=["Fund", "FM", "Date"], dtype=str)
        except (OSError, ValueError):
            continue
        d = d[d["Fund"] != d["FM"]].dropna()
        import aliases
        d["FM"] = aliases.canon_fm(d["FM"]).astype(str)
        d["_d"] = pd.to_datetime(d["Date"], format="mixed", dayfirst=True, errors="coerce")
        d["_f"] = d["Fund"].str.replace("\xa0", " ").str.strip()     # 'Maximiser Fund V\xa0' is 'Maximiser Fund V'
        cur = d.sort_values("_d").groupby("_f").tail(1)                # each fund's current team
        house = info.get("short", info["name"])
        people = {}
        for fund, team in zip(cur["Fund"], cur["FM"]):
            unread = team.endswith(NO_MANAGER)
            out.append((f"Fund · {fund.replace(chr(160), ' ').strip()} — {house}" + ("" if unread else f" · {team}"),
                        "fund", key, "fund", fund))
            for p in (x.strip() for x in team.split("&")):
                if p and p != "Not disclosed" and not unread:
                    people.setdefault(p.casefold(), [p, team, []])[2].append(fund)
        for name, team, funds in people.values():
            more = f" +{len(funds) - 3}" if len(funds) > 3 else ""
            out.append((f"Manager · {name} — {house} · {', '.join(funds[:3])}{more}", "manager", key, "manager", name))
    for name, alias in PENDING.items():
        out.append((f"House · {name} — {', '.join(alias)} (not on the dashboard yet)", "pending", None, None, name))
    for _id, _c in _AMCS.items():          # a house with no holdings yet: its funds and managers from AMFI's roster
        f = os.path.join(_HERE, "data", _id, "amfi_roster.csv")
        if os.path.exists(os.path.join(_HERE, f"{_id}_data.csv")) or not os.path.exists(f):
            continue
        r = pd.read_csv(f, encoding="utf-8-sig", dtype=str).fillna("")
        people = {}
        for fund, team in zip(r["Fund"], r["Managers"]):
            out.append((f"Fund · {fund} — {_c['short']} · {team} (holdings pending)", "pfund", None, None, _c["house"]))
            for p in (x.strip() for x in team.split("&") if x.strip()):
                people.setdefault(p, []).append(fund)
        for p, funds in people.items():
            more = f" +{len(funds) - 3}" if len(funds) > 3 else ""
            out.append((f"Manager · {p} — {_c['short']} · {', '.join(funds[:3])}{more} (holdings pending)",
                        "pmanager", None, None, _c["house"]))
    order = {"house": 0, "pending": 0, "manager": 1, "pmanager": 1, "fund": 2, "pfund": 2}   # every house first, then people, then funds
    return sorted(out, key=lambda r: (order[r[1]], r[0].casefold()))


def entries():
    """Every option, in display order: (label, kind, house, entity, id)."""
    return _index(_mtimes())


def link(house, entity=None, ident=None):
    q = {"provider": house}
    if entity:
        q.update(page="xray", entity=entity, id=ident)
    return q


BOXES = (("house", ("house", "pending"), "Fund house", "Fund house… (try IPru, Nippon, PPFAS)"),
         ("fund", ("fund", "pfund"), "Fund", "Fund… (try flexi, small cap, ELSS)"),
         ("manager", ("manager", "pmanager"), "Fund manager", "Fund manager… (try Taher, Samir, Meenakshi)"))


def _strip(label):
    return re.sub(r"^(Fund house|House|Fund|Manager|Fund manager)\s*·\s*", "", label)


def box(key, placeholder=None, scope=None):
    """Three search boxes side by side: fund house, fund, fund manager. Each narrows as you type and knows the
    names people use. `scope` limits funds and managers to one house; None searches every house."""
    idx = [r for r in _index(_mtimes()) if scope is None or r[1] == "house" or (r[2] == scope and r[1] not in ("pending", "pfund", "pmanager"))]
    picked = None
    for col, (name, kinds, label, ph) in zip(st.columns(3, gap="small"), BOXES):
        rows = [r for r in idx if r[1] in kinds]
        labels = [_strip(r[0]) for r in rows]
        with col:
            pick = st.selectbox(label, labels, index=None, key=f"{key}_{name}", placeholder=ph)
        if pick is not None and picked is None:
            picked = (f"{key}_{name}", rows[labels.index(pick)])
    if picked is None:
        return
    wkey, (_, kind, house, ent, ident) = picked
    if kind in ("pfund", "pmanager"):
        src = next((c["roster_from"] for c in _AMCS.values() if c["house"] == ident and "roster_from" in c), "AMFI's scheme summaries")
        st.info(f"{_strip(picked[1][0])}. Managers are from {src}; {ident} holdings appear once its "
                "portfolio files are in.")
        return
    if kind == "pending":
        st.info(f"{ident} is not on the dashboard yet: {PENDING_WHY.get(ident, 'queued for onboarding')}. "
                "It is a different company from any house of a similar name already here.")
        return
    st.session_state.pop(wkey, None)
    st.session_state["provider"] = house
    st.query_params.from_dict(link(house, ent, ident))
    st.rerun()
