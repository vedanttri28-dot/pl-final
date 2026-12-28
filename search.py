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

import desk as DK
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
_HERE = os.path.dirname(os.path.abspath(__file__))
PENDING = {_c["house"]: _c["aliases"] for _id, _c in _AMCS.items() if not os.path.exists(os.path.join(_HERE, f"{_id}_data.csv"))}
PENDING_WHY = {_c["house"]: f"{_c.get('why', 'its site blocks automatic download')}. You can add its Excel sheet on the home page"
               for _c in _AMCS.values()}


def _mtimes():
    return tuple(os.path.getmtime(v["data"]) if os.path.exists(v["data"]) else 0 for v in PC.PROVIDERS.values())


@PC.shared(show_spinner=False)
def _index(_mt):
    """[(label, kind, house, entity, id)] for every house, current manager and fund."""
    out = []
    for key, info in PC.PROVIDERS.items():
        names = ALIASES.get(key, [info["name"]])
        out.append((f"House · {names[0]} — {', '.join(names[1:])} ({info.get('kind', '')})", "house", key, None, None))
        try:
            d = DK.fund_lines(info["data"])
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
    here = {i.get("house") for i in PC.PROVIDERS.values()}
    for name, alias in PENDING.items():
        if name in here:                   # its sheet was added while the server runs
            continue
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


HOLDER = "🔍  Search any stock, sector, fund, manager or house"


@PC.shared(show_spinner=False, max_entries=2)
def _everything(mt, stamp, cov):
    """{label: what it opens} for the bar on the home pages."""
    import who
    rows = entries()
    out = {r[0]: r[1:] for r in rows if r[1] in ("house", "pending")}
    out.update({f"{'Sector' if k else 'Stock'} · {v.removesuffix(' · sector')}": ("who", k, x, None) for (k, x), v in who.names().items()})
    out.update({r[0]: r[1:] for r in rows if r[0] not in out})
    return out


def everything():
    import who
    return _everything(_mtimes(), who._stamp("ratings_book.csv.gz"), os.path.getmtime(who.E.COVERAGE_PATH) if os.path.exists(who.E.COVERAGE_PATH) else 0)


def _open(key):
    ss = st.session_state
    hit = everything().get(ss.get(key))
    ss[key] = None
    if not hit:
        return
    kind, house, ent, ident = hit
    if kind == "who":                                       # a stock or a sector: who holds it, in every house
        ss.pop("provider", None)
        ss["wh_call"] = (house, ent)
        if not house:
            ss["last_stock"] = ent
        st.query_params.from_dict({"provider": "home", "view": "call"})
    elif kind in ("pending", "pfund", "pmanager"):
        st.toast(f"{ident} has no holdings here yet. Add its Excel sheet from its card on Fund houses.")
    else:
        ss["provider"] = house
        st.query_params.from_dict(link(house, ent, ident))


def bar(key="hs_all"):
    """The one search box in the top bar of every page outside a house; inside a house app.search_box sits in the same place."""
    st.selectbox("Search everything", list(everything()), index=None, key=key, on_change=_open, args=(key,), placeholder=HOLDER,
                 label_visibility="collapsed")
