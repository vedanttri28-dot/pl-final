"""PL Capital · Institutional Sales — ICICI Pru Life fund-manager terminal.

Built for a sales desk. Every page answers one of four questions:
    Who to call · Why to call · What to pitch · Did it work
Raw tables live only inside closed "Show Raw Data" expanders.

Navigation is one graph: Manager <-> Fund <-> Sector <-> Stock, reachable
from any page. Every jump goes through go(), and the URL mirrors the view
(?page=…&entity=…&id=…), so the browser's Back / Forward buttons work.

Layers
  engine.py      tested math (cleaning, ETF look-through, implied returns)
  data.py        window / benchmark aware assembly, trades net of price moves
  signals.py     who to call, pitch ideas
  webdata.py     logos, live NIFTY quote, news feeds (all fail-safe)
  datastore.py   saving (local backup + GitHub)
  ui/            CSS, Plotly look, HTML components
"""
from __future__ import annotations

import os
import re
import json
import time

import numpy as np
import pandas as pd
import plotly.graph_objects as pgo
import streamlit as st

import provider_ctx as PC
PC.install()   # before data.py: every cache below is keyed on the fund house too

import data as D
import mandates as M
import datastore as DS
import engine as E
import signals as S
import shares as SH
import webdata as W
import aliases as A
import modelport as MP
import research as RS
import desk as DK
import audit as AU
import vault as V
import editor as ED
from engine import COVERAGE_PATH as E_COV
from ui import components as C
from ui import theme as T
from ui.theme import BLUE, GOLD, GREEN, INK, MUTED, NAVY, RED

st.set_page_config(page_title="PL Capital Dashboard", page_icon="◆",
                   layout="wide", initial_sidebar_state="auto")   # open on a computer, tucked away on a phone
T.inject()
ED.door()                               # nobody signed in: the form, and nothing below this line runs
if not ED.name():                       # a viewer: the small download button Streamlit puts on every table goes too
    st.markdown(ED.NO_CSV, unsafe_allow_html=True)
# On a new screen (another fund house, another tab) Streamlit keeps the previous screen's elements, faded,
# until the new ones replace them. Hide them instead, for this run only, so two screens never overlap.
if st.session_state.pop("_fresh", False) or st.session_state.get("_app_provider") != st.session_state.get("provider"):
    st.markdown('<style>[data-testid="stElementContainer"][data-stale="true"]{display:none !important}</style>',
                unsafe_allow_html=True)

# Keep the reader's place: a click redraws the page, and while it redraws a section above can shrink for a moment,
# which on a slow server throws the page up. If the page moves without the reader scrolling and the address is
# unchanged (same tab, same item), put it back. A real jump to another tab or item changes the address: left alone.
_KEEP_PLACE_JS = r"""
(function () {
  const w = window; if (w.__plKeepPlace) return; w.__plKeepPlace = true;
  const d = w.document, CTRL = 'button,[role=radio],[role=tab],[role=option],label,input';
  let userAt = 0, clickAt = 0, held = false, good = null, goodUrl = w.location.search;
  ['wheel', 'touchmove', 'keydown'].forEach(ev => d.addEventListener(ev, () => { userAt = Date.now(); }, true));
  d.addEventListener('pointerdown', e => {
    if (e.target.closest && e.target.closest(CTRL)) clickAt = Date.now(); else { held = true; userAt = Date.now(); }
  }, true);
  d.addEventListener('pointerup', () => { if (held) userAt = Date.now(); held = false; }, true);
  d.addEventListener('click', e => { if (e.target.closest && e.target.closest(CTRL)) clickAt = Date.now(); }, true);
  setInterval(() => {
    const m = d.querySelector('[data-testid="stMain"]'); if (!m) return;
    const now = Date.now(), y = m.scrollTop, url = w.location.search;
    const redraw = now - clickAt < 6000 || !!d.querySelector('[data-stale="true"]');
    const user = held || now - userAt < 1200;
    if (url !== goodUrl) { goodUrl = url; good = y; return; }        // another tab or item: its own place
    if (user || !redraw || good === null) { good = y; return; }       // the reader moved, or nothing is redrawing
    if (good - y > 150 && m.scrollHeight - m.clientHeight >= good - 2) m.scrollTop = good;   // thrown up: put back
  }, 100);
  // Live clock: every .pl-clock shows IST time from the browser, ticking each second, so a time on screen is never
  // frozen at the last server redraw (a sleeping laptop or a busy server would otherwise leave 09:56 up at 10:06).
  const fmt = new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false});
  const fmtD = new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', weekday: 'long', day: '2-digit', month: 'long', year: 'numeric'});
  setInterval(() => {
    const t = fmt.format(new Date()), dd = fmtD.format(new Date());
    d.querySelectorAll('.pl-clock').forEach(e => { if (e.textContent !== t) e.textContent = t; });
    d.querySelectorAll('.pl-date').forEach(e => { if (e.textContent !== dd) e.textContent = dd; });
  }, 1000);
})();
"""
_FOLD_JS = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui", "fold.js"), encoding="utf-8").read()
with st.container(key="pl_keep_place"):
    # the frame only plants the script in the page itself: a listener living in the frame would die with it
    st.iframe("""<script>
const d = window.parent.document;
if (!window.parent.__plKeepPlace && !d.getElementById('pl-keep-place')) {
  const s = d.createElement('script'); s.id = 'pl-keep-place'; s.textContent = """ + json.dumps(_KEEP_PLACE_JS + _FOLD_JS) + """;
  d.head.appendChild(s);
}
</script>""", height=1)

# ─────────────────────────────────────────────────────────────────────────────
#  Provider gate: ?provider=icici | sbi. Nothing below this block runs for SBI Life or the landing
#  page, so the ICICI data, caches and session keys are never touched by the other provider.
# ─────────────────────────────────────────────────────────────────────────────
import sbi_view as PV  # noqa: E402

def _warm_core():
    c = D.load_core()
    D.load_valuations()
    D.trades(c)
    D.market_universe(c)
    D.all_sectors(c)


if DS.LIVE and not os.path.exists(E_COV):
    V._S["restored"] = False            # an update took the private files off this server's disk: fetch them again
V.start()                               # after a restart: private files back, cut-off uploads finished. Before the caches fill
PC.warm([_warm_core])   # background, once per server start: both houses' heavy data ready before first click

V.banner()
PC.register_amcs()                      # a house onboarded while the server runs is known to every module at once
_qp = st.query_params.get("provider")
if _qp in PC.PROVIDERS:
    st.session_state["provider"] = _qp
elif _qp == "home":
    st.session_state.pop("provider", None)
PROVIDER = st.session_state.get("provider")
if PROVIDER is None and st.query_params.get("page"):   # an old ICICI deep link without provider=
    PROVIDER = st.session_state["provider"] = "icici"
if PROVIDER not in PC.PROVIDERS:
    import landing
    landing.render()
    ED.sign_out("out_home")
    st.stop()
if st.session_state.get("_app_provider") != PROVIDER:   # switching house: start clean, keep nothing of the other one
    for _k in [k for k in st.session_state if k != "provider" and k not in ED.KEEP]:
        del st.session_state[_k]
    st.session_state["_app_provider"] = PROVIDER
if PROVIDER == "sbi" and st.query_params.get("page") == "archive":   # SBI's newsletter history, 2010 onwards
    PV.render()
    st.stop()
HOUSE, HS = PC.info()["name"], PC.label()   # "ICICI Pru Life" / "ICICI", "SBI Life" / "SBI"
if st.session_state.pop(f"_hyb_set_{PROVIDER}", False):   # a manager page asked for his hybrid funds: before the data loads
    st.session_state[PC.hybrid_key()] = True

# ─────────────────────────────────────────────────────────────────────────────
#  Data
# ─────────────────────────────────────────────────────────────────────────────
core = D.load_core()
val = D.load_valuations()
TR = D.trades(core)
DATES = core["dates"]
# calendar months between the first and last month-end with no holdings on file (e.g. ICICI: Jan and Sep 2026)
_on_file = {pd.Timestamp(d).strftime("%Y-%m") for d in DATES}
MISSING_MONTHS = [m for m in pd.period_range(pd.Timestamp(DATES[0]), pd.Timestamp(DATES[-1]), freq="M").strftime("%Y-%m")
                  if m not in _on_file] if DATES else []
MISSING_TXT = " and ".join(pd.Timestamp(m + "-01").strftime("%b %Y") for m in MISSING_MONTHS)
@st.cache_resource(show_spinner=False, max_entries=4)
def _all_bb(provider, n, last, _core):
    return D.company_bb(_core)


BB = _all_bb(PROVIDER, len(core["funds"]), str(DATES[-1]) if DATES else "", core)   # shared name table, then fund rows, then index rows
VAL_BY_BB = val.drop_duplicates("BB code").set_index("BB code") if not val.empty else pd.DataFrame()
SECTOR_MED = D.sector_median_pe(val)
_TEAMS = set(core["fund_fm"].values())
# every team as filed and every person in one: a co-manager has a page of his own with every fund he runs
MANAGERS = sorted(_TEAMS | {p.strip() for t in _TEAMS if " · " not in t for p in t.split("&") if p.strip()})
FUNDS = sorted(core["fund_fm"])


def fm_label(m):
    """A manager as listed anywhere: name · how many funds · their combined assets."""
    fs = [f for f, x in core["fund_fm"].items() if x == m or m in (p.strip() for p in str(x).split("&"))]
    aum = sum(D.fund_aum(f) or 0 for f in fs)
    return f"{m}   ·   {len(fs)} fund{'s' if len(fs) != 1 else ''}" + (f" · {C.cr(aum)}" if aum else "")


def fund_label(f, with_fm=False):
    """A fund as listed anywhere: name · assets (· manager)."""
    a = D.fund_aum(f)
    return f"{f}   ·   {C.cr(a) if a else 'AUM n/a'}" + (f" · {core['fund_fm'].get(f, '')}" if with_fm else "")
SECTORS = D.sectors(core)
UNIV = D.market_universe(core)                 # every NSE-listed company (assets/universe.csv)
ALL_SECTORS = D.all_sectors(core)
@st.cache_resource(show_spinner=False, max_entries=4)
def _univ_maps(provider, n, last, _univ):
    """Lookups over ~2,700 listed companies: built once per house and data version, not on every click."""
    return ({f"NSE:{r.symbol}": r for r in _univ.itertuples(index=False)},
            {r.house_co: r for r in _univ.itertuples(index=False) if r.house_co})


UNIV_ROW, UNIV_BY_HOUSE = _univ_maps(PROVIDER, len(UNIV), str(DATES[-1]) if DATES else "", UNIV) if len(UNIV) else ({}, {})
short = S.short
MGR_COLORS = dict(zip(MANAGERS, [GOLD, BLUE, "#0E9384", "#D9822B", "#7C4DDB", "#D6457E"]))


@st.cache_data(show_spinner=False)
def _tview(start, end, bench):
    return D.trades_view(core, TR, bench, start, end)


@st.cache_data(show_spinner="Ranking today's calls…")
def _calls(start, end, lens, bench):
    return S.call_list(core, D.flow_trades(core, _tview(start, end, bench), end, lens), val, end, bench)


@st.cache_data(show_spinner=False)
def _composition(start, end, lens, bench):
    return S.composition(core, D.flow_trades(core, _tview(start, end, bench), end, lens), end)


@st.cache_data(show_spinner="Scoring every fund…")
def _skill(start, end, bench):
    return D.skill_points(core, start, end, bench, D.active_shares(core, end, bench))


@st.cache_data(show_spinner=False)
def _sector_own(sector, end, bench):
    return D.sector_ownership(core, sector, end, bench)


def val_for(company):
    bb = BB.get(company)
    if bb is None or VAL_BY_BB.empty or bb not in VAL_BY_BB.index:
        return None
    return VAL_BY_BB.loc[bb]


FWD, FWD_SYM = D.forward()


def fwd_for(co):
    """Forward valuation of any stock: PL's estimate where PL covers it, else Yahoo's analyst consensus.
    -> dict(pe, who, basis, ttm, pb, ev, n, as_of) or None when nobody publishes one."""
    v = val_for(co)
    if v is not None and C.nz(v.get("pe_current")) and v["pe_current"] > 0:
        return dict(pe=float(v["pe_current"]), who="PL", basis=D.vlabel("pe_current"), ttm=v.get("pe_trailing"), pb=v.get("pb_fwd"),
                    ev=v.get("ev_ebitda_fwd"), n=None, as_of=f"{SHEET_DATE:%d %b %Y}")
    sym = co[4:] if co.startswith("NSE:") else FWD_SYM.get(co)
    if sym is None or sym not in FWD.index:
        return None
    r = FWD.loc[sym]
    return dict(pe=r["pe_fwd"] if C.nz(r["pe_fwd"]) else None, who="Consensus", basis="forward P/E", ttm=r["pe_ttm"], pb=r["pb"],
                ev=r["ev_ebitda"], n=r["analysts"], as_of=f'{pd.Timestamp(r["as_of"]):%d %b %Y}')


def fwd_txt(co):
    """'18.4x PL' / '22.1x' (consensus) / 'loss' / 'no estimate', for a table cell."""
    v = val_for(co)
    if v is not None and C.nz(v.get("pe_current")) and v["pe_current"] < 0:
        return "loss (PL)"
    f = fwd_for(co)
    return f'{f["pe"]:.1f}x' + (" PL" if f["who"] == "PL" else "") if f and f["pe"] else "no estimate"


def fwd_cards(co):
    """Valuation cards for a stock PL does not cover: consensus forward multiples, each with its source and date."""
    f = fwd_for(co)
    if not f:
        html('<p class="note">No valuation: PL does not cover it and Yahoo Finance has no figures for it.</p>')
        return
    n = f'{int(f["n"])} analyst{"s" if f["n"] > 1 else ""}' if C.nz(f["n"]) else "analyst count not given"
    html(C.kpi_row([C.kpi("Forward P/E", C.mult(f["pe"]) if f["pe"] else "no estimate", f"next fiscal year · consensus of {n}" if f["pe"] else "no analyst publishes one", small=True),
                    C.kpi("Trailing P/E", C.mult(f["ttm"]) if C.nz(f["ttm"]) else "n/a", "last 12 months, reported", small=True),
                    C.kpi("P/B", C.mult(f["pb"]) if C.nz(f["pb"]) else "n/a", "latest book value", small=True),
                    C.kpi("EV/EBITDA", C.mult(f["ev"]) if C.nz(f["ev"]) else "n/a", "last 12 months", small=True)]))
    html(f'<p class="note">Not PL numbers. Yahoo Finance consensus on {f["as_of"]}; the forward P/E is kept only when it equals price ÷ forward EPS.</p>')


# ── Names: every stock answers to its name, short name, BB code, ticker, NSE
# symbol and PL's spelling, plus any alias in assets/aliases.csv.
@st.cache_data(show_spinner=False)
def _stock_index(key="v2"):
    syms = W._symbols()
    entries = {}
    for co in core["sector_all"]:
        bb = BB.get(co)
        al = [short(co)]
        if bb:
            al += [bb, bb.replace(" IN", ""), (syms.get(bb) or "").replace(".NS", "")]
            if not VAL_BY_BB.empty and bb in VAL_BY_BB.index:
                al.append(str(VAL_BY_BB.loc[bb, "Company"]))
        entries[co] = al
    held_bb = set(BB.values())
    if not val.empty:                         # PL-covered names no fund or index holds
        for _, r in val.drop_duplicates("BB code").iterrows():
            if r["BB code"] not in held_bb and isinstance(r["Company"], str):
                b = r["BB code"]
                entries.setdefault(r["Company"], [b, b.replace(" IN", ""),
                                                  (syms.get(b) or "").replace(".NS", "")])
    f = core["funds"]
    recency = f.groupby("Company")["Date"].max().astype(str).to_dict()
    return A.build_stock_index(entries, recency)


STOCK_IX = _stock_index()


# ── PL Model Portfolio (assets/pl_model_portfolio.csv, parsed from PL's PDF) ─
@st.cache_data(show_spinner=False)
def _model(key="v1"):
    m = MP.load()
    if m.empty:                                   # first run: read the PDF if it is here
        try:
            m, _, txt = MP.build()
            with open(MP.MODEL_FILE, "w", encoding="utf-8", newline="") as fh:
                fh.write(txt)
        except Exception:
            return pd.DataFrame(columns=MP.COLS + ["company", "pool"])
    m = m.copy()
    m["company"] = [A.resolve(STOCK_IX, n) if k == "stock" else None for n, k in zip(m["name"], m["kind"])]
    m["pool"] = m["sector"].map(A.canon_sector)   # Banks + Diversified Financials -> Financials
    return m


MODEL = _model()
MODEL_STK = (MODEL[(MODEL["kind"] == "stock") & MODEL["company"].notna()].drop_duplicates("company")
             .set_index("company") if not MODEL.empty else pd.DataFrame())
MODEL_ASOF = (pd.Timestamp(MODEL["as_of"].dropna().iloc[0]).strftime("%d %b %Y")
              if not MODEL.empty and MODEL["as_of"].notna().any() else "")


# ── PL equity reports (assets/research_notes.csv, reviewed by a person) ─────
@st.cache_data(show_spinner=False)
def _reports(mtime):
    return RS.latest_by_company(RS.load_notes())


REPORTS = _reports(os.path.getmtime(RS.NOTES_FILE) if os.path.exists(RS.NOTES_FILE) else 0)


def report_for(co):
    """The newest saved PL report note for a stock, if the switch is on."""
    return REPORTS.get(co) if ss.get("use_reports", True) else None


def effective_val(co):
    """PL's view of a stock: the coverage sheet, or, when a newer PL report
    has been saved and the switch is on, that report's rating and target."""
    v = val_for(co)
    r = report_for(co)
    if not r or not str(r.get("rating") or "").strip():
        return v, None
    v = (v.copy() if v is not None else pd.Series({"rating": None, "tp": np.nan, "upside": np.nan, "cmp": np.nan,
                                                    "pl_sector": None}))
    tp, cmp_ = pd.to_numeric(r.get("tp"), errors="coerce"), pd.to_numeric(r.get("cmp"), errors="coerce")
    base = cmp_ if C.nz(cmp_) else v.get("cmp")
    v["rating"] = str(r["rating"]).strip().upper()
    if C.nz(tp):
        v["tp"] = tp
        v["upside"] = (tp / base - 1) * 100 if C.nz(base) else np.nan
    return v, r


@st.cache_data(show_spinner=False)
def _checks(key):
    return AU.run(core, val, MODEL)


CHECKS = _checks((len(core["funds"]), len(val), len(MODEL), os.path.getmtime(E_COV) if os.path.exists(E_COV) else 0))
YRS = D.val_years()
SHEET_DATE = D.sheet_date()
PROMOTER = set(D.promoter_names(core))
DK.rate_if_stale(PROVIDER, PC.info()["data"])        # ratings follow the holdings, whichever way a month came in


@st.cache_data(show_spinner=False)
def _model_pages(pdf, sectors):
    return MP.sector_pages(pdf, list(sectors)) if pdf else {}


def model_pages(sector):
    if MODEL.empty:
        return []
    secs = tuple(sorted(MODEL.loc[MODEL["kind"] == "sector", "sector"].dropna().unique()))
    return _model_pages(MP.find_pdf(), secs).get(sector, [])


def model_info(co):
    """The PL model's view of one stock, for Point 5 and the model block."""
    if MODEL.empty:
        return None
    if co not in MODEL_STK.index:
        return dict(in_model=False)
    r = MODEL_STK.loc[co]
    sec = MODEL[(MODEL["kind"] == "sector") & (MODEL["sector"] == r["sector"])]
    stance = str(sec["stance"].iloc[0]) if len(sec) and C.nz(sec["stance"].iloc[0]) else None
    nf = r["nifty_wt"] if C.nz(r["nifty_wt"]) else None
    own = ("Overweight" if nf is not None and r["pl_wt"] > nf + .05 else
           "Underweight" if nf is not None and r["pl_wt"] < nf - .05 else
           "Equal weight" if nf is not None else "Not in NIFTY 50")
    return dict(in_model=True, pl_wt=float(r["pl_wt"]), nifty_wt=nf, stance=own, sector=r["sector"],
                sec_pl=float(sec["pl_wt"].iloc[0]) if len(sec) else None,
                sec_nifty=float(sec["nifty_wt"].iloc[0]) if len(sec) else None, sec_stance=stance)


def five_things(co, v, pos, rpt=None):
    return S.talking_points(v, SECTOR_MED, pos, rpt, YRS, model_info(co), SHEET_DATE)


def model_block(co, house_fw=None, who=None, who_fw=None):
    """'PL Model Portfolio' block: stock and sector weight vs NIFTY 50, the
    stance, and where in the PDF PL writes about the sector."""
    if MODEL.empty:
        return
    m = model_info(co)
    if not m.get("in_model"):
        html(f'<div class="mblock"><div class="mb-k">PL Model Portfolio · {C.esc(MODEL_ASOF)}</div>'
             f'<div class="mb-out">Not in PL Model Portfolio (large-cap NIFTY 50 model).</div></div>')
        return
    f = lambda x: f"{x:.1f}%" if x is not None and C.nz(x) else "—"
    gap = (m["pl_wt"] - m["nifty_wt"]) if m["nifty_wt"] is not None else None
    cells = [("PL model", f(m["pl_wt"])), ("NIFTY 50", f(m["nifty_wt"]) if m["nifty_wt"] is not None else "not in index"),
             ("Gap", f"{(gap) * 100:+,.0f} bps" if gap is not None else "—"), ("Stance", m["stance"])]
    if house_fw is not None:
        cells.append((f"{HS} avg", f(house_fw)))
    if who and who_fw is not None:
        cells.append((who, f(who_fw)))
    pages = model_pages(m["sector"])
    sec = (f'{C.esc(m["sector"])}: PL {f(m["sec_pl"])} vs NIFTY 50 {f(m["sec_nifty"])} · '
           f'PL stance <b>{C.esc(m["sec_stance"] or "—")}</b>')
    ptr = (f' · PL discusses {C.esc(m["sector"])} on p. {", ".join(map(str, pages))} of the PDF' if pages else "")
    html('<div class="mblock"><div class="mb-k">PL Model Portfolio · India Strategy ' + C.esc(MODEL_ASOF) + '</div>'
         '<div class="mb-grid">' + "".join(f'<div><span>{C.esc(k)}</span><b>{v}</b></div>' for k, v in cells)
         + f'</div><div class="mb-sec">Sector · {sec}{ptr}</div></div>')


def model_line(co, house_fw=None, who=None, who_fw=None):
    """PL model weight beside NIFTY 50 and what ICICI actually holds."""
    if MODEL.empty:
        return
    if co not in MODEL_STK.index:
        html(f'<div class="model-line"><span class="m"><b>PL model</b>not in the model portfolio '
             f'({C.esc(MODEL_ASOF)})</span></div>')
        return
    r = MODEL_STK.loc[co]
    f = lambda x: f"{x:.1f}%" if C.nz(x) else "—"
    parts = [("PL model", f(r["pl_wt"])), ("NIFTY 50", f(r["nifty_wt"]) if C.nz(r["nifty_wt"]) else "not in index")]
    if house_fw is not None:
        parts.append((f"{HS} avg", f(house_fw)))
    if who and who_fw is not None:
        parts.append((who, f(who_fw)))
    html('<div class="model-line">' + "".join(f'<span class="m"><b>{C.esc(k)}</b>{v}</span>' for k, v in parts)
         + f'<span class="m"><b>Source</b>PL India Strategy, {C.esc(MODEL_ASOF)} · {C.esc(r["sector"])}</span></div>')


@st.cache_resource(show_spinner=False, max_entries=4)
def _label_store(provider, last):
    return {}


_SL = _label_store(PROVIDER, str(DATES[-1]) if DATES else "")


def stock_label(co):
    """Search label: primary name first, then the codes people type (kept across reruns: they never change)."""
    hit = _SL.get(co)
    if hit is None:
        hit = _SL[co] = _stock_label(co)
    return hit


def _stock_label(co):
    bb = BB.get(co) or ""
    sym = (W.symbol_for(bb) or "").replace(".NS", "")
    tags = [bb.replace(" IN", "")] if bb else []
    if sym and sym not in tags:
        tags.append(sym)
    seen = {A.norm(short(co))} | {A.norm(t) for t in tags} | {A.norm(bb)}
    for a in STOCK_IX["extra"].get(co, []):
        if A.norm(a) not in seen and len(tags) < 5:
            tags.append(a)
            seen.add(A.norm(a))
    tags = [t for t in tags if t]
    return short(co) + ("  ·  " + " · ".join(tags) if tags else "")


# ─────────────────────────────────────────────────────────────────────────────
#  State
# ─────────────────────────────────────────────────────────────────────────────
PAGES = ["Command Centre", "Call Sheet", "Explorer", "Manager X-Ray", "Deep-Dive", "Valuation Matrix", "Compare", "Macro & News", "Data"]
TAB = {"Command Centre": "Command", "Call Sheet": "Call Sheet", "Explorer": "Explorer", "Manager X-Ray": "X-Ray",
       "Deep-Dive": "Deep-Dive", "Compare": "Compare", "Valuation Matrix": "Valuation", "Macro & News": "Macro & News", "Data": "Data"}
SLUG = {"Command Centre": "command", "Call Sheet": "callsheet", "Explorer": "explore", "Manager X-Ray": "xray",
        "Deep-Dive": "deepdive", "Compare": "compare", "Valuation Matrix": "valuation", "Macro & News": "news", "Data": "data"}
PAGE_OF = {v: k for k, v in SLUG.items()}

ss = st.session_state
for k, v in {"page": PAGES[0], "fm": None, "fund": None, "xray_entity": "fund",
             "stock": "HDFC Bank Ltd.", "sector": "Financials", "dd_mode": "Stock",
             "sector_filter": None, "live": True, "cmp_mode": "Funds",
             "cmp_a": None, "cmp_b": None, "cmp_sa": "HDFC Bank Ltd.", "cmp_sb": "ICICI Bank Ltd.",
             "lens": "Latest month", "bench": D.MANDATE, "cs_fm": None, "cs_stock": "HDFC Bank Ltd.",
             "rs_days": 7, "use_reports": True,
             "x_fm": None, "x_fund": None, "x_sector": None, "x_stock": None, "x_ver": 0}.items():
    ss.setdefault(k, v)


def bind(name):
    """Seed a page widget (key w_<name>) from the durable key <name>.
    Streamlit forgets a widget's state on runs where it is not drawn."""
    ss[f"w_{name}"] = ss[name]


def unbind(name, then=None):
    ss[name] = ss[f"w_{name}"]
    if then:
        then()


# ─────────────────────────────────────────────────────────────────────────────
#  Navigation: one function for every jump, and the URL that mirrors it
# ─────────────────────────────────────────────────────────────────────────────
TICKER_OF = {c: b.replace(" IN", "") for c, b in BB.items()}       # HDFC Bank Ltd. -> HDFCB
COMPANY_OF = {}
for _c, _t in TICKER_OF.items():
    COMPANY_OF.setdefault(_t.upper(), _c)


def _resolve_stock(v):
    """Any alias (ticker, NSE symbol, BB code, name) -> the holdings name."""
    if not v:
        return None
    hit = COMPANY_OF.get(str(v).upper()) or (v if v in core["sector_all"] else None)
    if hit is None:
        hit = A.resolve(STOCK_IX, v)
    return hit if hit in core["sector_all"] else None


def go(page, entity=None, id=None):
    """Every navigation in the app ends here (as a widget callback)."""
    if page != ss.get("page"):
        ss["_fresh"] = True            # a new screen: hide the old one's leftovers while this one draws
    if page == "Explorer":
        lvl = {"manager": "fm", "fund": "fund", "sector": "sector", "stock": "stock"}.get(entity)
        if lvl and id:                 # a jump to a specific item starts a fresh selection
            for k in ("fm", "fund", "sector", "stock"):
                ss[f"x_{k}"] = None
            x_pick(lvl, id)
        ss.x_ver = ss.get("x_ver", 0) + 1
        ss.page = page
        return
    if page == "Call Sheet":
        if entity == "manager" and id in MANAGERS:
            ss.cs_fm = id
        elif entity == "stock" and id:
            ss.cs_stock = id
        ss.page = page
        return
    if entity == "stock" and id:
        ss.stock, ss.dd_mode = id, "Stock"
    elif entity == "sector" and id:
        ss.sector, ss.dd_mode = id, "Sector"
    elif entity == "manager" and id in MANAGERS:
        ss.fm, ss.fund, ss.xray_entity = id, None, "manager"
    elif entity == "fund" and id in core["fund_fm"]:
        ss.fund, ss.fm, ss.xray_entity = id, core["fund_fm"][id], "fund"
    ss.page = page


# The URL protocol: ?page=<slug>&entity=<stock|sector|manager|fund>&id=<value>
#
# Streamlit behaviour this relies on (checked in its frontend source):
#   * a query-param write from the script PUSHES a browser history entry;
#   * Back / Forward fire popstate, and Streamlit reruns with that URL.
# Rule: if the URL differs from the one this session last wrote, it came
# from outside (Back, Forward, a pasted link) and wins. Otherwise state is in
# charge, and the URL is written once at the END of the run, after clicks
# and page defaults have settled, so one click = exactly one history entry.
def pitch(fm, co):
    """Open the Call Sheet with this manager and this stock filled in."""
    if fm in MANAGERS:
        ss.cs_fm = fm
    if co:
        ss.cs_stock = co
    ss.page = "Call Sheet"


def _norm(q):
    """A bare URL is the Command Centre: treating them as equal means a first
    visit does not push an extra history entry for Back to stumble on."""
    q = {k: v for k, v in q.items() if k != "provider"}
    return {"provider": PROVIDER, **(q or {"page": "command"})}


def url_wanted():
    q = {"provider": PROVIDER, "page": SLUG.get(ss.page, "command")}
    if ss.page == "Manager X-Ray":
        if ss.xray_entity == "manager" and ss.fm:
            q.update(entity="manager", id=ss.fm)
        elif ss.fund:
            q.update(entity="fund", id=ss.fund)
    elif ss.page == "Explorer":
        for k in ("fm", "fund", "sector", "stock"):
            v = ss.get(f"x_{k}")
            if v:
                q[k] = TICKER_OF.get(v, v) if k == "stock" else v
    elif ss.page == "Call Sheet":
        if ss.cs_fm:
            q["manager"] = ss.cs_fm
        if ss.cs_stock:
            q["stock"] = TICKER_OF.get(ss.cs_stock, ss.cs_stock)
    elif ss.page == "Deep-Dive":
        if ss.dd_mode == "Sector" and ss.sector:
            q.update(entity="sector", id=ss.sector)
        elif ss.stock:
            q.update(entity="stock", id=TICKER_OF.get(ss.stock, ss.stock))
    return q


def url_apply():
    try:
        url = st.query_params.to_dict()
    except Exception:
        return
    url = _norm(url)
    if url == ss.get("_qp_last"):
        return
    page = PAGE_OF.get(url.get("page", ""), "Command Centre")
    if page == "Explorer":
        fm, fd, sc = url.get("fm"), url.get("fund"), url.get("sector")
        ss.x_fm = fm if fm in MANAGERS else None
        ss.x_fund = fd if fd in core["fund_fm"] else None
        if ss.x_fund:
            ss.x_fm = core["fund_fm"][ss.x_fund]
        ss.x_sector = sc if sc in SECTORS else None
        ss.x_stock = _resolve_stock(url.get("stock"))
        if ss.x_stock:
            ss.x_sector = core["sector_all"].get(ss.x_stock, ss.x_sector)
        ss.x_ver = ss.get("x_ver", 0) + 1
    if page == "Call Sheet":
        if url.get("manager") in MANAGERS:
            ss.cs_fm = url["manager"]
        co = _resolve_stock(url.get("stock"))
        if co:
            ss.cs_stock = co
    ent, ident = url.get("entity"), url.get("id")
    if ent == "stock":
        go(page, "stock", _resolve_stock(ident) or (f"NSE:{str(ident).upper()}" if f"NSE:{str(ident).upper()}"
                                                    in UNIV_ROW else str(ident) if str(ident) in UNIV_ROW else None))
    elif ent == "sector" and ident in SECTORS:
        go(page, "sector", ident)
    elif ent in ("manager", "fund"):
        go(page, ent, ident)                 # unknown ids are ignored inside go()
    else:
        ss.page = page
    ss._qp_last = url


def url_commit():
    want = url_wanted()
    try:
        if _norm(st.query_params.to_dict()) != want:
            st.query_params.from_dict(want)
    except Exception:
        pass
    ss._qp_last = want


url_apply()


def nav_pills(key, items, label=None):
    """Clickable gold pills that route. items: [(label, page, entity, id)].

    Streamlit's own pills, restyled, rather than HTML links: a link reloads
    the whole page and resets the timeline; these switch instantly and still
    write the URL, so Back works.
    """
    if not items:
        return
    seen, opts, target = set(), [], {}
    for lab, page, ent, ident in items:
        if lab in seen:
            continue
        seen.add(lab)
        opts.append(lab)
        target[lab] = (page, ent, ident)

    def _cb():
        v = ss.get(key)
        ss[key] = None
        if v in target:
            go(*target[v])

    if label:
        st.markdown(f'<p class="pill-k">{C.esc(label)}</p>', unsafe_allow_html=True)
    with st.container(key=f"np_{key}"):
        st.pills(label or key, opts, key=key, on_change=_cb, label_visibility="collapsed")


def _points(key):
    try:
        return ss[key]["selection"]["points"] or []
    except (KeyError, TypeError):
        return []


def _custom(p):
    cd = p.get("customdata")
    return list(cd) if isinstance(cd, (list, tuple)) else ([cd] if cd is not None else [])


@st.cache_data(show_spinner=False)
def _search_index(key="v1"):
    """(options, labels) for the global search: every sector, every company the funds / indices know,
    every other NSE-listed company."""
    opts, lab = [], {}
    import search as SR
    for i, r in enumerate(SR.entries()):      # fund houses (with nicknames), managers, funds: every house
        opts.append(f"SR::{i}")
        lab[f"SR::{i}"] = r[0]
    for sname in ALL_SECTORS:
        k = f"SEC::{sname}"
        n = int((UNIV["sector"] == sname).sum()) if len(UNIV) else 0
        opts.append(k)
        lab[k] = f"▦  {sname}  ·  sector" + (f"  ·  {n} listed companies" if n else "")
    for co in sorted(core["sector_all"], key=lambda c: short(c).lower()):
        opts.append(co)
        lab[co] = f"{stock_label(co)}  ·  {core['sector_all'].get(co, '')}"
    for r in UNIV.itertuples(index=False) if len(UNIV) else []:
        if not r.house_co:
            k = f"NSE:{r.symbol}"
            opts.append(k)
            lab[k] = f"{r.company}  ·  {r.symbol}  ·  {r.sector}"
    return opts, lab


# ── PL's public research (plindia.com/research), fetched and read in the background ───────────
import pl_reports as PLR

PL_SECTOR_OF_CODE = {"AUTOMOBILES": "Automobile & Ancillaries", "BANKS": "Financials", "AMC": "Financials",
                     "INSURANCE": "Financials", "LIFEINSURANCE": "Financials", "BUILDINGMATERIAL": "Construction Materials",
                     "CEMENT": "Construction Materials", "CAPITALGOODS": "Capital Goods", "CHEMICALS": "Chemicals",
                     "CONSUMER": "FMCG", "HOSPITALS": "Healthcare", "IT": "IT", "OILGAS": "Crude Oil",
                     "RETAIL": "Retailing", "INFRASTRUCTURE": "Infrastructure"}


@W.live(6 * 3600, wait=0.2, default=0)
def _pl_public_refresh():
    """Look for new PDFs on plindia.com and read them; returns the file's mtime. Never raises."""
    try:
        cov = E.load_coverage()
        b = {str(t).replace(" IN", "").strip().upper(): t for t in cov["ticker"].dropna()}
        PLR.refresh(names=_report_names(), bb_of_code=b, company_of_bb={bb: c for c, bb in BB.items()})
    except Exception:
        pass
    return os.path.getmtime(PLR.OUT) if os.path.exists(PLR.OUT) else 0


@st.cache_data(show_spinner=False)
def _pl_public(mtime):
    t = pd.read_csv(PLR.OUT, dtype=str, keep_default_na=False) if os.path.exists(PLR.OUT) else pd.DataFrame()
    if len(t):
        t["when"] = pd.to_datetime(t["report_date"].where(t["report_date"] != "", t["file_date"]), errors="coerce")
        t["sector_hint"] = [PL_SECTOR_OF_CODE.get(c.split("-")[-1], "") for c in t["code"]]
        # a rating on page 1 of a sector report belongs to some stock inside it, not to the sector
        t.loc[t["kind"] != "company", ["rating", "cmp", "tp"]] = ""
    return t


def pl_public():
    _pl_public_refresh()                          # background; serves the file as it is meanwhile
    return _pl_public(os.path.getmtime(PLR.OUT) if os.path.exists(PLR.OUT) else 0)


def pl_public_block(co=None, sector=None):
    """The newest PL public reports for a company or a sector, with links, beside the coverage sheet's call."""
    t = pl_public()
    if t.empty:
        return
    if co:
        bb = BB.get(co, "")
        g = t[(t["bb"] == bb) & (bb != "")] if bb else t.iloc[0:0]
    else:
        g = t[t["sector_hint"] == sector]
    if g.empty:
        return
    g = g.sort_values("when", ascending=False).head(4)
    v = val_for(co) if co else None
    rows = []
    for r in g.itertuples(index=False):
        call = (f'<b>{C.esc(r.rating)}</b>' + (f' · CMP ₹{float(r.cmp):,.0f}' if r.cmp else "")
                + (f' · TP ₹{float(r.tp):,.0f}' if r.tp else "")) if r.rating else ""
        head_ = re.sub(r"^[A-Z][a-z]+ \d{1,2}, \d{4}\s*", "", r.headline or "") or r.file   # date is in its own column
        rows.append(f'<li class="plr"><span class="nw-t">{r.when:%d %b %Y}</span><a href="{C.esc(r.url)}" target="_blank" '
                    f'rel="noopener noreferrer">{C.esc(head_)} ↗</a><span class="nw-s">{call}</span></li>')
    vs = ""
    if co and v is not None and len(g) and g.iloc[0]["rating"]:
        sheet = str(v.get("rating") or "").upper()
        newest = g.iloc[0]["rating"]
        vs = (f' · newest report says <b>{C.esc(newest)}</b>, coverage sheet says <b>{C.esc(sheet or "—")}</b>'
              + (" · <span class='dn'>they differ</span>" if sheet and sheet != newest else ""))
    html(f'<div class="innews"><div class="in-k">PL public research{vs}</div><ul>{"".join(rows)}</ul>'
         '<div class="note">Read automatically from plindia.com/research (page 1, fixed patterns, no AI) · '
         'refreshed every 6 hours · open the PDF for the full report</div></div>')


_LABELS = _label_store(PROVIDER + ":any", str(DATES[-1]) if DATES else "")   # kept across reruns


def any_label(x):
    if not _LABELS:
        _LABELS.update(_search_index()[1])
    return _LABELS.get(x, x)


def _on_gsearch(wkey):
    v = ss.get(wkey)
    ss[wkey] = None
    if not v:
        return
    if v.startswith("SR::"):
        import search as SR
        _, kind, house, ent, ident = SR.entries()[int(v[4:])]
        if kind == "pending":
            st.toast(f"{ident} is not on the dashboard yet.")
        elif house == PROVIDER and ent:
            go("Manager X-Ray", ent, ident)
        elif house:
            ss["provider"] = house
            st.query_params.from_dict(SR.link(house, ent, ident))
        return
    if v.startswith("SEC::"):
        go("Deep-Dive", "sector", v[5:])
    else:
        go("Deep-Dive", "stock", v)


def search_box(wkey, label="Search any stock or sector", help_=None):
    """One searchable box over all sectors and all ~2,600 listed companies; picking one opens it."""
    import search as SR
    opts, labels = _search_index()      # once per run: a cached call per option unpickled the index 2,700 times
    st.selectbox(label, opts, index=None, key=wkey, format_func=lambda x: labels.get(x, x),
                 on_change=_on_gsearch, args=(wkey,), placeholder=SR.HOLDER,
                 label_visibility="collapsed", help=help_)


def universe_table(sector, key, highlight=None):
    """Every NSE-listed company in a sector (not only what the funds hold or PL covers), searchable,
    with a few words on each and a jump to its page."""
    if UNIV.empty:
        return
    u = UNIV[UNIV["sector"] == sector]
    if u.empty:
        return
    cur, _ = _current_book()
    nf = cur.groupby("Company")["Fund"].nunique()
    html(C.section(f"Every listed company in {sector}",
                   f"{len(u)} NSE-listed names, held or not, covered or not · sources: NSE equity list, "
                   "niftyindices industry, Yahoo Finance company profile"))
    c1, c2 = st.columns([3, 2])
    q = c1.text_input("Search this sector", key=f"ut_q_{key}", placeholder="Search name, symbol, industry or words…",
                      label_visibility="collapsed")
    show = c2.segmented_control("Filter", ["All", f"Held by {HS}", "PL covers", "Neither"], default="All",
                                key=f"ut_f_{key}", label_visibility="collapsed")
    held = [int(nf.get(h, 0)) if h else 0 for h in u["house_co"]]
    pl = [(_rating_of(h) or "") if h else "" for h in u["house_co"]]
    t = pd.DataFrame({"Company": u["company"].values, "NSE": u["symbol"].values, "Industry": u["industry"].values,
                      f"{HS} funds": held, "PL rating": [p or "—" for p in pl],
                      "In indices": u["indices"].values, "About (Yahoo Finance)": u["about"].values,
                      "_key": [h or f"NSE:{sy}" for h, sy in zip(u["house_co"], u["symbol"])]})
    if q:
        m = t.drop(columns="_key").apply(lambda c: c.astype(str).str.contains(q, case=False, regex=False)).any(axis=1)
        t = t[m]
    if show == f"Held by {HS}":
        t = t[t[f"{HS} funds"] > 0]
    elif show == "PL covers":
        t = t[t["PL rating"] != "—"]
    elif show == "Neither":
        t = t[(t[f"{HS} funds"] == 0) & (t["PL rating"] == "—")]
    t = t.sort_values([f"{HS} funds", "Company"], ascending=[False, True])
    st.dataframe(t.drop(columns="_key"), hide_index=True, width="stretch", height=min(460, 38 + 35 * max(len(t), 1)),
                 column_config={"About (Yahoo Finance)": st.column_config.TextColumn(width="large"),
                                f"{HS} funds": st.column_config.NumberColumn(format="%d")})
    ok_ = f"ut_open_{key}"
    ss[ok_] = None

    def _open():
        if ss.get(ok_):
            go("Deep-Dive", "stock", ss[ok_])
    lab = dict(zip(t["_key"], t["Company"] + "  ·  " + t["NSE"]))
    st.selectbox(f"Open any of these {len(t)}", list(t["_key"]), index=None, key=ok_, on_change=_open,
                 format_func=lambda k: lab.get(k, k), placeholder="Open a company's page…")


def listed_stock_view(key):
    """A company none of the ICICI files or PL's sheet carries: what it is, its price, its news, its peers."""
    r = UNIV_ROW.get(key)
    if r is None:
        html('<p class="note">Company not found in the listed universe.</p>')
        return
    crumbs("Command Centre", "Deep-Dive", r.sector, r.company)
    html(C.page_header(r.company, "", f"{C.esc(r.sector)} · {C.esc(r.industry or 'industry not given')} · "
                                      f"NSE {C.esc(r.symbol)} · ISIN {C.esc(r.isin)} · listed {C.esc(r.listed)}"))
    html(f'<div class="note" style="margin:2px 0 12px"><b>Not in any {HOUSE} fund, not in the indices in the {HS} '
         'workbook and not on PL\'s coverage sheet.</b> Shown so every listed company can be looked up.</div>')
    if r.about:
        html(f'<div class="about-box"><p>{C.esc(r.about)}</p><span>Yahoo Finance company profile'
             + (f' · <a href="{C.esc(r.website)}" target="_blank" rel="noopener noreferrer">{C.esc(r.website)}</a>'
                if r.website.startswith("http") else "") + '</span></div>')
    q = W.stock_quote(f"{r.symbol}.NS")
    if q:
        html(C.kpi_row([C.kpi("Last price", C.rupee(q["price"]), f'{q["time"]:%d %b %H:%M} IST · Yahoo Finance'),
                        C.kpi("Today", f'{q["pct"]:+.2f}%', f'{q["chg"]:+,.2f}', cls=C.sign_cls(q["pct"])),
                        C.kpi("52-week range", f'{C.rupee(q["lo52"])} – {C.rupee(q["hi52"])}' if q["hi52"] else "n/a",
                              "low – high", small=True),
                        C.kpi("Indices", C.esc(r.indices or "none of NIFTY 500 / Total Market / Microcap 250"),
                              "niftyindices.com lists", small=True)]))
    html(C.section("Valuation", "forward and trailing · analyst consensus, not PL"))
    fwd_cards(key)
    html(C.section("News, week by week", f"every headline naming {r.company}", shut=True))
    news_by_week(r.company)
    universe_table(r.sector, f"peers_{r.symbol}", highlight=key)


# ─────────────────────────────────────────────────────────────────────────────
#  Sidebar: the timeline up front, everything else tucked away
# ─────────────────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown(f'<p class="rail-h">{PC.info()["radar"]}</p>'
                '<p class="rail-sub">Who to call · what to pitch</p>', unsafe_allow_html=True)
    PV.accent_css(PROVIDER)
    PV.switch_button(st)
    _u = PC.info().get("unit", "fund")
    if DK._AMCS.get(PROVIDER, {}).get("partial"):
        st.warning("Largest holdings only. This house names just its biggest shares, so a share missing here may still be held, "
                   "and weights do not add up to the whole fund.")
    st.toggle(f"Equity {_u}s", value=True, disabled=True, key=f"{PROVIDER}_equity_on",
              help=f"Pure equity {_u}s are always in. Debt, liquid, money market, arbitrage, index funds, ETFs and "
                   "fund-of-funds are never included.")
    if "data_hybrid" in PC.PROVIDERS[PROVIDER]:
        st.toggle("Include hybrids", key=PC.hybrid_key(),
                  help=f"Adds the house's hybrid {_u}s (balanced, aggressive hybrid, equity savings, multi asset): "
                       "their equity sleeve only. Off = equity only.")
    else:
        st.toggle("Include hybrids", value=False, disabled=True, key=f"{PROVIDER}_hybrid_na",
                  help="The monthly workbook for this house has no hybrid funds in it, so there is nothing to add.")
    if PROVIDER == "sbi":
        st.button("SBI newsletter archive · 2010 →", key="sb_archive", width="stretch",
                  on_click=lambda: st.query_params.__setitem__("page", "archive"),
                  help="Every ULIP fund (debt and hybrid too) from SBI Life's monthly newsletters since 2010: "
                       "asset mix vs mandate, returns vs benchmark, managers, products")
    ss["live"] = True                    # always live: quotes and news refresh themselves
    st.markdown('<p class="rail-live"><span class="live-dot"></span>Live · every 60s</p>',
                unsafe_allow_html=True)
    if ED.name():
        st.button("＋  Add rating update", key="sb_add_rating", type="primary", width="stretch",
              on_click=lambda: ss.__setitem__("_open_rating", True),
              help="Record a new PL rating / target for any company; it replaces the coverage sheet's call "
                   "everywhere until a newer sheet is loaded")
    st.markdown('<p class="rail-k">Timeline</p>', unsafe_allow_html=True)
    st.select_slider("Timeline", options=DATES, value=(DATES[0], DATES[-1]), key="win",
                     format_func=lambda d: pd.Timestamp(d).strftime("%b %y"), label_visibility="collapsed")
    _w0, _w1 = ss.win
    st.markdown(f'<p class="rail-range">{pd.Timestamp(_w0):%b %Y} → {pd.Timestamp(_w1):%b %Y} '
                f'<span>{sum(1 for d in DATES if _w0 <= d <= _w1)} months on file</span></p>',
                unsafe_allow_html=True)
    st.markdown('<p class="rail-k">Benchmark</p>', unsafe_allow_html=True)
    st.selectbox("Benchmark", [D.MANDATE] + [b for b in D.BENCH_CHOICES if b in core["indices"]],
                 key="bench", label_visibility="collapsed",
                 format_func=lambda b: "Mandated (own)" if b == D.MANDATE else f"Custom: {b}",
                 help="Default: every fund is measured only against its own mandated benchmark. "
                      "Pick an index here for a custom comparison; a banner then shows on every page.")
    with st.expander("Advanced"):
        st.segmented_control("Flows", ["Latest month", "Whole window"], key="lens")
        bind("use_reports")
        st.toggle("Use saved PL reports", key="w_use_reports", on_change=unbind, args=("use_reports",),
                  help="On: a stock's talking points, PL call and THE ASK use its newest PL report saved on the "
                       "Data tab (labelled with the report date). Off: the PL coverage sheet only.")
    ED.sign_out("out_side")

start, end = ss.win
if start >= end:
    start = DATES[max(0, DATES.index(end) - 1)]
LENS = "window" if ss.lens == "Whole window" else "latest"
BENCH = ss.bench or D.MANDATE
PREV = DATES[max(0, DATES.index(end) - 1)]
FLOW_LABEL = (f"{C.mon(PREV)} → {C.mon(end)}" if LENS == "latest" else f"{C.mon(start)} → {C.mon(end)}")
BENCH_LABEL = "each fund's own benchmark" if BENCH == D.MANDATE else BENCH

TV = _tview(start, end, BENCH)
FT = D.flow_trades(core, TV, end, LENS)


@st.cache_data(show_spinner=False)
def _flows(kind, start, end, lens, bench):
    """The flow summaries, cached per window: they were redone on every click."""
    ft = D.flow_trades(core, _tview(start, end, bench), end, lens)
    return {"signals": S.complex_stock_signals, "totals": S.manager_flow_totals,
            "stocks": S.manager_stock_flows}[kind](ft)


@st.cache_data(show_spinner=False)
def _sector_picks(fund, start, end, bench):
    return D.sector_pick_vs_index(core, fund, start, end, bench)


CALLS = _calls(start, end, LENS, BENCH)
ASHARE = D.active_shares(core, end, BENCH)
SKILL = _skill(start, end, BENCH)
SPLIT = float(SKILL["active_share"].median()) if len(SKILL) else 30.0


def bench_mix(funds):
    """'NIFTY 100' for one benchmark; 'NIFTY 500 ×6 · Nifty Midcap 100 ×1' for several."""
    b = pd.Series([D.bench_of(core, f, BENCH) for f in funds], dtype=object)
    if b.empty:
        return ""
    vc = b.value_counts()
    return vc.index[0] if len(vc) == 1 else " · ".join(f"{k} ×{v}" for k, v in vc.items())


BKIND = {"exact": "its own index", "near": "a near twin of it", "equity leg": "its equity part", "stand-in": "a stand-in, not a verdict"}


def official_bench(fund):
    """'Nifty 500' when a fund is measured against its own benchmark, else what it is and what stands in for it."""
    b = core["bench"][fund]
    return b["name"] if b["kind"] == "exact" or BENCH != D.MANDATE else f"{b['name']} · measured against {b['index']}, {BKIND[b['kind']]}"


def bench_tag(text, label="Benchmark"):
    return f'<span class="bm-tag"><span class="k">{C.esc(label)}</span>{C.esc(text)}</span>'

@st.dialog("Add a PL rating update", width="large")
def rating_dialog(co=None):
    """A new PL call (rating, target, headline) for one company. Saved to assets/research_notes.csv
    and used everywhere in place of the coverage sheet's rating until a newer sheet is loaded."""
    universe = sorted(core["sector_all"], key=lambda c: short(c).lower())
    v_now = val_for(co) if co else None
    if not ED.gate("add a rating"):
        return
    with st.form("rating_dialog_form", border=False):
        c1, c2 = st.columns([3, 2])
        pick = c1.selectbox("Company", universe, format_func=stock_label,
                            index=universe.index(co) if co in universe else None, placeholder="Pick the company")
        rating = c2.segmented_control("New PL rating", RS.RATINGS, default=None)
        c3, c4, c5 = st.columns(3)
        tp = c3.number_input("New target price ₹", min_value=0.0, step=1.0,
                             value=float(v_now["tp"]) if v_now is not None and C.nz(v_now.get("tp")) else 0.0)
        cmp_ = c4.number_input("CMP in the note ₹ (0 = sheet's)", min_value=0.0, step=1.0)
        date = c5.date_input("Date of the call", value=pd.Timestamp.now(tz="Asia/Kolkata").date())
        head = st.text_area("Headline, word for word from PL", height=70, placeholder="e.g. Upgrade to BUY on margin recovery")
        if v_now is not None:
            html(f'<p class="note">On the coverage sheet now: {C.esc(str(v_now.get("rating") or "—"))} · TP '
                 f'{C.rupee(v_now.get("tp"))} · CMP {C.rupee(v_now.get("cmp"))}</p>')
        ok = st.form_submit_button("Save rating update", type="primary", width="stretch")
    if ok:
        if not pick or not rating:
            st.error("Pick the company and the new rating.")
            return
        row = dict(company=pick, bb=BB.get(pick, ""), date=str(date), rating=rating, tp=f"{tp:g}" if tp else "",
                   cmp=f"{cmp_:g}" if cmp_ else "", headline=head.strip(), source="rating update (by hand)",
                   added=pd.Timestamp.now(tz="Asia/Kolkata").strftime("%Y-%m-%d %H:%M"))
        with DS.ALONE:
            ss["_save_msgs"] = DS.save_text("assets/research_notes.csv", RS.notes_csv(RS.load_notes(), row),
                                            f"data: PL rating update for {short(pick)}")
        _reports.clear()
        good = ss["_save_msgs"][0][0] == "ok"
        st.toast(f"Saved: {short(pick)} → {rating}" if good else ss["_save_msgs"][0][1], icon="✅" if good else "⚠️")
        st.rerun()


if ss.pop("_open_rating", False):
    rating_dialog()

with st.sidebar:
    if BENCH in D.SECTOR_INDICES:
        st.markdown(f'<p class="note" style="color:#A87B07">Comparing diversified funds with {BENCH}: '
                    'active share is high by construction.</p>', unsafe_allow_html=True)
    with st.expander("How the numbers work"):
        st.markdown(
            '<p class="note">'
            '<b>Bank ETFs</b> are split into the banks inside them, so a fund holding ICICI Bank via an ETF '
            'shows that exposure.<br><br><b>Real buys / sells</b>: the change in a position after removing '
            'what the price move alone would have done.<br><br><b>Returns</b> are month-end closing '
            'prices adjusted for dividends and splits, times the weights held. So fund returns are holdings-based: before fees, '
            'cash and trades inside a month.<br><br><b>Benchmarks</b>: each fund is measured only against its own official '
            'benchmark (AMFI scheme performance page), with month-end weights published by index funds; a manager figure is the average of that manager&rsquo;s funds, each against its own.<br><br>'
            '<b>Financials</b> pools Bank, Finance and Insurance (assets/aliases.csv), judged against Nifty '
            'Financial Services. Active share is stock by stock, so pooling sectors does not change it. P/E '
            'medians stay at PL\'s own sub-sector (Banks, Insurance, NBFC).<br><br><b>Valuations</b> come from '
            'PL coverage. Nothing is estimated or generated.</p>', unsafe_allow_html=True)
    with st.expander("Symbols and labels"):
        keys = [("▲ / ▼", "bought / sold (green / red), or a PL Buy / Sell side"),
                ("◆ in a pill", f"a company {HS} holds, named in a headline"),
                ("Ringed diamond", "on the skill matrix: a manager, the average of their funds"),
                ("Dot size", "on the skill matrix: fund AUM"),
                ("Stars", "skill matrix group: above-median active share and beating their benchmark"),
                ("Quiet Winners", "beating the benchmark while staying close to it"),
                ("Stubborn", "big bets that are behind the benchmark"),
                ("Passive & Lagging", "close to the index and behind it"),
                ("Urgency 0-100", "45% how much they traded, 20% new or exited names, 35% size of the PL pitch; "
                                  "each a rank among the managers"),
                ("Active share", "how different a fund is from its own benchmark: 0% = a copy, 100% = nothing in common"),
                ("bps", "basis points: 2.00% vs 1.50% is +50 bps; 100 bps = 1 percentage point"),
                ("FY26A / FY27E", "A = actual reported results, E = PL estimate"),
                ("TRIM", "PL still rates it Buy / Hold, but the price is past PL's target"),
                ("RESTRICTED", f"{HS} promoter group (IRDAI): ETF exposure only, never an ask"),
                ("LAST CLOSE", "market shut: the price is the last close, not live"),
                ("PL sheet / Holdings / Our calc", f"where a number came from: PL as published, {HS} disclosures, "
                                                   "or worked out here from those"),
                ("Every formula", "Data tab → How every number is worked out")]
        st.markdown('<dl class="keys">' + "".join(f'<dt>{C.esc(k)}</dt><dd>{C.esc(v)}</dd>' for k, v in keys)
                    + '</dl>', unsafe_allow_html=True)

# ── Header: the tabs and the brand, on every page ────────────────────────
# Native st.buttons (each click is a Streamlit callback: go() switches the
# view, and url_commit() at the end of the run writes ?page=… to the URL,
# which adds the browser-history entry). Laid out in normal flow, with no
# position:fixed and nothing layered on top, so they are always clickable.
if ss.page not in PAGES:
    ss.page = PAGES[0]
with st.container(key="pl_head", horizontal=True):
    with st.container(key="pl_nav", horizontal=True, gap=None):
        st.button("⌂ All houses", key="nav_home", on_click=PV._to_landing, help="Back to the page with every fund house")
        for i, p in enumerate(PAGES):
            st.button(TAB[p], key=f"nav_{i}", type="primary" if p == ss.page else "secondary",
                      on_click=go, args=(p,))
    st.markdown('<span class="pl-side" role="button" tabindex="0">☰ Filters</span><span class="pl-fold-all">Minimise all</span>', unsafe_allow_html=True)
    st.markdown(T.BRAND, unsafe_allow_html=True)
    with st.container(key="pl_find"):
        search_box("gsearch_sb")

# Known holes in the provider's own source documents, said where the numbers are read rather than in a log.
GAPS = D.data_gaps()
if len(GAPS):
    _g = GAPS[GAPS["Month"].between(pd.Timestamp(ss.win[0]).strftime("%Y-%m"), pd.Timestamp(ss.win[1]).strftime("%Y-%m"))]
    if len(_g):
        _cut = _g[_g["Missing_pct"].notna()]
        _msg = (f"**Data gaps in {HOUSE}'s published documents ({len(_g)} in this timeline).** "
                + (f"{len(_cut)} fund-months come from portfolio PDFs that {HS} cut off before the end of the stock list, "
                   f"so up to {_cut['Missing_pct'].max():.1f}% of a fund's equity is not disclosed there; weights shown are what "
                   f"was published, and a stock missing from a cut-off list is not counted as bought or sold. " if len(_cut) else "")
                + (f"{len(_g) - len(_cut)} fund-months have no portfolio at all." if len(_g) > len(_cut) else ""))
        with st.expander("⚠ " + _msg.split("**")[1], expanded=False):
            st.markdown(_msg)
            st.dataframe(_g.assign(Month=pd.to_datetime(_g["Month"] + "-01").dt.strftime("%b %Y"))
                         .rename(columns={"Missing_pct": "Equity not listed (% of AUM)"}),
                         hide_index=True, width="stretch")


def _fmt_px(label, q):
    if label in ("US 10Y",):
        return f"{q['price']:.2f}%"
    if label in ("USD/INR",):
        return f"₹{q['price']:.2f}"
    if label in ("BRENT", "GOLD", "SILVER"):
        return f"${q['price']:,.2f}"
    return f"{q['price']:,.2f}"


@st.fragment(run_every="60s", parallel=True)
def market_tape():
    """The tape across the top of every page: India, overnight markets and
    macro, with day change and time. Refreshes itself every minute."""
    rows = W.TAPE["India"] + W.TAPE["Macro"] + W.TAPE["Overnight"]
    qs = W.quotes(W.TAPE_SYMS)            # one shared fetch with the pulse board
    cells, n_ok = [], 0
    for lab, sym in rows:
        q = qs.get(sym)
        if q is None:
            cells.append(f'<span class="tp-i"><b>{C.esc(lab)}</b><span class="mu">—</span></span>')
            continue
        n_ok += 1
        cls = "up" if q["chg"] >= 0 else "dn"
        cells.append(f'<span class="tp-i"><b>{C.esc(lab)}</b><span class="tp-p">{_fmt_px(lab, q)}</span>'
                     f'<span class="{cls}">{"▲" if q["chg"] >= 0 else "▼"} {q["pct"]:+.2f}%</span></span>')
    now = pd.Timestamp.now(tz="Asia/Kolkata")
    badge = ('<span class="tp-live"><span class="live-dot"></span>LIVE</span>' if n_ok else
             '<span class="tp-live off">OFFLINE</span>')
    track = "".join(cells)
    st.markdown(f'<div class="tape">{badge}<div class="marquee"><div class="track">{track}{track}</div></div>'
                f'<span class="tp-t"><span class="pl-clock">{now:%H:%M}</span> IST</span></div>', unsafe_allow_html=True)


W.prewarm(W.load_feeds())          # every live fetch starts now, in the background
if ss.page in ("Command Centre", "Macro & News"):
    market_tape()
if BENCH != D.MANDATE:
    st.markdown(f'<div class="bench-banner">◆ Custom comparison: <b>all funds vs {C.esc(BENCH)}</b>. '
                'Every active share, gap and alpha below is against this index, not the funds\' mandated '
                'benchmarks. Switch back under <b>Benchmark</b> in the sidebar.</div>', unsafe_allow_html=True)


def _padded(fig):
    """x-range with 45% headroom each side, so 'outside' bar labels fit."""
    xs = [v for tr in fig.data for v in (tr.x if tr.x is not None else []) if v is not None and v == v]
    if not xs:
        return None
    lo, hi = min(min(xs), 0), max(max(xs), 0)
    span = (hi - lo) or 1
    return [lo - span * .45, hi + span * .45]


def _axis_title(fig, ax):
    try:
        t = getattr(fig.layout, ax).title.text
        return re.sub(r"<[^>]+>", "", t) if t else None
    except Exception:
        return None


def fig_table(fig):
    """The numbers behind a figure, read straight from its traces: one row per point
    (or a grid for a heatmap), so the table can never disagree with the chart."""
    frames = []
    xt, yt = _axis_title(fig, "xaxis") or "x", _axis_title(fig, "yaxis") or "y"
    for i, tr in enumerate(fig.data):
        name = getattr(tr, "name", None) or f"Series {i + 1}"
        kind = tr.type
        try:
            if kind == "heatmap" and tr.z is not None:
                z = pd.DataFrame(list(tr.z), index=list(tr.y) if tr.y is not None else None,
                                 columns=list(tr.x) if tr.x is not None else None)
                return z.reset_index().rename(columns={"index": yt})
            if kind in ("pie",) and tr.labels is not None:
                frames.append(pd.DataFrame({"Label": list(tr.labels), "Value": list(tr.values)}).assign(Series=name))
            elif kind in ("treemap", "sunburst") and tr.labels is not None:
                frames.append(pd.DataFrame({"Label": list(tr.labels),
                                            "Parent": [str(x).split("::", 1)[-1] for x in (tr.parents or [""] * len(tr.labels))],
                                            "Value": list(tr.values) if tr.values is not None else None}))
            elif tr.x is not None or tr.y is not None:
                x = list(tr.x) if tr.x is not None else [None] * len(tr.y)
                y = list(tr.y) if tr.y is not None else [None] * len(x)
                if getattr(tr, "orientation", None) == "h":
                    df = pd.DataFrame({yt: y, xt: x})
                else:
                    df = pd.DataFrame({xt: x, yt: y})
                if getattr(tr, "text", None) is not None and not isinstance(tr.text, str) and len(tr.text) == len(df):
                    lab = [re.sub(r"<[^>]+>", " ", str(t)).strip() for t in tr.text]
                    if any(lab) and not all(l == "" for l in lab):
                        df["Label"] = lab
                frames.append(df.assign(Series=name))
        except Exception:
            continue
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    # Many line series over the same x: one row per x, one column per series
    if xt in out.columns and yt in out.columns and "Label" not in out.columns and out["Series"].nunique() > 1 \
            and not out.duplicated([xt, "Series"]).any():
        try:
            w = out.pivot(index=xt, columns="Series", values=yt).reset_index()
            w.columns.name = None
            return w
        except Exception:
            pass
    if out["Series"].nunique() == 1:
        out = out.drop(columns="Series")
    for c in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[c]):
            out[c] = out[c].dt.strftime("%d %b %Y")
    return out


def chart(fig, key=None, on_select=None, table=None):
    """Every chart on the dashboard, with its table one click away (tab 'Table').
    table: a DataFrame to show instead of the numbers read from the figure."""
    kw = dict(key=key, on_select=on_select, selection_mode="points") if on_select else {"key": key}
    tab_c, tab_t = st.tabs(["Chart", "Table"])
    with tab_c:
        try:
            _chart_find(fig, key)
        except Exception:
            pass                      # the search is a convenience; the chart always draws
        st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG, **kw)
    with tab_t:
        try:
            df = table if table is not None else fig_table(fig)
        except Exception:
            df = pd.DataFrame()
        if df is None or df.empty:
            st.caption("No numbers behind this chart.")
        else:
            if len(df) > 12:
                q_ = st.text_input("Search this table", key=f"tq_{key or id(fig)}", placeholder="Search…",
                                   label_visibility="collapsed")
                if q_:
                    df = df[df.apply(lambda c: c.astype(str).str.contains(q_, case=False, regex=False)).any(axis=1)]
            num = df.select_dtypes("number").columns
            st.dataframe(df.style.format({c: "{:,.2f}" for c in num}, na_rep="—"), hide_index=True, width="stretch",
                         height=min(520, 38 + 35 * len(df)))
            ED.download("Download CSV", df.to_csv(index=False).encode(), f"{key or 'chart'}.csv",
                               key=f"dlc_{key or id(fig)}_{len(df)}", type="tertiary")


def _chart_find(fig, key):
    """'Find on this chart': type-ahead over the chart's own rows, lines or points. Picks stay bright, the rest fade."""
    d = list(fig.data)
    if not d or not key:
        return
    t0, kind, labels = d[0], d[0].type, []
    if kind == "heatmap":
        labels = [str(v) for v in (t0.y if t0.y is not None else [])]
    elif kind == "bar" and len(d) == 1:
        labels = [str(v) for v in ((t0.y if t0.orientation == "h" else t0.x) or [])]
    elif kind == "scatter":
        lines = [t for t in d if t.mode and "lines" in t.mode and t.name]
        if len(lines) >= 6:
            kind, labels = "lines", [t.name for t in lines]
        elif t0.customdata is not None and len(t0.customdata) and isinstance(t0.customdata[0][0], str):
            kind, labels = "points", [str(r[0]) for r in t0.customdata]
    uniq = list(dict.fromkeys(l for l in labels if l))
    if len(uniq) < 6:
        return
    picks = st.multiselect("Find on this chart", uniq, key=f"cf_{key}", label_visibility="collapsed",
                           placeholder=f"🔍  Find on this chart: type any of the {len(uniq)} names, pick several")
    if not picks:
        return
    P = set(picks)
    if kind == "heatmap":
        for i, v in enumerate(labels):
            if v not in P:
                fig.add_shape(type="rect", xref="paper", x0=0, x1=1, yref="y", y0=i - .5, y1=i + .5,
                              fillcolor="rgba(246,243,236,.8)", line_width=0, layer="above")
        fig.update_yaxes(tickmode="array", tickvals=labels, ticktext=[f"<b>▶ {v}</b>" if v in P else v for v in labels])
    elif kind == "bar":
        t0.marker.opacity = [1 if v in P else .18 for v in labels]
    elif kind == "lines":
        for t in d:
            if t.name in P:
                t.update(opacity=1, line=dict(width=4))
            elif t.mode and "lines" in t.mode:
                t.update(opacity=.12)
    elif kind == "points":
        t0.marker.opacity = [1 if v in P else .15 for v in labels]
        t0.marker.size = [16 if v in P else 7 for v in labels]
        t0.text = [v if v in P else "" for v in labels]


def html(s):
    st.markdown(s, unsafe_allow_html=True)


def crumbs(*parts):
    trail = ' <span class="mu">›</span> '.join(C.esc(p) for p in parts if p)
    html(f'<p class="note" style="margin:0 0 6px 0;letter-spacing:.06em">{trail}</p>')
    if ss.page != "Command Centre":
        st.button("← Command Centre", key="back_cc", on_click=go, args=("Command Centre",))


# ─────────────────────────────────────────────────────────────────────────────
#  Shared visuals
# ─────────────────────────────────────────────────────────────────────────────
QUAD_TINT = {"Stars": "rgba(18,128,92,.08)", "Quiet Winners": "rgba(43,89,195,.07)",
             "Stubborn": "rgba(200,55,61,.07)", "Passive & Lagging": "rgba(91,101,119,.08)"}
QUAD_INK = {"Stars": GREEN, "Quiet Winners": BLUE, "Stubborn": RED, "Passive & Lagging": MUTED}


def skill_matrix(key, highlight_fm=None, height=520):
    """Conviction (active share) vs result (excess return vs benchmark).
    The chart only; the quadrant cards are skill_cards()."""
    pts = SKILL
    if pts.empty:
        html('<p class="note">Not enough priced periods in this window to score funds.</p>')
        return
    x_lo, x_hi = pts["active_share"].min() - 3, pts["active_share"].max() + 3
    pts = pts.assign(excess_pp=pts["excess_pp"] * 100)          # shown in bps
    pad = max(100.0, (pts["excess_pp"].abs().max()) * 0.25)
    y_lo, y_hi = min(pts["excess_pp"].min(), 0) - pad, max(pts["excess_pp"].max(), 0) + pad
    html('<div class="quad-key">' + "".join(
        f'<span><i style="background:{QUAD_INK[q]}"></i>{q} <em>{pos}</em></span>'
        for q, pos in [("Stars", "top right"), ("Quiet Winners", "top left"), ("Stubborn", "bottom right"),
                       ("Passive & Lagging", "bottom left")])
         + f'<span><i style="background:transparent;border-left:2px dotted {GOLD}"></i>house median active share '
           f'<em>{SPLIT:.0f}%</em></span></div>')
    fig = pgo.Figure()
    tint = QUAD_TINT
    for (x0, x1, y0, y1, name) in [(SPLIT, x_hi, 0, y_hi, "Stars"), (x_lo, SPLIT, 0, y_hi, "Quiet Winners"),
                                   (SPLIT, x_hi, y_lo, 0, "Stubborn"), (x_lo, SPLIT, y_lo, 0, "Passive & Lagging")]:
        fig.add_shape(type="rect", x0=x0, x1=x1, y0=y0, y1=y1, fillcolor=tint[name], line_width=0, layer="below")
    for (x, y, xa, ya, (name, what)) in [(x_hi, y_hi, "right", "top", D.QUADRANTS[(True, True)]),
                                          (x_lo, y_hi, "left", "top", D.QUADRANTS[(False, True)]),
                                          (x_hi, y_lo, "right", "bottom", D.QUADRANTS[(True, False)]),
                                          (x_lo, y_lo, "left", "bottom", D.QUADRANTS[(False, False)])]:
        fig.add_annotation(x=x, y=y, xanchor=xa, yanchor=ya, showarrow=False, align=xa,
                           text=f"<b>{name}</b><br><span style='font-size:11px'>{what.split(': ', 1)[-1][:1].upper() + what.split(': ', 1)[-1][1:]}</span>",
                           font=dict(color=QUAD_INK[name], size=12), xshift=-8 if xa == "right" else 8,
                           yshift=-6 if ya == "top" else 6)
    fig.add_vline(x=SPLIT, line=dict(color="rgba(168,123,7,.45)", width=1, dash="dot"))
    fig.add_hline(y=0, line=dict(color="rgba(15,27,45,.3)", width=1))
    aum = pd.to_numeric(pts["aum"]).fillna(0)
    size = 14 + 26 * np.sqrt(aum / max(aum.max(), 1))
    for fm in MANAGERS:
        g = pts[pts["FM"] == fm]
        if g.empty:
            continue
        dim = highlight_fm is not None and fm != highlight_fm
        fig.add_scatter(
            x=g["active_share"], y=g["excess_pp"], mode="markers", name=fm,
            marker=dict(size=size[g.index], color=MGR_COLORS.get(fm, GOLD), opacity=.18 if dim else .85,
                        line=dict(color="rgba(15,27,45,.35)" if not dim else "rgba(0,0,0,0)", width=1)),
            customdata=[["fund", f] for f in g["Fund"]],
            text=[f"<b>{f}</b><br>{fm}<br>Active share {a:.1f}%<br>vs {b}: {e:+,.0f} bps<br>"
                  f"{D.quadrant(a, e, SPLIT)[0]}"
                  for f, a, e, b in zip(g["Fund"], g["active_share"], g["excess_pp"], g["bench"])],
            hovertemplate="%{text}<extra></extra>")
        # The manager himself: the average of his funds, as a ringed diamond
        fig.add_scatter(
            x=[g["active_share"].mean()], y=[g["excess_pp"].mean()], mode="markers",
            marker=dict(symbol="diamond", size=20, color="rgba(0,0,0,0)",
                        line=dict(color=MGR_COLORS.get(fm, GOLD), width=2.5),
                        opacity=.3 if dim else 1),
            customdata=[["manager", fm]], showlegend=False,
            hovertemplate=f"<b>{fm}</b><br>average of {len(g)} funds<extra></extra>")
    fig.update_xaxes(title="Active share · how different from the index (%)", range=[x_lo, x_hi],
                     ticksuffix="%")
    fig.update_yaxes(title="Beat benchmark by (bps, ₹100 gap)", range=[y_lo, y_hi], ticksuffix=" bps", tickformat=",.0f")
    T.polish(fig, height=height)
    fig.update_layout(legend=dict(orientation="h", y=-0.18, x=0.5, xanchor="center"))

    def _on_click():
        p = _points(key)
        if p:
            cd = _custom(p[0])
            if len(cd) == 2 and cd[0] in ("fund", "manager"):
                go("Explorer", cd[0], cd[1])

    chart(fig, key=key, on_select=_on_click)


def skill_cards(highlight_fm=None):
    """The four quadrants as equal cards: who sits where, and the sales line."""
    pts = SKILL
    if pts.empty:
        return
    # The gaps, spelled out: which funds sit where, and what to do about it
    cards = []
    for name, prompt in [D.QUADRANTS[(True, True)], D.QUADRANTS[(False, True)],
                         D.QUADRANTS[(True, False)], D.QUADRANTS[(False, False)]]:
        members = [r for r in pts.itertuples(index=False)
                   if D.quadrant(r.active_share, r.excess_pp, SPLIT)[0] == name]
        if highlight_fm:
            members = [r for r in members if r.FM == highlight_fm]
        lst = "<br>".join(f'{C.esc(r.Fund)} <span class="mu">· {C.esc(r.FM.split()[0])} · '
                          f'{(r.excess_pp) * 100:+,.0f} bps</span>' for r in sorted(members, key=lambda r: -r.excess_pp)[:6])
        cards.append(f'<div class="glass quad" style="border-top:3px solid {QUAD_INK[name]}"><div class="qn" style="color:{QUAD_INK[name]}">{name}</div><div class="qp">{prompt}</div>'
                     f'<div class="qf">{lst or "<span class=mu>—</span>"}</div></div>')
    html(C.kpi_row(cards, "quad-row"))
    html(f'<p class="note" style="margin-top:10px">Vertical line: the median active share of this fund house '
         f'({SPLIT:.1f}%). Every fund here sits between {SKILL["active_share"].min():.0f}% and '
         f'{SKILL["active_share"].max():.0f}%, so the textbook 60% "closet indexer" line would put them all on one '
         f'side. Returns are estimated from holdings, before fees and cash, over {C.mon(start)} – {C.mon(end)}. '
         'Click a dot to open that fund, a diamond to open the manager.</p>')


def market_status(now=None):
    now = now or pd.Timestamp.now(tz="Asia/Kolkata")
    if now.weekday() >= 5:
        return "closed", "Market closed · weekend"
    hm = now.hour * 60 + now.minute
    if hm < 9 * 60:
        return "pre", "Pre-market · NSE opens 9:15"
    if hm < 9 * 60 + 15:
        return "pre", "Pre-open session · 9:00–9:15"
    if hm <= 15 * 60 + 30:
        return "open", "Market open · closes 15:30"
    return "closed", "Market closed · reopens 9:15"


@st.cache_data(show_spinner=False)
def _news_names(key="v1"):
    """{company: [names to look for in a headline]}: the short name and the
    user's aliases (4+ letters). Tickers are left out: too many are words."""
    out = {}
    for co in set(core["sector_all"]) | set(COMPANY_OF.values()):
        al = [short(co)] + [a for a in STOCK_IX["extra"].get(co, []) if len(a) >= 4 and not a.isupper()]
        out[co] = [a for a in dict.fromkeys(al) if len(a) >= 4]
    return out


@st.cache_data(show_spinner=False, max_entries=30)
def _headline_links(titles):
    """Companies, themes and sectors per headline. Cached per set of headlines, so the
    matching runs once per news refresh, not on every page."""
    names, secs = _news_names(), tuple(SECTORS)
    return [W.link_headline(t, names, secs) for t in titles]


def news(feeds):
    items, offline = W.all_headlines(feeds)
    links = _headline_links(tuple(it["title"] for it in items))
    return [{**it, **lk} for it, lk in zip(items, links)], offline


news.clear = W.all_headlines.clear


def news_now():
    return news(tuple(W.load_feeds()))


def news_for(company=None, sector=None, n=4):
    items, _ = news_now()
    hit = [it for it in items if (company and company in it["companies"]) or (sector and sector in it["sectors"])]
    return hit[:n]


def in_the_news(company=None, sector=None):
    """'In the news now' strip for a stock or sector view."""
    hit = news_for(company, sector)
    if not hit:
        return
    rows = "".join(f'<li><span class="nw-t">{_ago(it)}</span><a href="{C.esc(it["link"])}" target="_blank" '
                   f'rel="noopener noreferrer">{C.esc(W.clean_title(it))}</a><span class="nw-s">{C.esc(W.publisher(it))}</span></li>'
                   for it in hit)
    html(f'<div class="innews"><div class="in-k"><span class="live-dot"></span>In the news now</div><ul>{rows}</ul>'
         '<div class="note">Headlines that name this company or a word tied to this sector · keyword match, '
         'not a judgement</div></div>')


@st.fragment(run_every="20s", parallel=True)
def news_by_week(co):
    """Every headline naming the company, grouped by week (Mon–Sun), oldest week first.
    Past months come from Google News search; refreshes itself while the history is still loading."""
    rk = f"nbw_range_{co}"
    ss.setdefault(rk, 3)
    q = f'"{short(co)}" (share OR shares OR stock OR results OR NSE OR BSE OR dividend)'
    with st.container(horizontal=True, vertical_alignment="center"):
        html('<p class="pill-k" style="margin:0">Look back</p>')
        st.segmented_control("Look back", [1, 3, 6, 12], key=rk, label_visibility="collapsed",
                             format_func=lambda m: f"{m} month{'s' if m > 1 else ''}")
        ok = f"nbw_order_{co}"
        ss.setdefault(ok, "Oldest week first")
        st.segmented_control("Order", ["Oldest week first", "Newest week first"], key=ok, label_visibility="collapsed")
    months = ss.get(rk) or 3
    hist = W.news_history(q, max(months, 1))
    live_items = [it for it in news_now()[0] if co in it["companies"]]
    allit, seen = [], set()
    for it in list(hist) + live_items:
        k = re.sub(r"[^a-z0-9]", "", W.clean_title(it).lower())[:70]
        if it.get("ts") is None or k in seen:
            continue
        seen.add(k)
        allit.append(it)
    if not W.ready(W.news_history, q, max(months, 1)):
        html('<p class="note">Loading past headlines from Google News… this fills in within a few seconds.</p>')
    if not allit:
        html('<p class="note">No headlines found for this company in the window.</p>')
        return
    df = pd.DataFrame({"ts": [pd.Timestamp(it["ts"]).tz_convert("Asia/Kolkata").tz_localize(None) for it in allit],
                       "title": [W.clean_title(it) for it in allit], "pub": [W.publisher(it) for it in allit],
                       "link": [it["link"] for it in allit]})
    cutoff = pd.Timestamp.now() - pd.DateOffset(months=months)
    df = df[df["ts"] >= cutoff].sort_values("ts")
    df["week"] = df["ts"].dt.to_period("W-SUN").dt.start_time
    wk = df.groupby("week").size()
    fig = pgo.Figure(pgo.Bar(x=wk.index, y=wk.values, marker_color=T.GOLD_FILL, opacity=.85,
                             hovertemplate="Week of %{x|%d %b %Y}: %{y} headlines<extra></extra>"))
    T.polish(fig, height=220, title=f"Headlines naming {short(co)} per week", legend=False)
    chart(fig, key=f"nbw_bar_{co}", table=pd.DataFrame({"Week of (Mon)": wk.index.strftime("%d %b %Y"),
                                                         "Headlines": wk.values}))
    newest_first = ss.get(f"nbw_order_{co}") == "Newest week first"
    blocks = []
    for w, g in sorted(df.groupby("week"), key=lambda x: x[0], reverse=newest_first):
        g = g.sort_values("ts", ascending=not newest_first)
        rows = "".join(f'<li><span class="nw-t">{r.ts:%a %d %b · %H:%M}</span><a href="{C.esc(r.link)}" target="_blank" '
                       f'rel="noopener noreferrer">{C.esc(r.title)}</a><span class="nw-s">{C.esc(r.pub)}</span></li>'
                       for r in g.itertuples(index=False))
        end_w = w + pd.Timedelta(days=6)
        blocks.append(f'<details class="wk"{" open" if (w == df["week"].max()) else ""}><summary><b>Week of {w:%d %b %Y}</b>'
                      f'<span>{w:%a %d %b} – {end_w:%a %d %b}</span><em>{len(g)} headline{"s" if len(g) > 1 else ""}</em>'
                      f'</summary><ul class="wire">{rows}</ul></details>')
    html('<div class="wk-list">' + "".join(blocks) + '</div>')
    html(f'<p class="note">{len(df)} headlines over {len(wk)} weeks · Google News search for "{C.esc(short(co))}" with a '
         'market word (share, stock, results, NSE, BSE, dividend), plus today\'s feeds · duplicates removed · '
         'times in IST · no judgement on any headline.</p>')


@st.cache_data(show_spinner=False)
def _house_book(end, bench):
    """Every name the active funds hold: average weight across funds, its sector, and
    the benchmarks' average weight. All holdings, PL-covered or not."""
    funds = D.active_funds(core, end)
    parts = [D.positions(core, f, end, bench)[["Company", "Sector", "fund_wt", "bench_wt"]] for f in funds]
    parts = [p for p in parts if not p.empty]
    if not parts:
        return pd.DataFrame(columns=["Company", "Sector", "fund_wt", "bench_wt"])
    b = pd.concat(parts).groupby(["Company", "Sector"])[["fund_wt", "bench_wt"]].sum() / len(parts)
    return b.reset_index()


PITCH_LOOK = {"go": ("pt-go", "✓ PITCH TODAY"), "caution": ("pt-caution", "◆ PITCH WITH CARE"),
              "wait": ("pt-wait", "✕ HOLD OFF TODAY"), "none": ("pt-none", "NO CALL TO TIME")}


def pitch_verdict(co):
    """(level, reasons) for pitching PL's call on `co` today: desk.pitch_check over live prices and macro news."""
    v, _ = effective_val(co)
    if v is None or not str(v.get("rating") or "").strip():
        return "none", ["no PL call on this stock"]
    try:
        items, _ = news_now()
    except Exception:
        items = []
    tp = v.get("tp") if C.nz(v.get("tp")) else None
    return DK.live_pitch(v["rating"], W.symbol_for(BB.get(co)), core["sector_all"].get(co), tp, co, items)


@st.fragment(run_every="60s", parallel=True)
def pitch_today(co):
    """Shown under every PL call. Re-checked every minute while the page is open, with the reason."""
    lvl, why = pitch_verdict(co)
    cls, word = PITCH_LOOK[lvl]
    now = pd.Timestamp.now(tz="Asia/Kolkata")
    html(f'<div class="pt {cls}"><b>Pitch today? {word}</b><ul>' + "".join(f"<li>{C.esc(w)}</li>" for w in why[:5])
         + f'</ul><div class="note">Checked {now:%H:%M} IST, again every minute · fixed rules on today\'s tape and '
           'macro headlines in the last 24h (not PL\'s view): hold off on a major macro headline on the sector, '
           'the stock down 3%+, NIFTY down 1.5%+ or VIX up 8%+.</div></div>')


def pitch_chip(co):
    lvl, why = pitch_verdict(co)
    if lvl in ("go", "none"):
        return ""
    cls, word = PITCH_LOOK[lvl]
    return f'<span class="pt-chip {cls}" title="{C.esc("; ".join(why))}">{word}</span>'


def _touches(it, book):
    """The sectors a macro headline is tied to (fixed keyword rules) and ICICI's exposure there."""
    out = []
    for sec in it["sectors"][:4]:
        g = book[book["Sector"] == sec]
        if g.empty:
            continue
        fw, bw = g["fund_wt"].sum(), g["bench_wt"].sum()
        top = ", ".join(short(c) for c in g.sort_values("fund_wt", ascending=False)["Company"].head(3))
        out.append(f'<span class="mt-sec"><b>{C.esc(sec)}</b> {HS} {fw:.1f}% in {int((g["fund_wt"] > 0).sum())} stocks vs benchmarks {bw:.1f}% '
                   f'(<span class="{C.sign_cls(fw - bw)}">{(fw - bw) * 100:+,.0f} bps</span>) · {C.esc(top)}</span>')
    cos = [c for c in it["companies"] if c in set(book["Company"])][:3]
    if cos:
        out.append(f'<span class="mt-sec"><b>Named</b> {C.esc(", ".join(short(c) for c in cos))}</span>')
    return "".join(out)


def _macro_card(it, book):
    tag = '<span class="mt-major">Major</span>' if it["major"] else ""
    return (f'<div class="mt-card{" major" if it["major"] else ""}"><div class="mt-top">{tag}'
            f'<span class="mt-th">{C.esc(" · ".join(it["macro"][:2]))}</span><span class="mt-ago">{_ago(it)} ago · '
            f'{C.esc(W.publisher(it))}</span></div><a class="mt-h" href="{C.esc(it["link"])}" target="_blank" '
            f'rel="noopener noreferrer">{C.esc(W.clean_title(it))}</a>'
            f'<div class="mt-touch">{_touches(it, book) or f"<span class=mu>No {HS} sector tied to this theme.</span>"}</div></div>')


@st.fragment(run_every="120s", parallel=True)
def macro_section():
    try:
        items, _ = news_now()
    except Exception:
        html('<p class="note">News feeds offline.</p>')
        return
    al = W.macro_alerts(items)
    if not al:
        html('<p class="note">No macro headlines in the last 18 hours.</p>')
        return
    book = _house_book(end, BENCH)
    html('<div class="mt-grid">' + "".join(_macro_card(it, book) for it in al[:9]) + '</div>')
    html('<p class="note">Every macro headline from the last 18 hours, major ones flagged. <b>Major</b> = the headline '
         'has a strong-move word (hike, cut, surge, crash, war, sanctions, record…). Sectors are tied to each theme by a '
         f'fixed keyword rule (webdata.THEMES), with {HS}\'s average weight there across all its funds, PL-covered or '
         'not. The dashboard does not say whether the news is good or bad for a name: that is the call.</p>')


CORP_THEMES = ("IPOs", "M&A & stakes", "Demergers", "Payouts & buybacks", "Results")


@st.fragment(run_every="1800s", parallel=True)
def ipo_section():
    """IPOs open now and coming up, from NSE. Facts only: dates, price band, board."""
    ipos = W.nse_ipos()
    if not ipos:
        html('<p class="note">NSE\'s IPO list is unreachable right now.</p>')
        return
    today = _today()
    cards = []
    for x in ipos[:8]:
        live = x["status"].lower() == "active" or (x["start"] and x["end"] and x["start"] <= today <= x["end"])
        dates = (f'{x["start"]:%d %b} – {x["end"]:%d %b}' if x["start"] and x["end"] else "dates not out")
        cards.append(f'<div class="ipo{" live" if live else ""}"><div class="ipo-t"><span class="ipo-s">'
                     f'{"Open now" if live else "Upcoming"}</span><span class="ipo-b">{C.esc(x["board"])}</span></div>'
                     f'<div class="ipo-n">{C.esc(x["name"])}</div><div class="ipo-m">{dates} · {C.esc(x["price"] or "price band not out")}'
                     f'</div><div class="ipo-k">{C.esc(x["kind"])}</div></div>')
    html('<div class="ipo-row">' + "".join(cards) + '</div>')
    html('<p class="note">From NSE\'s current and upcoming issue lists, refreshed every 3 hours · SME issues are '
         'marked · no view on any issue.</p>')


@st.fragment(run_every="15s", parallel=True)
def corp_actions(co):
    """Every corporate action for one company, one row each, each with its date, the company
    and its tickers, the action, the detail and where it came from. Facts only.
    Re-checks every 15s, so a feed that was still loading when the page drew fills in."""
    bb = BB.get(co) or ""
    sym = W.symbol_for(bb)
    nse_sym = (sym or "").upper().removesuffix(".NS")
    who = f'{C.esc(short(co))}<span class="ca-tk">{C.esc(bb or "no BB code")}' + (f" · NSE {C.esc(nse_sym)}" if nse_sym else "") + "</span>"
    rows, pending = [], []
    if sym:
        for a in W.nse_corp_actions().get(nse_sym, []):
            when = f'ex {a["ex"]:%d %b %Y}' if a["ex"] else "ex-date not set"
            rec = f' · record date {a["record"]:%d %b %Y}' if a["record"] else " · record date not set"
            rows.append((a["ex"] or pd.Timestamp.max, f'<li class="ca-next"><span class="ca-d">{when}</span><span class="ca-c">{who}</span>'
                         f'<span class="ca-k">Announced</span><span>{C.esc(a["subject"])}{rec}</span><span class="ca-s">NSE</span></li>'))
        if not W.ready(W.nse_corp_actions):
            pending.append("NSE")
        for e in W.corp_events(sym)[:6]:
            rows.append((e["date"].replace(tzinfo=None), f'<li><span class="ca-d">{e["date"]:%d %b %Y}</span><span class="ca-c">{who}</span>'
                         f'<span class="ca-k">{e["kind"]}</span><span>{C.esc(e["text"])}</span><span class="ca-s">Yahoo (exchange record)</span></li>'))
        if not W.ready(W.corp_events, sym):
            pending.append("Yahoo")
    items, _ = news_now()
    for it in [it for it in items if co in it["companies"] and set(it["themes"]) & set(CORP_THEMES)][:3]:
        ts = pd.Timestamp(it["ts"]).tz_convert("Asia/Kolkata") if it.get("ts") is not None else None
        when = f'{ts:%d %b %Y %H:%M}' if ts is not None else "date not given"
        rows.append((ts.tz_localize(None) if ts is not None else pd.Timestamp.min,
                     f'<li><span class="ca-d">{when}</span><span class="ca-c">{who}</span><span class="ca-k">'
                     f'{C.esc(next(t for t in it["themes"] if t in CORP_THEMES))} (headline)</span>'
                     f'<a href="{C.esc(it["link"])}" target="_blank" rel="noopener noreferrer">{C.esc(W.clean_title(it))}</a>'
                     f'<span class="ca-s">{C.esc(W.publisher(it))}</span></li>'))
    if not sym:
        pending_note = "No NSE symbol is mapped for this BB code (assets/nse_symbols.csv), so NSE and Yahoo can't be asked."
    elif pending:
        pending_note = f"Still loading from {' and '.join(pending)}; this list fills in within a few seconds."
    else:
        pending_note = "" if rows else "No dividend, split, bonus, buyback or deal on record for the last 3 years."
    rows.sort(key=lambda r: r[0], reverse=True)
    head = ('<li class="ca-h"><span>Date</span><span>Company / ticker</span><span>Action</span><span>Detail</span>'
            '<span>Source</span></li>')
    html(f'<div class="ca"><div class="col-k">Corporate actions: {C.esc(short(co))} ({C.esc(bb or "no BB code")})</div>'
         f'<ul>{head}{"".join(r[1] for r in rows)}</ul>'
         + (f'<div class="note">{pending_note}</div>' if pending_note else "")
         + '<div class="note">Announced (green): NSE\'s corporate-actions list, with ex-date and record date. '
           'Past dividends and splits / bonus issues: exchange records republished by Yahoo Finance, last 3 years; '
           'a bonus shows as a split ratio, new : old shares. Headlines: news naming the company, with publish time (IST).'
           '</div></div>')


def _ago(it):
    ts = it.get("ts")
    if ts is None:
        return "—"
    mins = int((pd.Timestamp.now(tz="Asia/Kolkata") - pd.Timestamp(ts)).total_seconds() // 60)
    return f"{max(mins, 0)}m" if mins < 60 else f"{mins // 60}h" if mins < 24 * 60 else f"{mins // 1440}d"


def _wire_list(items, n):
    rows = []
    for it in items[:n]:
        tags = [f'<span class="tag co">{C.esc(short(c))}</span>' for c in it["companies"][:3]]
        tags += [f'<span class="tag th">{C.esc(t)}</span>' for t in it["themes"][:2]]
        rows.append(f'<li><span class="nw-t">{_ago(it)}</span><div><a href="{C.esc(it["link"])}" target="_blank" '
                    f'rel="noopener noreferrer">{C.esc(W.clean_title(it))}</a><div class="nw-m"><span class="nw-s">'
                    f'{C.esc(W.publisher(it))}</span>{"".join(tags)}</div></div></li>')
    return "<ul class=\"wire\">" + ("".join(rows) or '<li class="note">Nothing in this window.</li>') + "</ul>"


@st.fragment(run_every="120s", parallel=True)
def the_wire():
    """Overnight (since the last close) and right now (last two hours)."""
    items, offline = news_now()
    if not items:
        html('<div class="quote"><span class="q-k">NEWS</span><span class="badge b-na">OFFLINE</span>'
             f'<span class="q-meta">could not reach {C.esc(", ".join(offline) or "any feed")} · retrying</span></div>')
        return
    now = pd.Timestamp.now(tz="Asia/Kolkata")
    close = pd.Timestamp(W.last_close_ist(now.to_pydatetime()))
    recent = [it for it in items if it.get("ts") and pd.Timestamp(it["ts"]) >= now - pd.Timedelta(hours=2)]
    night = [it for it in items if it.get("ts") and close <= pd.Timestamp(it["ts"]) < now - pd.Timedelta(hours=2)]
    linked = [it for it in items if it["companies"] or it["themes"]]
    c1, c2, c3 = st.columns([5, 5, 4], gap="large")
    with c1:
        html(f'<div class="col-k">Right now · last 2 hours <span class="mu">{len(recent)}</span></div>'
             + _wire_list(recent, 8))
    with c2:
        html(f'<div class="col-k">Overnight · since the {close:%d %b %H:%M} close <span class="mu">{len(night)}</span></div>'
             + _wire_list(night, 8))
    with c3:
        cos = list(dict.fromkeys(c for it in items for c in it["companies"]))
        themes = pd.Series([t for it in items for t in it["themes"]]).value_counts()
        th = "".join(f'<li><span>{C.esc(t)}</span><b>{n}</b></li>' for t, n in themes.head(8).items())
        html('<div class="col-k">What the news touches</div>'
             f'<ul class="themes">{th or "<li class=note>No macro themes matched.</li>"}</ul>')
        if cos:
            nav_pills("wire_cos", [(f"◆ {short(c)}", "Deep-Dive", "stock", c) for c in cos[:10]
                                   if c in core["sector_all"]], label="Companies in the headlines")
    html(f'<p class="note">{len(items)} headlines from {len(W.load_feeds()) - len(offline)} feeds, refreshed every '
         f'2 min{" · offline: " + C.esc(", ".join(offline)) if offline else ""} · tags are keyword matches · '
         'feeds are edited on the Data tab</p>')


def _board(title, rows, qs):
    out = []
    for lab, sym in rows:
        q = qs.get(sym)
        if q is None:
            out.append(f'<li><span>{C.esc(lab)}</span><b class="mu">—</b><em class="mu">offline</em></li>')
            continue
        out.append(f'<li><span>{C.esc(lab)}</span><b>{_fmt_px(lab, q)}</b>'
                   f'<em class="{"up" if q["chg"] >= 0 else "dn"}">{q["pct"]:+.2f}%</em></li>')
    return f'<div class="board"><div class="col-k">{C.esc(title)}</div><ul>{"".join(out)}</ul></div>'


@st.fragment(run_every="60s", parallel=True)
def market_pulse():
    qs = W.quotes(W.TAPE_SYMS)
    g = lambda lab, grp: next((qs.get(s) for l, s in W.TAPE[grp] if l == lab), None)
    bits = []
    for lab, grp in [("NIFTY 50", "India"), ("BANK NIFTY", "India"), ("INDIA VIX", "India")]:
        q = g(lab, grp)
        if q:
            bits.append(f'{lab} <b>{_fmt_px(lab, q)}</b> <span class="{C.sign_cls(q["chg"])}">{q["pct"]:+.2f}%</span>')
    over = [(lab, g(lab, "Overnight")) for lab in ("S&P 500", "NASDAQ", "NIKKEI")]
    o = [f'{l} <span class="{C.sign_cls(q["chg"])}">{q["pct"]:+.2f}%</span>' for l, q in over if q]
    mac = [(lab, g(lab, "Macro")) for lab in ("BRENT", "USD/INR", "US 10Y")]
    m = [f'{l} <b>{_fmt_px(l, q)}</b>' for l, q in mac if q]
    lead = " · ".join(bits) + (" &nbsp;|&nbsp; Overnight: " + ", ".join(o) if o else "") + \
        (" &nbsp;|&nbsp; " + ", ".join(m) if m else "")
    html(f'<div class="lead">{lead or "Live quotes unavailable · retrying every minute"}</div>')
    c = st.columns([3.3, 3.3, 3.3, 4.1], gap="medium")
    with c[0]:
        html(_board("India", W.TAPE["India"], qs))
    with c[1]:
        html(_board("Overnight", W.TAPE["Overnight"], qs))
    with c[2]:
        html(_board("Macro", W.TAPE["Macro"], qs))
    with c[3]:
        sec = [(lab, qs.get(sym)) for lab, sym in W.TAPE["Sectors"]]
        sec = sorted([(l, q["pct"]) for l, q in sec if q], key=lambda x: x[1])
        html('<div class="col-k">NSE sectors today</div>')
        if sec:
            fig = pgo.Figure(pgo.Bar(y=[l for l, _ in sec], x=[p for _, p in sec], orientation="h",
                                     marker_color=[GREEN if p >= 0 else RED for _, p in sec], marker_line_width=0,
                                     text=[f"{p:+.2f}%" for _, p in sec], textposition="outside", cliponaxis=False,
                                     textfont=dict(family=T.MONO, size=11, color=INK),
                                     hovertemplate="%{y} %{x:+.2f}%<extra></extra>"))
            lim = max(abs(p) for _, p in sec) * 1.7 or 1   # room for the outside labels on the longest bar
            fig.update_xaxes(range=[-lim, lim], showticklabels=False)
            T.zero_line(T.polish(fig, height=300, legend=False), "x")
            fig.update_layout(margin=dict(l=8, r=8, t=4, b=4), bargap=.35)
            chart(fig)


@st.cache_data(show_spinner=False)
def _house_top(end, n=40):
    funds = tuple(D.active_funds(core, end))
    bk = _book(funds, end, BENCH)
    if bk.empty:
        return pd.DataFrame(columns=["Company", "house", "n"])
    h = (bk.groupby("Company")["fund_wt"].sum() / max(1, len(funds))).sort_values(ascending=False)
    return h.head(n).rename("house").reset_index().merge(bk.groupby("Company")["shares"].agg(SH.total).rename("n").reset_index(), on="Company")


def _short_rating(r):
    """BUY / ACC / HOLD / RED / SELL as a small badge; '—' when not covered."""
    if not r:
        return '<span class="mu">—</span>'
    cls = "b-buy" if r in C.POSITIVE else "b-sell" if r in C.NEGATIVE else "b-hold"
    return f'<span class="badge {cls}">{ {"ACCUMULATE": "ACC", "REDUCE": "RED"}.get(r, r) }</span>'


@st.fragment(run_every="60s", parallel=True)
def live_book():
    """Live moves in what ICICI owns most, and PL-target alerts."""
    top = _house_top(end)
    top["sym"] = top["Company"].map(lambda c: W.symbol_for(BB.get(c)))
    top = top[top["sym"].notna()]
    syms = tuple(top["sym"])
    qs, t0 = W.quotes(syms), time.time()
    while not any((qs or {}).values()) and not W.ready(W.quotes, syms) and time.time() - t0 < 6:
        time.sleep(0.5)                  # first fetch of the book's prices still running: wait a moment for it
        qs = W.quotes(syms)
    qs = qs or {}
    rows = []
    for r in top.itertuples(index=False):
        q = qs.get(r.sym)
        if q is None:
            continue
        v, _ = effective_val(r.Company)
        tp = v["tp"] if v is not None and C.nz(v["tp"]) else np.nan
        rat = str(v["rating"]).upper() if v is not None and C.nz(v["rating"]) else ""
        rows.append(dict(Company=r.Company, house=r.house, n=r.n, px=q["price"], pct=q["pct"], rating=rat, tp=tp,
                         up=(tp / q["price"] - 1) * 100 if C.nz(tp) else np.nan,
                         hi=q.get("hi52"), lo=q.get("lo52"),
                         pl_cmp=v["cmp"] if v is not None and C.nz(v["cmp"]) else None))
        ss.setdefault("live_px", {})[r.Company] = (q["price"], rows[-1]["pl_cmp"])
    if not rows:
        loading = not W.ready(W.quotes, syms)
        html('<div class="quote"><span class="q-k">BOOK</span><span class="badge b-na">'
             + ("LOADING" if loading else "OFFLINE") + '</span><span class="q-meta">'
             + ("fetching live prices · they appear within a minute" if loading else
                "live prices unavailable · retrying every minute") + '</span></div>')
        return
    df = pd.DataFrame(rows)

    def tbl(d, title):
        body = "".join(f'<tr><td><div class="cs-co">{C.esc(short(r.Company))}</div><div class="cs-sub">'
                       f'{r.house:.2f}% of the avg {HS} fund{f" · {SH.text(r.n)} shares" if C.nz(r.n) else ""}</div></td><td class="num">₹{r.px:,.1f}</td>'
                       f'<td class="num {C.sign_cls(r.pct)}">{r.pct:+.2f}%</td><td>{_short_rating(r.rating)}</td>'
                       f'<td class="num {C.sign_cls(r.up)}">{f"{r.up:+.1f}%" if C.nz(r.up) else "—"}</td></tr>'
                       for r in d.itertuples(index=False))
        return (f'<div class="lux-wrap"><table class="lux cs"><thead><tr><th>{title}</th><th class="num">Live</th>'
                f'<th class="num">Today</th><th>PL</th><th class="num">To PL target</th></tr></thead><tbody>{body}'
                '</tbody></table></div>')
    c1, c2 = st.columns(2, gap="large")
    with c1:
        html(tbl(df.sort_values("pct", ascending=False).head(6), "Up most today"))
    with c2:
        html(tbl(df.sort_values("pct").head(6), "Down most today"))
    al = []
    for r in df.itertuples(index=False):
        if r.rating in ("BUY", "ACCUMULATE") and C.nz(r.up) and r.up <= 0:
            al.append(("hot", f"{short(r.Company)} is through PL's ₹{r.tp:,.0f} target", f"live ₹{r.px:,.1f} · PL {r.rating}"))
        elif r.rating in ("REDUCE", "SELL") and C.nz(r.up) and r.up >= 10:
            al.append(("warm", f"{short(r.Company)} is {r.up:.0f}% below PL's target", f"PL {r.rating} · check before the call"))
        if r.hi and r.px >= r.hi * .98:
            al.append(("cool", f"{short(r.Company)} near its 52-week high", f"₹{r.px:,.1f} vs high ₹{r.hi:,.1f}"))
        elif r.lo and r.px <= r.lo * 1.02:
            al.append(("cool", f"{short(r.Company)} near its 52-week low", f"₹{r.px:,.1f} vs low ₹{r.lo:,.1f}"))
    body = "".join(f'<li class="{k}"><b>{C.esc(h)}</b><span>{C.esc(d)}</span></li>' for k, h, d in al[:8])
    html('<div class="col-k">Alerts</div><ul class="alerts">'
         + (body or '<li class="cool"><b>No alerts</b><span>No holding is through its PL target or at a 52-week '
            'extreme.</span></li>') + '</ul>')
    html(f'<p class="note">The {len(df)} largest holdings across {HS}\'s funds · live prices from Yahoo Finance '
         '(may lag 15 min) · target from the PL sheet or a newer saved PL report</p>')


def raw(title, df, filename=None):
    with st.expander(f"Show Raw Data · {title}"):
        st.dataframe(df, hide_index=True, width="stretch", height=380)
        if filename:
            ED.download("Download CSV", df.to_csv(index=False).encode(), filename, key=f"dl_{filename}")


# ═════════════════════════════════════════════════════════════════════════════
#  COMMAND CENTRE — who to call
# ═════════════════════════════════════════════════════════════════════════════
# ─────────────────────────────────────────────────────────────────────────────
#  Result season: earnings_calendar.csv × positions
# ─────────────────────────────────────────────────────────────────────────────
EARN_FILE = os.environ.get("PL_EARNINGS_FILE") or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                               "earnings_calendar.csv")


def _parse_date(x):
    x = str(x or "").strip()
    if not x:
        return pd.NaT
    if len(x) >= 10 and x[4] == "-":                       # 2026-12-15
        return pd.to_datetime(x[:10], format="%Y-%m-%d", errors="coerce")
    return pd.to_datetime(x, dayfirst=True, errors="coerce")  # 15/12/2026, 15-Dec-2026


@st.cache_data(show_spinner=False)
def _calendar(path, mtime):
    """Ticker, Date, Quarter -> one row each, with the matched company (or
    the reason it did not match). Column names are matched ignoring case."""
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    cols = {c.strip().lower(): c for c in raw.columns}
    t, d, q = cols.get("ticker"), cols.get("date"), cols.get("quarter")
    if not t or not d:
        raise ValueError("earnings_calendar.csv needs columns Ticker, Date (and Quarter).")
    out = pd.DataFrame({"Ticker": raw[t].str.strip(), "Date": raw[d].map(_parse_date),
                        "Quarter": raw[q].str.strip() if q else ""})
    out["company"] = out["Ticker"].map(_resolve_stock)
    out["problem"] = np.where(out["company"].isna(), "ticker not recognised (add it to assets/aliases.csv)",
                              np.where(out["Date"].isna(), "date not readable", ""))
    return out


@st.cache_data(show_spinner=False, ttl=6 * 3600)
def _held_symbols():
    """NSE symbols of every name the funds hold now, for the per-stock Yahoo fallback."""
    cur, _ = _current_book()
    syms = {(W.symbol_for(BB.get(c)) or "").replace(".NS", "") for c in cur["Company"].unique() if BB.get(c)}
    return tuple(sorted(x for x in syms if x))


@st.fragment(run_every="2s")
def _calendar_loading():
    """Stands in for the result dates while the exchange and Yahoo answer, then redraws the page once with them."""
    W.results_calendar(_held_symbols())
    if W.ready(W.results_calendar, _held_symbols()):
        st.rerun(scope="app")
    html('<p class="note">Loading result dates from the exchange and Yahoo Finance, up to 20 seconds…</p>')


def _nse_calendar():
    """Upcoming results board meetings (BSE first, NSE for the rest), for the names ICICI holds."""
    rows = [dict(Ticker=e["symbol"], Date=pd.Timestamp(e["date"]), Quarter=e["purpose"],
                 company=_resolve_stock(e["symbol"]) or _resolve_stock(e.get("company", "")), problem="", src=e["src"])
            for e in W.results_calendar(_held_symbols())]
    df = pd.DataFrame(rows, columns=["Ticker", "Date", "Quarter", "company", "problem", "src"])
    return df[df["company"].notna()]


def load_calendar():
    """(frame, error): NSE's results board meetings plus earnings_calendar.csv when present.
    frame is None when neither has anything; error is the CSV's problem, if any."""
    frames, err = [], None
    if os.path.exists(EARN_FILE):
        try:
            frames.append(_calendar(EARN_FILE, os.path.getmtime(EARN_FILE)).assign(src="calendar file"))
        except Exception as e:                               # a bad file must not stop the app
            err = str(e)
    try:
        nse = _nse_calendar()
        if len(nse):
            frames.append(nse)
    except Exception:
        pass
    if not frames:
        return None, err
    cal = pd.concat(frames, ignore_index=True)
    ok, bad = cal[cal["problem"] == ""], cal[cal["problem"] != ""]
    ok = ok.drop_duplicates(["company", "Date"], keep="first")
    return pd.concat([ok, bad], ignore_index=True), err


def _today():
    return pd.Timestamp.now(tz="Asia/Kolkata").normalize().tz_localize(None)


def _rating_of(co):
    v = val_for(co)
    return str(v["rating"]).upper() if v is not None and C.nz(v.get("rating")) else ""


def last_year_results():
    """The same weeks one year back: which held names reported then, and how the stock did
    in the month around it (from the pricing chain). Dates from NSE's event calendar."""
    a, b = (pd.to_datetime(x, dayfirst=True) for x in W.last_year())
    with st.expander(f"Last year's result season: {a:%d %b %Y} to {b:%d %b %Y}", expanded=False):
        rows = W.past_results(*W.last_year())
        if not W.ready(W.past_results, *W.last_year()):
            html('<p class="note">Loading last year\'s dates from NSE…</p>')
        if not rows:
            html('<p class="note">NSE did not return last year\'s calendar (offline or refused). No dates are invented.</p>')
            return
        df = pd.DataFrame(rows)
        df["company"] = [_resolve_stock(sy) or _resolve_stock(c) for sy, c in zip(df["symbol"], df["company"])]
        df = df[df["company"].notna()].drop_duplicates(["company", "date"]).sort_values("date")
        if df.empty:
            html(f'<p class="note">None of the names {HS} holds reported in that window.</p>')
            return
        house = tuple(D.active_funds(core, end))
        bk = _book(house, end, BENCH)
        g = bk.groupby("Company")[["fund_wt", "bench_wt"]].sum() / max(len(house), 1)
        nsh = bk.groupby("Company")["shares"].agg(SH.total)
        wk = df.assign(week=pd.to_datetime(df["date"]).dt.to_period("W-SUN").dt.start_time).groupby("week").size()
        fig = pgo.Figure(pgo.Bar(x=wk.index, y=wk.values, marker_color=NAVY, opacity=.8,
                                 hovertemplate="Week of %{x|%d %b %Y}: %{y} held names reported<extra></extra>"))
        T.polish(fig, height=220, title="Held names reporting each week, one year ago", legend=False)
        chart(fig, key="ly_rs_bar")
        t = pd.DataFrame({"Date": pd.to_datetime(df["date"]).dt.strftime("%a %d %b %Y"), "Company": df["company"].map(short),
                          "Symbol": df["symbol"], "Purpose": df["purpose"], "Source": df["src"],
                          "House gap today (bps)": [round((g.loc[c, "fund_wt"] - g.loc[c, "bench_wt"]) * 100)
                                                    if c in g.index else None for c in df["company"]],
                          "Shares held today": [SH.text(nsh.get(c, 0)) for c in df["company"]],
                          "PL rating today": [_rating_of(c) for c in df["company"]]})
        st.dataframe(t, hide_index=True, width="stretch", height=min(520, 38 + 35 * len(t)))
        html(f'<p class="note">{len(t)} results by names the funds hold, from NSE\'s event calendar and board-meeting filings (Source column) for the same weeks a '
             'year ago · gap = average fund weight minus benchmark weight today.</p>')


def result_season():
    days = ss.get("rs_days", 7)
    html(C.section("Result season", f"results due in the next {days} days × who is over / under the name · "
                                    f"sources, in order: BSE · NSE event calendar · NSE board-meeting filings · Yahoo Finance · last year's date · earnings_calendar.csv if uploaded · each row names its source · "
                                    f"positions as of {C.mon(end)}"))
    cal, err = load_calendar()
    if not W.ready(W.results_calendar, _held_symbols()):   # never hold the page for the exchanges
        _calendar_loading()
        return
    if err:
        html(f'<p class="note">Could not read earnings_calendar.csv: {C.esc(err)}. Showing NSE dates only.</p>')
    if cal is None:
        last_year_results()
        html('<p class="note">BSE and NSE are both unreachable right now and there is no earnings calendar '
             'file. Drop <b>earnings_calendar.csv</b> (columns Ticker, Date, '
             'Quarter) in the app folder, or upload it on the Data tab. Tickers can be BB codes, NSE symbols or '
             'names. No dates are invented.</p>')
        return
    bind("rs_days")
    st.segmented_control("Window", [3, 7, 14, 30, 45], key="w_rs_days", on_change=unbind, args=("rs_days",),
                         format_func=lambda d: f"Next {d} days", label_visibility="collapsed")
    today = _today()
    ok = cal[(cal["problem"] == "") & (cal["Date"] >= today) & (cal["Date"] <= today + pd.Timedelta(days=days))]
    bad = int((cal["problem"] != "").sum())
    if bad:
        html(f'<p class="note">{bad} calendar row(s) not matched; they are listed on the Data tab.</p>')
    if ok.empty:
        nxt = cal[(cal["problem"] == "") & (cal["Date"] >= today)]["Date"].min()
        html(f'<p class="note">No results due in the next {days} days.'
             + (f' Next on file: {nxt:%d %b %Y}.' if pd.notna(nxt) else ' Every date on file is in the past.') + '</p>')
        return
    house = tuple(D.active_funds(core, end))
    bk = _book(house, end, BENCH)
    events = []
    for r in ok.drop_duplicates(["company", "Date"]).itertuples(index=False):
        g = bk[bk["Company"] == r.company]
        rows = []
        for fd in house:
            h = g[g["Fund"] == fd]
            fw, bw = float(h["fund_wt"].sum()), float(h["bench_wt"].sum())
            if abs(fw - bw) > 0.5:
                rows.append((fd, fw - bw))
        rows.sort(key=lambda x: -abs(x[1]))
        events.append((r, rows))
    events.sort(key=lambda e: (e[0].Date, -(abs(e[1][0][1]) if e[1] else 0)))
    for i, (r, rows) in enumerate(events[:15]):
        n = (r.Date - today).days
        when = "today" if n == 0 else "tomorrow" if n == 1 else f"on {r.Date:%a %d %b}, in {n} days"
        tag, cls = (("CALL TODAY", "hot") if n <= 1 else ("CALL THIS WEEK", "warm") if n <= 3 else ("PREP", "cool"))
        v = val_for(r.company)
        pl = (f' · PL {C.esc(str(v["rating"]).upper())}' + (f', {v["upside"]:+.1f}% to PL target' if C.nz(v["upside"]) else "")
              if v is not None and C.nz(v["rating"]) else " · no PL call")
        q = f" · {C.esc(r.Quarter)}" if r.Quarter else ""
        own_n = SH.total(bk[bk["Company"] == r.company]["shares"])
        own_n = f" · {HS} funds hold {SH.text(own_n)} shares" if C.nz(own_n) and own_n else ""
        if rows:
            fd, gap = rows[0]
            more = f" · {len(rows) - 1} more fund{'s' if len(rows) > 2 else ''} beyond ±50 bps" if len(rows) > 1 else ""
            body = (f'{C.esc(fd)} is {"overweight" if gap > 0 else "underweight"} by {(abs(gap)) * 100:,.0f} bps vs '
                    f'{C.esc(D.bench_of(core, fd, BENCH))}{more}{pl}{own_n}.')
        else:
            tag, cls = "PREP", "cool"
            body = f"No {HS} fund is more than 50 bps away from its benchmark{pl}{own_n}."
        c1, c2 = st.columns([5, 1.4], gap="small", vertical_alignment="center")
        with c1:
            html(f'<div class="rs-row {cls}"><span class="rs-tag">{tag}</span><div><div class="rs-h">'
                 f'{C.esc(short(r.company))} {"reports" if r.src in W.ANNOUNCED + ("calendar file",) else "should report"} {when}{q} <span class="rs-src">{C.esc(r.src)}</span></div>'
                 f'<div class="rs-b">{body}</div></div></div>')
        with c2:
            if rows:
                fm = core["fund_fm"].get(rows[0][0], "")
                st.button(f"Pitch to {fm.split()[0]} →", key=f"rs_go_{i}", width="stretch",
                          on_click=pitch, args=(fm, r.company))
            else:
                st.button(f"Deep-Dive →", key=f"rs_go_{i}", width="stretch",
                          on_click=go, args=("Deep-Dive", "stock", r.company))
    last_year_results()


# ─────────────────────────────────────────────────────────────────────────────
#  PL model portfolio vs what ICICI holds
# ─────────────────────────────────────────────────────────────────────────────
LARGE_CAP_BENCH = {"NIFTY 50", "NIFTY 100", "NIFTY100 ESG", "S&P Bse 100", "S&P Bse Sensex"}


def model_vs_icici():
    """PL's model portfolio against what ICICI actually holds. Every series
    sums to ~100%: ICICI's weight outside PL's names (other stocks, mid and
    small caps, cash and debt) is its own 'Other ICICI holdings' bar."""
    if MODEL.empty:
        return
    html(C.section(f"PL model vs {HS}", shut=True, caption=f"PL India Strategy model portfolio ({MODEL_ASOF}) · built against NIFTY 50 · "
                                        "the funds are judged against their own benchmarks"))
    c1, c2, _ = st.columns([3, 3, 2], gap="medium")
    basis = c1.segmented_control("Funds", ["All funds (equal-weight)", "Large-cap mandate funds"],
                                 default="Large-cap mandate funds", key="mv_basis")
    view = c2.segmented_control("View", ["Total portfolio (incl. Other/Cash)", "Normalized to PL universe"],
                                default="Total portfolio (incl. Other/Cash)", key="mv_view")
    house = [f for f in D.active_funds(core, end)]
    if basis == "Large-cap mandate funds":
        house = [f for f in house if D.bench_of(core, f, D.MANDATE) in LARGE_CAP_BENCH]
    if not house:
        html('<p class="note">No funds in this basis.</p>')
        return
    bk = _book(tuple(house), end, BENCH)
    havg = (bk.groupby("Company")["fund_wt"].sum() / len(house)) if len(bk) else pd.Series(dtype=float)
    st_ = MODEL[MODEL["kind"] == "stock"].copy()
    st_["icici"] = st_["company"].map(havg).fillna(0.0)
    st_["n"] = st_["company"].map(bk.groupby("Company")["shares"].agg(SH.total)) if len(bk) else np.nan
    in_pl = float(st_["icici"].sum())
    norm = view == "Normalized to PL universe"
    if norm and in_pl > 0:
        st_["icici"] = st_["icici"] / in_pl * 100
    secs = MODEL[MODEL["kind"] == "sector"].groupby("pool").agg(nifty_wt=("nifty_wt", "sum"), pl_wt=("pl_wt", "sum"),
                                                               stance=("stance", lambda x: x.iloc[0] if x.nunique() == 1
                                                                      else "Mixed (" + " / ".join(x) + ")"))
    secs["icici"] = st_.groupby("pool")["icici"].sum()
    secs["nifty_names"] = st_.assign(n=st_["nifty_wt"].fillna(0)).groupby("pool")["n"].sum()
    secs[["icici", "nifty_names"]] = secs[["icici", "nifty_names"]].fillna(0.0)
    secs = secs.sort_values("pl_wt")
    other = 0.0 if norm else max(0.0, 100 - in_pl)
    plot = secs.copy()
    if not norm:
        plot = pd.concat([pd.DataFrame({"nifty_wt": [0.0], "pl_wt": [0.0], "icici": [other], "stance": ["—"]},
                                       index=[f"Other {HS} holdings"]), plot])
    left, right = st.columns([3, 2], gap="large")
    with left:
        fig = pgo.Figure()
        for col, nm, colr in [("nifty_wt", "NIFTY 50", "rgba(90,98,112,.45)"), ("pl_wt", "PL model", GOLD),
                              ("icici", f"{HS}" + (" (re-based to PL's names)" if norm else ""), NAVY)]:
            fig.add_bar(y=plot.index, x=plot[col], orientation="h", name=nm, marker_color=colr, marker_line_width=0,
                        customdata=plot["stance"],
                        hovertemplate="<b>%{y}</b><br>" + nm + " %{x:.1f}%<br>PL stance: %{customdata}<extra></extra>")
        fig.update_layout(barmode="group", bargap=.25, bargroupgap=.05)
        fig.update_xaxes(ticksuffix="%")
        T.polish(fig, height=max(380, 44 * len(plot)))
        fig.update_layout(legend=dict(orientation="h", y=1.06, x=0, xanchor="left"))
        if not norm:
            fig.add_annotation(x=other, y=f"Other {HS} holdings", text=f"  {other:.1f}% outside PL's 43 names",
                               showarrow=False, xanchor="left", font=dict(family=T.MONO, size=11, color=MUTED))
        chart(fig)
        tot_i = float(st_["icici"].sum()) + other
        html(f'<p class="recon"><b>Totals</b> · PL model {secs["pl_wt"].sum():.1f}% · NIFTY 50 {secs["nifty_wt"].sum():.1f}% · '
             f'{HS} {tot_i:.1f}% (' + (f'{in_pl:.1f}% in PL\'s names + {other:.1f}% other stocks, cash &amp; debt'
                                       if not norm else f're-based from the {in_pl:.1f}% held in PL\'s names') +
             f') · {len(house)} funds, equal-weight, {C.mon(end)}</p>')
    with right:
        st_["gap"] = st_["icici"] - st_["pl_wt"].fillna(0)
        st_["restricted"] = st_["company"].isin(PROMOTER)
        pitch = st_[(st_["gap"] < -0.05) & ~st_["restricted"]].sort_values("gap").head(6)
        more = st_[st_["gap"] > 0.05].sort_values("gap", ascending=False).head(6)
        restricted = st_[st_["restricted"]]

        def lst(df, title, empty):
            rows = "".join(f'<tr><td><div class="cs-co">{C.esc(short(r.company))}</div><div class="cs-sub">'
                           f'{C.esc(r.pool)}</div></td><td class="num">{r.pl_wt:.1f}%</td><td class="num">'
                           f'{r.icici:.1f}%<div class="cs-sub">{f"{SH.text(r.n)} shares" if C.nz(r.n) and r.n else ""}</div></td><td class="num {C.sign_cls(r.gap)}">{(r.gap) * 100:+,.0f} bps</td></tr>'
                           for r in df.itertuples(index=False))
            html(f'<div class="lux-wrap cs-wrap"><table class="lux cs"><thead><tr><th>{title}</th><th class="num">PL</th>'
                 f'<th class="num">{HS}</th><th class="num">{HS} − PL</th></tr></thead><tbody>'
                 f'{rows or f"<tr><td colspan=4 class=note>{empty}</td></tr>"}</tbody></table></div>')
        lst(pitch, "PL holds more · pitch these", f"{HS} holds at least PL's weight in every name.")
        lst(more, f"{HS} holds more than PL", f"No name where {HS} holds more than PL.")
        if 0 < len(more) < 5:
            html(f'<p class="note">Only {len(more)} name{"s" if len(more) > 1 else ""} where {HS} holds more than PL '
                 '(by more than 5 bps).</p>')
        if len(restricted):
            html('<div class="restrict">' + " · ".join(
                f'<b>{C.esc(short(r.company))}</b> (PL {r.pl_wt:.1f}%, {HS} {r.icici:.1f}%)' for r in restricted.itertuples())
                + f': <span>Restricted — {HS} promoter group. IRDAI limits {HOUSE}\'s direct holding; ETF '
                'look-through only, cannot be pitched direct.</span></div>')
        nav_pills("mv_open", [(short(c), "Deep-Dive", "stock", c) for c in list(pitch["company"]) + list(more["company"])],
                  label="Open a name")
    # Direction, not size: PL's printed stance vs NIFTY 50; ICICI over / under
    # NIFTY 50's weight in PL's own names (absolute weights for both).
    raw = MODEL[MODEL["kind"] == "stock"].assign(icici=lambda d: d["company"].map(havg).fillna(0.0))
    ic = raw.groupby("pool")["icici"].sum().reindex(secs.index).fillna(0)
    icici_side = np.where(ic > secs["nifty_names"] + .25, "Overweight",
                          np.where(ic < secs["nifty_names"] - .25, "Underweight", "Neutral"))
    pl_side = secs["stance"].astype(str)
    disagree = secs[pl_side.isin(["Overweight", "Underweight"]) & (icici_side != "Neutral") & (pl_side != icici_side)]
    if len(disagree):
        html(f'<p class="note"><b>Where {HS} leans the other way from PL:</b> ' + " · ".join(
            f'{C.esc(k)}: PL {str(r.stance).lower()} ({r.pl_wt:.1f}% vs NIFTY {r.nifty_wt:.1f}%); {HS} holds '
            f'{ic[k]:.1f}% in PL\'s names vs NIFTY\'s {r.nifty_names:.1f}% in them'
            for k, r in disagree.iterrows()) + ' · PL stance as printed in the PDF</p>')
    else:
        html(f'<p class="note">On direction, {HS} leans the same way as PL\'s printed stance in every model sector.</p>')


def masthead():
    now = pd.Timestamp.now(tz="Asia/Kolkata")
    st_cls, st_txt = market_status(now)
    chk = AU.summary(CHECKS)
    flag = chk["flag"]
    health = (f'<span class="mh-chk ok">✓ Numbers reconciled · {chk["ok"] + chk["fixed"] + chk["info"]} checks</span>'
              if not flag else f'<span class="mh-chk bad">◆ {flag} data check{"s" if flag > 1 else ""} to review · Data tab</span>')
    html(f'<div class="mast"><div><div class="kicker">PL Capital · Institutional Sales · The Morning Desk</div>'
         f'<h1 class="mast-h">{now:%A}, <em>{now.day} {now:%B}</em>&nbsp;{now:%Y}</h1>'
         f'<div class="mast-sub">Holdings as of {C.mon(end)} · PL sheet of {SHEET_DATE:%d %b %Y} · PL model of '
         f'{C.esc(MODEL_ASOF)} · {len(D.active_funds(core, end))} funds · {len(MANAGERS)} managers · vs {BENCH_LABEL}</div></div>'
         f'<div class="mast-r"><span class="mh-st {st_cls}"><span class="live-dot"></span>{C.esc(st_txt)}</span>'
         f'<span class="mh-time"><span class="pl-clock">{now:%H:%M}</span><span style="margin-left:.3em">IST</span></span>{health}</div></div>')


URGENCY_PARTS = [("gross_pp", S.W_FLOW, "Traded", "how much they bought + sold, bps of the fund"),
                 ("conviction", S.W_CONVICTION, "New or exited", "names they opened or closed out"),
                 ("pitch_score", S.W_PITCH, "PL pitch size", "upside × gap to the index on their top 5 PL ideas")]


def urgency_parts(fm):
    """The urgency score, taken apart: each part is a rank among the managers (0-100),
    weighted 45 / 20 / 35. Same numbers signals.call_list adds up."""
    if CALLS.empty or len(CALLS) < 2:
        return ""
    r = CALLS[CALLS["FM"] == fm].iloc[0]
    rows = []
    for col, w, lab, tip in URGENCY_PARTS:
        rk = 100 * CALLS[col].rank(pct=True)[CALLS["FM"] == fm].iloc[0]
        rows.append(f'<div class="us" title="{C.esc(tip)}"><span>{lab} <em>{w:.0%}</em></span>'
                    f'<i><u style="width:{rk:.0f}%"></u></i><b>{rk:.0f}</b></div>')
    return (f'<div class="ft-score"><div class="us-h">Why {r.call_score:.0f}: each part ranks {C.esc(fm.split()[0])} '
            f'against the other {len(CALLS) - 1} managers (100 = most), weighted</div>{"".join(rows)}</div>')


def call_of_the_day():
    """Bento: the lead call as a feature, the numbers stacked beside it."""
    funds_now = D.active_funds(core, end)
    left, right = st.columns([7, 5], gap="large")
    with left:
        if CALLS.empty:
            html('<div class="feature"><div class="ft-k">Call of the day</div><div class="ft-nm">No material moves</div>'
                 f'<div class="ft-why">Nobody bought or sold enough in {FLOW_LABEL} to call about.</div></div>')
        else:
            r = CALLS.iloc[0]
            buy = (f'<span class="up">▲ {C.esc(short(r.top_buy[0]))} {C.pp(r.top_buy[1])}{C.moved(r.top_buy[2])}</span>' if r.top_buy else "—")
            sell = (f'<span class="dn">▼ {C.esc(short(r.top_sell[0]))} {C.pp(r.top_sell[1])}{C.moved(r.top_sell[2])}</span>' if r.top_sell else "—")
            html(f'<div class="feature"><div class="ft-top"><span class="ft-k">N° 01 · Call of the day</span>'
                 f'<span class="ft-urg"><b>{r.call_score:.0f}</b> urgency</span></div>'
                 f'<div class="ft-nm">{C.esc(r.FM)}</div>'
                 f'<div class="ft-meta">{C.esc(r.lead_fund)} · {r.n_funds} funds · {C.cr(r.aum_cr) if r.aum_cr else "AUM n/a"}'
                 f' · Benchmark: {C.esc(bench_mix(_funds_of(r.FM)))}</div>'
                 f'<div class="ft-acts"><div><span>Bought</span>{buy}</div><div><span>Sold</span>{sell}</div></div>'
                 f'<div class="ft-why">“{C.esc(r.sentence)}”</div>{urgency_parts(r.FM)}</div>')
            with st.container(key="ft_go", horizontal=True):
                st.button(f"Open {r.FM.split()[0]}'s X-Ray →", key="ft_xray", type="primary",
                          on_click=go, args=("Manager X-Ray", "manager", r.FM))
                st.button("Call sheet →", key="ft_cs", on_click=go, args=("Call Sheet", "manager", r.FM))
        if len(sig := _flows('signals', start, end, LENS, BENCH)):
            nav_pills("cc_signals", [(f"{'▲' if cls == 'up' else '▼'} {short(r['Company'])}", "Deep-Dive", "stock", r["Company"])
                                     for r, cls in [(sig.iloc[-1], "up"), (sig.iloc[0], "dn")]],
                      label="Open the house's top buy and sell")
    with right:
        aum = {f: D.fund_aum(f) for f in funds_now}
        known = {f: a for f, a in aum.items() if a}
        asv = [v for v in ASHARE.values() if C.nz(v)]
        sig = _flows('signals', start, end, LENS, BENCH)
        mods = [("Total AUM", C.cr(sum(known.values())), f"{len(known)} of {len(aum)} funds disclose"),
                ("Active share · avg", C.pct(np.mean(asv), 1) if asv else "n/a", "distance from the index")]
        for label, row, cls in [("Top buy", sig.iloc[-1] if len(sig) else None, "up"),
                                ("Top sell", sig.iloc[0] if len(sig) else None, "dn")]:
            if row is None or (cls == "up" and row["net_pp"] <= 0) or (cls == "dn" and row["net_pp"] >= 0):
                mods.append((label, "—", "nothing material"))
            else:
                mods.append((label, f'<span class="{cls}">{C.esc(short(row["Company"]))}</span>',
                             f'{C.pp(row["net_pp"])} · {int(row["n_buy"])} buying, {int(row["n_sell"])} selling'))
        html('<div class="stack">' + "".join(f'<div class="mod"><span class="mod-k">{k}</span><span class="mod-v">{v}</span>'
                                             f'<span class="mod-s">{s_}</span></div>' for k, v, s_ in mods) + '</div>')
        if len(CALLS) > 1:
            rest = "".join(f'<li><span class="no">{i:02d}</span><b>{C.esc(x.FM)}</b><em>{x.call_score:.0f}</em>'
                           f'<span class="mu">{C.esc(x.sentence[:110])}{"…" if len(x.sentence) > 110 else ""}</span></li>'
                           for i, x in enumerate(CALLS.iloc[1:4].itertuples(index=False), 2))
            html(f'<div class="col-k">Also call <span class="mu">· urgency score out of 100</span></div><ol class="also">{rest}</ol>')
            nav_pills("cc_rest", [(f"{fm_label(x.FM)} →", "Explorer", "manager", x.FM)
                                  for x in CALLS.iloc[1:].itertuples(index=False)])


def page_news():
    """Everything about the market rather than the book: the one tab with macro and news on it."""
    html(C.page_header("Macro", "& news", f"the market, the headlines and IPOs, tied to what {HS} owns"))
    html(C.section("Macro alerts", f"rates, crude, war, tariffs, rupee, inflation · tied to the sectors {HS} owns"))
    macro_section()
    html(C.section("The wire", "overnight and right-now headlines from the feeds on the Data tab, tagged to the book"))
    the_wire()
    html(C.section("Market pulse", "India, overnight markets, macro and NSE sectors · live, every 60 seconds"))
    market_pulse()
    html(C.section("IPOs", "open now and coming up on NSE"))
    ipo_section()


def page_command():
    masthead()
    html(C.section("Who to call", f"ranked by urgency: how much they traded, new or exited names, and gaps vs PL "
                                  f"research · {FLOW_LABEL}"))
    call_of_the_day()
    # ── Skill matrix + who is buying / selling, side by side ────────────────
    left, right = st.columns([3, 2], gap="large")
    with left:
        html(C.section("Manager skill matrix", "conviction vs results · click a dot"))
        skill_matrix("skill_cc", height=520)
    with right:
        html(C.section("Buying & selling", f"avg per fund · {FLOW_LABEL} · click a bar"))
        ft = _flows('totals', start, end, LENS, BENCH).sort_values("gross_pp", ascending=False)
        fig = pgo.Figure()
        ft = ft.assign(bought_pp=ft["bought_pp"] * 100, sold_pp=ft["sold_pp"] * 100, net_pp=ft["net_pp"] * 100)  # bps
        fig.add_bar(x=ft["FM"], y=ft["bought_pp"], name="Bought", marker_color=GREEN, marker_line_width=0, opacity=.9,
                    customdata=ft["FM"], hovertemplate="<b>%{x}</b><br>Bought %{y:,.0f} bps<extra></extra>")
        fig.add_bar(x=ft["FM"], y=ft["sold_pp"], name="Sold", marker_color=RED, marker_line_width=0, opacity=.9,
                    customdata=ft["FM"], hovertemplate="<b>%{x}</b><br>Sold %{y:,.0f} bps<extra></extra>")
        fig.add_scatter(x=ft["FM"], y=ft["net_pp"], mode="markers", name="Net", customdata=ft["FM"],
                        marker=dict(symbol="diamond", size=13, color=GOLD, line=dict(color=T.BG, width=2)),
                        hovertemplate="<b>%{x}</b><br>Net %{y:+,.0f} bps<extra></extra>")
        fig.update_layout(barmode="relative", bargap=.55)
        fig.update_yaxes(showticklabels=False)
        fig.update_xaxes(tickfont=dict(family=T.SERIF_PLOT, size=14, color=INK),
                         tickvals=list(ft["FM"]), ticktext=[m.split()[0] for m in ft["FM"]])
        T.zero_line(T.polish(fig, height=520), "y")
        fig.update_layout(legend=dict(orientation="h", y=-0.18, x=0.5, xanchor="center"))

        def _on_flow():
            p = _points("flow")
            if p and p[0].get("x") in MANAGERS:
                go("Explorer", "manager", p[0]["x"])

        chart(fig, key="flow", on_select=_on_flow)
    html(C.section("How to pitch each fund", "four groups by conviction and result", shut=True))
    skill_cards()

    market_map(None, "cc", "the fund house")

    result_season()
    html(C.section("Live in the book", f"today's moves in what {HS} owns most · PL target and 52-week alerts", shut=True))
    live_book()
    model_vs_icici()


# ═════════════════════════════════════════════════════════════════════════════
#  MARKET MAP — for the house, a manager, or a fund, with the ask on every tile
# ═════════════════════════════════════════════════════════════════════════════
@st.cache_data(show_spinner=False)
def _composition_for(funds, start, end, lens, bench):
    ft = D.flow_trades(core, _tview(start, end, bench), end, lens)
    return S.composition(core, ft, end, funds=list(funds) if funds else None)


ASK_TAG = {"BUY": "▲ BUY", "ACCUMULATE": "▲ ACCUMULATE", "HOLD": "HOLD", "REDUCE": "▼ REDUCE",
           "SELL": "▼ SELL", "AVOID": "", "": ""}
ASK_SCORE = {"BUY": 1.0, "ACCUMULATE": 0.6, "HOLD": 0.0, "REDUCE": -0.6, "SELL": -1.0}


@st.fragment(run_every="60s", parallel=True)
def live_quote(co):
    """Live price, day change and 52-week range beside PL's CMP and target
    (refreshes itself every minute)."""
    sym = W.symbol_for(BB.get(co))
    if not sym:
        html('<div class="quote"><span class="q-k">LIVE</span><span class="q-meta">no NSE symbol on file for this '
             'company (assets/nse_symbols.csv)</span></div>')
        return
    q = W.stock_quote(sym)
    if q is None:
        html(f'<div class="quote"><span class="q-k">{C.esc(sym.replace(".NS", ""))}</span>'
             '<span class="badge b-na">OFFLINE</span><span class="q-meta">live price unavailable · retrying every minute'
             '</span></div>')
        return
    v, _ = effective_val(co)
    tp = v["tp"] if v is not None and C.nz(v["tp"]) else None
    pl_cmp = v["cmp"] if v is not None and C.nz(v["cmp"]) else None
    ss.setdefault("live_px", {})[co] = (q["price"], pl_cmp)
    cls, arrow = ("up", "▲") if q["chg"] >= 0 else ("dn", "▼")
    rng = ""
    if q.get("hi52") and q.get("lo52") and q["hi52"] > q["lo52"]:
        pos = (q["price"] - q["lo52"]) / (q["hi52"] - q["lo52"]) * 100
        rng = (f'<span class="q-cell"><span class="q-l">52-week</span><span class="rng"><i style="left:{pos:.0f}%"></i></span>'
               f'<span class="q-n">₹{q["lo52"]:,.0f} – ₹{q["hi52"]:,.0f}</span></span>')
    pl = ""
    if tp:
        pl = (f'<span class="q-cell"><span class="q-l">PL CMP · TP</span><span class="q-n">'
              f'{C.rupee(pl_cmp) if pl_cmp else "—"} · {C.rupee(tp)}</span></span>'
              f'<span class="q-cell"><span class="q-l">Upside at live price</span><span class="q-n {C.sign_cls(tp / q["price"] - 1)}">'
              f'{(tp / q["price"] - 1) * 100:+.1f}%</span></span>')
    state = "" if q.get("fresh") else '<span class="badge b-na">LAST CLOSE</span>'
    html(f'<div class="quote"><span class="live-dot"></span><span class="q-k">{C.esc(sym.replace(".NS", ""))} · NSE</span>'
         f'<span class="q-px">₹{q["price"]:,.2f}</span><span class="q-ch {cls}">{arrow} {q["chg"]:+,.2f} ({q["pct"]:+.2f}%)</span>'
         f'{state}{rng}{pl}<span class="q-meta">{q["time"]:%d %b %H:%M} IST · Yahoo Finance, may lag 15 min</span></div>')


def market_map(funds, key, who):
    """Portfolio map for the house, a manager, or one fund.

    * Fund buttons: with several funds you can open the same map for any one.
    * Map | Table: the table is his whole portfolio, fund by fund.
    * Clicks stay on the page: a sector zooms in, a stock opens a detail panel
      below (who of his funds holds it, how much, vs index, PL call, the ask).
    """
    fkey, skey, vkey, pkey = f"{key}_secf", f"{key}_stk", f"{key}_view", f"{key}_fund"
    for k_, d_ in [(fkey, None), (skey, None), (vkey, "Map"), (pkey, "All")]:
        ss.setdefault(k_, d_)

    # Which funds: all of them, or one of his
    funds = list(funds) if funds else None
    if funds and len(funds) > 1:
        opts_f = ["All"] + funds
        if ss[pkey] not in opts_f:
            ss[pkey] = "All"
        ss[f"w_{pkey}"] = ss[pkey]

        def _on_fund():
            ss[pkey] = ss.get(f"w_{pkey}") or "All"
            ss[skey] = None

        html('<p class="pill-k">Open the map for</p>')
        st.pills("Fund", opts_f, key=f"w_{pkey}", on_change=_on_fund, label_visibility="collapsed",
                 format_func=lambda x: f"All {len(funds)} funds" if x == "All" else fund_label(x))
        scope = funds if ss[pkey] == "All" else [ss[pkey]]
        who = who if ss[pkey] == "All" else ss[pkey]
    else:
        scope = funds
    scope_t = tuple(sorted(scope)) if scope else tuple(D.active_funds(core, end))

    comp, n = _composition_for(tuple(sorted(scope)) if scope else None, start, end, LENS, BENCH)
    if comp.empty:
        html('<p class="note">No holdings in this window.</p>')
        return
    cs, _ = _call_sheet(scope_t, end, BENCH)
    ask = dict(zip(cs["Company"], cs["ask"])) if len(cs) else {}
    pos = dict(zip(cs["Company"], cs["pos"])) if len(cs) else {}
    rat = dict(zip(cs["Company"], cs["rating"])) if len(cs) else {}
    one = len(scope_t) == 1
    what = "their weight" if one else f"average weight across {n} funds"
    html(C.section("Portfolio map" if scope else "Market map",
                   f"{C.esc(who)} · tile size = {what} · each stock shows what to ask · "
                   "click a sector to zoom in, a stock to see it below"))

    sec = comp.groupby("Sector")["Weight"].sum().sort_values(ascending=False)
    n_sec = comp.groupby("Sector")["Company"].nunique()
    opts = ["All sectors"] + list(sec.index)
    wk = f"w_{fkey}"
    ss[wk] = ss[fkey] if ss[fkey] in opts else "All sectors"

    def _on_filter():
        v = ss.get(wk)
        ss[fkey] = None if v in (None, "All sectors") else v
        ss[skey] = None

    mk = f"{key}_colour"
    ss.setdefault(mk, "Over / underweight")
    shk = f"{key}_show"
    ss.setdefault(shk, "What they hold")
    with st.container(horizontal=True, vertical_alignment="center", key=f"{key}_mmbar"):
        html('<p class="pill-k" style="margin:0">View</p>')
        st.segmented_control("View", ["Map", "Table", "Covered by PL"], key=vkey, label_visibility="collapsed",
                             help="Covered by PL: only the stocks these funds hold that PL also covers, with PL's call and target")
        html('<p class="pill-k" style="margin:0 0 0 18px">Colour tiles by</p>')
        st.segmented_control("Colour", ["Over / underweight", "Buying / selling", "What to ask"], key=mk,
                             label_visibility="collapsed")
    with st.container(horizontal=True, vertical_alignment="center", key=f"{key}_mmshow"):
        html('<p class="pill-k" style="margin:0">Show</p>')
        st.segmented_control("Show", ["What they hold", "+ rest of the benchmark", "+ every listed company"], key=shk,
                             label_visibility="collapsed",
                             help="What they hold: the funds' holdings. + rest of the benchmark: also every company in "
                                  "the funds' benchmarks they don't hold (tile = index weight). + every listed company: "
                                  "also every NSE-listed company in each sector, held by nobody (small tiles).")
    st.selectbox("Sector · type to search", opts, key=wk, on_change=_on_filter, label_visibility="collapsed",
                 format_func=lambda x: x if x == "All sectors" else f"{x}  ·  {float(sec.get(x, 0)):.1f}%  ·  {n_sec.get(x, 0)} stocks")
    by_ask = ss.get(mk) == "What to ask"
    by_gap = ss.get(mk) == "Over / underweight"
    view = comp if not ss[fkey] else comp[comp["Sector"] == ss[fkey]]
    # Gap to each fund's own index, averaged over the funds in scope (bps); sectors include index names not held
    bk = _book(scope_t, end, BENCH)
    nb = max(1, bk["Fund"].nunique()) if len(bk) else 1
    gap_co = ((bk.groupby("Company")["fund_wt"].sum() - bk.groupby("Company")["bench_wt"].sum()) / nb * 100
              if len(bk) else pd.Series(dtype=float))
    gap_sec = ((bk.groupby("Sector")["fund_wt"].sum() - bk.groupby("Sector")["bench_wt"].sum()) / nb * 100
               if len(bk) else pd.Series(dtype=float))

    mode = ss.get(shk) or "What they hold"
    held_ = view.groupby("Company").agg(Sector=("Sector", "first"), w=("Weight", "sum"), pp=("avg_pp", "sum"), n=("shares", SH.total))
    tiles = held_.assign(bw=0.0, kind="held")
    if mode != "What they hold" and len(bk):
        bb = bk.groupby("Company").agg(Sector=("Sector", "first"), fw=("fund_wt", "sum"), bw=("bench_wt", "sum"))
        bb[["fw", "bw"]] /= nb
        if ss[fkey]:
            bb = bb[bb["Sector"] == ss[fkey]]
        tiles["bw"] = bb["bw"].reindex(tiles.index).fillna(0.0)
        extra = bb[~bb.index.isin(tiles.index) & (bb["bw"] > 0)]
        tiles = pd.concat([tiles, pd.DataFrame({"Sector": extra["Sector"], "w": 0.0, "pp": 0.0, "bw": extra["bw"],
                                                "kind": "basket"})])
    if mode == "+ every listed company" and len(UNIV):
        u = UNIV[~UNIV["house_co"].isin(set(tiles.index))]
        u = u[u["sector"] == ss[fkey]] if ss[fkey] else u
        pos_ = np.maximum(tiles["w"], tiles["bw"])
        tiny = max(float(pos_[pos_ > 0].quantile(.05)) if (pos_ > 0).any() else .01, .003) * .6
        tiles = pd.concat([tiles, pd.DataFrame({"Sector": u["sector"].values, "w": 0.0, "pp": 0.0, "bw": 0.0,
                                                "kind": "listed"},
                                               index=[r.house_co or f"NSE:{r.symbol}" for r in u.itertuples()])])
        tiles = tiles[~tiles.index.duplicated()]
        tiles["size"] = np.where(tiles["kind"] == "listed", tiny, np.maximum(tiles["w"], tiles["bw"]))
    else:
        tiles["size"] = np.maximum(tiles["w"], tiles["bw"])
    n_k = tiles["kind"].value_counts()
    if mode != "What they hold":
        html(f'<p class="note">{int(n_k.get("held", 0))} held · {int(n_k.get("basket", 0))} more in their benchmarks, '
             'not held' + (f' · {int(n_k.get("listed", 0))} more NSE-listed, held by nobody here and in no benchmark '
                           '(small grey tiles; size means nothing)' if mode == "+ every listed company" else "")
             + ' · tile size = the larger of their weight and the index weight</p>')

    if ss.get(vkey) in ("Table", "Covered by PL"):
        _portfolio_table(scope_t, view, key, ask, rat, covered=ss[vkey] == "Covered by PL")
    else:
        lim = max(float(np.nanpercentile(np.abs(view["avg_pp"]), 90)) if len(view) else 0.1, 0.02)
        glim = max(float(np.nanpercentile(np.abs(gap_co.reindex(view["Company"]).fillna(0)), 90)) if len(view) else 10, 5)
        gfmt = lambda b: f"{b:+,.0f} bps {'over' if b > 0 else 'under' if b < 0 else 'vs'} index"
        ids, labels, parents, values, colors, cdata, texts = [], [], [], [], [], [], []
        # an explicit, light root: the implicit one draws as a dark band across the top
        ids.append("ROOT"); labels.append(""); parents.append(""); values.append(float(tiles["size"].sum()))
        colors.append(0.0); cdata.append(["root", "", 0.0, "", "", "", "", ""]); texts.append("")
        for s_, g in tiles.groupby("Sector"):
            ids.append(f"S::{s_}"); labels.append(s_); parents.append("ROOT")
            values.append(g["size"].sum())
            sg = float(gap_sec.get(s_, 0.0))
            gw = g["size"].where(g["size"] > 0, 1e-9)
            if by_ask:
                sc = [ASK_SCORE.get(ask.get(c, ""), 0.0) for c in g.index]
                colors.append(float(np.average(sc, weights=gw)) if len(sc) else 0.0)
            elif by_gap:
                colors.append(float(np.clip(sg, -glim * 3, glim * 3)))
            else:
                colors.append(float(np.clip(g["pp"].sum(), -lim, lim)))
            cdata.append(["sector", s_, g["pp"].sum() * 100, "", "", "", gfmt(sg), f"{g['w'].sum():.2f}% in {int((g['w'] > 0).sum())} stocks"])
            texts.append(f"{g['w'].sum():.2f}% held in {int((g['w'] > 0).sum())} stocks<br>{gfmt(sg)}")
            for c, r in g.iterrows():
                if r["kind"] == "listed":
                    ur = UNIV_ROW.get(c) if c.startswith("NSE:") else UNIV_BY_HOUSE.get(c)
                    nm = short(c) if not c.startswith("NSE:") else (ur.company if ur is not None else c[4:])
                    ids.append(f"L::{c}"); labels.append(nm); parents.append(f"S::{s_}"); values.append(r["size"])
                    colors.append(0.0)
                    cdata.append(["listed", c, 0.0, "—", _rating_of(c) or "not covered", "",
                                  "not held here · not in their benchmarks", "0%"])
                    texts.append("listed · held by nobody here")
                    continue
                a = ask.get(c, "")
                ids.append(f"C::{c}"); labels.append(short(c)); parents.append(f"S::{s_}")
                values.append(r["size"])
                cg = float(gap_co.get(c, 0.0))
                colors.append(ASK_SCORE.get(a, 0.0) if by_ask else float(np.clip(cg, -glim, glim)) if by_gap
                              else float(np.clip(r["pp"], -lim, lim)))
                nsh = f"{SH.text(r['n'])} shares" if r["kind"] == "held" and C.nz(r["n"]) else ""
                wtxt = f"{r['w']:.2f}%" + (f" · {nsh}" if nsh else "") + (f" · index {r['bw']:.2f}%" if r["bw"] else "")
                cdata.append(["stock", c, r["pp"] * 100, a or "—", rat.get(c, "") or _rating_of(c) or "not covered",
                              pos.get(c, ""), gfmt(cg), wtxt])
                texts.append((f"{r['w']:.2f}%<br>" + (f"{nsh}<br>" if nsh else "") if r["kind"] == "held" else f"not held · index {r['bw']:.2f}%<br>")
                             + gfmt(cg) + (f"<br>{ASK_TAG.get(a, '')}" if ASK_TAG.get(a) else ""))
        if by_ask:
            cmin, cmax = -1, 1
            scale = [[0, "#E8857F"], [0.2, "#F4C2BC"], [0.5, "#F1F3F7"], [0.8, "#B4DDC6"], [1, "#5DBB8A"]]
        elif by_gap:
            cmin, cmax = -glim, glim
            scale = [[0, "#E8857F"], [0.5, "#F1F3F7"], [1, "#5DBB8A"]]
        else:
            cmin, cmax = -lim, lim
            scale = [[0, "#E8857F"], [0.5, "#F1F3F7"], [1, "#5DBB8A"]]
        fig = pgo.Figure(pgo.Treemap(
            ids=ids, labels=labels, parents=parents, values=values, branchvalues="total", customdata=cdata,
            text=texts, maxdepth=3, tiling=dict(pad=3),
            marker=dict(colors=colors, cmid=0, cmin=cmin, cmax=cmax, colorscale=scale,
                        line=dict(color="#FFFFFF", width=2), pad=dict(t=26, l=4, r=4, b=4)),
            texttemplate="<b>%{label}</b><br>%{text}",
            textfont=dict(family="Plus Jakarta Sans, Segoe UI, sans-serif", color=INK, size=13),
            hovertemplate="<b>%{label}</b><br>Weight %{customdata[7]} · %{customdata[6]}<br>Net buying %{customdata[2]:+,.1f} bps"
                          "<br>PL: %{customdata[4]}<br>Ask: %{customdata[3]} · %{customdata[5]}<extra></extra>",
            pathbar=dict(visible=False), root=dict(color="rgba(0,0,0,0)")))
        T.polish(fig, height=600 if not ss[fkey] else 520, legend=False)
        fig.update_layout(uniformtext=dict(minsize=10, mode="hide"), margin=dict(l=0, r=0, t=6, b=0))
        # The figure's key changes with the zoom, so Plotly never keeps a stale
        # click-zoom from an earlier view (that is what "pulled back" before).
        tkey = f"{key}_tree_{ss[fkey] or 'all'}_{len(scope_t)}_{hash(scope_t) % 9973}_{mode[:3]}"

        def _on_tree():
            p = _points(tkey)
            if not p:
                return
            cd, pid = _custom(p[0]), str(p[0].get("id", ""))
            if (len(cd) > 1 and cd[0] == "listed") or pid.startswith("L::"):
                go("Deep-Dive", "stock", cd[1] if len(cd) > 1 else pid[3:])
                return
            stock = cd[1] if len(cd) > 1 and cd[0] == "stock" else pid[3:] if pid.startswith("C::") else None
            sector = cd[1] if len(cd) > 1 and cd[0] == "sector" else pid[3:] if pid.startswith("S::") else None
            if stock:
                ss[skey] = stock
            elif sector:
                ss[fkey], ss[skey] = sector, None

        chart(fig, key=tkey, on_select=_on_tree)
        html('<p class="note">' + (
            '<span class="up">green = ask them to buy / accumulate</span> · <span class="gd">dark gold = hold</span> · '
            '<span class="dn">red = ask them to reduce / sell</span>' if by_ask else
            ('<span class="up">green = overweight vs their index</span> · <span class="dn">red = underweight, or in the '
             'index and not held</span> · grey = in line, or listed and held by nobody here' if by_gap else
             '<span class="up">green = being bought</span> · <span class="dn">red = being sold</span>')) +
            ('' if by_gap else f' · {FLOW_LABEL}') + '</p>')

    # Quick picks for the biggest names (same as clicking a tile)
    topn = view.sort_values("Weight", ascending=False).head(12)
    pk = f"{key}_pick"

    allv = tiles.sort_values("size", ascending=False)
    kind_w = {"held": "held", "basket": "in their benchmark, not held", "listed": "listed, held by nobody here"}

    def _on_pick_any():
        v = ss.get(pk)
        ss[pk] = None
        if v and allv.loc[v, "kind"] == "listed":
            go("Deep-Dive", "stock", v)
        elif v:
            ss[skey] = v

    st.selectbox(f"Find any of the {len(allv)} companies on this map", list(allv.index), index=None, key=pk,
                 on_change=_on_pick_any, placeholder="🔍  Type a name or symbol…",
                 format_func=lambda c: (any_label(c) if c.startswith("NSE:") else stock_label(c))
                 + f" · {kind_w.get(allv.loc[c, 'kind'], '')}"
                 + (f" · {float(allv.loc[c, 'w']):.2f}%" if allv.loc[c, "w"] else "")
                 + (f" · {SH.text(allv.loc[c, 'n'])} shares" if C.nz(allv.loc[c, "n"]) else "")
                 + (f" · {ask[c]}" if ask.get(c) else ""))
    if ss[skey]:
        _stock_panel(ss[skey], scope_t, key, ask, pos, rat, who)
    elif ss[fkey]:
        _sector_panel(ss[fkey], scope_t, key, who)
        universe_table(ss[fkey], f"mm_{key}_{ss[fkey]}")


@st.cache_data(show_spinner=False)
def _book(funds, end, bench):
    """Long table: every (fund, stock) he holds or his index holds."""
    rows = []
    for fd in funds:
        p = D.positions(core, fd, end, bench)
        if p.empty:
            continue
        p = p[["Company", "Sector", "fund_wt", "bench_wt", "via_etf", "shares", "value", "change", "isin", "industry"]].copy()
        p["Fund"] = fd
        rows.append(p)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def position_of(co, funds):
    """Average weight in `co` across `funds`, each fund against its own
    benchmark, plus one row per fund. Returns (fw, bw, per-fund frame)."""
    funds = tuple(funds)
    bk = _book(funds, end, BENCH)
    rows = []
    for fd in funds:
        r = bk[(bk["Fund"] == fd) & (bk["Company"] == co)] if len(bk) else bk
        fw = float(r["fund_wt"].sum()) if len(r) else 0.0
        bw = float(r["bench_wt"].sum()) if len(r) else 0.0
        rows.append((fd, core["fund_fm"].get(fd, ""), D.bench_of(core, fd, BENCH), fw, bw, fw - bw,
                     *((SH.total(r["shares"]), SH.total(r["value"])) if len(r) else (0.0, 0.0))))
    df = pd.DataFrame(rows, columns=["Fund", "FM", "Benchmark", "fw", "bw", "gap", "shares", "value"])
    if df.empty:
        return 0.0, 0.0, df
    return float(df["fw"].mean()), float(df["bw"].mean()), df


def talking_points_html(points, title="5 Things to Say on the Call"):
    items = "".join(
        f'<li class="{"" if ok else "na"}"><span class="k">{i}. {C.esc(lab)}</span>'
        f'<span class="t">{C.esc(t)}</span></li>' for i, (lab, t, ok) in enumerate(points, 1))
    return (f'<div class="glass tp5"><div class="l">{C.esc(title)}</div>'
            f'<ol>{items}</ol><div class="src">PL coverage sheet ({SHEET_DATE:%d %b %Y}) · latest holdings · PL model '
            f'({C.esc(MODEL_ASOF)}) · sub-sector medians are worked out here from the PL sheet · fixed templates, '
            f'no generated text</div></div>')


def _portfolio_table(scope, view, key, ask, rat, covered=False):
    """The whole portfolio: one row per stock, its weight in each fund. covered: only what PL covers, with PL's target and upside."""
    bk = _book(scope, end, BENCH)
    if bk.empty:
        return
    bk = bk[bk["Company"].isin(view["Company"]) | (bk["fund_wt"] > 0)]
    if ss.get(f"{key}_secf"):
        bk = bk[bk["Sector"] == ss[f"{key}_secf"]]
    piv = bk.pivot_table(index="Company", columns="Fund", values="fund_wt", aggfunc="sum").fillna(0.0)
    piv = piv[[f for f in scope if f in piv.columns]]
    piv = piv[piv.sum(axis=1) > 0]
    n = len(scope)
    if covered:
        total, n_all = piv.sum().sum() / n, len(piv)
        piv = piv[[val_for(c) is not None for c in piv.index]]
        if piv.empty:
            html(f'<p class="note">PL covers none of the {n_all} stocks held here.</p>')
            return
        vals = [effective_val(c)[0] for c in piv.index]
        side = [str(v["rating"] or "").upper() for v in vals]
        html(C.kpi_row([C.kpi("Held and covered by PL", f"{len(piv)} of {n_all}", "stocks", small=True),
                        C.kpi("Share of the portfolio", f"{piv.sum().sum() / n:.1f}%", f"of the {total:.1f}% held in stocks", small=True),
                        C.kpi("PL says buy", f"{sum(r in C.POSITIVE for r in side)}", "Buy / Accumulate: ask for more", cls="up", small=True),
                        C.kpi("PL says cut", f"{sum(r in C.NEGATIVE for r in side)}", "Reduce / Sell: ask to trim", cls="dn", small=True)]))
    avg = piv.sum(axis=1) / n
    idx = bk.groupby("Company")["bench_wt"].sum().reindex(piv.index).fillna(0) / n
    flows = dict(zip(view["Company"], view["avg_pp"]))
    sect = bk.drop_duplicates("Company").set_index("Company")["Sector"]
    out = pd.DataFrame({"Stock": [short(c) for c in piv.index], "Sector": sect.reindex(piv.index).values})
    if n > 1:
        out["Avg"] = [f"{x:.2f}%" for x in avg]
        for f in piv.columns:
            out[f] = [f"{x:.2f}" if x > 0 else "·" for x in piv[f]]
        out["Held in"] = [f"{int((piv.loc[c] > 0).sum())}/{n}" for c in piv.index]
    else:
        out["Weight"] = [f"{x:.2f}%" for x in avg]
    out["Index"] = [f"{x:.2f}%" for x in idx]
    out["vs index"] = [f"{x * 100:+,.0f} bps" for x in (avg - idx)]
    out["Buying"] = [_flow_txt(flows.get(c, 0.0)) for c in piv.index]
    q = bk.groupby("Company").agg(shares=("shares", SH.total), value=("value", SH.total), change=("change", SH.total),
                                  isin=("isin", "first"), industry=("industry", "first")).reindex(piv.index)
    where = 2 if n == 1 else 3                                  # the count sits right beside the weight
    if HAS_N:
        out.insert(where + 0, "Shares", [SH.text(x) for x in q["shares"]])
        out.insert(where + 1, "Shares traded", ["·" if x == 0 else SH.text(x, True) if C.nz(x) else "n/a" for x in q["change"]])
        out.insert(where + 2, "Value", [f"₹{x:,.2f} cr" if C.nz(x) else "n/a" for x in q["value"]])
    out["Fwd P/E"] = [fwd_txt(c) for c in piv.index]
    if covered:
        out["Target"] = [C.rupee(v["tp"]) if C.nz(v["tp"]) else "—" for v in vals]
        out["Upside"] = [f"{v['upside']:+.0f}%" if C.nz(v["upside"]) else "—" for v in vals]
    out["PL call"] = [rat.get(c, "") or _rating_of(c) or "—" for c in piv.index]
    out["Ask"] = [ask.get(c, "") or "—" for c in piv.index]
    if HAS_N:
        out["Industry (as filed)"] = q["industry"].fillna("n/a").values
        out["ISIN"] = q["isin"].fillna("n/a").values
    order = np.argsort(-avg.values)
    out = out.iloc[order].reset_index(drop=True)
    names = list(piv.index[order])
    html(f'<p class="note">{len(out)} stocks {"held and covered by PL" if covered else "held"} · sorted by weight · click a row to see it below · '
         + (" · ".join(f"{C.esc(f)}: {int((piv[f] > 0).sum())} stocks" for f in piv.columns) + " · " if n > 1 else "")
         + ('Shares and value are the direct holding, as filed; shares traded is since the portfolio before · ' if HAS_N else f'{HS} publishes weights, not the number of shares · ') +
         'Fwd P/E: PL estimate where marked PL, else analyst consensus (Yahoo Finance)</p>')
    tk = f"{key}_{'cov' if covered else 'tbl'}_{ss.get(f'{key}_secf') or 'all'}_{len(scope)}"

    def _cb():
        try:
            sel = ss[tk]["selection"]
            rows = [c[0] for c in sel.get("cells", [])] or list(sel.get("rows", []))
        except (KeyError, TypeError, AttributeError):
            rows = []
        if rows and 0 <= rows[0] < len(names):
            ss[f"{key}_stk"] = names[rows[0]]

    sty = out.style
    for col in out.columns:
        if col == "Buying":
            sty = sty.map(_sty_flow, subset=[col])
        elif col in ("vs index", "Upside", "Shares traded"):
            sty = sty.map(_sty_signed, subset=[col])
        elif col in ("PL call", "Ask"):
            sty = sty.map(_sty_call, subset=[col])
    st.dataframe(sty, key=tk, on_select=_cb, selection_mode="single-cell", hide_index=True,
                 height=min(620, 38 + 35 * len(out)), width="stretch")


HAS_N = len(SH.held(PROVIDER)) > 0            # ICICI Pru Life and SBI Life print weights only: said once per page, not on every row


def n_words(n, weight=0.0, via_etf=0.0):
    return f" · {SH.words(n, weight, via_etf)}" if HAS_N else ""


def shares_kpi(g):
    """The number of shares behind a weight: g = rows of _book for one stock."""
    n, cr = (SH.total(g["shares"]), SH.total(g["value"])) if len(g) else (0.0, 0.0)
    return C.kpi("Shares held", SH.text(n), f"₹{cr:,.2f} cr, as filed" if C.nz(cr) and n else "none" if n == 0 else "this house prints weights only"
                 if not HAS_N else "held through an ETF, or no count printed", small=True)


def _stock_panel(co, scope, key, ask, pos, rat, who):
    """Everything about one stock for this manager / fund, right under the map."""
    bk = _book(scope, end, BENCH)
    g = bk[bk["Company"] == co] if len(bk) else bk
    n = len(scope)
    fw = g["fund_wt"].sum() / n if len(g) else 0.0
    bw = g["bench_wt"].sum() / n if len(g) else 0.0
    v = val_for(co)
    ret = D.stock_window_returns(core, start, end).get(co, np.nan)
    ft = FT[(FT["Company"] == co) & FT["Fund"].isin(scope)]
    tr = ft["trade_pp"].sum() / n
    a = ask.get(co, "")
    sector = core["sector_all"].get(co, "")
    html(f'<div class="glass" style="margin-top:14px"><div class="co-head">{W.logo_html(co, BB.get(co), size=44)}'
         f'<div><div style="font-family:Playfair Display;font-size:1.5rem">{C.esc(short(co))}</div>'
         f'<div class="note" style="margin:2px 0 0 0">{C.esc(sector)} · {C.esc(who)} · '
         f'{C.rating_badge(v["rating"] if v is not None else None)} '
         + (f'<span class="ask {ASK_STYLE.get(a, ASK_STYLE[""])[0]}">{ASK_STYLE.get(a, ASK_STYLE[""])[1]}</span>' if a else "")
         + f' <span class="mu">{C.esc(pos.get(co, ""))}</span></div></div></div></div>')
    pitch_today(co)
    live_quote(co)
    why, kind = D.why_line(v, SECTOR_MED.get(v["pl_sector"]) if v is not None else None)
    if why:
        html(C.why_html(why, kind))
    html(C.kpi_row([
        C.kpi("They hold", f"{fw:.2f}%", "average across these funds" if n > 1 else "of the fund"),
        shares_kpi(g),
        C.kpi("Index", f"{bw:.2f}%", f"{(fw - bw) * 100:+,.0f} bps vs index", cls=C.sign_cls(fw - bw)),
        C.kpi("Net buying", _flow_txt(tr), FLOW_LABEL + C.moved(SH.total(ft["change"])), cls="up" if tr > 0.005 else "dn" if tr < -0.005 else ""),
        C.kpi("Return", f"{ret:+.1f}%" if C.nz(ret) else "n/a", f"{C.mon(start)} – {C.mon(end)}", cls=C.sign_cls(ret)),
        C.kpi("Forward P/E", fwd_txt(co), (lambda f: f"{f['basis']} · {f['who']}" if f else "")(fwd_for(co)), small=True),
        C.kpi("PL upside", f"{v['upside']:+.0f}%" if v is not None and C.nz(v["upside"]) else "n/a",
              f"TP {C.rupee(v['tp'])}" if v is not None and C.nz(v["tp"]) else "not covered",
              cls=C.sign_cls(v["upside"]) if v is not None else ""),
    ]))
    if n > 1 and len(g):
        gg = g.set_index("Fund").reindex(list(scope))
        gg[["fund_wt", "bench_wt", "via_etf"]] = gg[["fund_wt", "bench_wt", "via_etf"]].fillna(0)
        gg["shares"] = gg["shares"].where(gg["fund_wt"] > 0, 0.0)
        gg = gg.sort_values("fund_wt")
        fig = pgo.Figure()
        fig.add_bar(y=gg.index, x=gg["bench_wt"], orientation="h", name="Index", marker_color="rgba(91,101,119,.45)",
                    hovertemplate="%{y}: index %{x:.2f}%<extra></extra>")
        fig.add_bar(y=gg.index, x=gg["fund_wt"], orientation="h", name="Fund", marker_color=GOLD,
                    customdata=[n_words(*x) for x in zip(gg["shares"], gg["fund_wt"], gg["via_etf"])],
                    hovertemplate="%{y}: %{x:.2f}%%{customdata}<extra></extra>")
        fig.update_layout(barmode="group", bargap=.3)
        fig.update_xaxes(ticksuffix="%")
        T.polish(fig, height=max(240, 34 * len(gg)), title="Which of their funds hold it")
        fig.update_layout(legend=dict(orientation="h", y=1.1, x=1, xanchor="right"))
        chart(fig)
    with st.container(horizontal=True):
        st.button(f"Full Deep-Dive on {short(co)} →", key=f"{key}_dd", type="primary", on_click=go,
                  args=("Deep-Dive", "stock", co))
        fms = {core["fund_fm"].get(f) for f in scope}
        one = next(iter(fms)) if len(fms) == 1 else None
        st.button(f"Pitch to {one.split()[0]} on the Call Sheet →" if one else "Open on the Call Sheet →",
                  key=f"{key}_pitch", on_click=pitch, args=(one, co))
        st.button("Close", key=f"{key}_close", on_click=lambda: ss.update({f"{key}_stk": None}))


def _sector_panel(sector, scope, key, who):
    """One sector for this manager / fund: each fund's weight vs index."""
    bk = _book(scope, end, BENCH)
    g = bk[bk["Sector"] == sector] if len(bk) else bk
    if g.empty:
        return
    per = g.groupby("Fund")[["fund_wt", "bench_wt"]].sum().reindex(list(scope)).fillna(0)
    n = len(scope)
    fw, bw = per["fund_wt"].sum() / n, per["bench_wt"].sum() / n
    held = g[g["fund_wt"] > 0]["Company"].nunique()
    html(C.kpi_row([
        C.kpi(f"{C.esc(sector)} · they hold", f"{fw:.1f}%", C.esc(who)),
        C.kpi("Index", f"{bw:.1f}%", f"{(fw - bw) * 100:+,.0f} bps vs index", cls=C.sign_cls(fw - bw)),
        C.kpi("Stocks held", f"{held}", "in this sector"),
    ]))
    if n > 1:
        per = per.sort_values("fund_wt")
        fig = pgo.Figure()
        fig.add_bar(y=per.index, x=per["bench_wt"], orientation="h", name="Index", marker_color="rgba(91,101,119,.45)")
        cnt = g[g["fund_wt"] > 0].groupby("Fund")["Company"].nunique().reindex(per.index).fillna(0).astype(int)
        fig.add_bar(y=per.index, x=per["fund_wt"], orientation="h", name="Fund", marker_color=GOLD, customdata=cnt,
                    hovertemplate="%{y}: %{x:.2f}% · %{customdata} stocks<extra></extra>")
        fig.update_layout(barmode="group", bargap=.3)
        fig.update_xaxes(ticksuffix="%")
        T.polish(fig, height=max(240, 34 * len(per)), title=f"{sector}: each fund vs its index")
        fig.update_layout(legend=dict(orientation="h", y=1.1, x=1, xanchor="right"))
        chart(fig)
    st.button(f"Open the {sector} sector view →", key=f"{key}_secgo", on_click=go, args=("Deep-Dive", "sector", sector))


# ═════════════════════════════════════════════════════════════════════════════
#  CALL SHEET — PL's calls laid against what he actually holds
# ═════════════════════════════════════════════════════════════════════════════
ASK_STYLE = {"TRIM": ("b-ask-red", "Ask them to TRIM"), "BUY": ("b-ask-buy", "Ask them to BUY"), "ACCUMULATE": ("b-ask-acc", "Ask them to ACCUMULATE"),
             "HOLD": ("b-ask-hold", "HOLD"), "REDUCE": ("b-ask-red", "Ask them to REDUCE"),
             "SELL": ("b-ask-sell", "Ask them to SELL"), "AVOID": ("b-ask-avoid", "AVOID · agrees"),
             "MANDATE": ("b-ask-avoid", "Outside mandate"), "DRIFT": ("b-ask-avoid", "Drift · review"),
             "RESTRICTED": ("b-ask-avoid", "Related party"), "": ("b-ask-avoid", "—")}
ASK_INK = {"BUY": GREEN, "ACCUMULATE": "#2E9E6E", "HOLD": GOLD, "REDUCE": "#C46A1C", "SELL": RED, "AVOID": MUTED,
           "RESTRICTED": NAVY}


@st.cache_data(show_spinner="Laying PL's calls against the book…")
def _call_sheet(funds, end, bench):
    return S.call_sheet(core, val, list(funds), end, bench, SECTOR_MED)      # already checked against every fund's mandate


SRC_TAG = {"pl": ("PL sheet", "PL coverage sheet: rating, target, CMP, P/E, ROE as PL published them"),
           "book": ("Holdings", f"{HS} disclosed holdings vs the fund's own benchmark"),
           "calc": ("Our calc", "Worked out here from the PL sheet, e.g. the median P/E of the PL sub-sector"),
           "rpt": ("PL report", "A saved PL equity report, newer than the coverage sheet")}


def src(kind):
    lab, tip = SRC_TAG[kind]
    return f'<span class="sx sx-{kind}" title="{C.esc(tip)}">{lab}</span>'


def _reasons(r, bench):
    """Why a name is on the list: each fact with the place it came from."""
    out = []
    if r.rating:
        tp = f", TP ₹{r.tp:,.0f}" if C.nz(r.tp) else ""
        up = f", {r.upside:+.1f}% to target" if C.nz(r.upside) else ""
        out.append((f"PL {r.rating}{tp}{up}", "pl"))
    out.append((f"holds {r.fund_wt:.2f}%" + (f" · {SH.text(r.shares)} shares" if C.nz(r.shares) and r.shares else "") + f" vs {r.bench_wt:.2f}% in {bench} ({(r.gap) * 100:+,.0f} bps)", "book"))
    if C.nz(r.pe) and r.pe > 0 and C.nz(r.med):
        side = ("in line with" if abs(r.pe / r.med - 1) < .02 else "cheaper than" if r.pe < r.med else "dearer than")
        out.append((f"{D.vlabel('pe_trailing')} {r.pe:.1f}x, {side} the {r.pl_sector} median {r.med:.1f}x", "calc"))
    if C.nz(r.roe):
        out.append((f"{D.vlabel('roe_forward')} {r.roe:.1f}%", "pl"))
    out.append((fits_words(r), "calc"))
    return " ".join(f'<span class="rs">{C.esc(t)} {src(k)}</span>' for t, k in out)


MAND = D.mandates(core)


def fits_words(r):
    """Why the mandate allows this name: 'fits Mid Cap (rank 143)' or which of several funds it fits."""
    t = D.tag_of(core, r.Company, r.bb)
    what = f"{t['cap'].lower()} cap, AMFI rank {t['rank']}" if t["rank"] else "not on AMFI's list"
    if r.n_fit == 1:
        return f"fits {r.fits[0]} · {M.label(MAND[r.fits[0]])} ({what})"
    return (f"fits all {r.n_fit} funds" if r.n_fit == r.n_funds else f"fits {r.n_fit} of {r.n_funds} funds") + f" ({what})"


def mandate_pick(funds, key, all_=False):
    """The funds of one mandate. A manager's midcap and flexicap funds are different books, so they are never averaged;
    all_=True (the whole house) adds 'All mandates', where each stock still counts only the funds it fits."""
    g = M.groups({f: MAND[f] for f in funds})
    if len(g) < 2:
        return list(funds)
    opts = (["All mandates"] if all_ else []) + list(g)
    if ss.get(key) not in opts:
        ss[key] = opts[0]
    st.selectbox("Mandate", opts, key=key,
                 format_func=lambda k: k if k == "All mandates" else f"{k} · {len(g[k])} fund{'s' if len(g[k]) > 1 else ''}")
    return list(funds) if ss[key] == "All mandates" else g[ss[key]]


def tag_chips(co):
    t = D.tag_of(core, co)
    out = [f"{t['cap']} cap" + (f" · AMFI rank {t['rank']}" if t["rank"] else ""), t["sector"]]
    out += ["Government-owned"] if t["psu"] else []
    out += [f"{HS} group · related party"] if t["related"] else []
    return " ".join(f'<span class="badge b-hold">{C.esc(x)}</span>' for x in out)


COMPLY = {"pass": ("b-buy", "Within mandate"), "warning": ("b-hold", "Watch"), "fail": ("b-sell", "Below its floor"),
          "n/a": ("b-hold", "Not judged")}


@st.cache_data(show_spinner=False)
def _saved_ratings(house, what, mtime):
    return pd.read_csv(M.path(house, what))


def saved_ratings(what="ratings.csv"):
    p = M.path(PROVIDER, what)
    return _saved_ratings(PROVIDER, what, os.path.getmtime(p)) if os.path.exists(p) else pd.DataFrame()


def mandate_block(fund):
    """The scheme's mandate, whether the latest book keeps to it, its ratings one by one, and every holding tagged."""
    p, R = MAND[fund], saved_ratings()
    d = D.fund_date_at(core, fund, end)
    b = D.positions(core, fund, end, BENCH)
    b = b[b["fund_wt"] > 0].copy()
    tags = {c: D.tag_of(core, c) for c in b["Company"]}
    a = M.assess(p, [(w, tags[c], v) for c, w, v in zip(b["Company"], b["fund_wt"], b["via_etf"])])
    cls, word = COMPLY[a["status"]]
    src = f'<a href="{C.esc(p["sourceUrl"])}" target="_blank">{C.esc(p["basis"])}</a>' if str(p["sourceUrl"] or "").startswith("http") else C.esc(p["basis"])
    html(C.section("Mandate", f"{fund} · {M.label(p)} · holdings at {C.mon(d)}"))
    facts = [("May own", p["allowedUniverse"]), ("Benchmark", p["benchmark"]), ("Lock-in", p["lockIn"]), ("Risk", p["riskProfile"]),
             ("SEBI category", p["sebiCategory"])]
    checks = "".join(f'<li><span class="badge {COMPLY[s][0]}">{C.esc(s)}</span> {C.esc(x)}: {C.esc(t)}</li>' for x, s, t in a["checks"])
    fact = "".join(f'<div><span class="cs-sub">{k}</span><br>{C.esc(v)}</div>' for k, v in facts if v)
    html(f'<div class="glass"><div><span class="badge {cls}">{word}</span></div>'
         f'<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px 22px;margin:12px 0 4px">{fact}</div>'
         + (f'<ul style="margin:8px 0 4px 18px">{checks}</ul>' if checks else "")
         + f'<p class="note">Mandate read from {src} · confidence {C.esc(p["confidence"])}. Caps: AMFI list of {M.list_for()} '
           '(published every six months). Themes are judged on this dashboard\'s sector tags, not the AMC\'s own classification.'
         + (" SEBI's cap floors do not bind ULIP funds; they are a yardstick here." if p["kind"] == "Life insurer" else "")
         + (f' {C.esc(p["lockIn"])} lock-in: not a short-term idea for its investors.' if p["mandateType"] == "ELSS" else "") + '</p></div>')
    r = R[R["Fund"] == fund].sort_values("Month") if len(R) else R
    if len(r):
        x = r.iloc[-1]
        f1 = lambda v, u="%": f"{v:.1f}{u}" if C.nz(v) else "n/a"
        html(C.kpi_row([
            C.kpi("In-mandate conviction", f1(x["Conviction_pp"], " pp"), C.esc(x["Conviction_method"])),
            C.kpi("Active share", f1(x["Active_share"]), "in-mandate names only"),
            C.kpi("Top 10 weight", f1(x["Top10_pct"]), f"{int(x['Stocks'])} stocks"),
            C.kpi("Biggest sector tilt", C.esc(x["Sector_tilt"]) if isinstance(x["Sector_tilt"], str) else "n/a", C.esc(f"vs {x['Measured_vs']}") if isinstance(x["Measured_vs"], str) else "its own index is not on file", small=True),
            C.kpi("Track record", C.esc(x["Track"]), (f"{x['Excess_12m_bps']:+,.0f} bps over {int(x['Months'])} months vs {x['Measured_vs']}, from holdings"
                                                      if C.nz(x["Excess_12m_bps"]) else "its own index is not on file" if not isinstance(x["Measured_vs"], str) else "no priced months"), small=True)]))
    b["Rank"] = [tags[c]["rank"] for c in b["Company"]]
    b["Cap"] = [tags[c]["cap"] for c in b["Company"]]
    res = [M.fit(p, tags[c]) if p["sleeve"] != "passive" else (True, "") for c in b["Company"]]
    if not p["sectorThemeRules"]["testable"]:
        res = [M.fit(p, tags[c], True) for c in b["Company"]]
    b["In mandate"] = ["yes" if ok else "review" for ok, _ in res]
    b["Why"] = [w for _, w in res]
    b["PSU"] = ["yes" if tags[c]["psu"] else "" for c in b["Company"]]
    b["Related"] = ["yes" if tags[c]["related"] else "" for c in b["Company"]]
    n_out = int((b["In mandate"] == "review").sum())
    with st.expander(f"Holdings against the mandate · {len(b) - n_out} in, {n_out} to review ({b.loc[b['In mandate'] == 'review', 'fund_wt'].sum():.1f}% of the fund)"):
        st.dataframe(b.sort_values(["In mandate", "fund_wt"], ascending=[True, False])[
            ["Company", "fund_wt", "shares", "value", "Cap", "Rank", "Sector", "PSU", "Related", "In mandate", "Why"]].rename(columns={"fund_wt": "Weight %", "shares": "Shares", "value": "₹ cr"}),
            hide_index=True, width="stretch", column_config={"Weight %": st.column_config.NumberColumn(format="%.2f"), "Shares": st.column_config.NumberColumn(format="localized"),
                                                             "₹ cr": st.column_config.NumberColumn(format="%.2f")})
        html('<p class="note">A name to review sits outside the band the fund is named for. SEBI lets most funds keep 20 to 35% there, so '
             'it is a breach only when a floor above says so. These names are left out of conviction and never shown as an ask.</p>')
    if len(r) > 1:
        with st.expander(f"Rating history · {len(r)} months"):
            st.dataframe(r.iloc[::-1][["Month", "Compliance", "Compliance_why", "In_pct", "Out_pct", "Large_pct", "Mid_pct", "Small_pct",
                                       "Conviction_pp", "Conviction_method", "Active_share", "Excess_1m_bps", "Excess_12m_bps", "Track", "Measured_vs"]],
                         hide_index=True, width="stretch")


def manager_mandates(fm):
    """The manager's funds grouped by mandate, each group rated on its own."""
    g = M.groups({f: MAND[f] for f in _funds_of(fm)})
    R, MR = saved_ratings(), saved_ratings("manager_ratings.csv")
    last = R.sort_values("Month").drop_duplicates("Fund", keep="last").set_index("Fund") if len(R) else pd.DataFrame()
    me = {x.strip() for x in fm.split("&")}
    html(C.section("By mandate", f"{fm} · each mandate rated separately, never blended"))
    body = []
    for lab, fs in g.items():
        q = MR[(MR["Mandate"] == lab) & MR["Manager"].isin(me)] if len(MR) else MR
        tr = q.iloc[0] if len(q) else None
        head = (f'{C.esc(tr["Track"])}' + (f' · {tr["Excess_12m_bps"]:+,.0f} bps vs benchmark' if C.nz(tr["Excess_12m_bps"]) else "")) if tr is not None else "not rated yet"
        body.append(f'<tr class="cs-sec"><td colspan="5"><span class="gd">{C.esc(lab)}</span> &nbsp; track record in this mandate: {head}</td></tr>')
        for f in fs:
            x = last.loc[f] if f in last.index else None
            cls, word = COMPLY.get(x["Compliance"] if x is not None and isinstance(x["Compliance"], str) else "n/a")
            co = [m.strip() for m in str(core["fund_fm"].get(f, "")).split("&") if m.strip() not in me]
            num = lambda k, u: f"{x[k]:,.1f}{u}" if x is not None and C.nz(x[k]) else "n/a"
            body.append(f'<tr><td><div class="cs-co">{C.esc(f)}</div><div class="cs-sub">{C.esc("with " + ", ".join(co) if co else "sole manager")}</div></td>'
                        f'<td><span class="badge {cls}">{word}</span></td><td class="num">{num("Conviction_pp", " pp")}</td>'
                        f'<td class="num">{num("Active_share", "%")}</td><td class="num">{num("Out_pct", "%")}</td></tr>')
    html('<div class="lux-wrap cs-wrap"><table class="lux cs"><thead><tr><th>Mandate · fund</th><th>Compliance</th><th class="num">Conviction</th>'
         f'<th class="num">Active share</th><th class="num">Outside band</th></tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def drift_review(cs, key):
    """Names that are not asks: held outside the mandate, or the insurer's own group. Shown with the reason, never as a call."""
    d = cs[cs["ask"].isin(["DRIFT", "RESTRICTED"]) & (cs["fund_wt"] > 0.005)].sort_values("fund_wt", ascending=False)
    n = int((cs["ask"] == "MANDATE").sum())
    if d.empty and not n:
        return
    with st.expander(f"Drift / review · {len(d)} held outside the mandate · {n} PL names left out"):
        if len(d):
            st.dataframe(pd.DataFrame({"Stock": [short(c) for c in d["Company"]], "Weight %": d["fund_wt"].round(2).values, "Shares": [SH.text(x) for x in d["shares"]],
                                       "PL rating": d["rating"].values, "Why it is not an ask": d["pos"].values}), hide_index=True, width="stretch")
        html(f'<p class="note">{n} PL-rated names they do not hold are left out because no fund in this view may own them.</p>')


def top_moves(funds, who, n=5):
    """Top n names to ask them to buy, and to sell or trim, with the reasons.

    Buy:  PL Buy/Accumulate, under the index · ranked by how far under (capped at 300 bps) × upside.
    Sell: PL Reduce/Sell they hold · ranked by weight held × downside. If fewer than n, names
          they are overweight in that trade past PL's target (negative upside) fill the list as TRIM.
    ICICI promoter-group names never appear.
    """
    cs, _ = _call_sheet(tuple(sorted(funds)), end, BENCH)
    if cs.empty:
        return
    cs = cs[~cs["Company"].isin(PROMOTER) & ~cs["ask"].isin(S.BLOCKED)].copy()
    v = val.set_index("BB code")
    cs["pe"] = cs["bb"].map(v["pe_trailing"]); cs["roe"] = cs["bb"].map(v["roe_forward"])
    cs["pl_sector"] = cs["bb"].map(v["pl_sector"]); cs["med"] = cs["pl_sector"].map(SECTOR_MED)
    bench = bench_mix(list(funds))
    buy = cs[cs["ask"].isin(["BUY", "ACCUMULATE"]) & (cs["gap"] < -0.05) & (cs["upside"] > 0)].copy()
    buy["score"] = (-buy["gap"]).clip(upper=3) * buy["upside"]
    buy = buy.sort_values("score", ascending=False).head(n)
    sell = cs[cs["ask"].isin(["REDUCE", "SELL"]) & (cs["fund_wt"] > 0.005)].copy()
    sell["score"] = sell["fund_wt"] * (-sell["upside"]).clip(lower=1)
    sell = sell.sort_values("score", ascending=False).head(n)
    if len(sell) < n:
        trim = cs[(cs["gap"] > 0.05) & (cs["upside"] < 0) & ~cs["Company"].isin(sell["Company"])].copy()
        trim["score"] = trim["gap"] * -trim["upside"]
        trim = trim.sort_values("score", ascending=False).head(n - len(sell))
        trim["ask"] = "TRIM"
        sell = pd.concat([sell, trim])

    def card(df, title, sub, empty):
        if df.empty:
            return (f'<div class="mv"><div class="mv-h">{title}</div><div class="mv-s">{sub}</div>'
                    f'<p class="note">{empty}</p></div>')
        rows = "".join(
            f'<li><span class="mv-n">{i}</span><div><div class="mv-co">{C.esc(short(r.Company))} '
            f'<span class="ask {ASK_STYLE.get(r.ask, ("b-ask-red", ""))[0]}">{r.ask}</span>{pitch_chip(r.Company)}</div>'
            f'<div class="mv-why">{_reasons(r, bench)}</div></div></li>'
            for i, r in enumerate(df.itertuples(index=False), 1))
        return f'<div class="mv"><div class="mv-h">{title}</div><div class="mv-s">{sub}</div><ol>{rows}</ol></div>'

    html(C.section(f"Top {n} to buy and to sell · {who}",
                   "ranked from PL's calls against their weights · every reason shows where it came from"))

    @st.fragment(parallel=True)              # the chips need live prices: the rest of the page draws meanwhile
    def cards():
        W.quotes(tuple(dict.fromkeys(s for c in [*buy["Company"], *sell["Company"]]   # one wait, not one per name
                                     for s in DK.pitch_symbols(W.symbol_for(BB.get(c)), core["sector_all"].get(c)))))
        html('<div class="mv-row">'
         + card(buy, "Ask them to buy", "PL Buy / Accumulate where they sit under the index · ranked by gap × upside",
                "They are at or over the index on every PL Buy / Accumulate name.")
         + card(sell, "Ask them to sell or trim", "PL Reduce / Sell they hold, then overweights trading past PL's target",
                "Nothing they hold is a PL Reduce / Sell or trading past PL's target.")
         + '</div>')
    cards()
    html('<p class="note">Sources: ' + " ".join(f'{src(k)} {C.esc(SRC_TAG[k][1])}' for k in ("pl", "book", "calc"))
         + '. TRIM means PL has not cut the rating, but the price is already past PL\'s target.</p>')


def _gapbar(gap, lim):
    w = min(50.0, abs(gap) / lim * 50) if lim else 0
    side = f"left:50%;width:{w:.1f}%" if gap >= 0 else f"left:{50 - w:.1f}%;width:{w:.1f}%"
    col = GOLD if gap >= 0 else RED
    return (f'<div class="gapbar"><i class="mid"></i><b style="{side};background:{col}"></b></div>'
            f'<span class="{C.sign_cls(gap)}" style="font-size:.74rem">{(gap) * 100:+,.0f} bps</span>')


def call_sheet_ui(funds, key, who, sector=None, stock=None, default_scope=False):
    """For one fund, one manager's funds, or the whole house: by sector,
    what he has vs the index, PL's call, the ask, and the one-liner."""
    funds = tuple(sorted(f for f in funds if f))
    if not funds or val.empty:
        html('<p class="note">No PL coverage file loaded.</p>')
        return
    cs, secs = _call_sheet(funds, end, BENCH)
    if cs.empty:
        return
    everything = cs
    cs = cs[~cs["ask"].isin(S.BLOCKED)]
    if sector:
        cs = cs[cs["Sector"] == sector]
    if stock:
        cs = cs[cs["Company"] == stock]

    # Scope: his book + his index by default; PL ideas he has never touched optional
    ss.setdefault(f"{key}_new", default_scope)
    base = cs[cs["in_book"] | (cs["bench_wt"] > 0)]
    scope = cs if ss[f"{key}_new"] else base

    counts = scope["ask"].value_counts()
    cards = []
    for a, sub in [("BUY", "PL Buy · they are under or out"), ("ACCUMULATE", "PL Accumulate · they are under or out"),
                   ("HOLD", "PL Hold, or they are already over"), ("REDUCE", "PL Reduce · they still hold"),
                   ("SELL", "PL Sell · they still hold")]:
        cards.append(f'<div class="glass kpi" style="border-top:3px solid {ASK_INK[a]}"><div class="l">{a}</div>'
                     f'<div class="v" style="color:{ASK_INK[a]}">{int(counts.get(a, 0))}</div>'
                     f'<div class="s">{sub}</div></div>')
    html(C.kpi_row(cards))

    c1, c2 = st.columns([3, 2], vertical_alignment="center")
    with c1:
        ss.setdefault(f"{key}_f", "All")
        st.segmented_control("Show", ["All", "BUY", "ACCUMULATE", "HOLD", "REDUCE", "SELL"], key=f"{key}_f",
                             label_visibility="collapsed")
    with c2:
        st.toggle("Add PL ideas outside their book and index", key=f"{key}_new")
    flt = ss.get(f"{key}_f") or "All"
    view = scope if flt == "All" else scope[scope["ask"] == flt]
    if view.empty:
        html(f'<p class="note">Nothing to ask {C.esc(who)} under "{C.esc(flt)}".</p>')
        drift_review(everything, key)
        return

    lim = max(0.5, float(view["gap"].abs().quantile(0.95)) if len(view) else 1)
    order = secs["fund_wt"].sort_values(ascending=False).index.tolist()
    groups = sorted(view["Sector"].unique(), key=lambda s_: order.index(s_) if s_ in order else 999)
    body = []
    for sname in groups:
        g = view[view["Sector"] == sname].sort_values(["order", "gap"], key=lambda c: c if c.name == "order" else c.abs(),
                                                     ascending=[True, False])
        if sname in secs.index:
            sr = secs.loc[sname]
            stxt = (f'they hold <b>{sr.fund_wt:.1f}%</b> in <b>{sr.stocks:.0f} stock{"s" if sr.stocks != 1 else ""}</b> · index {sr.bench_wt:.1f}% · '
                    f'<span class="{C.sign_cls(sr.gap)}">{(sr.gap) * 100:+,.0f} bps {"over" if sr.gap >= 0 else "under"}</span>')
        else:
            stxt = '<span class="mu">not in their book or index</span>'
        body.append(f'<tr class="cs-sec"><td colspan="6"><span class="gd">{C.esc(sname)}</span> &nbsp; {stxt}</td></tr>')
        for r in g.itertuples(index=False):
            cls, lab = ASK_STYLE.get(r.ask, ASK_STYLE[""])
            pl = (f'<span class="badge {C_rating_cls(r.rating)}">PL {C.esc(r.rating)}</span>'
                  if r.rating else '<span class="mu">—</span>')
            up = f'{r.upside:+.0f}%' if C.nz(r.upside) else "—"
            tp = f'TP {C.rupee(r.tp)}' if C.nz(r.tp) else ""
            body.append(
                f'<tr><td><div class="cs-co">{C.esc(short(r.Company))}</div>'
                f'<div class="cs-why">{C.esc(r.why)} · {C.esc(fits_words(r))}</div></td>'
                f'<td class="num">{r.fund_wt:.2f}%<div class="cs-sub">{f"{SH.text(r.shares)} shares<br>" if C.nz(r.shares) and r.shares else "count not disclosed<br>" if r.n_hold and HAS_N else ""}{r.n_hold} of {len(funds)} hold</div></td>'
                f'<td class="num">{r.bench_wt:.2f}%</td>'
                f'<td>{_gapbar(r.gap, lim)}</td>'
                f'<td>{pl}<div class="cs-sub"><span class="{C.sign_cls(r.upside)}">{up}</span> {tp}</div></td>'
                f'<td><span class="ask {cls}">{lab}</span><div class="cs-sub">{C.esc(r.pos)}</div></td></tr>')
    html(f'<div class="lux-wrap cs-wrap"><table class="lux cs"><thead><tr><th>Stock · why (PL facts)</th>'
         f'<th class="num">Holds</th><th class="num">Index</th><th>vs index</th><th>PL call</th><th>What to ask</th>'
         f'</tr></thead><tbody>{"".join(body)}</tbody></table></div>')
    drift_review(everything, key)
    acts = view[view["ask"].isin(["BUY", "ACCUMULATE", "REDUCE", "SELL"])].sort_values(["order"]).head(12)
    nav_pills(f"{key}_open", [(f"{'▲' if a in ('BUY', 'ACCUMULATE') else '▼'} {short(c)}", "Deep-Dive", "stock", c)
                              for c, a in zip(acts["Company"], acts["ask"])], label="Open a stock")


def C_rating_cls(r):
    return "b-buy" if r in S.PL_POS else "b-sell" if r in S.PL_NEG else "b-hold"


def sector_bars(funds, key, who):
    """His sector weights against the index: gold = him, grey = index. Click a sector."""
    funds = tuple(sorted(f for f in funds if f))
    if not funds:
        return
    _, secs = _call_sheet(funds, end, BENCH)
    if secs.empty:
        return
    s = secs[(secs["fund_wt"] > 0.3) | (secs["bench_wt"] > 0.3)].sort_values("fund_wt").tail(14)
    fig = pgo.Figure()
    fig.add_bar(y=s.index, x=s["bench_wt"], orientation="h", name="Index", marker_color="rgba(91,101,119,.45)",
                hovertemplate="%{y}: index %{x:.1f}%<extra></extra>")
    fig.add_bar(y=s.index, x=s["fund_wt"], orientation="h", name=who, marker_color=GOLD, customdata=s["stocks"],
                hovertemplate="%{y}: " + who.replace("%", "") + " %{x:.1f}% · %{customdata} stocks<extra></extra>")
    fig.update_layout(barmode="group", bargap=.35, bargroupgap=.08)
    fig.update_xaxes(ticksuffix="%")
    fig.update_yaxes(tickfont=dict(size=12, color="#4A5465"))
    T.polish(fig, height=max(340, 30 * len(s)))
    fig.update_layout(legend=dict(orientation="h", y=1.06, x=0, xanchor="left"))

    def _on():
        p = _points(key)
        if p and p[0].get("y"):
            if ss.page == "Explorer":
                x_pick("sector", p[0]["y"])
            else:
                go("Deep-Dive", "sector", p[0]["y"])

    chart(fig, key=key, on_select=_on)


def _sel_funds():
    """The funds the Explorer's current selection points at."""
    if ss.get("x_fund"):
        return [ss.x_fund], ss.x_fund
    if ss.get("x_fm"):
        return _funds_of(ss.x_fm), f"{ss.x_fm}'s funds"
    return D.active_funds(core, end), "the fund house"


# ═════════════════════════════════════════════════════════════════════════════
#  EXPLORER — Manager → Fund → Sector → Stock, all linked
# ═════════════════════════════════════════════════════════════════════════════
X_LEVELS = [("fm", "FM", "Manager"), ("fund", "Fund", "Fund"), ("sector", "Sector", "Sector"),
            ("stock", "Company", "Stock")]
X_COL = {k: c for k, c, _ in X_LEVELS}


@st.cache_data(show_spinner="Linking managers, funds, sectors and stocks…")
def _links(start, end, lens, bench):
    ft = D.flow_trades(core, _tview(start, end, bench), end, lens)
    return D.link_table(core, ft, end, bench, start)


@st.cache_data(show_spinner=False)
def _pl_calls():
    out = {}
    for co, bb in BB.items():
        v = val_for(co)
        if v is not None:
            out[co] = (str(v["rating"]).upper() if C.nz(v["rating"]) else "", v["upside"])
    return out


def x_pick(level, value):
    """Select (or, if already selected, clear) one item; keep the chain consistent."""
    if ss.get(f"x_{level}") == value:
        ss[f"x_{level}"] = None
    else:
        ss[f"x_{level}"] = value
        if level == "fund":
            ss.x_fm = core["fund_fm"].get(value, ss.x_fm)
        if level == "fm" and ss.x_fund and core["fund_fm"].get(ss.x_fund) != value:
            ss.x_fund = None
        if level == "stock":
            ss.x_sector = core["sector_all"].get(value, ss.x_sector)
        if level == "sector" and ss.x_stock and core["sector_all"].get(ss.x_stock) != value:
            ss.x_stock = None
    ss.x_ver = ss.get("x_ver", 0) + 1


def x_clear(level=None):
    for k, _, _ in X_LEVELS:
        if level in (None, k):
            ss[f"x_{k}"] = None
    ss.x_ver = ss.get("x_ver", 0) + 1


def _xfilter(t, skip=None):
    m = pd.Series(True, index=t.index)
    for k, col, _ in X_LEVELS:
        v = ss.get(f"x_{k}")
        if v and k != skip:
            m &= t[col] == v
    return t[m]


def _flow_txt(x):
    if not C.nz(x) or abs(x) < 0.005:
        return "·"
    return f"▲ +{x * 100:,.0f} bps" if x > 0 else f"▼ {x * 100:,.0f} bps"


def _sty_flow(v):
    s = str(v)
    return f"color:{GREEN};font-weight:600" if s.startswith("▲") else f"color:{RED};font-weight:600" if s.startswith("▼") else f"color:{MUTED}"


def _sty_signed(v):
    s = str(v).strip()
    if s.startswith("+") and s not in ("+0.0%", "+0.00", "+0 bps"):
        return f"color:{GREEN}"
    if s.startswith("-") or s.startswith("−"):
        return f"color:{RED}"
    return f"color:{MUTED}"


def _sty_call(v):
    s = str(v).upper()
    if s.startswith("PITCH") or s in C.POSITIVE or s.startswith("STARS") or s.startswith("BUY"):
        return f"color:{GREEN};font-weight:600"
    if s.startswith("WARN") or s in C.NEGATIVE or s.startswith("STUBBORN") or s.startswith("SELL"):
        return f"color:{RED};font-weight:600"
    if s in ("", "—", "·", "N/A"):
        return f"color:{MUTED}"
    return f"color:{GOLD}"


def _x_table(level, df, names, height):
    """A clickable, colour-coded table: click a row to select it."""
    key = f"xt_{level}_{ss.get('x_ver', 0)}"

    def _cb():
        # single-cell mode: a click anywhere in a row selects it (row mode only
        # reacts to the small checkbox at the far left)
        try:
            sel = ss[key]["selection"]
            rows = [c[0] for c in sel.get("cells", [])] or list(sel.get("rows", []))
        except (KeyError, TypeError, AttributeError):
            rows = []
        if rows and 0 <= rows[0] < len(names):
            x_pick(level, names[rows[0]])

    df = df.reset_index(drop=True)
    sty = df.style
    for col in df.columns:
        if col in ("Buying", "Net buying"):
            sty = sty.map(_sty_flow, subset=[col])
        elif col in ("vs index", "Perf", "Return", "vs bench"):
            sty = sty.map(_sty_signed, subset=[col])
        elif col in ("PL call", "Action", "Ask", "Quadrant"):
            sty = sty.map(_sty_call, subset=[col])
    sel = ss.get(f"x_{level}")
    if sel in list(names):
        i = list(names).index(sel)
        sty = sty.apply(lambda r: ["background-color:rgba(168,123,7,.18)" if r.name == i else "" for _ in r], axis=1)
    st.dataframe(sty, key=key, on_select=_cb, selection_mode="single-cell", hide_index=True,
                 height=height, width="stretch")


@st.cache_data(show_spinner=False, max_entries=300)
def _x_columns_cached(sel, start, end, lens, bench):
    """_x_columns for one Explorer selection (sel = the x_fm/x_fund/x_sector/x_stock values it filters on)."""
    return _x_columns(_links(start, end, lens, bench))


def _x_columns(t):
    nf = lambda g: max(1, g["Fund"].nunique())
    # beside every weight: how many shares when one stock is picked, else how many stocks
    one = bool(ss.get("x_stock"))
    what = "Shares" if one else "Stocks"
    count = lambda h: SH.text(SH.total(h["shares"])) if one else str(h[h["fund_wt"] > 0]["Company"].nunique())
    out = {}
    # Managers
    g = _xfilter(t, "fm")
    perf = SKILL.groupby("FM")["excess_pp"].mean() if len(SKILL) else pd.Series(dtype=float)
    asx = SKILL.groupby("FM")["active_share"].mean() if len(SKILL) else pd.Series(dtype=float)
    rows = []
    for fm, h in g.groupby("FM"):
        n = nf(h)
        q = D.quadrant(asx.get(fm, SPLIT), perf.get(fm, 0), SPLIT)[0] if fm in perf else "n/a"
        rows.append((fm, h["fund_wt"].sum() / n, h["trade_pp"].sum() / n, perf.get(fm, np.nan), q, count(h)))
    m = pd.DataFrame(rows, columns=["name", "w", "tr", "perf", "q", "n"]).sort_values("w", ascending=False)
    out["fm"] = (m["name"].tolist(), pd.DataFrame({
        "Manager": m["name"], "Weight": [f"{x:.2f}%" for x in m["w"]], what: m["n"], "Buying": [_flow_txt(x) for x in m["tr"]],
        "vs bench": [f"{(x) * 100:+,.0f} bps" if C.nz(x) else "n/a" for x in m["perf"]], "Quadrant": m["q"]}))
    # Funds
    g = _xfilter(t, "fund")
    sk = SKILL.set_index("Fund") if len(SKILL) else pd.DataFrame()
    rows = []
    for fd, h in g.groupby("Fund"):
        e = sk["excess_pp"].get(fd, np.nan) if len(sk) else np.nan
        q = D.quadrant(sk["active_share"][fd], e, SPLIT)[0] if len(sk) and fd in sk.index else "n/a"
        rows.append((fd, h["fund_wt"].sum(), h["active_wt"].sum(), h["trade_pp"].sum(), e, q, count(h)))
    f = pd.DataFrame(rows, columns=["name", "w", "gap", "tr", "perf", "q", "n"]).sort_values("w", ascending=False)
    out["fund"] = (f["name"].tolist(), pd.DataFrame({
        "Fund": f["name"], "Benchmark": [D.bench_of(core, x, BENCH) for x in f["name"]],
        "Weight": [f"{x:.2f}%" for x in f["w"]], what: f["n"], "vs index": [f"{x * 100:+,.0f} bps" for x in f["gap"]],
        "Buying": [_flow_txt(x) for x in f["tr"]], "vs bench": [f"{(x) * 100:+,.0f} bps" if C.nz(x) else "n/a" for x in f["perf"]],
        "Quadrant": f["q"]}))
    # Sectors
    g = _xfilter(t, "sector")
    rows = []
    for s_, h in g.groupby("Sector"):
        n = nf(h)
        w = h["fund_wt"]
        r = (h["ret"] * w).sum() / w[h["ret"].notna()].sum() if w[h["ret"].notna()].sum() > 0 else np.nan
        rows.append((s_, w.sum() / n, h["active_wt"].sum() / n, h["trade_pp"].sum() / n, r, count(h)))
    s = pd.DataFrame(rows, columns=["name", "w", "gap", "tr", "ret", "n"]).sort_values("w", ascending=False)
    s = s[s["w"] > 0.005]
    out["sector"] = (s["name"].tolist(), pd.DataFrame({
        "Sector": s["name"], "Weight": [f"{x:.2f}%" for x in s["w"]], what: s["n"], "vs index": [f"{x * 100:+,.0f} bps" for x in s["gap"]],
        "Buying": [_flow_txt(x) for x in s["tr"]], "Return": [f"{x:+.1f}%" if C.nz(x) else "n/a" for x in s["ret"]]}))
    # Stocks
    g = _xfilter(t, "stock")
    calls = _pl_calls()
    rows = []
    for co, h in g.groupby("Company"):
        n = nf(h)
        held = int((h["fund_wt"] > 0).sum())
        gap = h["active_wt"].sum() / n
        rt, up = calls.get(co, ("", np.nan))
        act = S.ask_in(core, co, rt, {f: (a, b) for f, a, b in zip(h["Fund"], h["fund_wt"], h["bench_wt"])})["ask"]
        act = ASK_STYLE[act][1] if act in S.BLOCKED else act or "—"
        rows.append((co, h["fund_wt"].sum() / n, gap, h["trade_pp"].sum() / n, h["ret"].iloc[0], rt or "—", up, act, held,
                     SH.total(h["shares"]), SH.total(h["change"])))
    k = pd.DataFrame(rows, columns=["name", "w", "gap", "tr", "ret", "rt", "up", "act", "held", "n", "ch"])
    k = k[(k["w"] > 0.005) | (k["gap"].abs() > 0.1)].sort_values("w", ascending=False)
    out["stock"] = (k["name"].tolist(), pd.DataFrame({
        "Stock": [short(x) for x in k["name"]], "Weight": [f"{x:.2f}%" for x in k["w"]], "Shares": [SH.text(x) for x in k["n"]],
        "Shares traded": ["·" if x == 0 else SH.text(x, True) if C.nz(x) else "n/a" for x in k["ch"]],
        "vs index": [f"{x * 100:+,.0f} bps" for x in k["gap"]], "Buying": [_flow_txt(x) for x in k["tr"]],
        "Return": [f"{x:+.1f}%" if C.nz(x) else "n/a" for x in k["ret"]], "Fwd P/E": [fwd_txt(x) for x in k["name"]], "PL call": k["rt"],
        "Upside": [f"{x:+.0f}%" if C.nz(x) else "—" for x in k["up"]], "Ask": k["act"]}))
    return out


def _x_series(level, name):
    """₹100 lines for whatever is selected: (dates, {label: series})."""
    if level == "stock":
        b = BENCH if BENCH != D.MANDATE else D.DEFAULT_BENCH
        ln, si = D.stock_lines(core, name, core["sector_all"].get(name, ""), b, start, end)
        if ln.empty:
            return [], {}
        out = {short(name): ln["Stock"]}
        if si and si in ln:
            out[si] = ln[si]
        out[b] = ln[b]
        return ln["Date"], out
    if level == "sector":
        ln, idx = D.sector_lines(core, name, start, end)
        if ln.empty:
            return [], {}
        return ln["Date"], {c: ln[c] for c in ln.columns if c != "Date"}
    if level == "fund":
        b = D.bench_of(core, name, BENCH)
        v = D.value_of_100(core, name, b, start, end)
        return (v["Date"], {name: v["Fund"], b: v["Benchmark"]}) if len(v) else ([], {})
    if level == "fm":
        fs = _funds_of(name)
        series, dates = [], None
        for fd in fs:
            v = D.value_of_100(core, fd, D.bench_of(core, fd, BENCH), start, end)
            if len(v):
                series.append(v.set_index("Date")[["Fund", "Benchmark"]])
        if not series:
            return [], {}
        allv = pd.concat(series, axis=1, keys=range(len(series)))
        fund = allv.xs("Fund", axis=1, level=1).mean(axis=1)
        bench = allv.xs("Benchmark", axis=1, level=1).mean(axis=1)
        return list(fund.index), {f"{name} (avg of {len(series)} funds)": fund.values,
                                  "Their benchmarks (avg)": bench.values}
    return [], {}


def _x_verdict(t):
    """What the selection means, in numbers and one fact-only sentence."""
    level = next((k for k in ("stock", "sector", "fund", "fm") if ss.get(f"x_{k}")), None)
    if level is None:
        if not CALLS.empty:
            top = CALLS.iloc[0]
            html(f'<div class="glass"><div class="kpi"><div class="l">Start here</div></div>'
                 f'<div style="font-family:Playfair Display;font-size:1.3rem;margin-top:6px">Today\'s most urgent call is '
                 f'<span class="gd">{C.esc(top.FM)}</span>. Click them in the Manager table, or any fund, sector or stock: '
                 'the other three tables narrow to what is connected.</div></div>')
        return
    name = ss[f"x_{level}"]
    g = _xfilter(t)
    n = max(1, g["Fund"].nunique())
    w, gap, tr = g["fund_wt"].sum() / n, g["active_wt"].sum() / n, g["trade_pp"].sum() / n
    dates, lines = _x_series(level, name)
    lines = {k: np.asarray(v, dtype=float) for k, v in lines.items()}
    first = list(lines.values())[0] if lines else []
    perf = (first[-1] - 100) if len(first) and C.nz(first[-1]) else np.nan
    rel = (first[-1] - list(lines.values())[-1][-1]) if len(lines) > 1 and C.nz(perf) else np.nan
    label = {"fm": "Manager", "fund": "Fund", "sector": "Sector", "stock": "Stock"}[level]
    disp = short(name) if level == "stock" else name

    cards = [C.kpi(f"{label} · return", f"{perf:+.1f}%" if C.nz(perf) else "n/a",
                   f"{C.mon(start)} – {C.mon(end)}", cls=C.sign_cls(perf)),
             C.kpi("vs benchmark", f"{(rel) * 100:+,.0f} bps" if C.nz(rel) else "n/a",
                   C.esc(bench_mix([name] if level == "fund" else _funds_of(name))) if level in ("fund", "fm")
                   else C.esc(list(lines)[-1]) if len(lines) > 1 else "", cls=C.sign_cls(rel)),
             C.kpi("Net buying", _flow_txt(tr), f"avg per fund · {FLOW_LABEL}",
                   cls="up" if tr > 0.005 else "dn" if tr < -0.005 else "")]
    sentence = ""
    if level == "stock":
        rt, up = _pl_calls().get(name, ("", np.nan))
        act = S.ask_in(core, name, rt, {f: (a, b) for f, a, b in zip(g["Fund"], g["fund_wt"], g["bench_wt"])})["ask"]
        act = ASK_STYLE[act][1] if act in S.BLOCKED else act or "n/a"
        cards.append(C.kpi("What to ask", act, (f"PL {C.esc(rt)} · {up:+.0f}% upside · " if rt else "not in PL coverage · ")
                           + f"{(gap) * 100:+,.0f} bps vs index", cls="up" if act in S.PL_POS else "dn" if act in S.PL_NEG else "gd"))
        who = (f"{C.esc(ss.x_fund)}" if ss.x_fund else f"{C.esc(ss.x_fm)}'s funds" if ss.x_fm else f"{n} funds")
        nsh = SH.total(g["shares"])
        sentence = (f"{who} hold {C.esc(disp)} at {w:.2f}% on average" + (f" ({SH.text(nsh)} shares in all)" if C.nz(nsh) else "") + f", {(gap) * 100:+,.0f} bps vs their index, "
                    f"net {'bought' if tr > 0 else 'sold' if tr < 0 else 'unchanged'} {(abs(tr)) * 100:,.0f} bps{C.moved(SH.total(g["change"]))} ({FLOW_LABEL}).")
    else:
        sk = SKILL[SKILL["Fund"] == name] if level == "fund" else SKILL[SKILL["FM"] == name] if level == "fm" else pd.DataFrame()
        if len(sk):
            q = D.quadrant(sk["active_share"].mean(), sk["excess_pp"].mean(), SPLIT)
            cards.append(C.kpi("Quadrant", q[0], C.esc(q[1]), small=True, cls="gd"))
        else:
            cards.append(C.kpi("Weight", f"{w:.2f}%", f"{(gap) * 100:+,.0f} bps vs index", cls=C.sign_cls(gap)))
    if level == "stock":
        live_quote(name)
    html(C.kpi_row(cards))
    if sentence:
        html(f'<p class="whyline">{sentence}</p>')
    if lines:
        fig = pgo.Figure()
        pal = [GOLD, "rgba(15,27,45,.75)", BLUE]
        for i, (lab, s) in enumerate(lines.items()):
            fig.add_scatter(x=dates, y=s, name=lab, mode="lines",
                            line=dict(shape="spline", color=pal[min(i, 2)], width=3.5 if i == 0 else 2,
                                      dash=None if i < 2 else "dot"),
                            hovertemplate="₹%{y:.1f}<extra>" + str(lab) + "</extra>")
        fig.add_hline(y=100, line=dict(color="rgba(15,27,45,.12)", width=1))
        fig.update_yaxes(tickprefix="₹")
        T.polish(fig, height=340)
        fig.update_layout(hovermode="x unified", legend=dict(orientation="h", y=-0.22, x=0.5, xanchor="center"))
        chart(fig)
    target = {"fm": ("Manager X-Ray", "manager"), "fund": ("Manager X-Ray", "fund"),
              "sector": ("Deep-Dive", "sector"), "stock": ("Deep-Dive", "stock")}[level]
    with st.container(horizontal=True):
        st.button(f"Full {'X-Ray' if level in ('fm', 'fund') else 'Deep-Dive'} →", key="x_open", type="primary",
                  on_click=go, args=(target[0], target[1], name))
        if True:
            st.button("Compare side by side →", key="x_cmp", on_click=_x_to_compare, args=(level, name))


def _x_to_compare(level, name):
    mode = {"fm": "Managers", "fund": "Funds", "sector": "Sectors", "stock": "Stocks"}[level]
    ss.cmp_mode = mode
    ss[f"cmp_{level}_a"] = name
    ss.page = "Compare"


def page_explorer():
    for k, _, _ in X_LEVELS:
        ss.setdefault(f"x_{k}", None)
    t = _links(start, end, LENS, BENCH)
    html(C.page_header("Explorer", "", f"click any manager, fund, sector or stock: the rest narrows to what is "
                                       f"connected · moves {FLOW_LABEL} · vs {BENCH_LABEL}"))
    if t.empty:
        html('<p class="note">No holdings in this window.</p>')
        return
    # Selection trail: each chip clears that level
    chips = [(lab, ss.get(f"x_{k}"), k) for k, _, lab in X_LEVELS if ss.get(f"x_{k}")]
    with st.container(horizontal=True, key="x_trail"):
        if chips:
            for lab, v, k in chips:
                st.button(f"✕  {lab}: {short(v) if k == 'stock' else v}", key=f"x_clr_{k}", on_click=x_clear, args=(k,))
            st.button("Clear all", key="x_clr_all", on_click=x_clear)
        else:
            html('<p class="note" style="margin:0">Nothing selected · showing the whole fund house</p>')
    if ss.get("x_fm") in MANAGERS:
        portfolio_search(ss.x_fm, _funds_of(ss.x_fm))

    _x_verdict(t)

    funds, who = _sel_funds()
    html(C.section("Where their money is", f"{who} · sector weight vs index · click a sector to narrow"))
    sector_bars(funds, "x_secbars", "Selection" if ss.get("x_fm") or ss.get("x_fund") else "Fund house")
    if ss.get("_x_mm_last") != ss.get("x_sector"):     # follow the Explorer's sector once,
        ss["x_mm_secf"] = ss.get("x_sector")            # then leave the map's own zoom alone
        ss["_x_mm_last"] = ss.get("x_sector")
    market_map(funds if (ss.get("x_fm") or ss.get("x_fund")) else None, "x_mm", who)
    html(C.section("PL calls on the book", f"{who} · every PL-rated name in their book or index, by sector · "
                                 "what they hold, what PL says, what to ask"))
    funds = mandate_pick(funds, "x_mandate", all_=not ss.get("x_fm"))
    call_sheet_ui(funds, "x_cs", who, sector=ss.get("x_sector"), stock=ss.get("x_stock"))

    cols = _x_columns_cached(tuple(ss.get(f'x_{k}') for k, _, _ in X_LEVELS), start, end, LENS, BENCH)
    html(C.section("Pick", "click a row · click it again to clear"))
    html('<p class="note" style="margin:-6px 0 6px 0"><span class="up">▲ green = buying / beating / PL buy</span>'
         ' &nbsp;·&nbsp; <span class="dn">▼ red = selling / lagging / PL sell</span>'
         ' &nbsp;·&nbsp; <span class="gd">gold = hold / middle</span> &nbsp;·&nbsp; selected row in gold</p>')
    a, b = st.columns(2, gap="medium")
    with a:
        html('<p class="pill-k">1 · Managers</p>')
        _x_table("fm", cols["fm"][1], cols["fm"][0], 240)
    with b:
        html('<p class="pill-k">2 · Funds</p>')
        _x_table("fund", cols["fund"][1], cols["fund"][0], 240)
    a, b = st.columns([2, 3], gap="medium")
    with a:
        html('<p class="pill-k">3 · Sectors</p>')
        _x_table("sector", cols["sector"][1], cols["sector"][0], 460)
    with b:
        html('<p class="pill-k">4 · Stocks</p>')
        _x_table("stock", cols["stock"][1], cols["stock"][0], 460)


# ═════════════════════════════════════════════════════════════════════════════
#  MANAGER X-RAY — why to call, what to pitch, did it work
# ═════════════════════════════════════════════════════════════════════════════
def _funds_of(fm):
    return sorted(f for f, m in core["fund_fm"].items()
                  if (m == fm or fm in (x.strip() for x in m.split("&"))) and D.fund_date_at(core, f, end) is not None)


def _default_fund(fm):
    fs = _funds_of(fm)
    return max(fs, key=lambda f: (D.fund_aum(f) or 0, f)) if fs else None


DIVERGE = [[0, "#C2413B"], [0.35, "#F2C4BE"], [0.5, "#F6F3EC"], [0.65, "#BFE0CC"], [1, "#0E7C5B"]]


def _heat(z, x, y, title, unit="bps", height=None, fmt=",.0f", hi=()):
    """A diverging heatmap (red under / green over, zero in the middle), values printed in the cells."""
    lim = float(np.nanpercentile(np.abs(z.values), 95)) if z.size and np.isfinite(z.values).any() else 1.0
    lim = max(lim, 1e-9)
    fig = pgo.Figure(pgo.Heatmap(
        z=z.values, x=x, y=y, colorscale=DIVERGE, zmid=0, zmin=-lim, zmax=lim, xgap=2, ygap=2,
        text=[[("" if not np.isfinite(v) else format(v, fmt)) for v in row] for row in z.values],
        texttemplate="%{text}", textfont=dict(size=10, family="IBM Plex Mono"),
        hovertemplate="<b>%{y}</b> · %{x}<br>%{z:" + fmt + "} " + unit + "<extra></extra>",
        colorbar=dict(title=unit, thickness=10, len=.7)))
    h_ = height or max(320, 26 * len(y) + 120)
    T.polish(fig, height=h_, title=title, legend=False)
    fig.update_layout(margin=dict(l=8, r=8, t=96, b=8), title=dict(y=1, yanchor="top", pad=dict(t=8)))
    fig.update_traces(colorbar=dict(len=min(1.0, 360 / h_), y=1, yanchor="top", thickness=10, title="bps"))
    fig.update_xaxes(side="top", tickfont=dict(size=11), tickangle=0, tickmode="array", tickvals=list(x),
                     ticktext=[str(v).replace(" ", "<br>", 1) for v in x])   # "Apr<br>25": months never run together
    fig.update_yaxes(autorange="reversed", tickfont=dict(size=11))
    hi = set(hi)
    if hi:   # what you searched stays bright, every other row fades
        for i, v in enumerate(y):
            if v not in hi:
                fig.add_shape(type="rect", xref="paper", x0=0, x1=1, yref="y", y0=i - .5, y1=i + .5,
                              fillcolor="rgba(246,243,236,.78)", line_width=0, layer="above")
        fig.update_yaxes(tickmode="array", tickvals=list(y),
                         ticktext=[f"<b>▶ {v}</b>" if v in hi else str(v) for v in y])
    return fig


def _hi_first(df, names):
    """Searched rows to the top, in the order searched; everything else keeps its order below."""
    top = [n for n in dict.fromkeys(names) if n in df.index]
    return df.reindex(top + [i for i in df.index if i not in set(top)])


def _growth_chart(fm, pick, bench, psec, pstk, d_from, d_to, plabel):
    """₹100 over the period: each searched stock and sector, the fund, its benchmark, the manager's funds on average."""
    per = [(a, b) for a, b in core["chain"] if a >= d_from and b <= d_to]
    if not per:
        return
    lut, h = core["lut"], D.fund_history(core, pick, BENCH)
    def comp(rs):
        v, out = 100.0, [100.0]
        for r in rs:
            if r is None or not np.isfinite(r):
                out.append(None)      # no price that month: a gap, never a guess
            else:
                v *= 1 + r / 100
                out.append(v)
        return out
    def sec_ret(sec, a, b):
        g = h[(h["Date"] == a) & (h["Sector"] == sec)]
        w = g["bench_wt"].where(g["bench_wt"] > 0, g["fund_wt"]).fillna(0)
        r = g["Company"].map(lambda c: lut.get((c, a, b), np.nan))
        ok = r.notna() & (w > 0)
        return float((w[ok] * r[ok]).sum() / w[ok].sum()) if ok.any() else None
    sec_of = h.groupby("Company")["Sector"].first()
    secs = list(dict.fromkeys(list(psec) + [sec_of.get(c) for c in pstk if sec_of.get(c)]))
    fmn = D.fund_monthly(core, pick, BENCH).set_index(["d0", "d1"])
    mgr = [D.fund_monthly(core, f, BENCH).set_index(["d0", "d1"])["fund_ret"] for f in _funds_of(fm)]
    x = [f"{d_from:%b %y}"] + [f"{b:%b %y}" for _, b in per]
    fig = pgo.Figure()
    def line(name, rs, **ln):
        fig.add_scatter(x=x, y=comp(rs), name=name, mode="lines+markers", connectgaps=False, line=ln,
                        hovertemplate="₹%{y:.1f}<extra>" + name + "</extra>")
    for i, c in enumerate(pstk):
        line(f"{short(c)} (stock)", [lut.get((c, a, b)) for a, b in per], color=T.SERIES[i % len(T.SERIES)], width=3)
    for i, sname in enumerate(secs):
        line(f"{sname} (sector, inside {bench})", [sec_ret(sname, a, b) for a, b in per],
             color=T.SERIES[(len(pstk) + i) % len(T.SERIES)], width=2, dash="dash")
    line(f"{pick} (fund)", [fmn["fund_ret"].get((a, b)) for a, b in per], color=GOLD, width=3.5)
    line(f"{bench} (benchmark)", [fmn["bench_ret"].get((a, b)) for a, b in per], color=BLUE, width=2, dash="dot")
    if len(mgr) > 1:
        line(f"{fm.split()[0]}'s {len(mgr)} funds, average",
             [np.nanmean([m.get((a, b), np.nan) for m in mgr]) for a, b in per], color="#8A8F98", width=2, dash="dashdot")
    fig.add_hline(y=100, line=dict(color="rgba(15,27,45,.35)", width=1))
    fig.update_yaxes(tickprefix="₹")
    T.polish(fig, height=460, title=f"How it did over time: ₹100 at the start of {plabel}")
    fig.update_layout(hovermode="x unified")
    chart(fig, key=f"ot_growth_{pick}")
    html('<p class="note measure"><b>How it is measured:</b> ₹100 put in at the start of the period, compounded month '
         'by month. Stock: its price return. Sector: the index-weighted return of that sector\'s stocks inside the '
         'benchmark. Fund and benchmark: rebuilt from the disclosed holdings (before fees). A gap in a line means '
         'no price that month.</p>')


MEASURE = {
    "gap": "<b>How it is measured:</b> gap = the fund's weight − the same name's weight in the fund's own benchmark, "
           "at each month-end, in bps (100 bps = 1%). Positive = overweight, negative = underweight.",
    "rel": "<b>How it is measured:</b> added = for each month, the gap at the start of the month × (the stock's "
           "price return − the benchmark's return that month), summed over the timeline, in bps of fund return. "
           "A bet paid off if it added more than zero. Gap = fund weight − benchmark weight. Relative return "
           "(in the table and on hover) = price return vs the benchmark, compounded; a sector's return is its "
           "stocks' index-weighted return.",
    "perf": "<b>How it is measured:</b> fund and benchmark returns are rebuilt from the disclosed holdings at each "
            "month-start and the month's stock returns (before fees, no intra-month trading); beat by = fund − benchmark, in bps.",
}


def measure(kind):
    html(f'<p class="note measure">{MEASURE[kind]}</p>')


@st.cache_data(show_spinner=False, max_entries=64)
def _bets_calc(fund, d_from, d_to, bench, data_month):
    """Over the window: per stock and per sector, average gap (bps), relative return (%), added (bps)."""
    att = D.fund_attribution(core, fund, bench)
    if att.empty:
        return pd.DataFrame(), pd.DataFrame()
    if d_from is not None:
        att = att[(att["d0"] >= pd.Timestamp(d_from)) & (att["d1"] <= pd.Timestamp(d_to))]
    if att.empty:
        return pd.DataFrame(), pd.DataFrame()
    h = D.fund_history(core, fund, bench)[["Date", "Company", "bench_wt", "fund_wt"]]
    a = att.merge(h, left_on=["d0", "Company"], right_on=["Date", "Company"], how="left")
    a["rel"] = (1 + a["ret"] / 100) / (1 + a["bench_ret"] / 100)
    stk = a.groupby("Company").agg(Sector=("Sector", "first"), gap=("gap_bps", "mean"), rel=("rel", "prod"),
                                   added=("contrib_bps", "sum"), months=("d1", "nunique"),
                                   fund_wt=("fund_wt", "last"), bench_wt=("bench_wt", "last"))
    stk["rel"] = (stk["rel"] - 1) * 100
    # sector return inside the benchmark (index-weighted; fund-weighted where the index has none)
    def _sec(g):
        w = g["bench_wt"].where(g["bench_wt"] > 0, g["fund_wt"]).fillna(0)
        r = float((w * g["ret"]).sum() / w.sum()) if w.sum() > 0 else np.nan
        return pd.Series({"r": r, "Rb": float(g["bench_ret"].iloc[0]), "gap": float(g["gap_bps"].sum()),
                          "added": float(g["contrib_bps"].sum())})
    per = a.groupby(["Sector", "d0"]).apply(_sec, include_groups=False).reset_index()
    per["relf"] = (1 + per["r"] / 100) / (1 + per["Rb"] / 100)
    sec = per.groupby("Sector").agg(gap=("gap", "mean"), rel=("relf", "prod"), added=("added", "sum"),
                                    months=("d0", "nunique"))
    sec["rel"] = (sec["rel"] - 1) * 100
    return stk.reset_index(), sec.reset_index()



def _bets(fund, d_from=None, d_to=None):
    """Cached per fund, period, benchmark and data month: the same click no longer recomputes it."""
    return _bets_calc(fund, None if d_from is None else pd.Timestamp(d_from), None if d_to is None else pd.Timestamp(d_to),
                      BENCH, str(DATES[-1]) if DATES else "")

def _verdict(gap, added):
    """One rule everywhere: a bet paid off if it added to the fund's return vs its benchmark."""
    side = "overweight" if gap > 0 else "underweight" if gap < 0 else "in line"
    if added > 0.05:
        return f"Paid off · {side}"
    if added < -0.05:
        return f"Hurt · {side}"
    return f"No effect · {side}"


OT_PERIODS = {"1M": 1, "3M": 3, "6M": 6, "1Y": 12, "All on file": None, "Custom": "custom"}


def _ot_period(dates, key):
    """This section's own period, separate from the sidebar timeline. Returns (from, to, label)."""
    c1, c2 = st.columns([3, 4], vertical_alignment="bottom")
    with c1:
        p = st.segmented_control("Period", list(OT_PERIODS), key=f"{key}_per", default="All on file") or "All on file"
    d_to = dates[-1]
    if p == "Custom" and len(dates) > 1:
        with c2:
            a, b = st.select_slider("From → to (month-ends on file)", options=dates, value=(dates[0], dates[-1]),
                                    key=f"{key}_rng", format_func=lambda d: f"{d:%b %y}")
        d_from, d_to = a, b
    elif OT_PERIODS.get(p):
        cut = d_to - pd.DateOffset(months=OT_PERIODS[p])
        prior = [d for d in dates if d <= cut + pd.Timedelta(days=5)]
        d_from = prior[-1] if prior else dates[0]
    else:
        d_from = dates[0]
    if d_from >= d_to and len(dates) > 1:
        d_from = dates[max(0, dates.index(d_to) - 1)]
    return d_from, d_to, f"{d_from:%b %Y} → {d_to:%b %Y}"


def _ot_search(h, key):
    """Type-ahead over every sector and stock this fund or its benchmark held: matches drop down as you type."""
    sec_of = h.groupby("Company")["Sector"].first()
    last = h[h["Date"] == h["Date"].max()].set_index("Company")["gap_bps"]
    secs = sorted(h["Sector"].dropna().unique())
    cos = sorted(sec_of.index, key=lambda c: -abs(float(last.get(c, 0) or 0)))
    opts = [f"SEC::{s}" for s in secs] + cos
    picked = st.multiselect(
        "Find sectors or stocks", opts, key=f"{key}_find",
        format_func=lambda x: f"▦  {x[5:]}  ·  sector" if x.startswith("SEC::") else f"{short(x)}  ·  {sec_of.get(x, '')}",
        placeholder=f"🔍  Type a sector or stock: {len(secs)} sectors and {len(cos)} stocks · pick several to compare")
    return [x[5:] for x in picked if x.startswith("SEC::")], [x for x in picked if not x.startswith("SEC::")]


def _ot_key(bench, pick):
    html('<div class="ot-key">'
         f'<span><b>Benchmark</b> {C.esc(bench)}: the index {C.esc(pick)} is measured against</span>'
         '<span><b>Gap</b> fund weight − benchmark weight · <i class="g"></i>overweight <i class="r"></i>underweight</span>'
         '<span><b>Profit / loss</b> what a bet added to the fund\'s return vs the benchmark · '
         '<i class="g"></i>profit <i class="r"></i>loss</span>'
         '<span><b>bps</b> 100 bps = 1%</span></div>')


LINES_MAX = 25


def _lines(series, title, key, ytitle="bps", height=380, total=None):
    """series: {name: pd.Series indexed by Timestamp}. Connected lines, zero line. Any number of lines:
    past twelve the legend moves to a scrolling column on the right and hover shows one line at a time."""
    fig = pgo.Figure()
    total = total or sum(1 for s_ in series.values() if not s_.dropna().empty)   # callers may pass only the lines drawn
    if total > LINES_MAX:   # callers pass the biggest first: past this, a chart is a hairball and slow to draw
        series = dict([(n, s_) for n, s_ in series.items() if not s_.dropna().empty][:LINES_MAX])
        title = f"{title} · the {LINES_MAX} biggest of {total} shown (search above for any other)"
    many = len(series) > 12
    for i, (n, s_) in enumerate(series.items()):
        s_ = s_.dropna()
        if s_.empty:
            continue
        fig.add_scatter(x=[f"{d:%b %y}" for d in s_.index], y=s_.values, name=n,
                        mode="lines" if many else "lines+markers",
                        line=dict(width=1.4 if many else 2.4, color=T.SERIES[i % len(T.SERIES)]), connectgaps=True,
                        hovertemplate="%{y:+,.1f} " + ytitle + "<extra>" + n + "</extra>")
    fig.add_hline(y=0, line=dict(color="rgba(15,27,45,.35)", width=1))
    fig.update_yaxes(title=ytitle, tickformat="+,.0f")
    T.polish(fig, height=max(height, 560) if many else height, title=title)
    if many:
        fig.update_layout(hovermode="closest", margin=dict(t=60, r=8),
                          legend=dict(orientation="v", x=1.01, y=1, yanchor="top", font=dict(size=10)))
    else:
        fig.update_layout(hovermode="x unified")
    chart(fig, key=key)


def _period_att(fund, d_from, d_to):
    att = D.fund_attribution(core, fund, BENCH)
    if att.empty:
        return att
    return att[(att["d0"] >= d_from) & (att["d1"] <= d_to)]


def bets_scatter(df, label_col, title, key, n_labels=12, paths=None, picked=()):
    """x = average gap (bps), y = profit / loss (bps), green profit / red loss.
    paths: {name: DataFrame(gap, cum)} drawn as connected month-by-month lines for the names searched."""
    if df.empty:
        return
    d = df.dropna(subset=["gap", "added"]).copy()
    d["Verdict"] = [_verdict(g, a) for g, a in zip(d["gap"], d["added"])]
    pk = set(picked)
    lab = set(d.reindex(d["added"].abs().sort_values(ascending=False).index).head(n_labels)[label_col]) | pk
    fig = pgo.Figure()
    fig.add_scatter(x=d["gap"], y=d["added"], mode="markers+text", showlegend=False,
                    text=[short(x) if x in lab else "" for x in d[label_col]],
                    # neighbours by gap alternate above / below so labels of close dots don't sit on each other
                    textposition=["top center" if k % 2 == 0 else "bottom center"
                                  for k in d["gap"].rank(method="first").astype(int)],
                    textfont=dict(size=10, color=INK),
                    marker=dict(size=[15 if x in pk else 9 for x in d[label_col]],
                                color=[GREEN if v > 0 else RED for v in d["added"]],
                                opacity=[1 if (not pk or x in pk) else .25 for x in d[label_col]],
                                line=dict(color=[INK if x in pk else "#FFFFFF" for x in d[label_col]], width=1.5)),
                    customdata=np.stack([d[label_col].map(short), d["rel"].round(1), d["Verdict"]], axis=-1),
                    hovertemplate="<b>%{customdata[0]}</b><br>gap %{x:+,.0f} bps · profit / loss %{y:+,.1f} bps"
                                  "<br>relative return %{customdata[1]}%<br>%{customdata[2]}<extra></extra>")
    for i, (n, p_) in enumerate((paths or {}).items()):
        fig.add_scatter(x=p_["gap"], y=p_["cum"], mode="lines+markers", name=f"{short(n)}, month by month",
                        line=dict(color=T.SERIES[i % len(T.SERIES)], width=2), marker=dict(size=6),
                        text=[f"{m:%b %y}" for m in p_.index],
                        hovertemplate="<b>" + short(n) + "</b> · %{text}<br>gap %{x:+,.0f} bps<br>"
                                      "running profit / loss %{y:+,.1f} bps<extra></extra>")
    fig.add_hline(y=0, line=dict(color="rgba(15,27,45,.35)", width=1))
    fig.add_vline(x=0, line=dict(color="rgba(15,27,45,.35)", width=1))
    for x_, y_, t_, c_ in [(.99, .99, "OVERWEIGHT · PROFIT", GREEN), (.01, .99, "UNDERWEIGHT · PROFIT", GREEN),
                           (.99, .01, "OVERWEIGHT · LOSS", RED), (.01, .01, "UNDERWEIGHT · LOSS", RED)]:
        fig.add_annotation(xref="paper", yref="paper", x=x_, y=y_, text=t_, showarrow=False,
                           xanchor="right" if x_ > .5 else "left", yanchor="top" if y_ > .5 else "bottom",
                           font=dict(size=10, color=c_), opacity=.75)
    xs = pd.concat([d["gap"]] + [p_["gap"] for p_ in (paths or {}).values()])
    ys = pd.concat([d["added"]] + [p_["cum"] for p_ in (paths or {}).values()])
    def _pad(v, f):          # head-room so no dot or label reaches the corner captions
        lo, hi_ = min(float(v.min()), 0), max(float(v.max()), 0)
        sp = (hi_ - lo) or 1
        return [lo - f * sp, hi_ + f * sp]
    fig.update_xaxes(title="← underweight · average gap vs benchmark (bps) · overweight →", zeroline=False,
                     range=_pad(xs, .1))
    fig.update_yaxes(title="profit / loss vs benchmark (bps)", zeroline=False, tickformat="+,.0f", range=_pad(ys, .16))
    T.polish(fig, height=540, title=title, legend=bool(paths))
    tbl = d.assign(**{label_col: d[label_col].map(short)}).sort_values("added", ascending=False)
    tbl = tbl.rename(columns={"gap": "Avg gap (bps)", "rel": "Relative return %", "added": "Profit / loss (bps)",
                              "months": "Months"}).round(1)
    chart(fig, key=key, table=tbl)


def _paths(att, names, by):
    """Month-by-month (gap at the month's start, running profit / loss) for each searched name."""
    names = list(dict.fromkeys(names))
    if not names or att.empty:
        return {}
    sub = att[att[by].isin(names)]          # one grouped pass, not one scan of the table per name
    agg = sub.groupby([by, "d1"]).agg(gap=("gap_bps", "sum"), c=("contrib_bps", "sum")).sort_index()
    agg["cum"] = agg.groupby(level=0)["c"].cumsum()
    by_name = {n: g.droplevel(0) for n, g in agg.groupby(level=0)}
    return {n: by_name[n] for n in names if n in by_name}


def bets_section(fund, bench, d_from=None, d_to=None, label="", psec=(), pstk=()):
    d_from, d_to = d_from or start, d_to or end
    stk, sec = _bets(fund, d_from, d_to)
    if stk.empty:
        html('<p class="note">No priced months for this fund in this period. Pick a longer one above.</p>')
        return
    def rate(df):
        d = df[(df["gap"].abs() >= 5)]
        return int((d["added"] > 0.05).sum()), len(d), float(df["added"].sum())
    gs, ns, tot = rate(stk)
    gq, nq, _ = rate(sec)
    html(C.kpi_row([
        C.kpi("Sector bets in profit", f"{gq} of {nq}", f"{gq / nq:.0%} of sectors with a gap of 5 bps or more" if nq else "",
              cls="up" if nq and gq / nq >= .5 else "dn"),
        C.kpi("Stock bets in profit", f"{gs} of {ns}", f"{gs / ns:.0%} of names with a gap of 5 bps or more" if ns else "",
              cls="up" if ns and gs / ns >= .5 else "dn"),
        C.kpi("Total profit / loss", f"{tot:+,.0f} bps", f"to {fund}'s return vs {bench}, {label}", cls=C.sign_cls(tot)),
    ]))
    att = _period_att(fund, d_from, d_to)
    bets_scatter(sec, "Sector", f"Sector bets: profit or loss vs {bench} · {label}", key=f"bets_sec_{fund}",
                 paths=_paths(att, psec, "Sector"), picked=psec)
    bets_scatter(stk, "Company", f"Stock bets: profit or loss vs {bench} · {label}", key=f"bets_stk_{fund}",
                 paths=_paths(att, pstk, "Company"), picked=pstk)
    names = list(psec) + list(pstk)
    if names:
        ser = {(n if n in psec else short(n)): p_["cum"] for n, p_ in
               {**_paths(att, psec, "Sector"), **_paths(att, pstk, "Company")}.items()}
        _lines(ser, "Running profit / loss of what you searched, month by month", key=f"bets_run_{fund}")
    else:
        top = stk.reindex(stk["added"].abs().sort_values(ascending=False).index)["Company"]
        n_all = int(top.nunique())               # only the lines that get drawn are built: a book has ~500 names
        ser = {short(n): p_["cum"] for n, p_ in _paths(att, list(top[:LINES_MAX]), "Company").items()}
        _lines(ser, f"Running profit / loss of every stock bet ({n_all}) · biggest first · "
                    "use Find on this chart to pick some out", key=f"bets_run_{fund}", total=n_all)
    measure("rel")


def portfolio_search(fm, funds):
    """Type any sector or stock in this manager's funds (held, or in their benchmarks): its detail opens right here."""
    bk = _book(tuple(sorted(funds)), end, BENCH)
    if bk.empty:
        return
    n = max(1, len(funds))
    co_g = bk.groupby("Company").agg(Sector=("Sector", "first"), fw=("fund_wt", "sum"), bw=("bench_wt", "sum"), n=("shares", SH.total))
    co_g[["fw", "bw"]] /= n
    sec_g = co_g.groupby("Sector")[["fw", "bw"]].sum()
    sec_g["n"] = (co_g["fw"] > 0).groupby(co_g["Sector"]).sum()
    opts = [f"SEC::{x}" for x in sec_g.sort_values("fw", ascending=False).index] + \
           list(co_g.sort_values("fw", ascending=False).index)
    lab = {f"SEC::{x}": f"▦  {x}  ·  sector  ·  {r.n:.0f} stocks  ·  {r.fw:.1f}% vs {r.bw:.1f}% ({(r.fw - r.bw) * 100:+,.0f} bps)"
           for x, r in sec_g.iterrows()}
    lab.update({c: f"{stock_label(c)}  ·  {r.Sector}  ·  {r.fw:.2f}% vs {r.bw:.2f}% ({(r.fw - r.bw) * 100:+,.0f} bps)" + (f"  ·  {SH.text(r.n)} shares" if C.nz(r.n) and r.n else "")
                for c, r in co_g.iterrows()})
    k = f"pf_search_{fm}"
    st.selectbox(f"Find any sector or stock in {fm}'s portfolio", opts, index=None, key=k,
                 format_func=lambda x: lab.get(x, x), placeholder=f"🔍  Search {len(sec_g)} sectors and {len(co_g)} stocks "
                 f"in {fm.split()[0]}'s {n} fund{'s' if n > 1 else ''} (held or in their benchmarks)…")
    pick = ss.get(k)
    if not pick:
        return
    with st.container(border=True, key=f"pf_focus_{fm}"):
        if pick.startswith("SEC::"):
            _focus_sector(pick[5:], funds, bk)
        else:
            _focus_stock(pick, funds, bk)
        st.button("Close", key=f"pf_close_{fm}", on_click=lambda: ss.__setitem__(k, None), type="tertiary")


def _focus_lines(funds, series_of, title, key):
    fig = pgo.Figure()
    for i, f in enumerate(funds):
        s_ = series_of(f)
        if s_ is None or s_.empty:
            continue
        fig.add_scatter(x=_mon_cols(s_.index), y=s_.values, name=f, mode="lines+markers",
                        line=dict(width=2.4, shape="spline", color=T.SERIES[i % len(T.SERIES)]),
                        hovertemplate="%{y:+,.0f} bps<extra>" + f + "</extra>")
    fig.add_hline(y=0, line=dict(color="rgba(15,27,45,.35)", width=1))
    fig.update_yaxes(ticksuffix=" bps", tickformat="+,.0f")
    T.polish(fig, height=340, title=title)
    fig.update_layout(hovermode="x unified")
    chart(fig, key=key)


def _focus_stock(co, funds, bk):
    g = bk[bk["Company"] == co]
    v = val_for(co)
    html(f'<h3 class="pf-h">{C.esc(short(co))} <span>{C.esc(core["sector_all"].get(co, ""))} · '
         f'PL {C.esc(str(v["rating"]).upper()) if v is not None and C.nz(v["rating"]) else "not covered"}</span></h3>')
    rows = []
    for f in funds:
        h = g[g["Fund"] == f]
        fw, bw = float(h["fund_wt"].sum()), float(h["bench_wt"].sum())
        stk, _ = _bets(f, start, end)
        r = stk.set_index("Company").loc[co] if len(stk) and co in set(stk["Company"]) else None
        rows.append(dict(Fund=f, Benchmark=D.bench_of(core, f, BENCH), **{"Fund wt %": round(fw, 2), "Shares": SH.words(SH.total(h["shares"]) if len(h) else 0.0, fw, float(h["via_etf"].sum())),
                    "Benchmark wt %": round(bw, 2), "Gap (bps)": round((fw - bw) * 100),
                    "Relative return %": round(float(r["rel"]), 1) if r is not None else None,
                    "Added (bps)": round(float(r["added"]), 1) if r is not None else None,
                    "Verdict": _verdict(fw - bw, float(r["added"])) if r is not None else "not priced"}))
    t = pd.DataFrame(rows)
    st.dataframe(t, hide_index=True, width="stretch")
    def ser(f):
        h = D.fund_history(core, f, BENCH)
        x = h[h["Company"] == co].set_index("Date")["gap_bps"]
        return x.reindex(sorted(core["fund_dates"].get(f, [])))
    _focus_lines(funds, ser, f"{short(co)}: gap vs each fund's benchmark, month by month", key=f"pf_stk_{co}")
    measure("gap")
    with st.container(horizontal=True):
        st.button(f"Deep-Dive {short(co)} →", key=f"pf_dd_{co}", on_click=go, args=("Deep-Dive", "stock", co))
        st.button("Call Sheet →", key=f"pf_cs_{co}", on_click=go, args=("Call Sheet", "stock", co))


def _focus_sector(sec, funds, bk):
    g = bk[bk["Sector"] == sec]
    html(f'<h3 class="pf-h">{C.esc(sec)} <span>sector · {g[g["fund_wt"] > 0]["Company"].nunique()} stocks held · {g["Company"].nunique()} with the benchmarks</span></h3>')
    def ser(f):
        h = D.fund_history(core, f, BENCH)
        x = h[h["Sector"] == sec].groupby("Date")["gap_bps"].sum()
        return x.reindex(sorted(core["fund_dates"].get(f, [])))
    _focus_lines(funds, ser, f"{sec}: gap vs each fund's benchmark, month by month", key=f"pf_sec_{sec}")
    n = max(1, len(funds))
    t = g.groupby("Company").agg(fw=("fund_wt", "sum"), bw=("bench_wt", "sum"), n=("shares", SH.total))
    t[["fw", "bw"]] /= n
    t["gap"] = (t["fw"] - t["bw"]) * 100
    added = {}
    for f in funds:
        stk, _ = _bets(f, start, end)
        for c_, a_ in zip(stk.get("Company", []), stk.get("added", [])):
            added[c_] = added.get(c_, 0.0) + float(a_) / n
    t["added"] = t.index.map(lambda c_: added.get(c_))
    t = t.sort_values("gap", ascending=False)
    out = pd.DataFrame({"Stock": [short(c_) for c_ in t.index], "Avg fund wt %": t["fw"].round(2).values, "Shares": [SH.text(x) for x in t["n"]],
                        "Avg benchmark wt %": t["bw"].round(2).values, "Gap (bps)": t["gap"].round(0).values,
                        "Added over window (bps)": t["added"].round(1).values,
                        "PL rating": [_rating_of(c_) or "—" for c_ in t.index]})
    html(f'<p class="pill-k">Every stock in {C.esc(sec)} across {n} fund{"s" if n > 1 else ""} · averaged per fund</p>')
    st.dataframe(out, hide_index=True, width="stretch", height=min(520, 38 + 35 * len(out)))
    measure("gap")
    st.button(f"Open the {sec} sector →", key=f"pf_sv_{sec}", on_click=go, args=("Deep-Dive", "sector", sec))


def _trend_table(piv):
    """piv: rows = name, columns = months (bps). First, latest, change, range and a plain trend word."""
    if piv.empty:
        return pd.DataFrame()
    first = piv.apply(lambda r: r.dropna().iloc[0] if r.notna().any() else np.nan, axis=1)
    last = piv.apply(lambda r: r.dropna().iloc[-1] if r.notna().any() else np.nan, axis=1)
    ch = last - first

    def word(r):
        v = r.dropna()
        if len(v) < 2:
            return "one month only"
        slope = np.polyfit(np.arange(len(v)), v.values, 1)[0]
        side = "overweight" if v.iloc[-1] > 0 else "underweight" if v.iloc[-1] < 0 else "neutral"
        if abs(slope) < 2:
            return f"steady {side}"
        return ("building " if (slope > 0) == (v.iloc[-1] > 0) else "cutting ") + side
    return pd.DataFrame({"Name": piv.index, f"First ({piv.columns[0]})": first.round(0).values,
                         f"Latest ({piv.columns[-1]})": last.round(0).values, "Change": ch.round(0).values,
                         "Lowest": piv.min(axis=1).round(0).values, "Highest": piv.max(axis=1).round(0).values,
                         "Months over": (piv > 0).sum(axis=1).values, "Months under": (piv < 0).sum(axis=1).values,
                         "Trend": [word(piv.iloc[k]) for k in range(len(piv))]})   # by position: two names can shorten alike


def _mon_cols(dates):
    return [pd.Timestamp(d).strftime("%b %y") for d in dates]


def gap_note(funds, month=None):
    """Known problems in the house's own documents for these funds, each next to its month, so a figure
    from a cut-off or missing document is never read as complete. Nothing shows when there are none."""
    g = GAPS[GAPS["Fund"].isin(funds)] if len(GAPS) else GAPS
    if month is not None and len(g):
        g = g[g["Month"] == pd.Timestamp(month).strftime("%Y-%m")]
    if not len(g):
        return
    def one(r):
        mon = pd.Timestamp(r.Month + "-01").strftime("%b %Y")
        what = (f"{r.Missing_pct:.1f}% of the stock list not published" if pd.notna(r.Missing_pct)
                else str(r.Issue).split(":")[0])
        return f"<li><b>{mon}</b> · {C.esc(r.Fund)} · {C.esc(what)}</li>"
    rows = "".join(one(r) for r in g.sort_values(["Month", "Fund"]).itertuples(index=False))
    html(f'<details class="gapnote"><summary>⚠ {len(g)} known problem{"s" if len(g) > 1 else ""} in {HS}\'s own documents '
         f'for {"this fund" if len(funds) == 1 else "these funds"}: figures for these months are incomplete</summary>'
         f'<ul>{rows}</ul></details>')


def factsheet_block(fund):
    """ICICI's own factsheet numbers for the fund: AUM, equity / debt this month and last,
    the benchmark as ICICI names it, and its Top 10 sectors (NIC classes)."""
    fs, ts = D.factsheet(), D.top_sectors()
    r = fs[fs["Fund"] == fund]
    if r.empty:
        return
    r = r.iloc[pd.to_datetime(r["Month"], format="%b %Y").values.argmax()]   # latest month, whatever the file order
    html(C.section(f"{HS} factsheet", f"{fund} · {r['Month']} · as {HS} publishes it (Summary sheet "
                                      f"and the fund's own sheet) · SFIN {C.esc(r['SFIN'])}"))
    de = r["Equity_pct"] - r["Equity_pct_prev"]
    html(C.kpi_row([
        C.kpi("Assets", C.cr(r["AUM_mn"] / 10), f"₹{r['AUM_mn']:,.1f} mn in the sheet"),
        C.kpi("In equity", f"{r['Equity_pct']:.1f}%", f'{r["Prev_month"]}: {r["Equity_pct_prev"]:.1f}% · '
              f'<span class="{C.sign_cls(de)}">{de * 100:+,.0f} bps</span>', cls=C.sign_cls(de)),
        C.kpi("In debt & cash", f"{r['Debt_pct']:.1f}%", f'{r["Prev_month"]}: {r["Debt_pct_prev"]:.1f}%'),
        C.kpi("Official benchmark", C.esc(core["bench"][fund]["name"] or "not published"), f"mapped here to {C.esc(D.bench_of(core, fund, BENCH))}",
              small=True)]))
    g = ts[ts["Fund"] == fund]
    if len(g):
        # one month only (SBI's file keeps every month): the factsheet's month, else the latest on file
        mon = pd.to_datetime(g["Month"], format="%b %Y")
        want = pd.to_datetime(r["Month"], format="%b %Y")
        cur = want if (mon == want).any() else mon.max()
        prev = mon[mon < cur].max() if (mon < cur).any() else None
        last = g[mon == prev].set_index("Sector_NIC")["Pct"] if prev is not None else pd.Series(dtype=float)
        g = g[mon == cur].copy()
        g["o"] = g["Sector_NIC"].str.lower().eq("others")
        g = g.sort_values(["o", "Pct"], ascending=[False, True])          # bars draw bottom-up: largest on top, Others last
        lab = [f"{v:.1f}%" + (f"  ({(v - last[n]) * 100:+,.0f} bps)" if n in last.index else "  (new)" if len(last) else "")
               for n, v in zip(g["Sector_NIC"], g["Pct"])]
        fig = pgo.Figure(pgo.Bar(y=g["Sector_NIC"], x=g["Pct"], orientation="h", opacity=.85,
                                 marker_color=["rgba(123,114,102,.45)" if o else T.GOLD_FILL for o in g["o"]],
                                 text=lab, textposition="outside", cliponaxis=False,
                                 hovertemplate="%{y}: %{x:.2f}%<extra></extra>"))
        fig.update_xaxes(showticklabels=False, range=[0, g["Pct"].max() * 1.45])
        fig.update_yaxes(tickfont=dict(size=11), automargin=True)
        T.polish(fig, height=34 * len(g) + 70,
                 title=f"Top sectors as {HS} classifies them · {cur:%b %Y}"
                       + (f" · change vs {prev:%b %Y}" if prev is not None else ""), legend=False)
        chart(fig, key=f"fs_sec_{fund}", table=g.iloc[::-1][["Sector_NIC", "Pct"]].rename(
            columns={"Sector_NIC": f"Sector ({HS} label)", "Pct": "% of assets"}))
        html(f'<p class="note">These are {HS}\'s industry classes, which group differently from the sector labels used '
             'everywhere else on this dashboard (e.g. "Infrastructure" spans power, telecom and construction), so the '
             'two will not match line for line.</p>')


def history_section(fm, fund):
    """Every fund, every month: where the money sat vs the index, what each bet earned, and
    whether the fund beat its benchmark. Never an average across funds."""
    funds = _funds_of(fm)
    html(C.section("Over time", "month by month, each fund on its own · bps = basis points vs the fund's own "
                                f"benchmark" + (f" · {MISSING_TXT} not in the {HS} files" if MISSING_TXT else "")))
    hk = "hist_fund"
    if ss.get(hk) not in funds + ["Every fund"]:
        ss[hk] = fund
    st.pills("Fund", funds + ["Every fund"], key=hk, label_visibility="collapsed",
             format_func=lambda f: f"Every fund side by side ({len(funds)})" if f == "Every fund" else fund_label(f))
    pick = ss.get(hk) or fund
    if pick == "Every fund":
        _history_every(fm, funds)
        return
    bench = D.bench_of(core, pick, BENCH)
    h = D.fund_history(core, pick, BENCH)
    if h.empty:
        html('<p class="note">No holdings on file for this fund.</p>')
        return
    dates = [pd.Timestamp(d) for d in sorted(h["Date"].unique())]
    d_from, d_to, plabel = _ot_period(dates, f"ot_{pick}")
    psec, pstk = _ot_search(h, f"ot_{pick}")
    _ot_key(bench, pick)
    pdates = [d for d in dates if d_from <= d <= d_to]
    hp = h[h["Date"].isin(pdates)]
    _growth_chart(fm, pick, bench, psec, pstk, d_from, d_to, plabel)
    _ot_tabs(pick, bench, h, hp, pdates, d_from, d_to, plabel, psec, pstk)


OT_TABS = ["Sectors over time", "Stocks over time", "Did the bets pay off?", "What each bet earned", "Fund vs benchmark"]


@st.fragment
def _ot_tabs(*a):
    """Only the open tab is built (the others hold heatmaps of 500 rows), and opening one redraws just this block."""
    tabs = st.tabs(OT_TABS, key="ot_tabs", on_change="rerun")
    i = next((n for n, t in enumerate(tabs) if t.open), 0)
    with tabs[i]:
        _ot_tab(OT_TABS[i], *a)


def _ot_tab(tab, pick, bench, h, hp, pdates, d_from, d_to, plabel, psec, pstk):
    if tab == "Did the bets pay off?":
        bets_section(pick, bench, d_from, d_to, plabel, psec, pstk)
    if tab == "Sectors over time":
        sp = hp.groupby(["Sector", "Date"])["gap_bps"].sum().unstack().reindex(columns=pdates)
        sp = sp[sp.abs().max(axis=1) > 0.5]
        sp = _hi_first(sp.reindex(sp.iloc[:, -1].abs().sort_values(ascending=False).index), psec)
        if sp.empty:
            html('<p class="note">Nothing matches. Clear the search or pick a longer period.</p>')
        else:
            sp.columns = _mon_cols(pdates)
            chart(_heat(sp, list(sp.columns), list(sp.index),
                        f"Every sector ({len(sp)}): over / underweight vs {bench} (bps) · {plabel}", hi=psec),
                  key=f"hist_sec_heat_{len(sp)}", table=_trend_table(sp))
            measure("gap")
            top = [s_ for s_ in psec if s_ in sp.index] or list(sp.index)
            _lines({s_: pd.Series(sp.loc[s_].values, index=pdates) for s_ in top},
                   "Your sectors, month by month (gap vs benchmark)" if psec else
                   f"Every sector bet ({len(top)}), month by month · biggest at the end of the period first · "
                   "use Find on this chart to pick some out", key="hist_sec_lines")
    if tab == "Stocks over time":
        secs_ = ["All sectors"] + sorted(h["Sector"].dropna().unique())
        sf = st.selectbox("Sector", secs_, key=f"hist_stk_sec_{pick}", label_visibility="collapsed")
        hh = hp if sf == "All sectors" else hp[hp["Sector"] == sf]
        lat = hh[hh["Date"] == pdates[-1]]
        ever = hh.groupby("Company")["gap_bps"].apply(lambda s_: s_.abs().max())
        names = list(lat.reindex(lat["gap_bps"].abs().sort_values(ascending=False).index)["Company"]) + \
            [c for c in ever.sort_values(ascending=False).index if c not in set(lat["Company"])]
        names = [c for c in dict.fromkeys(names) if ever.get(c, 0) >= 0.5]
        names = [c for c in pstk if c in set(names)] + [c for c in names if c not in set(pstk)]
        if not names:
            html('<p class="note">No stock matches. Clear the search, change the sector or pick a longer period.</p>')
        else:
            kp = hh[hh["Company"].isin(names)].pivot_table(index="Company", columns="Date", values="gap_bps", aggfunc="sum")
            kp = kp.reindex(index=names, columns=pdates)
            kp.index = [short(c) for c in kp.index]
            kp.columns = _mon_cols(pdates)
            chart(_heat(kp, list(kp.columns), list(kp.index),
                        f"Every stock ({len(names)}): over / underweight vs {bench} (bps) · {plabel}",
                        hi=[short(c) for c in pstk]),
                  key=f"hist_stk_heat_{sf}_{len(names)}", table=_trend_table(kp))
            measure("gap")
            follow = [c for c in pstk if c in set(names)] or names
            _lines({short(c): hh[hh["Company"] == c].set_index("Date")["gap_bps"].reindex(pdates) for c in follow},
                   "Your stocks, month by month (gap vs benchmark)" if pstk else
                   f"Every stock bet ({len(follow)}), month by month · biggest at the end of the period first · "
                   "use Find on this chart to pick some out", key=f"hist_stk_lines_{sf}")
            if len(pstk) == 1:
                g = h[h["Company"] == pstk[0]].set_index("Date").reindex(pdates)
                _lines({f"{pick} weight": g["fund_wt"], f"{bench} weight": g["bench_wt"]},
                       f"{short(pstk[0])}: weight in {pick} vs in {bench}", key="hist_stk_wt", ytitle="%")
                if g["shares"].notna().any():
                    _lines({"Shares held": g["shares"]}, f"{short(pstk[0])}: number of shares {pick} holds, as filed (a bonus or split raises it)",
                           key="hist_stk_n", ytitle="")
    if tab == "What each bet earned":
        att = _period_att(pick, d_from, d_to)
        if att.empty:
            html('<p class="note">No priced months for this fund in this period.</p>')
        else:
            att = att.assign(M=pd.to_datetime(att["d1"]).dt.strftime("%b %y"))
            order = _mon_cols(sorted(att["d1"].unique()))
            sa = att.pivot_table(index="Sector", columns="M", values="contrib_bps", aggfunc="sum").reindex(columns=order)
            sa = _hi_first(sa.reindex(sa.sum(axis=1).abs().sort_values(ascending=False).index), psec)
            if len(sa):
                tbl = sa.copy(); tbl["Total"] = sa.sum(axis=1)
                chart(_heat(sa, order, list(sa.index),
                            f"Every sector ({len(sa)}): profit / loss vs {bench}, month by month (bps) · {plabel}", hi=psec),
                      key=f"hist_att_heat_{len(sa)}", table=tbl.round(1).reset_index())
            sk = att.pivot_table(index="Company", columns="M", values="contrib_bps", aggfunc="sum").reindex(columns=order)
            sk = _hi_first(sk.reindex(sk.sum(axis=1).abs().sort_values(ascending=False).index), pstk)
            if len(sk):
                tbl = sk.copy(); tbl["Total"] = sk.sum(axis=1)
                tbl.index = [short(c) for c in tbl.index]
                sk.index = [short(c) for c in sk.index]
                chart(_heat(sk, order, list(sk.index),
                            f"Every stock ({len(sk)}): profit / loss vs {bench}, month by month (bps) · "
                            + ("what you searched first" if pstk else "biggest first"), hi=[short(c) for c in pstk]),
                      key=f"hist_att_stk_heat_{len(sk)}", table=tbl.round(1).reset_index().rename(columns={"index": "Stock"}))
            html('<p class="note measure"><b>How it is measured:</b> profit / loss of a bet in a month = (fund weight − '
                 'benchmark weight at the start of the month) × (stock return − benchmark return that month). Profit when '
                 'an overweight beat the benchmark or an underweight lagged it; loss the other way round.</p>')
    if tab == "Fund vs benchmark":
        fmn = D.fund_monthly(core, pick, BENCH)
        fmn = fmn[(fmn["d0"] >= d_from) & (fmn["d1"] <= d_to)] if len(fmn) else fmn
        if fmn.empty:
            html('<p class="note">No priced months for this fund in this period.</p>')
        else:
            from plotly.subplots import make_subplots
            m = _mon_cols(fmn["d1"])
            fv = 100 * (1 + fmn["fund_ret"] / 100).cumprod()
            bv = 100 * (1 + fmn["bench_ret"] / 100).cumprod()
            m0 = [f"{pd.Timestamp(fmn['d0'].iloc[0]):%b %y}"] + list(m)
            fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[.62, .38], vertical_spacing=.08,
                                subplot_titles=(f"₹100 invested at the start: {pick} vs {bench}",
                                                "Each month: profit (green) or loss (red) vs the benchmark, bps"))
            fig.add_scatter(x=m0, y=[100] + list(fv), name=pick, mode="lines+markers",
                            line=dict(color=GOLD, width=3), row=1, col=1, hovertemplate="₹%{y:.1f}<extra>" + pick + "</extra>")
            fig.add_scatter(x=m0, y=[100] + list(bv), name=f"{bench} (benchmark)", mode="lines+markers",
                            line=dict(color=BLUE, width=2, dash="dot"), row=1, col=1,
                            hovertemplate="₹%{y:.1f}<extra>" + bench + "</extra>")
            fig.add_bar(x=list(m), y=fmn["excess_bps"], name="Beat benchmark by", showlegend=False, row=2, col=1,
                        marker_color=[GREEN if v > 0 else RED for v in fmn["excess_bps"]],
                        text=[f"{v:+,.0f}" for v in fmn["excess_bps"]], textposition="outside", cliponaxis=False,
                        hovertemplate="%{y:+,.0f} bps<extra>vs benchmark</extra>")
            fig.update_yaxes(tickprefix="₹", row=1, col=1)
            fig.update_yaxes(tickformat="+,.0f", ticksuffix=" bps", row=2, col=1)
            T.polish(fig, height=600, title=f"{pick} vs {bench} · {plabel} (holdings-based, before fees)")
            fig.update_annotations(font=dict(size=12, color=MUTED), x=0, xanchor="left")
            fig.update_layout(margin=dict(t=130), legend=dict(y=1.09, yanchor="bottom"))
            fig.update_layout(hovermode="x unified")
            chart(fig, key="hist_perf", table=pd.DataFrame({
                "From": pd.to_datetime(fmn["d0"]).dt.strftime("%d %b %y"), "To": pd.to_datetime(fmn["d1"]).dt.strftime("%d %b %y"),
                "Fund return %": fmn["fund_ret"].round(2), "Benchmark return %": fmn["bench_ret"].round(2),
                "Beat by (bps)": fmn["excess_bps"].round(0), "Active share at start %": fmn["active_share"].round(1)}))
            won = int((fmn["excess_bps"] > 0).sum())
            html(f'<p class="note measure"><b>{C.esc(pick)} beat {C.esc(bench)} in {won} of {len(fmn)} months</b>, '
                 f'₹100 became ₹{fv.iloc[-1]:.1f} vs ₹{bv.iloc[-1]:.1f}. Returns are estimated from the disclosed holdings '
                 'at the start of each month, so trading inside a month and fees are not in them.'
                 + (f' A period that skips {MISSING_TXT} spans two months, because those months are not on file.' if MISSING_TXT else '')
                 + '</p>')


def _history_every(fm, funds):
    """Each fund of the manager in its own row: active share and excess return, month by month."""
    ex, ac = {}, {}
    for f in funds:
        m = D.fund_monthly(core, f, BENCH)
        if len(m):
            ex[f] = pd.Series(m["excess_bps"].values, index=_mon_cols(m["d1"]))
            ac[f] = pd.Series(m["active_share"].values, index=_mon_cols(m["d0"]))
    if not ex:
        html('<p class="note">No priced months for these funds.</p>')
        return
    E_ = pd.DataFrame(ex).T
    E_ = E_[[c for c in _mon_cols(sorted({d for f in funds for d in core["fund_dates"].get(f, [])})) if c in E_.columns]]
    t = E_.copy(); t["Months beaten"] = (E_ > 0).sum(axis=1); t["Total (bps, simple sum)"] = E_.sum(axis=1)
    chart(_heat(E_, list(E_.columns), list(E_.index), f"{fm}: each fund vs its own benchmark, month by month (bps)"),
          key="hist_every_ex", table=t.round(0).reset_index().rename(columns={"index": "Fund"}))
    A_ = pd.DataFrame(ac).T
    fig = pgo.Figure()
    for i, f in enumerate(A_.index):
        fig.add_scatter(x=list(A_.columns), y=A_.loc[f], name=f, mode="lines+markers",
                        line=dict(width=2.5, shape="spline", color=T.SERIES[i % len(T.SERIES)]),
                        hovertemplate="%{y:.1f}%<extra>" + f + "</extra>")
    fig.update_yaxes(ticksuffix="%")
    T.polish(fig, height=380, title="Active share of each fund over time (how far from its index)")
    fig.update_layout(hovermode="x unified")
    chart(fig, key="hist_every_as")
    rows = []
    for f in funds:
        h = D.fund_history(core, f, BENCH)
        if len(h):
            rows.append(h.groupby(["Sector", "Date"])["gap_bps"].sum().rename(f))
    if rows:
        last = pd.concat(rows, axis=1)
        d_last = last.index.get_level_values("Date").max()
        cur = last.xs(d_last, level="Date").fillna(0)
        cur = cur[cur.abs().max(axis=1) >= 10]
        cur = cur.reindex(cur.abs().max(axis=1).sort_values(ascending=False).index).head(16)
        chart(_heat(cur.T, list(cur.index), list(cur.columns),
                    f"Sector over / underweight in each fund at {pd.Timestamp(d_last):%b %Y} (bps)"),
              key="hist_every_sec")


@st.cache_data(show_spinner=False, max_entries=64)
def _hybrid_funds_by_manager(path, mtime):
    """{manager: {funds}} from a house's equity + hybrid file, names in the dashboard's spelling."""
    import aliases
    d = pd.read_csv(path, encoding="utf-8-sig", dtype=str, usecols=["Fund", "FM"]).dropna()
    d = d[d["Fund"] != d["FM"]].drop_duplicates()
    out = {}
    for fund, team in zip(d["Fund"], aliases.canon_fm(d["FM"])):
        for p in str(team).split("&"):
            out.setdefault(p.strip(), set()).add(fund)
    return out


def _include_managers_hybrids(fm):
    """Opening a manager who also runs hybrid funds turns on this house's hybrid view, once per manager, so every
    fund he runs (and how it did) is on his page. Turning the toggle off afterwards is respected."""
    if not fm or PC.hybrid_on():
        return
    path = PC.PROVIDERS[PC.current()].get("data_hybrid")
    if not path or not os.path.exists(path):
        return
    done = ss.setdefault("_hyb_auto", set())
    if (PC.current(), fm) in done:
        return
    done.add((PC.current(), fm))
    if _hybrid_funds_by_manager(path, os.path.getmtime(path)).get(fm, set()) - set(_funds_of(fm)):
        ss[f"_hyb_set_{PC.current()}"] = True          # applied before the toggle draws on the next run
        st.toast(f"Including {fm.split()[0]}'s hybrid funds too", icon="➕")
        st.rerun()


def rest_block(fund, p):
    """What the fund's sheet lists besides Indian shares: bonds, cash, futures, foreign shares, with rating, yield and maturity as printed."""
    r = SH.rest(PROVIDER)
    r = r[r["Fund"] == fund]
    if r.empty:
        return
    direct = p[p["shares"] > 0] if len(p) else p
    html(C.section("Everything else in the sheet", f"bonds, cash, futures, foreign shares and REITs · {r['Weight'].sum():.1f}% of the fund in {len(r)} lines, "
                   f"beside {len(direct)} Indian stocks · as filed for {pd.Timestamp(r['Date'].iloc[0] + '-01'):%b %Y}", shut=True))
    g = r.assign(Section=r["Section"].fillna("Other")).groupby("Section", sort=False).agg(Lines=("Name", "size"), w=("Weight", "sum"), v=("Value_cr", "sum")).reset_index()
    num = st.column_config.NumberColumn
    st.dataframe(g.rename(columns={"w": "Weight %", "v": "₹ cr"}), hide_index=True, width="stretch",
                 column_config={"Weight %": num(format="%.2f"), "₹ cr": num(format="%.2f")})
    t = r.drop(columns=["Date", "Fund"]).rename(columns={"Rating": "Rating / industry", "Value_cr": "₹ cr", "Weight": "Weight %", "Yield": "Yield %", "Coupon": "Coupon %"})
    st.dataframe(t.dropna(axis=1, how="all"), hide_index=True, width="stretch", height=min(480, 38 + 35 * len(t)),
                 column_config={"Quantity": num(format="localized"), "₹ cr": num(format="%.2f"), "Weight %": num(format="%.2f"), "Yield %": num(format="%.2f")})


def page_manager():
    _include_managers_hybrids(ss.get("fm"))
    if ss.fm not in MANAGERS:
        ss.fm = CALLS["FM"].iloc[0] if not CALLS.empty else MANAGERS[0]
    if ss.fund not in _funds_of(ss.fm):
        ss.fund = _default_fund(ss.fm)
    fm, fund = ss.fm, ss.fund
    crumbs("Command Centre", "Manager X-Ray", fm, fund)
    c1, c2, _ = st.columns([2, 3, 3], gap="medium")
    with c1:
        bind("fm")
        st.selectbox("Fund manager", MANAGERS, key="w_fm", on_change=unbind, format_func=fm_label,
                     args=("fm", lambda: ss.update(fund=_default_fund(ss.fm), xray_entity="manager")))
    with c2:
        bind("fund")
        st.selectbox("Fund", _funds_of(ss.fm), key="w_fund", on_change=unbind,
                     args=("fund", lambda: ss.update(xray_entity="fund")),
                     format_func=fund_label)
    fm, fund = ss.fm, ss.fund
    bench = D.bench_of(core, fund, BENCH)
    asof = D.fund_date_at(core, fund, end)
    html(C.page_header(fm.split()[0], " ".join(fm.split()[1:]),
                       f"{C.esc(fund)} · holdings at {C.mon(asof)}"))
    mix = bench_mix(_funds_of(fm))
    html('<div class="bm-row">' + bench_tag(official_bench(fund), "Official benchmark") + (bench_tag(bench, "Compared with") if BENCH != D.MANDATE else "")
         + (bench_tag(mix, f"Across {fm.split()[0]}'s {len(_funds_of(fm))} funds") if mix != bench else "")
         + '</div>' + (f'<p class="note">{C.esc(core["bench"][fund]["note"])}.</p>' if core["bench"][fund]["note"] and BENCH == D.MANDATE else ""))
    portfolio_search(fm, _funds_of(fm))

    hr = S.hit_rate(TV, fund)
    cs = D.cap_shift(core, fund, start, end)
    v100 = D.value_of_100(core, fund, bench, start, end)
    sk = SKILL[SKILL["Fund"] == fund]
    quad = D.quadrant(sk["active_share"].iloc[0], sk["excess_pp"].iloc[0], SPLIT) if len(sk) else None
    cards = [C.kpi("Skill quadrant", quad[0] if quad else "n/a", C.esc(quad[1]) if quad else "", small=True, cls="gd"),
             C.kpi("Active Share", C.pct(ASHARE.get(fund), 1), "how different from the index")]
    cards.append(C.kpi("Trades that worked", C.pct(hr["rate"], 0) if hr else "n/a",
                       (f'{hr["n"]} judged trades · <span class="{C.sign_cls(hr["pnl_bps"])}">{C.bps(hr["pnl_bps"])}</span>'
                        ' total impact') if hr else "none judged in this window",
                       cls=("up" if hr["rate"] >= 50 else "dn") if hr else ""))
    if len(v100) > 1 and C.nz(v100["Fund"].iloc[-1]):
        fe, be = v100["Fund"].iloc[-1], v100["Benchmark"].iloc[-1]
        cards.append(C.kpi("₹100 became", f"₹{fe:.1f}", f'vs ₹{be:.1f} in {C.esc(bench)} · '
                           f'<span class="{C.sign_cls(fe - be)}">{C.pp(fe - be, 1)}</span>', cls=C.sign_cls(fe - be)))
    held_now = D.positions(core, fund, end, BENCH)
    held_now = held_now[held_now["fund_wt"] > 0] if len(held_now) else held_now
    if len(held_now):
        cards.append(C.kpi("Stocks held", f"{len(held_now)}", f"{held_now['fund_wt'].sum():.1f}% of the fund in {held_now['Sector'].nunique()} sectors"))
    cards.append(C.kpi("AUM", C.cr(D.fund_aum(fund)), f"{len(_funds_of(fm))} funds under {C.esc(fm.split()[0])}"))
    html(C.kpi_row(cards))
    gap_note(_funds_of(fm) if ss.get("xray_entity") == "manager" else [fund])
    mandate_block(fund)
    manager_mandates(fm)

    # What to pitch: the call sheet, for this fund or all his funds
    html(C.section("PL calls on the book", "what they hold vs their index, PL's call on every name, and what to ask · by sector"))
    ss.setdefault("xr_scope", "This fund")
    st.segmented_control("Scope", ["This fund", "All their funds"], key="xr_scope", label_visibility="collapsed")
    if ss.get("xr_scope") == "All their funds":
        mine = mandate_pick(_funds_of(fm), "xr_mandate")
        lab = M.label(MAND[mine[0]])
        top_moves(mine, f"{fm}, {lab}")
        call_sheet_ui(mine, "xr_cs", f"{fm}'s {lab} funds")
    else:
        top_moves([fund], fund)
        call_sheet_ui([fund], "xr_cs", fund)

    # His whole portfolio: map or table, all his funds or any one of them
    if ss.get("_xr_mm_for") != (fm, fund):
        ss["xr_mm_fund"] = fund
        ss["_xr_mm_for"] = (fm, fund)
    market_map(_funds_of(fm), "xr_mm", f"{fm}'s funds")

    # Top holdings + sector tilts
    p = D.positions(core, fund, end, BENCH)
    html(C.section("Top holdings", "their ten biggest positions · weight, number of shares and gap to the index · click to open"))
    if len(p):
        th = p[p["fund_wt"] > 0].sort_values("fund_wt", ascending=False).head(10)
        nav_pills("xr_hold", [(f"{short(r.Company)} · {r.fund_wt:.1f}%{n_words(r.shares, r.fund_wt, r.via_etf)} · {(r.active_wt) * 100:+,.0f} bps", "Deep-Dive", "stock",
                               r.Company) for r in th.itertuples(index=False)])

    rest_block(fund, p)

    html(C.section("Sector bets", f"vs {bench} · click a bar to open the sector"))
    left, right = st.columns([3, 2], gap="large")
    tilts = D.sector_tilts(core, fund, end, BENCH)
    with left:
        t = tilts[(tilts["fund_wt"] > 0.05) | (tilts["bench_wt"] > 0.5)]
        t = t.reindex(t["active_pp"].abs().sort_values(ascending=False).index).head(14).sort_values("active_pp")
        fig = pgo.Figure(pgo.Bar(
            y=t["Sector"], x=t["active_pp"] * 100, orientation="h", customdata=[["sector", s] for s in t["Sector"]],
            marker=dict(color=[GREEN if a > 0 else RED for a in t["active_pp"]], line_width=0), opacity=.9,
            hovertext=[f"<b>{r.Sector}</b><br>Fund {r.fund_wt:.2f}% in {r.stocks} stocks · Index {r.bench_wt:.2f}%<br>"
                       f"Gap {(r.active_pp) * 100:+,.0f} bps" for r in t.itertuples(index=False)], hoverinfo="text",
            text=[C.pp(a) for a in t["active_pp"]], textposition="outside", textfont=dict(size=11, color=MUTED),
            cliponaxis=False))
        fig.update_xaxes(showticklabels=False, range=_padded(fig))
        fig.update_yaxes(tickfont=dict(size=12, color="#4A5465"))
        T.zero_line(T.polish(fig, height=max(400, 28 * len(t)), legend=False))

        def _on_tilt():
            pt = _points("tilt")
            if pt:
                s = pt[0].get("y") or (_custom(pt[0]) + [None, None])[1]
                if s:
                    go("Deep-Dive", "sector", s)

        chart(fig, key="tilt", on_select=_on_tilt)
        big = t.reindex(t["active_pp"].abs().sort_values(ascending=False).index).head(6)
        nav_pills("xr_tilts", [(f"{r.Sector} · {r.stocks} stock{'' if r.stocks == 1 else 's'} · {(r.active_pp) * 100:+,.0f} bps", "Deep-Dive", "sector", r.Sector)
                               for r in big.itertuples(index=False)])
    with right:
        mix = D.cap_mix(core, fund, asof)  # always Large, Mid, Small, Unlisted in that order; empty buckets are 0
        d = cs["down_pp"] if cs else 0
        badge = "↓ ROTATING DOWN THE CAP CURVE" if d > 1 else "↑ ROTATING UP THE CAP CURVE" if d < -1 else "STABLE CAP MIX"
        fig = T.cap_donut(mix)                       # shared: fixed order, colours by bucket, no rotation
        fig.add_annotation(text=f"<span style='font-family:Playfair Display;font-size:28px'>{C.pp(d, 1)}</span>"
                                f"<br><span style='font-size:9px;letter-spacing:2px;color:{GOLD}'>{badge}</span>"
                                f"<br><span style='font-size:10px;color:{MUTED}'>Mid + Small since {C.mon(cs['then']) if cs else '—'}</span>",
                           showarrow=False, font=dict(color=INK))
        T.polish(fig, height=360, title="Small vs large cap")
        fig.update_layout(legend=dict(orientation="h", y=-0.05, x=0.5, xanchor="center", traceorder="normal"))
        chart(fig)

    # Did it work
    html(C.section("Did it work?", "their biggest real buys and sells, and whether the stock then beat their benchmark", shut=True))
    tt = TV[(TV["Fund"] == fund) & TV["verdict"].isin(["Hit", "Miss"])]
    cb, cs_ = st.columns(2, gap="large")
    tt = tt.astype({"trade_pp": float})          # an empty table (one month on file) has no number type
    buys = tt[tt["trade_pp"] > 0].nlargest(5, "trade_pp")
    sells = tt[tt["trade_pp"] < 0].nsmallest(5, "trade_pp")
    for col, side, dd in [(cb, "Top 5 buys", buys), (cs_, "Top 5 sells", sells)]:
        with col:
            html(f'<p class="rail-k" style="margin-top:0">{side}</p>')
            html("".join(C.hm_row(r, short) for r in dd.itertuples(index=False))
                 or '<p class="note">None with a known outcome in this window.</p>')
    nav_pills("xr_trades", [(short(c), "Deep-Dive", "stock", c)
                            for c in pd.concat([buys, sells])["Company"].unique()], label="Open a trade")

    html(C.section("Value of ₹100", f"their fund vs {bench}, estimated from holdings"))
    if len(v100) > 1:
        fig = pgo.Figure()
        fig.add_scatter(x=v100["Date"], y=v100["Benchmark"], name=bench, mode="lines",
                        line=dict(color=BLUE, width=2, dash="dot", shape="spline"),
                        hovertemplate="₹%{y:.1f}<extra>" + bench + "</extra>")
        fig.add_scatter(x=v100["Date"], y=v100["Fund"], name=fund, mode="lines+markers",
                        line=dict(color=GOLD, width=3, shape="spline"),
                        marker=dict(size=6, color=GOLD, line=dict(color=T.BG, width=2)),
                        fill="tonexty", fillcolor="rgba(168,123,7,.06)",
                        hovertemplate="₹%{y:.1f}<extra>" + fund + "</extra>")
        fig.update_yaxes(tickprefix="₹")
        T.polish(fig, height=380)
        fig.update_layout(hovermode="x unified")
        chart(fig)

    factsheet_block(fund)
    history_section(fm, fund)

    html(C.section("Where they sit", f"{fm}'s funds highlighted against the whole fund house", shut=True))
    skill_matrix("skill_xr", highlight_fm=fm)
    skill_cards(highlight_fm=fm)

    picks = _sector_picks(fund, start, end, BENCH)
    if len(p):
        raw("positions vs benchmark", p.assign(active_wt=p["active_wt"] * 100).rename(columns={"fund_wt": "Fund %", "bench_wt": "Index %",
                                                         "active_wt": "Gap bps", "via_etf": "Via ETF %", "shares": "Shares", "value": "Value ₹ cr",
                                                         "change": "Shares bought or sold", "isin": "ISIN", "industry": "Industry (as filed)"}),
            f"{fund}_positions.csv")
    if len(picks):
        raw("stock-picking by sector vs each sector's own index", picks.round(2))


# ═════════════════════════════════════════════════════════════════════════════
#  DEEP-DIVE — stock or sector
# ═════════════════════════════════════════════════════════════════════════════
def _current_book():
    f = core["funds"]
    last = {fd: D.fund_date_at(core, fd, end) for fd in core["fund_bench"]}
    return SH.with_shares(f[f["Date"] == f["Fund"].map(last)], PROVIDER), last


def page_deepdive():
    bind("dd_mode")
    st.segmented_control("View", ["Stock", "Sector"], key="w_dd_mode", on_change=unbind, args=("dd_mode",),
                         label_visibility="collapsed")
    if ss.dd_mode == "Sector":
        sector_view()
    else:
        stock_view()


def stock_view():
    cur, last_dates = _current_book()
    owned = set(cur["Company"].unique())
    bse = D.universe(core)
    held = [o for o in _search_index()[0] if not o.startswith("SEC::")]   # every company we know of
    if ss.stock not in held:
        ss.stock = "HDFC Bank Ltd." if "HDFC Bank Ltd." in held else held[0]
    c1, _ = st.columns([2, 4])
    with c1:
        bind("stock")
        st.selectbox(f"Search any of {len(held)} companies · every NSE-listed name, every {HS} holding, PL coverage",
                     held, key="w_stock", on_change=unbind, args=("stock",), format_func=any_label)
    co = ss.stock
    if co.startswith("NSE:"):
        listed_stock_view(co)
        return
    if co not in owned:
        html(f'<div class="note" style="margin:2px 0 10px"><b>No {HOUSE} fund holds {C.esc(short(co))} today.</b> '
             + ("PL covers it. " if val_for(co) is not None else "PL does not cover it. ")
             + ("It is in the BSE 500. " if co in set(bse["Company"]) else "")
             + 'Index weights, prices and news below still apply.</div>')
    sector = core["sector_all"].get(co, "Unclassified")
    crumbs("Command Centre", "Deep-Dive", sector, short(co))
    cap = core["caps"].get(co, "Unlisted / Other")
    v = val_for(co)
    price = (f' · CMP {C.rupee(v["cmp"])} · TP {C.rupee(v["tp"])} · '
             f'<span class="{C.sign_cls(v["upside"])}">{v["upside"]:+.1f}% upside</span>'
             if v is not None and C.nz(v["cmp"]) and C.nz(v["tp"]) else "")
    html('<div class="co-head">' + W.logo_html(co, BB.get(co), size=56) + '<div>'
         + C.page_header(short(co), "", f'{C.esc(sector)} · {cap} cap · {C.esc(BB.get(co, "no BB code"))} &nbsp; '
                         f'{C.rating_badge(v["rating"] if v is not None else None)}{price}') + tag_chips(co) + '</div></div>')
    pitch_today(co)
    house = D.active_funds(core, end)
    fw, bw, _ = position_of(co, house)
    ev, rpt = effective_val(co)
    html(talking_points_html(five_things(co, ev, dict(
        who=f"{HOUSE} funds (avg of {len(house)})", plural=True, fw=fw, bw=bw,
        bench=("their own benchmarks" if BENCH == D.MANDATE else BENCH)), rpt)))
    live_quote(co)
    if v is not None and isinstance(v.get("note"), str) and v["note"].strip():
        html(C.why_html(v["note"].strip(), "note"))
    with st.container(horizontal=True, horizontal_alignment="right"):
        if st.button(f"＋  Rating update for {short(co)}", key=f"add_rating_{co}", type="secondary"):
            rating_dialog(co)
    model_block(co, house_fw=fw)
    who_to_call_on_stock(co, v)
    nav_pills("dd_sector", [(f"Open the {sector} sector →", "Deep-Dive", "sector", sector)])

    html(C.section("Valuation", f"trailing = actual reported · forward = PL estimate · vs the median of PL's "
                                f"{v['pl_sector'] if v is not None else ''} coverage"))
    if v is not None:
        val_cards(v)
    else:
        fwd_cards(co)

    # Who holds it -> pills to their X-Ray
    holders = cur[cur["Company"] == co].sort_values("Weight", ascending=False)
    if len(holders):
        nav_pills("dd_funds", [(f"{r.Fund} · {r.Weight:.2f}%{n_words(r.shares, r.Weight, r.via_etf)}", "Manager X-Ray", "fund", r.Fund)
                               for r in holders.itertuples(index=False)], label=f"Held by {len(holders)} funds" + (f" · {SH.text(SH.total(holders['shares']))} shares in all" if holders["shares"].notna().any() else ""))
        mg = holders.groupby("FM")["Fund"].nunique().sort_values(ascending=False)
        nav_pills("dd_mgrs", [(f"{m} · {n} fund{'s' if n > 1 else ''}", "Manager X-Ray", "manager", m)
                              for m, n in mg.items()], label="Managers")

    # Stock vs sector vs benchmark
    if BENCH != D.MANDATE:
        cb = BENCH
    elif len(holders):
        cb = pd.Series([core["fund_bench"][h] for h in holders["Fund"]]).mode().iloc[0]
    else:
        cb = D.DEFAULT_BENCH
    lines, sec_idx = D.stock_lines(core, co, sector, cb, start, end)
    html(C.section("Stock vs sector vs benchmark", "₹100 at the start · ▲▼ = the funds' net buying / selling"))
    if lines.empty:
        html('<p class="note">No priced periods in this window.</p>')
    else:
        fig = pgo.Figure()
        style = {cb: dict(color=BLUE, width=2, dash="dot")}
        if sec_idx and sec_idx in lines:
            style[sec_idx] = dict(color="rgba(15,27,45,.75)", width=2)
        for name, ln in style.items():
            fig.add_scatter(x=lines["Date"], y=lines[name], name=name, mode="lines",
                            line=dict(shape="spline", **ln), hovertemplate="%{y:.1f}<extra>" + name + "</extra>")
        fig.add_scatter(x=lines["Date"], y=lines["Stock"], name=short(co), mode="lines",
                        line=dict(color=GOLD, width=3.5, shape="spline"),
                        hovertemplate="%{y:.1f}<extra>" + short(co) + "</extra>")
        flows = S.stock_flow_series(TV, co)
        lk = lines.set_index("Date")["Stock"]
        mk = [(d, lk.get(d), fl) for d, fl in flows.items() if abs(fl) >= 0.1 and C.nz(lk.get(d))]
        if mk:
            fig.add_scatter(x=[m[0] for m in mk], y=[m[1] for m in mk], mode="markers", name="Funds' net trade",
                            marker=dict(symbol=["triangle-up" if m[2] > 0 else "triangle-down" for m in mk],
                                        color=[GREEN if m[2] > 0 else RED for m in mk],
                                        size=[10 + min(14, abs(m[2]) * 3) for m in mk], line=dict(color=T.BG, width=1.5)),
                            customdata=[m[2] * 100 for m in mk], hovertemplate="Net trade %{customdata:+,.0f} bps<extra>funds</extra>")
        fig.add_hline(y=100, line=dict(color="rgba(15,27,45,.12)", width=1))
        T.polish(fig, height=440)
        fig.update_layout(hovermode="x unified")
        chart(fig)

    # Who owns this (active weight per fund) — click a bar to open the fund
    rows = []
    for fd, dd in last_dates.items():
        if dd is None:
            continue
        b = D.bench_of(core, fd, BENCH)
        bw = float(E.bench_weights(core["lt"], b, dd).get(co, 0.0))
        g = cur[(cur["Fund"] == fd) & (cur["Company"] == co)]
        fw = float(g["Weight"].sum())
        if fw > 0 or bw > 0:
            rows.append((fd, fw, bw, fw - bw, float(g["via_etf"].sum()), b, SH.total(g["shares"]) if len(g) else 0.0, SH.total(g["value"]) if len(g) else 0.0))
    o = pd.DataFrame(rows, columns=["Fund", "fund_wt", "bench_wt", "active", "via", "bench", "shares", "value_cr"]).sort_values("active")
    html(C.section("Who owns this?", "their weight minus their own benchmark's weight · gold = overweight · click a bar"))
    if len(o):
        fig = pgo.Figure(pgo.Bar(
            y=o["Fund"], x=o["active"] * 100, orientation="h", customdata=[["fund", f] for f in o["Fund"]],
            marker=dict(color=[GOLD if a > 0 else "rgba(200,55,61,.85)" for a in o["active"]], line_width=0),
            hovertext=[f"<b>{r.Fund}</b><br>Gap {(r.active) * 100:+,.0f} bps<br>Fund {r.fund_wt:.2f}% (via ETF {r.via:.2f}%)<br>{n_words(r.shares, r.fund_wt, r.via).removeprefix(' · ')}"
                       f"<br>{r.bench} {r.bench_wt:.2f}%" for r in o.itertuples(index=False)], hoverinfo="text",
            text=[C.pp(a) for a in o["active"]], textposition="outside", textfont=dict(size=11, color=MUTED),
            cliponaxis=False))
        fig.update_xaxes(showticklabels=False, range=_padded(fig))
        T.zero_line(T.polish(fig, height=max(320, 26 * len(o)), legend=False))

        def _on_own():
            pt = _points("own")
            if pt and pt[0].get("y") in core["fund_fm"]:
                go("Manager X-Ray", "fund", pt[0]["y"])

        chart(fig, key="own", on_select=_on_own)
        eh = D.etf_holders(core, co, end)
        if eh:
            html(f'<p class="note">Also held through bank/IT ETFs in {eh["funds"]} funds (avg {eh["avg_via"]:.2f}%).</p>')

    # Momentum
    html(C.section("Recent buying and selling", f"real buys and sells · {FLOW_LABEL}"))
    f = core["funds"]
    mt = FT[FT["Company"] == co].groupby("Fund")["trade_pp"].sum().sort_values()
    held_prev = f[(f["Company"] == co) & (f["Date"] == PREV)]["Fund"].nunique()
    held_now = f[(f["Company"] == co) & (f["Date"] == end)]["Fund"].nunique()
    html(C.kpi_row([
        C.kpi("Funds holding", f"{held_now}", f'<span class="{C.sign_cls(held_now - held_prev)}">{held_now - held_prev:+d}'
              f'</span> vs {C.mon(PREV)}'),
        shares_kpi(cur[cur["Company"] == co]),
        C.kpi("Net buying", C.pp(mt.sum()), f"{C.moved(SH.total(FT[FT['Company'] == co]['change'])).removeprefix(' · ') or 'no share count'} · {int((mt > 0).sum())} buying · {int((mt < 0).sum())} selling",
              cls=C.sign_cls(mt.sum())),
    ]))
    if len(o):
        raw("ownership", o.round(3), f"{TICKER_OF.get(co, 'stock')}_ownership.csv")
    pl_years_block(co)
    html(C.section("Dividends, splits and PL research", "corporate actions with dates, and PL's published notes on the name", shut=True))
    corp_actions(co)
    pl_public_block(co=co)
    html(C.section("News on this stock", f"every headline naming {short(co)}, grouped Monday to Sunday", shut=True))
    in_the_news(company=co)
    news_by_week(co)


def sector_model_block(sec):
    """The PL model's sector call(s) that map to this (pooled) sector."""
    if MODEL.empty or "pool" not in MODEL:
        return
    rows = MODEL[(MODEL["kind"] == "sector") & (MODEL["pool"] == sec)]
    if rows.empty:
        html(f'<div class="mblock"><div class="mb-k">PL Model Portfolio · {C.esc(MODEL_ASOF)}</div>'
             f'<div class="mb-out">{C.esc(sec)} is not a sector in the PL Model Portfolio (large-cap NIFTY 50 model).'
             '</div></div>')
        return
    for r in rows.itertuples(index=False):
        pages = model_pages(r.sector)
        names = MODEL[(MODEL["kind"] == "stock") & (MODEL["sector"] == r.sector)].sort_values("pl_wt", ascending=False)
        top = ", ".join(f"{short(c) if isinstance(c, str) else n} {w:.1f}%"
                        for c, n, w in zip(names["company"], names["name"], names["pl_wt"]))
        html(f'<div class="mblock"><div class="mb-k">PL Model Portfolio · {C.esc(r.sector)} · {C.esc(MODEL_ASOF)}</div>'
             f'<div class="mb-grid"><div><span>PL model</span><b>{r.pl_wt:.1f}%</b></div>'
             f'<div><span>NIFTY 50</span><b>{r.nifty_wt:.1f}%</b></div>'
             f'<div><span>Gap</span><b>{(r.pl_wt - r.nifty_wt) * 100:+,.0f} bps</b></div>'
             f'<div><span>PL stance</span><b>{C.esc(r.stance)}</b></div></div>'
             f'<div class="mb-sec">PL\'s names: {C.esc(top)}'
             + (f' · PL discusses it on p. {", ".join(map(str, pages))} of the PDF' if pages else "") + '</div></div>')


def val_cards(v):
    """Trailing (actual) and forward (PL estimate) multiples, each with its
    year read from the sheet, against the PL sub-sector median."""
    peers = val[val["pl_sector"] == v["pl_sector"]] if v is not None else pd.DataFrame()
    cards = []
    for key, pct in [("pe_trailing", False), ("pe_current", False), ("pb", False), ("pb_fwd", False),
                     ("ev_ebitda", False), ("ev_ebitda_fwd", False), ("roe_forward", True), ("eps_cagr", True)]:
        lab, kind = D.vlabel(key, with_kind=True)
        x = v[key] if v is not None and key in v else np.nan
        med = peers[key].median() if len(peers) and key in peers else np.nan
        shown = (f"{x:.1f}%" if pct else C.mult(x)) if C.nz(x) else "n/a"
        if not C.nz(x):
            sub = "not in PL coverage"
        elif C.nz(med) and not pct and x > 0 and med > 0:
            dlt = x / med - 1
            sub = (f'{kind} · <span class="{"up" if dlt < 0 else "dn"}">{dlt:+.0%}</span> vs median {C.mult(med)}')
        elif C.nz(med) and pct:
            sub = f'{kind} · median {med:.1f}%'
        else:
            sub = kind
        cards.append(C.kpi(lab, shown, sub, small=True))
    html(C.kpi_row(cards[:4]))
    html(C.kpi_row(cards[4:]))


def who_to_call_on_stock(co, v):
    """Every fund: what he has in this stock vs his index, and what to ask him."""
    rating = str(v["rating"]).upper() if v is not None and C.nz(v["rating"]) else ""
    rows = []
    for fd in D.active_funds(core, end):
        p = D.positions(core, fd, end, BENCH)
        r = p[p["Company"] == co] if len(p) else p
        fw = float(r["fund_wt"].sum()) if len(r) else 0.0
        bw = float(r["bench_wt"].sum()) if len(r) else 0.0
        x = S.ask_in(core, co, rating, {fd: (fw, bw)})
        rows.append((fd, core["fund_fm"].get(fd, ""), fw, bw, x["ask"], x["pos"],
                     n_words(SH.total(r["shares"]), fw, float(r["via_etf"].sum())).removeprefix(" · ") if fw > 0 else ""))
    df = pd.DataFrame(rows, columns=["Fund", "FM", "fw", "bw", "ask", "pos", "n"])
    df["order"] = df["ask"].map(S.ASK_ORDER).fillna(9)
    df = df.sort_values(["order", "fw"], ascending=[True, False])
    html(C.section("Who to call about this stock",
                   (f"PL says {C.esc(rating)} · " if rating else "not in PL coverage · ") + "each fund's position and the ask"))
    if not rating:
        html('<p class="note">No PL call on this stock, so there is nothing to ask.</p>')
    counts = df["ask"].value_counts()
    html(C.kpi_row([f'<div class="glass kpi" style="border-top:3px solid {ASK_INK.get(a, MUTED)}"><div class="l">{a}</div>'
                    f'<div class="v" style="color:{ASK_INK.get(a, MUTED)}">{int(counts.get(a, 0))}</div>'
                    f'<div class="s">funds</div></div>' for a in ["BUY", "ACCUMULATE", "HOLD", "REDUCE", "SELL", "AVOID"]
                    if counts.get(a, 0) or a in ("BUY", "HOLD", "SELL")]))
    lim = max(0.5, float((df["fw"] - df["bw"]).abs().max()))
    body = "".join(
        f'<tr><td><div class="cs-co">{C.esc(r.Fund)}</div><div class="cs-sub">{C.esc(r.FM)} · {C.esc(M.label(MAND[r.Fund]))} · vs {C.esc(D.bench_of(core, r.Fund, BENCH))}</div></td>'
        f'<td class="num">{r.fw:.2f}%<div class="cs-sub">{r.n}</div></td><td class="num">{r.bw:.2f}%</td><td>{_gapbar(r.fw - r.bw, lim)}</td>'
        f'<td><span class="ask {ASK_STYLE.get(r.ask, ASK_STYLE[""])[0]}">{ASK_STYLE.get(r.ask, ASK_STYLE[""])[1]}</span>'
        f'<div class="cs-sub">{C.esc(r.pos)}</div></td></tr>' for r in df.itertuples(index=False))
    html(f'<div class="lux-wrap cs-wrap"><table class="lux cs"><thead><tr><th>Fund · manager</th><th class="num">Fund</th>'
         f'<th class="num">Its benchmark</th><th>vs index</th><th>What to ask</th></tr></thead><tbody>{body}</tbody></table></div>')
    acts = df[df["ask"].isin(["BUY", "ACCUMULATE", "REDUCE", "SELL"])]
    nav_pills("dd_call", [(f"{r.Fund} · {r.ask}", "Explorer", "fund", r.Fund) for r in acts.head(10).itertuples(index=False)],
              label="Open their call sheet")


def sector_view():
    if ss.sector not in ALL_SECTORS:
        ss.sector = "Financials" if "Financials" in ALL_SECTORS else ALL_SECTORS[0]
    c1, _ = st.columns([2, 4])
    with c1:
        bind("sector")
        st.selectbox("Sector · type to search", ALL_SECTORS, key="w_sector", on_change=unbind, args=("sector",),
                     format_func=lambda x: x + ("" if x in SECTORS else f"  ·  no {HS} holdings"))
    sec = ss.sector
    if sec not in SECTORS:
        crumbs("Command Centre", "Deep-Dive", sec)
        html(C.page_header(sec, "", f"no {HOUSE} fund or workbook index holds this sector · listed companies only"))
        universe_table(sec, f"sv_{sec}")
        return
    crumbs("Command Centre", "Deep-Dive", sec)
    lines, idx = D.sector_lines(core, sec, start, end)
    own = _sector_own(sec, end, BENCH)
    html(C.page_header(sec, "", (f"judged against {C.esc(idx)}" if idx else
                                 "no sector index in the data · shown against NIFTY 50")))

    ft = FT[FT["Sector"] == sec]
    n_ow = int((own["active"] > 0.1).sum()) if len(own) else 0
    n_uw = int((own["active"] < -0.1).sum()) if len(own) else 0
    gap = None
    if len(lines) > 1 and idx and idx in lines:
        gap = lines[f"{HOUSE} holdings"].iloc[-1] - lines[idx].iloc[-1]
    html(C.kpi_row([
        C.kpi("Avg weight", C.pct(own["fund_wt"].mean()) if len(own) else "n/a", "across funds"),
        C.kpi("Stocks held", f"{_current_book()[0].query('Sector == @sec')['Company'].nunique()}", f"different names · {own['stocks'].mean():.0f} in the average fund" if len(own) else ""),
        C.kpi("Over / under index", f"{n_ow} / {n_uw}", "funds overweight / underweight"),
        C.kpi("Net buying", C.pp(ft["trade_pp"].sum() / max(1, FT["Fund"].nunique())),
              f"average per fund · {FLOW_LABEL}", cls=C.sign_cls(ft["trade_pp"].sum())),
        C.kpi("Their picks vs index", C.pp(gap, 1) if gap is not None and C.nz(gap) else "n/a",
              f"₹100 gap since {C.mon(lines['Date'].iloc[0])}" if len(lines) else "", cls=C.sign_cls(gap)),
    ]))
    sector_model_block(sec)

    html(C.section("Sector vs market", "₹100 at the start of the window"))
    if len(lines) > 1:
        fig = pgo.Figure()
        for name, ln in [(D.DEFAULT_BENCH, dict(color=BLUE, width=2, dash="dot")),
                         (idx, dict(color="rgba(15,27,45,.75)", width=2)),
                         (f"{HOUSE} holdings", dict(color=GOLD, width=3.5))]:
            if name and name in lines:
                fig.add_scatter(x=lines["Date"], y=lines[name], name=name, mode="lines",
                                line=dict(shape="spline", **ln), hovertemplate="%{y:.1f}<extra>" + name + "</extra>")
        fig.add_hline(y=100, line=dict(color="rgba(15,27,45,.12)", width=1))
        T.polish(fig, height=400)
        fig.update_layout(hovermode="x unified")
        chart(fig)

    html(C.section("Who is over / under the sector", "fund weight minus its benchmark's weight · click a bar"))
    if len(own):
        o = own.sort_values("active")
        fig = pgo.Figure(pgo.Bar(
            y=o["Fund"], x=o["active"] * 100, orientation="h",
            marker=dict(color=[GOLD if a > 0 else "rgba(200,55,61,.85)" for a in o["active"]], line_width=0),
            hovertext=[f"<b>{r.Fund}</b> · {r.FM}<br>Fund {r.fund_wt:.2f}% in {r.stocks} stocks · {r.bench} {r.bench_wt:.2f}%"
                       f"<br>Gap {(r.active) * 100:+,.0f} bps" for r in o.itertuples(index=False)], hoverinfo="text",
            text=[C.pp(a) for a in o["active"]], textposition="outside", textfont=dict(size=11, color=MUTED),
            cliponaxis=False))
        fig.update_xaxes(showticklabels=False, range=_padded(fig))
        T.zero_line(T.polish(fig, height=max(320, 26 * len(o)), legend=False))

        def _on_sown():
            pt = _points("sown")
            if pt and pt[0].get("y") in core["fund_fm"]:
                go("Manager X-Ray", "fund", pt[0]["y"])

        chart(fig, key="sown", on_select=_on_sown)

    html(C.section("PL calls on the book", f"every PL-rated {sec} name · fund-house average vs index · what to ask"))
    call_sheet_ui(D.active_funds(core, end), "sec_cs", "the fund house", sector=sec)

    comp, _ = _composition(start, end, LENS, BENCH)
    top = comp[comp["Sector"] == sec].sort_values("Weight", ascending=False).head(14)
    nav_pills("sec_stocks", [(f"{short(r.Company)} · {r.Weight:.2f}%{n_words(r.shares)} · {(r.avg_pp) * 100:+,.0f} bps", "Deep-Dive", "stock", r.Company)
                             for r in top.itertuples(index=False)], label="Biggest names · avg weight · shares held by all funds · net buying")
    if len(own):
        mg = own.groupby("FM")["active"].mean().sort_values()
        nav_pills("sec_mgrs", [(f"{m} · {(a) * 100:+,.0f} bps", "Manager X-Ray", "manager", m) for m, a in mg.items()],
                  label="Managers · average gap to the index in this sector")
        raw("sector ownership", own.round(3), f"{sec}_ownership.csv")
    universe_table(sec, f"sv_{sec}")
    html(C.section("News and PL research on this sector", "headlines tied to it, and PL's published notes", shut=True))
    in_the_news(sector=sec)
    pl_public_block(sector=sec)


# ═════════════════════════════════════════════════════════════════════════════
#  COMPARE — two side by side, on one scale
# ═════════════════════════════════════════════════════════════════════════════
CMP_LEVEL = {"Managers": "fm", "Funds": "fund", "Sectors": "sector", "Stocks": "stock"}


def _cmp_options(mode):
    if mode == "Managers":
        return MANAGERS
    if mode == "Funds":
        return D.active_funds(core, end)
    if mode == "Sectors":
        return SECTORS
    cur, _ = _current_book()
    return sorted(cur["Company"].unique())


def _cmp_cards(mode, name):
    """Equal KPI cards for one side: return, vs benchmark, buying, and the call."""
    level = CMP_LEVEL[mode]
    dates, lines = _x_series(level, name)
    lines = {k: np.asarray(v, dtype=float) for k, v in lines.items()}
    first = list(lines.values())[0] if lines else np.array([])
    perf = first[-1] - 100 if len(first) and C.nz(first[-1]) else np.nan
    rel = first[-1] - list(lines.values())[-1][-1] if len(lines) > 1 and C.nz(perf) else np.nan
    col = {"fm": "FM", "fund": "Fund", "sector": "Sector", "stock": "Company"}[level]
    g = FT[FT[col] == name]
    nf = max(1, g["Fund"].nunique()) if level in ("sector", "stock") else max(1, FT[FT[col] == name]["Fund"].nunique())
    tr = g["trade_pp"].sum() / nf if len(g) else 0.0
    cards = [C.kpi("Return", f"{perf:+.1f}%" if C.nz(perf) else "n/a", f"{C.mon(start)} – {C.mon(end)}", cls=C.sign_cls(perf)),
             C.kpi("vs benchmark", f"{(rel) * 100:+,.0f} bps" if C.nz(rel) else "n/a",
                   C.esc(bench_mix([name] if level == "fund" else _funds_of(name))) if level in ("fund", "fm")
                   else C.esc(list(lines)[-1]) if len(lines) > 1 else "", cls=C.sign_cls(rel)),
             C.kpi("Net buying", _flow_txt(tr), FLOW_LABEL, cls="up" if tr > 0.005 else "dn" if tr < -0.005 else "")]
    if level == "stock":
        rt, up = _pl_calls().get(name, ("", np.nan))
        cards.append(shares_kpi(_current_book()[0].query("Company == @name")))
        cards.append(C.kpi("PL call", rt or "n/a", f"{up:+.0f}% upside" if C.nz(up) else "not covered",
                           cls="up" if rt in C.POSITIVE else "dn" if rt in C.NEGATIVE else "gd"))
    elif level in ("fm", "fund"):
        sk = SKILL[SKILL[col] == name]
        q = D.quadrant(sk["active_share"].mean(), sk["excess_pp"].mean(), SPLIT)[0] if len(sk) else "n/a"
        cards.append(C.kpi("Stocks held", f"{_current_book()[0].query(col + ' == @name')['Company'].nunique()}", "different names"))
        cards.append(C.kpi("Quadrant", q, f"active share {sk['active_share'].mean():.0f}%" if len(sk) else "",
                           cls="gd", small=True))
        labs = [M.label(MAND[name])] if level == "fund" else list(M.groups({f: MAND[f] for f in _funds_of(name)}))
        cards.append(C.kpi("Mandate", C.esc(labs[0]) if len(labs) == 1 else f"{len(labs)} mandates",
                           C.esc(", ".join(labs)) if len(labs) > 1 else C.esc(MAND[name]["allowedUniverse"]) if level == "fund" else "", small=True))
    else:
        own = _sector_own(name, end, BENCH)
        cards.append(C.kpi("Stocks held", f"{_current_book()[0].query('Sector == @name')['Company'].nunique()}", "different names"))
        cards.append(C.kpi("Funds over index", f"{int((own['active'] > 0.1).sum())} / {len(own)}" if len(own) else "n/a",
                           "overweight / holding"))
    return dates, lines, perf, cards


def page_compare():
    crumbs("Command Centre", "Compare")
    html(C.page_header("Compare", "side by side", f"₹100 at the start of {C.mon(start)} – {C.mon(end)} · "
                                                  "both charts on the same scale"))
    if ss.cmp_mode not in CMP_LEVEL:
        ss.cmp_mode = "Funds"
    bind("cmp_mode")
    st.segmented_control("Compare", list(CMP_LEVEL), key="w_cmp_mode", on_change=unbind, args=("cmp_mode",),
                         label_visibility="collapsed")
    mode = ss.cmp_mode
    opts = _cmp_options(mode)
    if len(opts) < 2:
        html(f'<p class="note">{HOUSE} has only one of these on file, so there is nothing to set beside it. Pick another kind above.</p>')
        return
    ka, kb = f"cmp_{CMP_LEVEL[mode]}_a", f"cmp_{CMP_LEVEL[mode]}_b"
    seed = {"Funds": (ss.get("cmp_a"), None), "Stocks": (ss.get("cmp_sa"), ss.get("cmp_sb"))}.get(mode, (None, None))
    ss.setdefault(ka, seed[0]); ss.setdefault(kb, seed[1])
    if ss[ka] not in opts:
        ss[ka] = opts[0]
    if ss[kb] not in opts or ss[kb] == ss[ka]:
        ss[kb] = next(o for o in opts if o != ss[ka])

    fmt = {"Stocks": stock_label, "Managers": fm_label, "Funds": lambda f: fund_label(f, True)}.get(mode, lambda x: x)
    sides = []
    cols = st.columns(2, gap="large")
    for col, k, tag in zip(cols, [ka, kb], ["A", "B"]):
        with col:
            html(f'<p class="pill-k">{tag}</p>')
            bind(k)
            st.selectbox(tag, opts, key=f"w_{k}", on_change=unbind, args=(k,), format_func=fmt,
                         label_visibility="collapsed")
            dates, lines, perf, cards = _cmp_cards(mode, ss[k])
            html(C.kpi_row(cards))
            sides.append((ss[k], dates, lines, perf))

    allv = [x for _, _, ln, _ in sides for v in ln.values() for x in v if C.nz(x)]
    if not allv:
        html('<p class="note">No priced periods in this window.</p>')
        return
    lo, hi = min(allv), max(allv)
    pad = (hi - lo) * 0.08 or 2
    cols = st.columns(2, gap="large")
    for col, (name, dates, lines, _) in zip(cols, sides):
        with col:
            fig = pgo.Figure()
            pal = [GOLD, "rgba(15,27,45,.75)", BLUE]
            for i, (lab, v) in enumerate(lines.items()):
                fig.add_scatter(x=dates, y=v, name=str(lab), mode="lines",
                                line=dict(shape="spline", color=pal[min(i, 2)], width=3.2 if i == 0 else 2,
                                          dash=None if i < 2 else "dot"),
                                hovertemplate="₹%{y:.1f}<extra>" + str(lab) + "</extra>")
            fig.add_hline(y=100, line=dict(color="rgba(15,27,45,.12)", width=1))
            fig.update_yaxes(range=[lo - pad, hi + pad], tickprefix="₹")
            T.polish(fig, height=380)
            fig.update_layout(hovermode="x unified", legend=dict(orientation="h", y=-0.22, x=0.5, xanchor="center"))
            chart(fig)
    (na, _, _, pa), (nb, _, _, pb) = sides
    if mode == "Funds" and M.label(MAND[na]) != M.label(MAND[nb]):
        html(f'<div class="note">Different mandates: {C.esc(na)} is {C.esc(M.label(MAND[na]))}, {C.esc(nb)} is {C.esc(M.label(MAND[nb]))}. '
             'Part of the gap is the mandate, not the manager.</div>')
    if C.nz(pa) and C.nz(pb):
        lead, lag = (na, nb) if pa >= pb else (nb, na)
        html(f'<div class="glass" style="text-align:center;margin-top:8px"><span class="gd" style="font-family:Playfair Display;'
             f'font-size:1.2rem">{C.esc(fmt(lead))}</span> beat {C.esc(fmt(lag))} by <b>{(abs(pa - pb)) * 100:,.0f} bps</b> '
             f'({max(pa, pb):+.1f}% vs {min(pa, pb):+.1f}%) over {C.mon(start)} – {C.mon(end)}</div>')
    level = CMP_LEVEL[mode]
    with st.container(horizontal=True):
        for nm in (na, nb):
            st.button(f"Explore {fmt(nm)} →", key=f"cmp_x_{nm}", on_click=go, args=("Explorer",
                      {"fm": "manager", "fund": "fund", "sector": "sector", "stock": "stock"}[level], nm))


# ═════════════════════════════════════════════════════════════════════════════
#  VALUATION MATRIX
# ═════════════════════════════════════════════════════════════════════════════
# Every per-year metric in pl_coverage.csv: (prefix, label, unit)
PL_YEAR_METRICS = [("revenue", "Revenue", "₹ mn"), ("ebitda", "EBITDA", "₹ mn"), ("pat", "PAT", "₹ mn"),
                   ("eps", "EPS", "₹"), ("eps_growth", "EPS growth", "%"), ("bv", "Book value / share", "₹"),
                   ("roe", "ROE", "%"), ("roce", "ROCE", "%"), ("pe", "P/E", "x"), ("pbv", "P/BV", "x"),
                   ("ev_ebitda", "EV/EBITDA", "x"), ("ev_sales", "EV/Sales", "x"), ("ev", "EV", "₹ mn"),
                   ("mcap", "Market cap", "₹ bn")]


@st.cache_data(show_spinner=False)
def _coverage(key="v1"):
    cov = E.load_coverage()
    return cov.set_index("ticker").copy() if len(cov) and "ticker" in cov else pd.DataFrame()


def _cov_years(cov):
    return sorted({int(c.rsplit("_", 1)[1]) for c in cov.columns if re.fullmatch(r"[a-z_]+_20\d\d", c)})


def pl_years_block(co):
    """Every PL number for one company, every year in the sheet (FY24A … FY29E), as a table and a chart."""
    cov = _coverage()
    bb = BB.get(co)
    if cov.empty or not bb or bb not in cov.index:
        return
    r = cov.loc[bb]
    yrs = _cov_years(cov)
    tags = [D.fy_tag(y, SHEET_DATE) for y in yrs]
    rows = []
    for pre, lab, unit in PL_YEAR_METRICS:
        vals = [r.get(f"{pre}_{y}") for y in yrs]
        if all(pd.isna(v) for v in vals):
            continue
        rows.append([f"{lab} ({unit})"] + [float(v) if pd.notna(v) else np.nan for v in vals])
    t = pd.DataFrame(rows, columns=["Metric"] + tags)
    html(C.section("PL numbers, every year", f"{short(co)} · {tags[0]} to {tags[-1]} · A = reported, "
                                             f"E = PL estimate · straight from the PL coverage sheet of {SHEET_DATE:%d %b %Y}"))
    eps = [r.get(f"eps_{y}") for y in yrs]
    pe = [r.get(f"pe_{y}") for y in yrs]
    fig = pgo.Figure()
    fig.add_bar(x=tags, y=eps, name="EPS (₹)", marker_color=[T.GOLD_FILL if t_.endswith("E") else NAVY for t_ in tags],
                opacity=.85, hovertemplate="%{x}: EPS ₹%{y:,.1f}<extra></extra>")
    fig.add_scatter(x=tags, y=pe, name="P/E (x)", yaxis="y2", mode="lines+markers+text",
                    text=[f"{v:.1f}x" if pd.notna(v) and v > 0 else "" for v in pe], textposition="top center",
                    line=dict(color=INK, width=2.5, shape="spline"), hovertemplate="%{x}: P/E %{y:.1f}x<extra></extra>")
    fig.update_layout(yaxis=dict(tickprefix="₹"), yaxis2=dict(overlaying="y", side="right", ticksuffix="x", showgrid=False))
    T.polish(fig, height=330, title="EPS (navy = reported, bronze = PL estimate) and the P/E it implies at today's price")
    chart(fig, key=f"plyrs_{bb}", table=t)
    perf = [(lab, r.get(c)) for lab, c in [("1M", "abs_1m"), ("3M", "abs_3m"), ("6M", "abs_6m"), ("12M", "abs_12m")]]
    rel = [(lab, r.get(c)) for lab, c in [("1M", "rel_1m"), ("3M", "rel_3m"), ("6M", "rel_6m"), ("12M", "rel_12m")]]
    html('<div class="perf-row">' + "".join(
        f'<div><span>{lab}</span><b class="{C.sign_cls(a)}">{a:+.1f}%</b><em class="{C.sign_cls(b)}">'
        f'{b:+.1f}% vs index</em></div>' for (lab, a), (_, b) in zip(perf, rel) if pd.notna(a) and pd.notna(b))
         + f'<div><span>Shares out</span><b>{r.get("shares_os", float("nan")):,.1f} mn</b><em>PL sheet</em></div></div>')


def valuation_by_year():
    """One metric, every company, every year: the whole per-year part of the PL sheet."""
    cov = _coverage()
    if cov.empty:
        return
    yrs = _cov_years(cov)
    html(C.section("Every year, every name", "pick a metric · FY24A to FY29E for every PL-covered company · "
                                             "straight from the PL coverage sheet"))
    labs = {lab: (pre, unit) for pre, lab, unit in PL_YEAR_METRICS}
    c1, c2 = st.columns([3, 2])
    with c1:
        ss.setdefault("vy_metric", "P/E")
        st.pills("Metric", list(labs), key="vy_metric", label_visibility="collapsed")
    with c2:
        qy = st.text_input("Find a company", key="vy_q", placeholder="company or ticker", label_visibility="collapsed")
    pre, unit = labs[ss.get("vy_metric") or "P/E"]
    t = pd.DataFrame({"Company": cov["company"], "Ticker": cov.index, "PL sector": cov["pl_sector"],
                      "Rating": cov["rating"]})
    for y in yrs:
        if f"{pre}_{y}" in cov:
            t[D.fy_tag(y, SHEET_DATE)] = pd.to_numeric(cov[f"{pre}_{y}"], errors="coerce").values
    if qy:
        t = t[t["Company"].str.contains(qy, case=False, na=False) | t["Ticker"].astype(str).str.contains(qy, case=False)]
    yc = [c for c in t.columns if c.startswith("FY")]
    fmt = "{:,.0f}" if unit in ("₹ mn", "₹ bn") else "{:,.1f}"
    st.dataframe(t.reset_index(drop=True).style.format({c: fmt for c in yc}, na_rep="—"),
                 hide_index=True, width="stretch", height=520)
    html(f'<p class="note">{ss.get("vy_metric")} in {unit} · {len(t)} companies · A = reported, E = PL estimate · '
         'click a column header to sort.</p>')
    full = cov.reset_index()
    ED.download("Download the whole PL sheet (all {} columns)".format(full.shape[1]),
                       full.to_csv(index=False).encode(), "pl_coverage_full.csv", key="dl_cov_full")


def forward_everyone(cur):
    """Forward P/E of every NSE-listed company: PL's where PL covers it, consensus for the rest."""
    if FWD.empty:
        return
    html(C.section("Forward valuation, every stock", "PL estimate where PL covers it, analyst consensus for the rest"))
    n_f = cur.groupby("Company")["Fund"].nunique()
    rows = []
    for r in UNIV.itertuples(index=False):
        co = r.house_co or f"NSE:{r.symbol}"
        f = fwd_for(co)
        if f:
            rows.append((r.company, r.symbol, r.sector, f["pe"], f["who"] if f["pe"] else "", f["ttm"], f["pb"], f["ev"], f["n"], int(n_f.get(co, 0))))
    t = pd.DataFrame(rows, columns=["Company", "NSE", "Sector", "Forward P/E", "Estimate by", "Trailing P/E", "P/B", "EV/EBITDA", "Analysts", "Funds holding"])
    c = st.columns([2, 2, 2], gap="medium", vertical_alignment="bottom")
    q = c[0].text_input("Search", placeholder="company or NSE symbol", key="fw_q")
    sec = c[1].multiselect("Sector", sorted(t["Sector"].dropna().unique()), key="fw_sec")
    show = c[2].segmented_control("Show", ["All", "Held here", "With an estimate"], default="With an estimate", key="fw_show")
    if q:
        t = t[t["Company"].str.contains(q, case=False, regex=False) | t["NSE"].str.contains(q, case=False, regex=False)]
    if sec:
        t = t[t["Sector"].isin(sec)]
    if not q and show == "Held here":
        t = t[t["Funds holding"] > 0]
    elif not q and show == "With an estimate":
        t = t[t["Forward P/E"].notna()]
    num = st.column_config.NumberColumn
    st.dataframe(t.sort_values(["Funds holding", "Company"], ascending=[False, True]), hide_index=True, width="stretch", height=460,
                 column_config={k: num(format="%.1fx") for k in ("Forward P/E", "Trailing P/E", "P/B", "EV/EBITDA")} | {"Analysts": num(format="%d")})
    html(f'<p class="note">{len(t)} companies shown. Estimate by PL = {D.vlabel("pe_current")} from the coverage sheet; Consensus = Yahoo Finance, '
         f'next fiscal year, read on {pd.Timestamp(FWD["as_of"].max()):%d %b %Y}. A blank forward P/E means no analyst publishes an estimate, '
         'or the published one did not match price ÷ EPS and was dropped. EV/EBITDA and P/B are PL forward figures only on PL rows.</p>')


def bse500_universe():
    """All 500 BSE 500 names, whether or not ICICI holds them or PL covers them."""
    u = D.universe(core)
    if u.empty:
        return
    cur, _ = _current_book()
    house = D.active_funds(core, end)
    n_f = cur.groupby("Company")["Fund"].nunique()
    avg_w = cur.groupby("Company")["fund_wt"].sum() / max(len(house), 1) if "fund_wt" in cur else \
        cur.groupby("Company")["Weight"].sum() / max(len(house), 1)
    u["Funds holding"] = u["Company"].map(n_f).fillna(0).astype(int)
    u[f"{HS} avg wt %"] = u["Company"].map(avg_w).fillna(0.0).round(2)
    v = [val_for(c) for c in u["Company"]]
    u["PL rating"] = [str(x["rating"]).upper() if x is not None and C.nz(x.get("rating")) else "not covered" for x in v]
    u["Upside %"] = [round(float(x["upside"]), 1) if x is not None and C.nz(x.get("upside")) else np.nan for x in v]
    u["Cap"] = u["Company"].map(core["caps"]).fillna("—")
    u["Status"] = np.select([(u["Funds holding"] > 0) & (u["PL rating"] != "not covered"), u["Funds holding"] > 0,
                             u["PL rating"] != "not covered"],
                            [f"{HS} holds · PL covers", f"{HS} holds · no PL call", f"PL covers · {HS} does not hold"],
                            "Neither")
    cnt = u["Status"].value_counts()
    html(C.section("The whole BSE 500", f"all {len(u)} constituents as of {pd.Timestamp(u['Date'].iloc[0]):%d %b %Y} "
                                        f"(latest BSE 500 weights in the {HS} workbook), held or not, covered or not"))
    html(C.kpi_row([C.kpi(k, f"{int(cnt.get(k, 0))}", f"{u.loc[u['Status'] == k, 'Weight'].sum():.1f}% of the index")
                    for k in [f"{HS} holds · PL covers", f"{HS} holds · no PL call", f"PL covers · {HS} does not hold",
                              "Neither"]]))
    col = {f"{HS} holds · PL covers": T.GOLD_FILL, f"{HS} holds · no PL call": NAVY,
           f"PL covers · {HS} does not hold": "#0E9384", "Neither": "#C9C1B4"}
    secs = u.groupby("Sector")["Weight"].sum()
    fig = pgo.Figure(pgo.Treemap(
        labels=list(secs.index) + [short(c) for c in u["Company"]],
        ids=list(secs.index) + list(u["Company"]),
        parents=[""] * len(secs) + list(u["Sector"]),
        values=list(secs.values) + list(u["Weight"]), branchvalues="total",
        marker=dict(colors=["#EDE7DC"] * len(secs) + [col[s_] for s_ in u["Status"]], line=dict(width=1, color="#FBF8F2")),
        customdata=[[""] * 3] * len(secs) + u[["Status", "PL rating", "Funds holding"]].astype(str).values.tolist(),
        hovertemplate="<b>%{label}</b><br>BSE 500 weight %{value:.2f}%<br>%{customdata[0]}<br>PL: %{customdata[1]}"
                      " · funds holding: %{customdata[2]}<extra></extra>",
        texttemplate="%{label}", textfont=dict(size=11)))
    T.polish(fig, height=620, title="Every BSE 500 name, sized by index weight · bronze = held & covered, navy = held only, "
                                    "teal = PL only, grey = neither", legend=False)
    fig.update_layout(margin=dict(l=4, r=4, t=48, b=4))
    pick = st.segmented_control("Show", ["All 500", "Neither", f"PL covers · {HS} does not hold", f"{HS} holds · no PL call"],
                                default="All 500", key="bse_show")
    t = u if pick in (None, "All 500") else u[u["Status"] == pick]
    t = t.sort_values("Weight", ascending=False).assign(Company=lambda d: d["Company"].map(short)) \
        .rename(columns={"Weight": "BSE 500 wt %"}).drop(columns=["Date"])
    chart(fig, key="bse500_map", table=t.reset_index(drop=True))
    ss["bse_open"] = None

    def _open():
        if ss.get("bse_open"):
            go("Deep-Dive", "stock", ss.bse_open)

    st.selectbox("Open any BSE 500 name in the Deep-Dive", sorted(u["Company"], key=lambda c: short(c).lower()),
                 index=None, key="bse_open", on_change=_open, format_func=stock_label, placeholder="Choose a company…")


def page_valuation():
    crumbs("Command Centre", "Valuation Matrix")
    html(C.page_header("Valuation", "Matrix", f"PL coverage sheet of {SHEET_DATE:%d %b %Y} · {len(val)} names · trailing = actual reported, forward = PL estimate · cheap or dear vs its PL sub-sector"))
    if val.empty:
        html('<p class="note">No valuation file found.</p>')
        return
    cur, _ = _current_book()
    held = cur.groupby("BB code").agg(funds=("Fund", "nunique"))
    v = val.copy()
    v["funds"] = v["BB code"].map(held["funds"]).fillna(0).astype(int)
    v["med"] = v["pl_sector"].map(SECTOR_MED)
    v["vs_med"] = v["pe_trailing"] / v["med"] - 1
    v["why"] = [D.why_line(r, r["med"])[0] for _, r in v.iterrows()]

    c = st.columns([2, 2, 2, 2, 1], gap="medium")
    secs = c[0].multiselect("Sector", sorted(v["pl_sector"].dropna().unique()))
    rts = c[1].multiselect("Rating", sorted(v["rating"].dropna().unique()))
    sort = c[2].selectbox("Sort by", [f"{D.vlabel('pe_trailing')} (low → high)", "Cheapest vs sub-sector",
                                      "Upside (high → low)", "Funds holding"])
    q = c[3].text_input("Search", placeholder="company or ticker")
    only = c[4].toggle("Held", value=False, help=f"Only names an {HOUSE} fund holds")
    if secs:
        v = v[v["pl_sector"].isin(secs)]
    if rts:
        v = v[v["rating"].isin(rts)]
    if only:
        v = v[v["funds"] > 0]
    if q:
        v = v[v["Company"].str.contains(q, case=False, na=False) | v["BB code"].str.contains(q, case=False, na=False)]
    key, asc = {f"{D.vlabel('pe_trailing')} (low → high)": ("pe_trailing", True), "Cheapest vs sub-sector": ("vs_med", True),
                "Upside (high → low)": ("upside", False), "Funds holding": ("funds", False)}[sort]
    v = v.sort_values(key, ascending=asc, na_position="last")

    # Open any held name in the Deep-Dive
    co_of_bb = {b: c for c, b in BB.items()}
    openable = [co_of_bb[b] for b in v["BB code"] if b in co_of_bb]
    if openable:
        ss["w_val_open"] = None

        def _open():
            if ss.get("w_val_open"):
                go("Deep-Dive", "stock", ss.w_val_open)

        st.selectbox("Open a held name in the Deep-Dive", openable, index=None, key="w_val_open",
                     on_change=_open, placeholder="Choose a company…", format_func=stock_label)

    rc = lambda x: (f"color:{GREEN};font-weight:600" if str(x).upper() in C.POSITIVE else
                    f"color:{RED};font-weight:600" if str(x).upper() in C.NEGATIVE else f"color:{GOLD}")
    html(f'<p class="note">{len(v)} names · <span class="up">green</span> = cheaper than its PL sub-sector median, '
         '<span class="dn">red</span> = dearer · the grey line under each name is hard numbers only</p>')
    html('<p class="note">Where each column comes from: rating, upside, every P/E, P/B, EV/EBITDA and ROE '
         + src("pl") + ' as published · the sub-sector median and "vs sub-sector" ' + src("calc")
         + ': the median trailing P/E of every PL-covered name in the same PL sub-sector, worked out here, so '
         '"cheaper" or "dearer" is our comparison, not a PL statement · Funds ' + src("book") + '</p>')
    tip = lambda col: f"{D.vlabel(col, True)[1].capitalize()} · column {col} of pl_coverage.csv"
    html(C.lux_table(v, [
        ("Company", "Company"), ("PL rating", "rating"), ("Upside", "upside", "TP ÷ CMP − 1, from the PL sheet"),
        (D.vlabel("pe_trailing"), "pe_trailing", tip("pe_trailing")),
        ("vs sub-sector", "vs_med", f"{D.vlabel('pe_trailing')} vs the median of the same PL sub-sector · our calc from the PL sheet, not a PL figure"),
        (D.vlabel("pe_current"), "pe_current", tip("pe_current")),
        (D.vlabel("pb"), "pb", tip("pb")), (D.vlabel("ev_ebitda_fwd"), "ev_ebitda_fwd", tip("ev_ebitda_fwd")),
        (D.vlabel("roe_forward"), "roe_forward", tip("roe_forward")), ("Funds holding", "funds", f"{HOUSE} funds holding it now"),
    ], fmt={
        "Company": lambda x, r: f'{C.esc(x)}<small>{C.esc(r["pl_sector"])} · {C.esc(r["why"])}</small>',
        "rating": lambda x, r: C.rating_badge(x).replace("PL ", ""),
        "upside": lambda x, r: f"{x:+.1f}%" if C.nz(x) else "n/a",
        "pe_trailing": lambda x, r: C.mult(x), "vs_med": lambda x, r: f"{x:+.0%}" if C.nz(x) else "n/a",
        "pe_current": lambda x, r: "loss" if C.nz(x) and x < 0 else C.mult(x), "pb": lambda x, r: C.mult(x), "ev_ebitda_fwd": lambda x, r: C.mult(x),
        "roe_forward": lambda x, r: f"{x:.1f}%" if C.nz(x) else "n/a",
        "funds": lambda x, r: str(x) if x else "—",
    }, css={
        "rating": lambda x, r: "",
        "upside": lambda x, r: f"color:{GREEN}" if C.nz(x) and x > 0 else f"color:{RED}" if C.nz(x) else "",
        "pe_trailing": lambda x, r: C.pe_vs_median_style(r["vs_med"]),
        "vs_med": lambda x, r: C.pe_vs_median_style(x),
    }))
    raw("full valuation sheet", v.drop(columns=["why"]), "pl_valuation_matrix.csv")
    forward_everyone(cur)
    valuation_by_year()
    bse500_universe()


# ═════════════════════════════════════════════════════════════════════════════
#  DATA MANAGER
# ═════════════════════════════════════════════════════════════════════════════
def checked_returns():
    """assets/verification.csv (scripts/verify.py): our figures beside AMFI's official ones, for this house."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "verification.csv")
    v = pd.read_csv(path) if os.path.exists(path) else pd.DataFrame(columns=["House", "Index_AMFI"])
    v = v[(v["House"] == PROVIDER) & v["Index_AMFI"].notna()]
    if v.empty:
        return
    ix = v[v["Kind"] == "exact"].drop_duplicates("Measured_vs")
    html(C.section("Checked against AMFI", f"one-year returns to {pd.Timestamp(v['To'].max()):%b %Y}: ours from holdings and closing prices, AMFI's as the houses report them"))
    gap, fund = (ix["Index_ours"] - ix["Index_AMFI"]).abs(), (v["Fund_ours"] - v["Fund_AMFI"])[v["Equity_pct"] > 85]
    html(C.kpi_row([C.kpi("Indices, typical gap", f"{gap.median():.2f} pp" if len(gap) else "—", f"{len(ix)} indices, widest {gap.max():.2f} pp" if len(gap) else "none to compare"),
                    C.kpi("Funds, typical gap", f"{fund.median():+.2f} pp" if len(fund) else "—", "ours are before fees and trades inside a month, so they run higher")]))
    pc = ["Benchmark, ours", "Benchmark, AMFI", "Fund, ours", "Fund, AMFI", "In Indian equity"]
    t = v[["Fund", "Benchmark", "Index_ours", "Index_AMFI", "Fund_ours", "Fund_AMFI", "Equity_pct"]].set_axis(["Fund", "Benchmark", *pc], axis=1)
    st.dataframe(t, hide_index=True, width="stretch", height=min(420, 38 + 35 * len(t)), column_config={k: st.column_config.NumberColumn(format="%.1f%%") for k in pc})


def opened(box, now):
    """The text a person started from when they opened this box: what others save while it is open is then kept, not wiped."""
    n = ss.setdefault(f"_{box}_n", 0)
    if f"{box}_txt{n}" not in ss:
        ss[f"_{box}_start"] = now
    return ss[f"_{box}_start"]


def closed(box):
    ss[f"_{box}_n"] += 1                                       # a new box with the file as it is now


def data_sources():
    """Benchmarks, aliases, the earnings calendar and the PL model: each
    shown with what did not match, so nothing is guessed silently."""
    # Benchmarks
    html(C.section("Benchmarks", "every fund's official benchmark, where that comes from, and the index weights it is measured against"))
    if BENCH != D.MANDATE:
        st.info(f"The sidebar override is on: every page now compares with {BENCH} instead of the official benchmarks below.")
    bm = pd.DataFrame([(f, core["fund_fm"].get(f, ""), b["name"], re.sub("^S&P Bse ", "BSE ", b["index"]), BKIND[b["kind"]], b["note"] or "", b["source"] + (f", {b['as_of']}" if b["as_of"] else ""))
                       for f in FUNDS for b in [core["bench"][f]]],
                      columns=["Fund", "Manager", "Official benchmark", "Measured against", "Which is", "Why", "Where the benchmark comes from"])
    st.dataframe(bm, hide_index=True, width="stretch", height=min(420, 38 + 35 * len(bm)))
    checked_returns()

    # Aliases
    html(C.section("Names & aliases", "assets/aliases.csv · kind, primary, aliases separated by | or /"))
    conf, unm = STOCK_IX["conflicts"], STOCK_IX["unmatched"]
    html(C.kpi_row([
        C.kpi("Searchable names", f"{len(STOCK_IX['lookup']):,}", "names, BB codes, tickers, NSE symbols, aliases"),
        C.kpi("Ambiguous", f"{len(conf)}", "an alias that fits two companies is not used" if conf else "none",
              cls="dn" if conf else ""),
        C.kpi("Your rows not matched", f"{len(unm)}", ", ".join(unm[:3]) if unm else "all matched",
              cls="dn" if unm else ""),
    ]))
    if conf:
        with st.expander(f"Ambiguous aliases ({len(conf)}): add a row to assets/aliases.csv to pick the winner"):
            st.dataframe(pd.DataFrame([(k, " | ".join(v)) for k, v in conf], columns=["Alias (normalised)", "Could mean"]),
                         hide_index=True, width="stretch")
    if ED.name() and os.path.exists(A.ALIAS_FILE):
        with st.expander("Edit assets/aliases.csv"):
            start = opened("alias", open(A.ALIAS_FILE, encoding="utf-8").read())
            txt = st.text_area("aliases.csv", start, height=220, label_visibility="collapsed", key=f"alias_txt{ss['_alias_n']}")
            if st.button("Save aliases", key="alias_save"):
                ss["_save_msgs"] = DS.save_text("assets/aliases.csv", txt, "data: update aliases", base=start) + [
                    ("info", "Restart the app (or clear the cache) for a changed alias to apply everywhere.")]
                closed("alias")
                st.rerun()

    # Earnings calendar
    html(C.section("Earnings calendar", "NSE's board-meeting calendar (automatic, every 3 hours) plus an optional "
                                        "earnings_calendar.csv · Ticker, Date, Quarter · feeds Result season"))
    cal, err = load_calendar()
    if err:
        st.error(f"earnings_calendar.csv could not be read: {err}")
    if cal is None and not W.ready(W.results_calendar, _held_symbols()):
        _calendar_loading()
    elif cal is None:
        html('<p class="note">NSE is unreachable and there is no calendar file. Upload one below.</p>')
    else:
        bad = cal[cal["problem"] != ""]
        n_nse = int((cal["src"] == "NSE").sum())
        html(C.kpi_row([C.kpi("From NSE", f"{n_nse}", f"results meetings for names {HS} holds"),
                        C.kpi("Rows", f"{len(cal)}"), C.kpi("Matched", f"{len(cal) - len(bad)}"),
                        C.kpi("Not matched", f"{len(bad)}", "listed below" if len(bad) else "none",
                              cls="dn" if len(bad) else "")]))
        if len(bad):
            st.dataframe(bad[["Ticker", "Date", "Quarter", "problem"]], hide_index=True, width="stretch")
    upc = st.file_uploader("Upload earnings_calendar.csv", type=["csv"], key="cal_up") if ED.name() else None
    if upc is not None and st.button("Save calendar", key="cal_save", type="primary"):
        V.keep("calendar", [(upc.name, upc.getvalue())])
        ss["_save_msgs"] = DS.save_text("earnings_calendar.csv", upc.getvalue().decode("utf-8-sig"),
                                        "data: earnings calendar", merge=DS.last_wins)
        _calendar.clear()
        st.rerun()

    research_ui()

    # PL model portfolio
    html(C.section("PL model portfolio", "parsed from PL's India Strategy PDF · assets/pl_model_portfolio.csv"))
    if MODEL.empty:
        html('<p class="note">No model portfolio yet. Put PL\'s India Strategy PDF in the app folder and press '
             '<b>Re-read the PDF</b>.</p>')
    else:
        chk = MP.checks(MODEL)
        stocks = MODEL[MODEL["kind"] == "stock"]
        html(C.kpi_row([
            C.kpi("As of", C.esc(MODEL_ASOF), C.esc(str(MODEL["source"].iloc[0])), small=True),
            C.kpi("Stocks", f"{len(stocks)}", f"{int(stocks['company'].notna().sum())} matched to our names"),
            C.kpi("Sectors", f"{int((MODEL['kind'] == 'sector').sum())}",
                  f"PL weights add to {MODEL.loc[MODEL['kind'] == 'sector', 'pl_wt'].sum():.1f}%"),
        ]))
        for lvl, msg in chk:
            html(f'<p class="note">{"✓" if lvl == "ok" else "⚠"} {C.esc(msg)}</p>')
        miss = stocks[stocks["company"].isna()]
        if len(miss):
            html('<p class="note">Not matched (add to assets/aliases.csv): ' + C.esc(", ".join(miss["name"])) + '</p>')
        raw("model portfolio rows", MODEL.drop(columns=["source"]))
    if ED.name() and st.button("Re-read the PDF", key="mp_reread"):
        try:
            _df, _chk, txt = MP.build()
            ss["_save_msgs"] = DS.save_text("assets/pl_model_portfolio.csv", txt, "data: PL model portfolio", merge=DS.last_wins)
            _model.clear()
        except Exception as e:
            ss["_save_msgs"] = [("err", f"Could not read the PDF: {e}")]
        st.rerun()


def _report_names():
    """What to look for on a report's first page, per company."""
    out = {}
    for co in core["sector_all"]:
        bb = BB.get(co) or ""
        out[co] = [short(co), bb.replace(" IN", "") if len(bb.replace(" IN", "")) >= 4 else "",
                   (W.symbol_for(bb) or "").replace(".NS", "")]
    return out


def research_ui():
    """PL equity reports: read page 1, a person checks the fields, then save."""
    if ED.name() and st.button("＋  Add a rating update by hand", key="data_add_rating", type="primary"):
        rating_dialog()
    html(C.section("PL equity reports", "update the talking points from new PL company reports · reviewed by you "
                                        "before anything is saved · assets/research_notes.csv"))
    notes = RS.load_notes()
    pend = RS.pending_files(notes)
    html(C.kpi_row([
        C.kpi("Reports saved", f"{len(notes)}", f"{notes['company'].nunique() if len(notes) else 0} companies"),
        C.kpi("Waiting in reports/", f"{len(pend)}", "PDFs not yet reviewed" if pend else "none", cls="gd" if pend else ""),
        C.kpi("In use", "Yes" if ss.get("use_reports", True) else "No", "switch under Advanced in the sidebar",
              small=True),
    ]))
    if not ED.name():
        if len(notes):
            show = notes.sort_values("added", ascending=False)
            st.dataframe(show.assign(company=show["company"].map(short)), hide_index=True, width="stretch", height=min(320, 38 + 35 * len(show)))
        return
    ups = st.file_uploader("Upload PL company reports (PDF)", type=["pdf"], accept_multiple_files=True, key="rep_up")
    if ups:
        os.makedirs(RS.REPORTS_DIR, exist_ok=True)
        for u in ups:
            with open(os.path.join(RS.REPORTS_DIR, os.path.basename(u.name)), "wb") as fh:
                fh.write(u.getvalue())
        if DS.LIVE and ss.get("_rep_kept") != [u.file_id for u in ups]:      # once per upload, not on every click
            try:
                V.state([os.path.relpath(os.path.join(RS.REPORTS_DIR, os.path.basename(u.name)), RS.HERE).replace(os.sep, "/") for u in ups], "PL reports")
                ss["_rep_kept"] = [u.file_id for u in ups]
            except Exception as e:  # noqa: BLE001
                st.warning(f"These PDFs are not stored for good yet: {e}. Keep the files.")
        pend = RS.pending_files(notes)
    src = st.selectbox("Report to review", pend + ["(enter a note by hand)"], key="rep_pick")
    found, msgs = {}, []
    if src != "(enter a note by hand)":
        try:
            with open(os.path.join(RS.REPORTS_DIR, src), "rb") as fh:
                found, msgs = RS.extract(fh.read(), _report_names())
        except Exception as e:
            msgs = [f"Could not read the PDF: {e}. Fill the fields in by hand."]
        for m in msgs:
            html(f'<p class="note">· {C.esc(m)}</p>')
    universe = sorted(core["sector_all"], key=lambda c: short(c).lower())
    with st.form(f"rep_form_{src}"):
        c1, c2, c3 = st.columns([3, 2, 2])
        co = c1.selectbox("Company", universe, format_func=stock_label,
                          index=universe.index(found["company"]) if found.get("company") in universe else None,
                          placeholder="Pick the company")
        rating = c2.selectbox("PL rating", ["", *RS.RATINGS],
                              index=(["", *RS.RATINGS].index(found["rating"]) if found.get("rating") in RS.RATINGS else 0))
        date = c3.text_input("Report date (YYYY-MM-DD)", found.get("date", ""))
        c4, c5 = st.columns(2)
        tp = c4.number_input("Target price ₹", min_value=0.0, value=float(found.get("tp") or 0.0), step=1.0)
        cmp_ = c5.number_input("CMP in the report ₹ (0 = use the PL sheet's)", min_value=0.0,
                               value=float(found.get("cmp") or 0.0), step=1.0)
        head = st.text_area("Headline, word for word from the report", found.get("headline", ""), height=80)
        ok = st.form_submit_button("Save this report", type="primary")
    if ok:
        if not co or not rating:
            st.error("Pick the company and the rating before saving.")
        else:
            row = dict(company=co, bb=BB.get(co, ""), date=date.strip(), rating=rating, tp=f"{tp:g}" if tp else "",
                       cmp=f"{cmp_:g}" if cmp_ else "", headline=head.strip(),
                       source="" if src == "(enter a note by hand)" else src,
                       added=pd.Timestamp.now(tz="Asia/Kolkata").strftime("%Y-%m-%d %H:%M"))
            with DS.ALONE:
                ss["_save_msgs"] = DS.save_text("assets/research_notes.csv", RS.notes_csv(RS.load_notes(), row),
                                                f"data: PL report note for {short(co)}")
            _reports.clear()
            st.rerun()
    if len(notes):
        show = notes.sort_values("added", ascending=False)
        st.dataframe(show.assign(company=show["company"].map(short)), hide_index=True, width="stretch",
                     height=min(320, 38 + 35 * len(show)))
        with st.expander("Edit or delete saved reports (assets/research_notes.csv)"):
            start = opened("rep", notes.to_csv(index=False))
            txt = st.text_area("research_notes.csv", start, height=200, label_visibility="collapsed", key=f"rep_txt{ss['_rep_n']}")
            if st.button("Save the file", key="rep_txt_save"):
                ss["_save_msgs"] = DS.save_text("assets/research_notes.csv", txt, "data: edit PL report notes", base=start)
                closed("rep")
                _reports.clear()
                st.rerun()


def number_checks():
    """Every disparity check, run on each load; fixes are listed, never silent."""
    checks = CHECKS + AU.live_check(ss.get("live_px"))
    n = AU.summary(checks)
    html(C.section("Number checks", f"run on every load · {n['ok']} agree · {n['fixed']} fixed automatically · "
                                    f"{n['flag']} to review · {n['info']} worth knowing"))
    mark = {"ok": ("up", "Agrees"), "fixed": ("gd", "Fixed"), "flag": ("dn", "Review"), "info": ("mu", "Note")}
    for i, c in enumerate(checks):
        cls, word = mark[c["status"]]
        html(f'<div class="hm"><div><div class="n">{C.esc(c["name"])}</div><div class="d">{C.esc(c["detail"])}</div></div>'
             f'<div class="v {cls}" style="font-size:.9rem">{word}</div></div>')
        if c["table"] is not None and len(c["table"]):
            with st.expander(f"Show the {len(c['table'])} rows"):
                st.dataframe(c["table"], hide_index=True, width="stretch", height=min(360, 38 + 35 * len(c["table"])))


# Every number on the dashboard: what it is, the formula, the source, the thresholds.
# Written from the code that computes it; update this list when a rule changes.
METHOD = [
    ("Holdings and benchmarks", [
        ("Fund weight", "The fund's disclosed % of assets in the stock, as published. ETFs are looked through: an ETF's "
         "weight is spread over the index it tracks (ETF weight × index weight), shown as 'via ETF'.",
         f"{HS} monthly disclosures (icici_data.csv); index weights from the same file"),
        ("Number of shares", "The Quantity column of the house's own month-end portfolio: the direct holding, all lines of one company "
         "added. Shares a fund holds only through an ETF are not counted ('held via ETF'). 'Not disclosed' where the house prints "
         "weights and no quantity (ICICI Pru Life, SBI Life, some months of ICICI Pension and Tata, short futures positions).",
         "Monthly portfolio files (data/<house>/ratings_shares.csv.gz)"),
        ("Shares bought or sold", "This month's count minus last month's, after scaling last month's for a bonus or split (found where the "
         "price in the filing and the adjusted price part by a plain ratio). It can differ in sign from the trade in bps: a fund with "
         "new money buys more of everything and its weights stay put. Rights, mergers and demergers are not adjusted.", "Our calc"),
        ("Value (₹ cr), ISIN, industry", "As printed in the same file; the industry is the AMC's own label, so it can differ from the "
         "sector used on this dashboard.", "Monthly portfolio files"),
        ("Benchmark weight", "The stock's weight in the fund's mandated benchmark on the same month-end. If that month "
         "has no index snapshot, the latest earlier snapshot is used (listed under Number checks).",
         "Index rows of icici_data.csv; mandate from the Summary sheet"),
        ("Active weight / gap (bps)", "Fund weight − benchmark weight. Overweight above +10 bps, underweight below −10 bps, "
         "neutral in between. Across several funds: the simple average over the funds.", "Our calc"),
        ("Active share (%)", "½ × Σ |fund weight − benchmark weight|, after rescaling both sides to 100% so cash and "
         "debt don't count as 'underweight everything'. 0% = index copy, 100% = nothing in common.",
         "Our calc (Cremers & Petajisto definition)"),
        ("Sector weight", "Sum of fund (or benchmark) weights by sector. One sector per company for all months: the "
         "most recent label wins; Bank, Finance and Insurance are pooled as Financials (assets/aliases.csv).", "Our calc"),
        ("Cap bucket", "Large if in NIFTY 50 / NIFTY 100 / BSE LargeCap / BSE 100; else Mid if in a midcap index; "
         "else Small if in a smallcap index; else 'Unlisted / Other'. Latest snapshot of each index.", "Index rows"),
    ]),
    ("Buying and selling", [
        ("Trade (bps)", "New weight − expected weight, where expected = old weight × (1 + stock return) ÷ (1 + book "
         "return). A weight change that the price move explains is not a trade. Below 5 bps is ignored.",
         "Our calc; stock returns implied by index weight drift, or Yahoo adjusted closes where no snapshot exists"),
        ("New / Exit / Add / Trim", "New: 0 → held. Exit: held → 0. Otherwise Add if trade > 0, Trim if < 0.", "Our calc"),
        ("Hit / Miss", "After a trade, the stock's return over the next period minus the benchmark's. Hit if the trade "
         "and that relative return have the same sign. 'Pending' until the next month's data exists.", "Our calc"),
        ("Hit rate", "Hits ÷ (hits + misses), pending trades excluded.", "Our calc"),
        ("Stock return", "From two index snapshots: (w1 ÷ w0) × (1 + index return) − 1, median across every index "
         "holding the stock. A return outside −95% to +300%, or one flagged as a probable corporate action, is left out.", "Our calc from index rows"),
    ]),
    ("Scores and rankings", [
        ("Urgency score (1–100)", f"100 × ({S.W_FLOW:.0%} × rank of gross traded bps + {S.W_CONVICTION:.0%} × rank of "
         f"names opened or exited + {S.W_PITCH:.0%} × rank of PL pitch size). Each rank is the manager's percentile "
         "among all managers, so the score is relative: 100 = most of everything this month.", "Our calc"),
        ("PL pitch size", "Sum over the manager's top 5 PL ideas of |PL upside %| × |average active weight|, the "
         "weight capped at 300 bps. PITCH = PL Buy/Accumulate and underweight by more than 5 bps; WARN = PL "
         f"Reduce/Sell and overweight by more than 5 bps. {HS} promoter-group names excluded.", "PL coverage + our calc"),
        ("Top 5 to buy", "PL Buy/Accumulate, positive upside, under the benchmark by more than 5 bps; ranked by "
         "min(how far under, 300 bps) × upside %.", "PL coverage + holdings"),
        ("Top 5 to sell", "PL Reduce/Sell names held above 0.005%; ranked by weight held × max(downside %, 1). If fewer "
         "than 5, overweights (> 5 bps) already above PL's target (negative upside) fill in as TRIM, ranked by "
         "overweight × downside.", "PL coverage + holdings"),
        ("Skill quadrant", "x = active share; y = the fund's holdings-based return minus its benchmark's over the window "
         "(₹100 grown, before fees). Split at the house median active share and at 0 excess: Stars, Quiet Winners, "
         "Stubborn, Passive & Lagging.", "Our calc"),
    ]),
    ("Valuation and PL calls", [
        ("PL rating, CMP, target, upside", "As published in the PL coverage sheet. Upside = target ÷ CMP − 1 "
         "(checked on every load).", "pl_coverage.csv"),
        ("P/E, P/B, EV/EBITDA, ROE, ROCE", "As published by PL. The year of each column is read from the sheet "
         "(FY26A once results are out, else FY27E). ROCE is not shown for financials.", "pl_coverage.csv"),
        ("Cheaper / dearer / in line", "Stock's trailing P/E against the median trailing P/E of its PL sector. Within "
         "±2% of the median reads 'in line with'.", "Our calc from pl_coverage.csv"),
        ("Macro watch", "Macro headlines from the last 48h whose theme maps to the stock's sector (fixed keyword "
         "table, webdata.THEMES) or that name the company. Flagged when newer than the PL coverage file, as the call "
         "may not reflect it. No view on whether it helps or hurts. 'Major' = a strong-move word in the headline "
         "(hike, cut, record, war, sanction…).", "News feeds + fixed rules"),
    ]),
    ("Live and calendar data", [
        ("Prices and tape", "Yahoo Finance quotes, refreshed every ~60s in the background; can lag the exchange a few "
         "minutes. LAST CLOSE when the market is shut.", "Yahoo Finance"),
        ("Result season", "NSE board-meeting calendar, meetings whose purpose mentions financial results, for names "
         f"{HS} holds; plus earnings_calendar.csv if uploaded. A fund is named when its position is more than ±50 bps "
         "from its benchmark.", "NSE + holdings"),
        ("Corporate actions", "Announced: NSE corporate-actions list (ex-date, record date). Past: dividends and "
         "splits / bonus from exchange records via Yahoo, 3 years. Headlines naming the company.", "NSE, Yahoo, news"),
        ("IPOs", "NSE current and upcoming issue lists: dates, price band, main board / SME. No view on any issue.", "NSE"),
    ]),
]


def method_section():
    html(C.section("How every number is worked out", "each metric, its formula, where it comes from · "
                                                     "'Our calc' means worked out here from the sources named"))
    for grp, rows in METHOD:
        with st.expander(grp, expanded=False):
            html('<table class="method"><tr><th>Metric</th><th>Formula / rule</th><th>Source</th></tr>'
                 + "".join(f'<tr><td>{C.esc(a)}</td><td>{C.esc(b)}</td><td>{C.esc(c)}</td></tr>' for a, b, c in rows)
                 + '</table>')


FETCH_TXT = {
    "sbi": ("Fetch SBI Life months", "downloads SBI Life's own per-fund portfolio PDFs not yet on disk, reads them and "
            "rebuilds sbi_data.csv", "Fetch latest from sbilife.co.in"),
    "invesco": ("Fetch Invesco months", "reads Invesco's content API for the latest factsheet and every scheme's full "
                "monthly portfolio, downloads what is not on disk, and rebuilds invesco_data.csv",
                "Fetch latest from invescomutualfund.com")}


def fetch_panel(house):
    """Houses whose months are fetched, never uploaded."""
    name = PC.PROVIDERS[house]["name"]
    title, what, label = FETCH_TXT.get(house, (
        f"Fetch {name} months", f"reads the AMC's monthly portfolio page (found through AMFI's list), downloads each "
        f"month's SEBI portfolio workbook not yet on disk and rebuilds {house}_data.csv", f"Fetch latest {name} months"))
    html(C.section(title, what + " · the other houses are never touched"))
    job = DK.job(house)
    rs = " Result season (quarterly results month): quarter-end portfolios are being filed now." if DK.result_season() else ""
    c = st.columns([2, 5], vertical_alignment="center")
    if c[0].button(label, type="primary", disabled=job["running"], width="stretch", key=f"fetch_{house}"):
        DK.fetch(house)
        st.rerun()
    c[1].markdown(f'<p class="note">Files already on disk are skipped; a month re-published at a new link replaces '
                  f'the old one.{rs}</p>', unsafe_allow_html=True)
    fetch_status(house)


@st.fragment(run_every="3s")
def fetch_status(house):
    job = DK.job(house)
    if not job["log"]:
        return
    if job["running"]:
        st.info("Fetching… you can keep using the dashboard; this box updates by itself.")
    elif job["done"] == "ok":
        st.success("Done. The new months are in.")
        if st.button("Show the new data", key=f"reload_{house}"):
            st.cache_data.clear()
            st.rerun(scope="app")
    elif job["done"] == "failed":
        st.error("The fetch stopped. Details below; nothing already on file was changed.")
    st.code("\n".join(job["log"]), language=None)


def saved_changes():
    """The owner's list of every save on the live app, and the way back from one."""
    if not (DS.LIVE and ED.owner()):
        return
    html(C.section("Saved changes", "every save on the live app, newest first · nothing is erased: an undo is a new save, and what others saved after it stays"))
    try:
        ev = V.events()
    except Exception as e:  # noqa: BLE001
        st.warning(f"The list could not be read from the vault ({type(e).__name__}). Saving is not affected.")
        return
    if not ev:
        html('<p class="note">No saves yet since receipts began.</p>')
        return
    t = pd.DataFrame(ev)
    st.dataframe(pd.DataFrame({"When": pd.to_datetime(t["at_ist"]).dt.tz_localize(None), "Who": t["actor"], "File": t["path"], "What": t["note"], "Receipt": t["event_id"].str[:8]}),
                 hide_index=True, width="stretch", height=min(360, 38 + 35 * len(t)), column_config={"When": st.column_config.DatetimeColumn(format="D MMM, HH:mm:ss")})
    c = st.columns([4, 1], vertical_alignment="bottom")
    pick = c[0].selectbox("Take one back", ev, index=None, key="undo_pick", placeholder="Pick a change", format_func=lambda e: f"{e['at_ist'][5:16].replace('T', ' ')} · {e['actor']} · {e['note']} · {e['event_id'][:8]}")
    if c[1].button("Undo it", key="undo_go", width="stretch", disabled=not pick):
        ss["_save_msgs"] = V.undo(pick)
        for box in ("alias", "rep"):                                             # an open box would still show the file as it was
            if f"_{box}_n" in ss:
                closed(box)
        ss.pop("_fix", None)
        st.rerun()


def add_month_panel(raw_df):
    html(C.section("Add a month", "drop the monthly CSV or Excel · column titles that differ are matched for you · "
                                  "nothing is saved until you press Save"))
    up = st.file_uploader("Monthly file", type=["csv", "xlsx", "xls"], label_visibility="collapsed")
    if up is None:
        return
    new, note = E.read_monthly_file(up.getvalue(), up.name)
    if new is None:
        st.error(note)
        return
    clean, notes = E.ingest_month(new, existing=raw_df)
    for n in [note] + notes:
        html(f'<p class="note">· {C.esc(n)}</p>')
    if clean.empty:
        return
    replace = set(clean.attrs.get("replace", []))
    rows = E.to_csv_rows(clean)
    rows = rows.where(rows.notna(), "").astype(str).replace({"None": "", "nan": ""})
    dts = pd.to_datetime(raw_df["Date"], format="mixed", dayfirst=True, errors="coerce")
    old_m = dts.dt.to_period("M").astype(str)
    gone = pd.Series([(f, m) in replace for f, m in zip(raw_df["Fund"], old_m)], index=raw_df.index)
    prev = raw_df[dts == dts.max()]
    pw = pd.to_numeric(prev["Weight"].str.rstrip("%"), errors="coerce")
    pm = dict(zip(zip(prev["Fund"], prev["Company"]), pw))
    jumps = [(r.Fund, r.Company, pm[(r.Fund, r.Company)], r.Weight) for r in clean.itertuples(index=False)
             if (r.Fund, r.Company) in pm and abs(r.Weight - pm[(r.Fund, r.Company)]) > 5]
    html(C.kpi_row([C.kpi("Rows to add", f"{len(rows):,}"), C.kpi("Books", f"{clean['Fund'].nunique()}"),
                    C.kpi("Old rows replaced", f"{int(gone.sum()):,}", "same month, newer upload" if gone.any() else "none"),
                    C.kpi("Big jumps (> 500 bps)", f"{len(jumps)}", "check before saving" if jumps else "none",
                          cls="dn" if jumps else "")]))
    if jumps:
        st.dataframe(pd.DataFrame(jumps, columns=["Fund", "Company", "Was %", "Now %"]), hide_index=True, width="stretch")
    raw("rows to add", rows.head(200))
    seen, ss["_add_seen"] = ss.get("_add_seen"), (up.file_id, int(pd.util.hash_pandas_object(raw_df[gone], index=False).sum()))
    if st.button("Save", type="primary"):
        if seen != ss["_add_seen"]:
            st.warning("Somebody changed this month while you were looking. Check the numbers above again, then press Save once more.")
            return
        V.keep(PROVIDER, [(up.name, up.getvalue())])
        months = sorted({pd.Timestamp(d).strftime("%b %Y") for d in clean["Date"]}, key=lambda m: pd.Timestamp("01 " + m))
        ss["_save_msgs"] = DS.save(pd.concat([raw_df[~gone], rows], ignore_index=True),
                                   f"data: {PROVIDER} add {len(rows)} rows from {up.name}"
                                   + (f", replacing {int(gone.sum())}" if gone.any() else ""), base=raw_df)
        ss["_save_msgs"] += DK.log_update(PROVIDER, "month", ", ".join(months),
                                          f"uploaded {up.name}" + (" (replaced an earlier upload)" if gone.any() else ""))
        st.rerun()


def fix_rows(raw_df):
    html(C.section("Fix a bad row", "pick the fund and month, edit or delete, then save"))
    c = st.columns([3, 2, 3], gap="medium")
    fsel = c[0].selectbox("Fund or index", sorted(raw_df["Fund"].unique()), key="ed_fund")

    def _dkey(s):
        d = pd.to_datetime(s, dayfirst=True, errors="coerce")
        return d if pd.notna(d) else pd.Timestamp(0)

    dsel = c[1].selectbox("Date", sorted(raw_df[raw_df["Fund"] == fsel]["Date"].unique(), key=_dkey, reverse=True),
                          key="ed_date")
    q = c[2].text_input("Company contains", key="ed_q")
    mask = (raw_df["Fund"] == fsel) & (raw_df["Date"] == dsel)
    if q:
        mask &= raw_df["Company"].str.contains(q, case=False, na=False)
    now, what = raw_df[mask], (PROVIDER, fsel, dsel, q)
    if ss.get("_fix", (None,))[0] != what:
        ss["_fix"] = (what, now)
    sub = ss["_fix"][1]                                        # the rows as they were when this person opened them
    with st.expander(f"Show Raw Data · edit {len(sub)} rows"):
        edited = st.data_editor(sub, num_rows="dynamic", width="stretch", height=420, key="editor")
        kept = edited.index.intersection(sub.index)
        deleted, added = len(sub) - len(kept), len(edited) - len(kept)
        changed = int((edited.loc[kept].astype(str) != sub.loc[kept].astype(str)).any(axis=1).sum()) if len(kept) else 0
        html(f'<p class="note">Pending: <span class="gd">{changed}</span> changed · <span class="dn">{deleted}</span> deleted · '
             f'<span class="up">{added}</span> added</p>')
        if changed or deleted or added:
            ok = st.checkbox("I have checked these changes", key="ed_ok")
            if st.button("Save changes", type="primary", disabled=not ok):
                rest = raw_df.drop(index=now.index)
                full = pd.concat([rest, edited.fillna("").astype(str)], ignore_index=True)
                same = now.reset_index(drop=True).equals(sub.reset_index(drop=True))
                ss["_save_msgs"] = DS.save(full, f"data: edit {fsel} {dsel} ({changed} changed, {deleted} deleted, "
                                                 f"{added} added)", base=raw_df if same else pd.concat([rest, sub], ignore_index=True))
                ss.pop("_fix")
                st.rerun()


def page_data():
    mandate_coverage()
    crumbs("Command Centre", "Data")
    html(C.page_header("Data", "Manager", "add a month, fix a bad row, manage the news feed"))
    raw_df = DS.read_raw()
    gh = DS.github_config()
    html(C.kpi_row([
        C.kpi("Rows stored", f"{len(raw_df):,}", os.path.basename(DS.data_file())),
        C.kpi("Latest month", C.mon(DATES[-1]), f"{len(DATES)} months in use"),
        C.kpi("Saves go to", "GitHub" if gh else "This machine",
              (f"{C.esc(gh['repo'])} + local backup" if gh else "local file + backup in backups/"), small=True),
    ]))
    for lvl, msg in ss.pop("_save_msgs", []):
        (st.success if lvl == "ok" else st.error if lvl == "err" else st.info)(msg)
    saved_changes()
    number_checks()
    method_section()
    pp_ = pl_public()
    if len(pp_):
        html(C.section("PL public research", f"{len(pp_)} PDFs from plindia.com/research, fetched and read "
                                             "automatically every 6 hours · page 1 only, fixed patterns"))
        show_ = pp_.sort_values("when", ascending=False)[["when", "kind", "company", "code", "rating", "cmp", "tp",
                                                          "headline", "url", "read_note"]]
        st.dataframe(show_.assign(when=show_["when"].dt.strftime("%d %b %Y")), hide_index=True, width="stretch",
                     height=420, column_config={"url": st.column_config.LinkColumn("PDF", display_text="open"),
                                                "headline": st.column_config.TextColumn(width="large")})
    fs, tsx = D.factsheet(), D.top_sectors()
    if len(fs):   # SBI keeps every month in these files: show the latest one, never a blend of months
        _m = pd.to_datetime(fs["Month"], format="%b %Y"); fs = fs[_m == _m.max()]
    if len(tsx):
        _m = pd.to_datetime(tsx["Month"], format="%b %Y"); tsx = tsx[_m == _m.max()]
    if len(fs):
        html(C.section(f"{HS} workbook", f"everything from the monthly workbook besides holdings · {fs['Month'].iloc[0]}"))
        t1, t2 = st.tabs(["Summary sheet (every fund)", "Top 10 sectors (every fund)"])
        with t1:
            fs = fs.assign(Benchmark_name=[(core["bench"].get(f) or {}).get("name") or b for f, b in zip(fs["Fund"], fs["Benchmark_name"])])
            st.dataframe(fs.rename(columns={"AUM_mn": "Assets ₹ mn", "Equity_pct": "Equity %", "Debt_pct": "Debt %",
                                            "Equity_pct_prev": "Equity % prev", "Debt_pct_prev": "Debt % prev",
                                            "Benchmark_name": "Official benchmark"}),
                         hide_index=True, width="stretch", height=min(700, 38 + 35 * len(fs)))
        with t2:
            st.dataframe(tsx.pivot_table(index="Sector_NIC", columns="Fund", values="Pct").round(2).reset_index(),
                         hide_index=True, width="stretch", height=520)

    # Months on file, and when each was last added (assets/update_log.csv)
    html(C.section(f"{HS} months on file", "every month of holdings this house has, newest first, and when it was "
                                            "last added · the other house is never shown or touched here"))
    st.dataframe(DK.months_status(PROVIDER, DS.data_file()), hide_index=True, width="stretch", height=260)

    if not ED.name():
        pass
    elif PROVIDER in DK.FETCHED:
        fetch_panel(PROVIDER)
    else:
        add_month_panel(raw_df)

    # News feeds
    data_sources()

    html(C.section("News feeds", "RSS / Atom feeds or news pages for The Wire and 'In the news now' · saved to "
                                 "assets/feeds.json (and GitHub when configured)"))
    feeds = W.load_feeds()
    if ED.name() and st.button("Reset to the default feeds", key="feed_reset"):
        ss["_save_msgs"] = DS.save_text("assets/feeds.json", W.feeds_json(W.DEFAULT_FEEDS), "feeds: reset to defaults", merge=DS.last_wins)
        news.clear()
        st.rerun()
    nc = st.columns([5, 1], vertical_alignment="bottom")
    new_url = nc[0].text_input("Feed or page URL", key="feed_url", placeholder="https://…/rss") if ED.name() else ""
    if ED.name() and nc[1].button("Add feed", width="stretch"):
        u = (new_url or "").strip()
        if not u.lower().startswith(("http://", "https://")):
            st.error("Enter a full http(s) URL.")
        else:
            r = W.fetch_headlines.__wrapped__(u)
            if r["ok"]:
                ss["_save_msgs"] = DS.save_text("assets/feeds.json", W.feeds_json(feeds + [u]), base=W.feeds_json(feeds), message=f"feeds: add {r['source']}")
                news.clear()
                st.rerun()
            st.error(f"No headlines found at {u}: unreachable, or neither a feed nor a page with headlines. "
                     "Nothing saved.")
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, min(8, len(feeds)))) as ex:
        fetched = list(ex.map(W.fetch_headlines, feeds))
    for i, (u, r) in enumerate(zip(feeds, fetched)):
        fc = st.columns([5, 1], vertical_alignment="center")
        status = ('<span class="badge b-buy">LIVE</span>' if r["ok"] else
                  '<span class="badge b-hold">LOADING</span>' if r.get("loading") else '<span class="badge b-na">OFFLINE</span>')
        lines = "".join(f'<div class="d">· {C.esc(W.clean_title(it))}</div>' for it in r["items"])
        fc[0].markdown(f'<div class="hm" style="display:block"><div class="n">{C.esc(r["source"] or u)} {status}</div>'
                       f'<div class="d">{C.esc(u)}</div>{lines}</div>', unsafe_allow_html=True)
        if ED.name() and fc[1].button("Remove", key=f"feed_rm_{i}", width="stretch"):
            ss["_save_msgs"] = DS.save_text("assets/feeds.json", W.feeds_json([x for x in feeds if x != u]),
                                            f"feeds: remove {r['source']}", base=W.feeds_json(feeds))
            news.clear()
            st.rerun()

    if ED.name():
        fix_rows(raw_df)

    html(C.section("Exports", "the layers behind every chart"))
    fund = st.selectbox("Fund", FUNDS, key="raw_fund", format_func=lambda f: fund_label(f, True))
    raw(f"{fund} holdings after ETF look-through", D.positions(core, fund, end, BENCH), f"{fund}_lookthrough.csv")
    raw("real buys and sells in this window", TV.sort_values("d1", ascending=False), "trades.csv")
    etf = core["etf_raw"]
    e = (etf[etf["Date"] == etf.groupby("Fund")["Date"].transform("max")]
         .groupby("Company")["Weight"].agg(["count", "mean"]).reset_index())
    e["Tracks"] = e["Company"].map(core["etf_map"])
    raw("ETF look-through map", e.rename(columns={"Company": "ETF", "count": "Funds", "mean": "Avg weight %"}))


# ─────────────────────────────────────────────────────────────────────────────
#  CALL SHEET: one manager, one stock, one sentence
# ─────────────────────────────────────────────────────────────────────────────
ASK_WORD = {"BUY": "BUY", "ACCUMULATE": "ACCUMULATE", "HOLD": "NO ASK", "REDUCE": "REDUCE", "SELL": "SELL",
            "AVOID": "NO ASK", "": "NO ASK", "RESTRICTED": "RESTRICTED"}


def best_asks(fm, first, funds, n=6):
    """PL Buy/Accumulate names where this manager is furthest under the index."""
    cs, _ = _call_sheet(tuple(funds), end, BENCH)
    if cs.empty:
        return
    c = cs[cs["ask"].isin(["BUY", "ACCUMULATE"]) & cs["upside"].notna()].copy()
    c["score"] = (-c["gap"]).clip(lower=0) * c["upside"].clip(lower=0)
    c = c[c["score"] > 0].sort_values("score", ascending=False).head(n)
    html(C.section(f"Best asks for {first}", "PL Buy / Accumulate · furthest under the index × upside · PL coverage sheet"))
    if c.empty:
        html(f'<p class="note">{C.esc(first)} is at or over the index on every PL Buy / Accumulate name.</p>')
        return
    body = "".join(f'<tr><td><div class="cs-co">{C.esc(short(r.Company))}</div><div class="cs-sub">{C.esc(r.Sector)}</div></td>'
                   f'<td><span class="ask {ASK_STYLE.get(r.ask, ASK_STYLE[""])[0]}">{r.ask}</span></td>'
                   f'<td class="num dn">{(r.gap) * 100:+,.0f} bps</td><td class="num up">{r.upside:+.1f}%</td></tr>'
                   f'<tr><td colspan="4"><div class="cs-sub" style="white-space:normal">{f"holds {SH.text(r.shares)} shares · " if C.nz(r.shares) and r.shares else ""}{C.esc(fits_words(r))}</div></td></tr>'
                   for r in c.itertuples(index=False))
    html(f'<div class="lux-wrap cs-wrap"><table class="lux cs"><thead><tr><th>Name</th><th>PL</th><th class="num">vs index</th>'
         f'<th class="num">Upside</th></tr></thead><tbody>{body}</tbody></table></div>')
    pick = {short(x): x for x in c["Company"] if x in core["sector_all"]}

    def _load():
        k = ss.get("cs_best")
        ss["cs_best"] = None
        if k in pick:
            ss.cs_stock = pick[k]
    st.pills("Load into the call sheet", list(pick), key="cs_best", on_change=_load)


def peer_valuation(co, v):
    """The stock beside its PL sub-sector peers: rating, P/E, P/B, ROE, upside."""
    if v is None or not C.nz(v.get("pl_sector")) or val.empty:
        return
    bb = BB.get(co)
    peers = val[val["pl_sector"] == v["pl_sector"]].copy()
    if len(peers) < 2:
        return
    peers["me"] = peers["BB code"] == bb
    peers = pd.concat([peers[peers["me"]], peers[~peers["me"]].sort_values("mcap_bn", ascending=False).head(5)])
    f1 = lambda x, suf="x": f"{x:.1f}{suf}" if C.nz(x) else "—"
    body = "".join(f'<tr style="{"background:rgba(168,123,7,.08)" if r.me else ""}"><td><div class="cs-co">{C.esc(short(r.Company))}</div></td>'
                   f'<td>{C.esc(str(r.rating).upper()) if C.nz(r.rating) else "—"}</td><td class="num">{f1(r.pe_trailing)}</td>'
                   f'<td class="num">{f1(r.pb)}</td><td class="num">{f1(r.roe_forward, "%")}</td>'
                   f'<td class="num {C.sign_cls(r.upside) if C.nz(r.upside) else ""}">{f1(r.upside, "%")}</td></tr>'
                   for r in peers.itertuples(index=False))
    med = SECTOR_MED.get(v["pl_sector"])
    html(f'<div class="lux-wrap cs-wrap"><table class="lux cs"><thead><tr><th>Valuation vs PL peers · {C.esc(v["pl_sector"])}</th>'
         f'<th>PL</th><th class="num">{D.vlabel("pe_trailing")}</th><th class="num">{D.vlabel("pb")}</th>'
         f'<th class="num">{D.vlabel("roe_forward")}</th><th class="num">Upside</th>'
         f'</tr></thead><tbody>{body}</tbody></table></div>'
         + (f'<p class="note">Sub-sector median {D.vlabel("pe_trailing")} {med:.1f}x · largest PL-covered peers by market cap · PL coverage sheet</p>'
            if C.nz(med) else ""))


def contact_pick(funds):
    """Optional: who the call is for, from a private local contact file (the box is not drawn where the file is absent).
    -> (contact or None, 'ok' | 'review' | 'no', reason)"""
    people = {c["name"]: c for c in M.contacts(PROVIDER)}
    if not people:
        return None, "ok", ""
    if ss.get("cs_contact") not in people:
        ss["cs_contact"] = None
    st.selectbox("Contact · optional", list(people), key="cs_contact", index=None, placeholder="Check a contact against this mandate",
                 format_func=lambda n: f"{n} · {people[n]['category'] or 'no category'}")
    c = people.get(ss.get("cs_contact"))
    if not c:
        return None, "ok", ""
    res = [M.contact_fit(c, MAND[f], [m.strip() for m in str(core["fund_fm"].get(f, "")).split("&")]) for f in funds]
    return (c, *min(res, key=lambda r: ["ok", "review", "no"].index(r[0])))


def mandate_coverage():
    """How each scheme was classified, and what could not be."""
    R = saved_ratings()
    last = R.sort_values("Month").drop_duplicates("Fund", keep="last").set_index("Fund") if len(R) else pd.DataFrame(columns=["Compliance", "Out_pct", "Month"])
    rows = [dict(Fund=f, Mandate=M.label(p), Confidence=p["confidence"], Basis=p["basis"], Compliance=last["Compliance"].get(f), **{
        "Outside band %": last["Out_pct"].get(f), "Rated to": last["Month"].get(f), "May own": p["allowedUniverse"]}) for f, p in sorted(MAND.items())]
    low = sum(r["Confidence"] == "low" for r in rows)
    with st.expander(f"Mandates and ratings · {len(rows)} funds classified · {low} from the name alone, with no mandate wording"):
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        html(f'<p class="note">Caps come from AMFI\'s average market-cap list of {M.list_for()}; AMFI publishes it twice a year. Ratings are '
             'worked out again in the background whenever this house\'s holdings change.</p>')


def page_callsheet():
    if ss.cs_fm not in MANAGERS:
        ss.cs_fm = CALLS["FM"].iloc[0] if not CALLS.empty else MANAGERS[0]
    universe = sorted(core["sector_all"], key=lambda c: short(c).lower())
    if ss.cs_stock not in core["sector_all"]:
        ss.cs_stock = "HDFC Bank Ltd." if "HDFC Bank Ltd." in core["sector_all"] else universe[0]
    html(C.page_header("Call", "Sheet", f"As of {C.mon(end)} · one manager, one stock, one ask · "
                       "every number from PL coverage and the latest holdings"))
    left, right = st.columns(2, gap="large")

    with left:
        html('<p class="pill-k">The manager</p>')
        bind("cs_fm")
        st.selectbox("Fund manager", MANAGERS, key="w_cs_fm", on_change=unbind, args=("cs_fm",),
                     label_visibility="collapsed", format_func=fm_label)
        fm = ss.cs_fm
        first = fm.split()[0]
        funds = mandate_pick([f for f in _funds_of(fm) if D.fund_date_at(core, f, end) is not None], "cs_mandate")
        contact, c_level, c_why = contact_pick(funds)
        aum = {f: D.fund_aum(f) for f in funds}
        known = [a for a in aum.values() if a]
        mf = _flows('stocks', start, end, LENS, BENCH)
        mf = mf[mf["FM"] == fm].sort_values("avg_pp")
        buy = mf.iloc[-1] if len(mf) and mf["avg_pp"].iloc[-1] > 0.005 else None
        sell = mf.iloc[0] if len(mf) and mf["avg_pp"].iloc[0] < -0.005 else None
        html(C.kpi_row([
            C.kpi("AUM", C.cr(sum(known)) if known else "n/a", f"disclosed for {len(known)} of {len(funds)} funds"),
            C.kpi("Recent top buy", C.esc(short(buy["Company"])) if buy is not None else "—",
                  f'<span class="up">{C.pp(buy["avg_pp"])}</span> avg per fund{C.moved(buy["change"])} · {FLOW_LABEL}' if buy is not None
                  else "nothing material", small=True,
                  cls=("up" if buy is not None else "") + (" long" if buy is not None and len(short(buy["Company"])) > 16 else "")),
            C.kpi("Recent top sell", C.esc(short(sell["Company"])) if sell is not None else "—",
                  f'<span class="dn">{C.pp(sell["avg_pp"])}</span> avg per fund{C.moved(sell["change"])} · {FLOW_LABEL}' if sell is not None
                  else "nothing material", small=True,
                  cls=("dn" if sell is not None else "") + (" long" if sell is not None and len(short(sell["Company"])) > 16 else "")),
        ]))
        body = "".join(f'<tr><td><div class="cs-co">{C.esc(f)}</div></td><td>{C.esc(D.bench_of(core, f, BENCH))}</td>'
                       f'<td class="num">{C.cr(aum[f]) if aum[f] else "n/a"}</td></tr>' for f in funds)
        html(f'<div class="lux-wrap cs-wrap"><table class="lux cs"><thead><tr><th>{C.esc(first)}\'s funds</th>'
             f'<th>Benchmark</th><th class="num">AUM</th></tr></thead><tbody>{body}</tbody></table></div>')
        if c_level == "no":
            html(f'<div class="warnbox">No asks for this contact: {C.esc(c_why)}.</div>')
        else:
            if contact:
                html(f'<p class="note">{C.esc(contact["name"])}: {C.esc(c_why)}{" · check before sending" if c_level == "review" else ""}.</p>')
            best_asks(fm, first, funds)

    with right:
        html('<p class="pill-k">The stock</p>')
        bind("cs_stock")
        st.selectbox("Stock · name, ticker, NSE symbol or alias", universe, key="w_cs_stock", on_change=unbind,
                     args=("cs_stock",), format_func=stock_label, label_visibility="collapsed")
        co = ss.cs_stock
        sheet_v = val_for(co)
        v, rpt = effective_val(co)
        v_pos = {f: (r.fw, r.bw) for f in funds for r in position_of(co, [f])[2].itertuples(index=False)}
        allow, not_why = S.fitting(core, co, {f: v_pos.get(f, (0.0, 0.0)) for f in funds}, BB.get(co))
        fw, bw, per = position_of(co, allow or funds)
        mix = bench_mix(funds)
        bench_words = mix if " ×" not in mix else "the funds\' own benchmarks"
        rating = str(v["rating"]).upper() if v is not None and C.nz(v["rating"]) else ""
        html(talking_points_html(five_things(co, v, dict(
            who=f"{first}\'s funds" if len(funds) > 1 else funds[0] if funds else first,
            plural=len(funds) > 1, fw=fw, bw=bw, bench=bench_words), rpt)))
        live_quote(co)
        html(C.kpi_row([
            C.kpi("PL call", rating or "n/a", C.esc(v["pl_sector"]) if v is not None else "not in PL coverage",
                  cls="up" if rating in C.POSITIVE else "dn" if rating in C.NEGATIVE else "gd"),
            C.kpi("PL target", C.rupee(v["tp"]) if v is not None and C.nz(v["tp"]) else "n/a",
                  f'{v["upside"]:+.1f}% vs PL CMP {C.rupee(v["cmp"])}' if v is not None and C.nz(v["upside"]) else "",
                  cls=C.sign_cls(v["upside"]) if v is not None and C.nz(v["upside"]) else ""),
            C.kpi(f"{first} vs index", f"{(fw - bw) * 100:+,.0f} bps", f"{fw:.2f}% vs {bw:.2f}% · avg of {len(funds)} funds",
                  cls=C.sign_cls(fw - bw)),
        ]))
        if rpt is not None:
            html(f'<p class="note">PL call and target from the PL report of {C.esc(rpt.get("date") or "?")} '
                 f'({C.esc(rpt.get("source") or "entered by hand")}); the coverage sheet says '
                 f'{C.esc(str(sheet_v["rating"]).upper() if sheet_v is not None and C.nz(sheet_v["rating"]) else "no call")}. '
                 'Switch off under Advanced to use the sheet only.</p>')
        house = D.active_funds(core, end)
        hfw, _, _ = position_of(co, house)
        model_block(co, house_fw=hfw, who=first, who_fw=fw)
        if len(per) > 1:
            lim = max(0.5, float(per["gap"].abs().max()))
            body = "".join(f'<tr><td><div class="cs-co">{C.esc(r.Fund)}</div><div class="cs-sub">vs {C.esc(r.Benchmark)}</div></td>'
                           f'<td class="num">{r.fw:.2f}%</td><td class="num">{r.bw:.2f}%</td><td>{_gapbar(r.gap, lim)}</td></tr>'
                           for r in per.sort_values("gap").itertuples(index=False))
            html(f'<div class="lux-wrap cs-wrap"><table class="lux cs"><thead><tr><th>Fund by fund</th><th class="num">Fund</th>'
                 f'<th class="num">Its benchmark</th><th>Over / under</th></tr></thead><tbody>{body}</tbody></table></div>')

    # full width under both columns: these are long and made the right column run on alone
    corp_actions(co)
    peer_valuation(co, v)
    ask, sentence = S.the_ask(first, short(co), v, fw, bw, bench_words)
    if co in PROMOTER:
        ask, sentence = "RESTRICTED", (f"{short(co)} is an {HS} promoter-group company: IRDAI limits {HOUSE} "
                                       f"direct holding, so {first} owns it only through ETF look-through. "
                                       "Not a direct pitch.")
    elif not allow:
        ask, sentence = "MANDATE", f"{short(co)} is not an ask for {first}'s {M.label(MAND[funds[0]])} funds. {not_why[:1].upper() + not_why[1:]}."
    elif c_level == "no":
        ask, sentence = "MANDATE", f"Not for this contact: {c_why}."
    word = ASK_WORD.get(ask, "NO ASK")
    ink = ASK_INK.get(ask, MUTED) if word != "NO ASK" else MUTED
    html(f'<div class="the-ask" style="--ask:{ink}"><div class="k">THE ASK · {C.esc(word)}</div>'
         f'<div class="s">{C.esc(sentence)}</div>'
         f'<div class="src">Rule: PL {C.esc(rating or "no call")} × {C.esc(first)} at {fw:.2f}% vs {bw:.2f}% '
         f'({C.esc(bench_words)}) · fixed template, no generated text</div></div>')
    with st.container(horizontal=True):
        st.button(f"X-Ray {first} →", key="cs_xr", on_click=go, args=("Manager X-Ray", "manager", fm))
        st.button(f"Deep-Dive {short(co)} →", key="cs_dd", on_click=go, args=("Deep-Dive", "stock", co))
        st.button(f"{first} in the Explorer →", key="cs_x", on_click=go, args=("Explorer", "manager", fm))
        pts = five_things(co, v, dict(who=f"{first}'s funds" if len(funds) > 1 else (funds[0] if funds else first),
                                      plural=len(funds) > 1, fw=fw, bw=bw, bench=bench_words), rpt)
        note = "\n".join([f"CALL NOTE · {fm} · {short(co)} · {pd.Timestamp.now(tz='Asia/Kolkata'):%d %b %Y}",
                           f"Funds: " + ", ".join(f"{f} (vs {D.bench_of(core, f, BENCH)})" for f in funds),
                           f"Position: {fw:.2f}% vs {bw:.2f}% ({(fw - bw) * 100:+,.0f} bps), holdings as of {C.mon(end)}", "",
                           *[f"{i}. {lab}: {t}" for i, (lab, t, _) in enumerate(pts, 1)], "",
                           f"THE ASK: {sentence}", "",
                           "Source: PL coverage sheet, latest holdings" + (", PL report" if rpt is not None else "")
                           + ". Fixed templates; no generated text."])
        ED.download("Download call note", note, file_name=f"call_note_{first}_{TICKER_OF.get(co, 'stock')}.txt",
                           key="cs_note")


C.SEC_N[0] = 0
{"Command Centre": page_command, "Call Sheet": page_callsheet, "Explorer": page_explorer, "Manager X-Ray": page_manager, "Deep-Dive": page_deepdive,
 "Compare": page_compare, "Valuation Matrix": page_valuation, "Macro & News": page_news, "Data": page_data}[ss.page]()
url_commit()
try:                                   # after the page is drawn: warm the book's prices for the next view
    W.prewarm(W.load_feeds(), tuple(x for x in _house_top(end)["Company"].map(lambda c: W.symbol_for(BB.get(c))) if x))
except Exception:
    pass
