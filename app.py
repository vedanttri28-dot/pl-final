# =============================================================================
#  PL ALPHA RADAR
#  Institutional Sales Dashboard  |  Prabhudas Lilladher
#
#  Built for a broker on the phone, not an analyst running a screen. Open one
#  fund and answer, in seconds: who to call, what he got right and wrong, what
#  he is tilted toward, how to pitch him, and how he is doing against mandate.
#
#  Two kinds of number appear, and both are always labelled:
#    OFFICIAL  quoted from a published source. Safe to repeat to a client.
#    DERIVED   computed here from holdings. Good for ranking and attribution,
#              not an official performance record.
#
#  Files: app.py, engine.py, refdata.py, nav_master.csv, icici_data.csv,
#         .streamlit/config.toml
#  Run:   python -m streamlit run app.py
# =============================================================================

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

import engine as E
import refdata as R

st.set_page_config(page_title="PL Alpha Radar", layout="wide",
                   initial_sidebar_state="expanded")

# ── PALETTE ──────────────────────────────────────────────────────────────────
BG       = "#0A0A0A"
SURFACE  = "#141414"
SURFACE2 = "#1C1C1C"
BORDER   = "#262626"
TEXT     = "#E5E5E5"
MUTED    = "#8A8A8A"
GOLD     = "#C9A227"
GOLD_DIM = "#6E5916"
RED      = "#B33A3A"
RED_TXT  = "#D96B6B"          # lighter red, for small text on near-black
NEUTRAL  = "#5A5A5A"
# Gold and red are reserved for meaning: gold = good / positive / favourable,
# red = bad / negative. Nothing categorical may use them, or the reader learns
# the wrong lesson from the colour.
GOOD     = GOLD
BAD      = RED
# Categorical palette, for series that carry no good/bad meaning at all.
CAT      = ["#7FA8C9", "#C98F6B", "#8FBF9F", "#9B8FC9", "#6BB8B8", "#B8A06B"]
SERIES   = CAT

# The font has to come in through @import inside the style block. A <link>
# tag before it gets stripped by Streamlit's sanitiser, which breaks the
# parse and dumps the whole stylesheet onto the page as visible text.
st.markdown(f"""
<style>
  @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500;600&display=swap');

  html, body, .stApp, .main {{ background:{BG}; color:{TEXT};
      font-family:'IBM Plex Sans',-apple-system,sans-serif; }}
  section[data-testid="stSidebar"] {{ background:{SURFACE};
      border-right:1px solid {BORDER}; }}
  #MainMenu, footer, header {{ visibility:hidden; }}
  .block-container {{ padding-top:.5rem; padding-bottom:3rem; max-width:1600px; }}

  /* every figure in the UI is monospaced so columns stop wobbling */
  .num, .kpi .v, .tape .v, table td, .stDataFrame {{
      font-family:'IBM Plex Mono',monospace; font-variant-numeric:tabular-nums; }}

  .masthead {{ display:flex; justify-content:space-between; align-items:flex-end;
      border-bottom:1px solid {GOLD}; padding:2px 2px 8px 2px; margin-bottom:0; }}
  .masthead .t1 {{ font-size:1.32rem; font-weight:700; letter-spacing:.2px; line-height:1.1; }}
  .masthead .t2 {{ font-size:.62rem; letter-spacing:2.2px; color:{MUTED};
      text-transform:uppercase; }}
  .masthead .ctx {{ font-family:'IBM Plex Mono',monospace; font-size:.68rem;
      color:{MUTED}; margin-top:4px; }}
  .masthead .logo {{ font-size:.98rem; font-weight:700; letter-spacing:3.2px;
      color:{GOLD}; text-align:right; }}
  .masthead .logo small {{ display:block; font-size:.55rem; letter-spacing:1.4px;
      color:{MUTED}; font-weight:400; margin-top:3px; }}

  /* ── Call Sheet ──────────────────────────────────────────────── */
  .csid {{ display:flex; justify-content:space-between; align-items:flex-end;
      gap:18px; flex-wrap:wrap; border-bottom:1px solid {BORDER};
      padding:10px 2px 12px 2px; margin:14px 0 16px 0; }}
  .csname {{ font-size:1.5rem; font-weight:600; color:{TEXT};
      letter-spacing:-.01em; }}
  .csmeta {{ font-family:'IBM Plex Mono',monospace; font-size:.66rem;
      color:{MUTED}; margin-left:12px; }}
  .csrule {{ border-bottom:1px solid {BORDER}; margin:20px 0 14px 0; }}

  .openwith {{ border:1px solid {GOLD}; border-left:3px solid {GOLD};
      background:linear-gradient(90deg,rgba(201,162,39,.09),transparent 65%);
      border-radius:3px; padding:13px 16px; margin:18px 0 14px 0; }}
  .owhead {{ font-family:'IBM Plex Mono',monospace; font-size:.6rem;
      letter-spacing:.14em; text-transform:uppercase; color:{GOLD};
      margin-bottom:6px; }}
  .owline {{ font-size:1.0rem; color:{TEXT}; line-height:1.5; }}

  .tpcard {{ border:1px solid {BORDER}; background:{SURFACE};
      border-radius:3px; padding:11px 13px; height:100%; }}
  .tph {{ font-family:'IBM Plex Mono',monospace; font-size:.58rem;
      letter-spacing:.12em; text-transform:uppercase; color:{GOLD};
      margin-bottom:5px; }}
  .tpb {{ font-size:.8rem; color:{TEXT}; line-height:1.45; }}

  .winbar {{ display:flex; justify-content:space-between; gap:18px;
      flex-wrap:wrap; font-family:'IBM Plex Mono',monospace; font-size:.6rem;
      color:{MUTED}; border-bottom:1px solid {BORDER}; padding:5px 2px 6px 2px;
      margin-bottom:6px; }}
  .winbar b {{ color:{GOLD}; font-weight:600; }}

  /* ── Depth ladder: trail, call rows, verdict band ────────────────── */
  .crumb {{ font-family:'IBM Plex Mono',monospace; font-size:.68rem;
      letter-spacing:.6px; padding:5px 2px; white-space:nowrap;
      overflow:hidden; text-overflow:ellipsis; }}
  .crumb.cur {{ color:{GOLD}; font-weight:600; }}

  /* One call. Rank, who, the one line of why, the action. Nothing else
     is allowed on the landing page. */
  .callrow {{ display:flex; align-items:center; gap:14px;
      border:1px solid {BORDER}; border-left:3px solid {NEUTRAL};
      background:{SURFACE}; border-radius:3px; padding:11px 14px;
      margin-bottom:7px; }}
  .callrow.hot {{ border-left-color:{GOLD}; }}
  .callrow.cold {{ border-left-color:{RED}; }}
  .callrank {{ font-family:'IBM Plex Mono',monospace; font-size:1.1rem;
      font-weight:600; color:{MUTED}; min-width:26px; }}
  .callwho {{ min-width:0; flex:0 0 27%; }}
  .callname {{ font-size:.92rem; font-weight:600; color:{TEXT};
      line-height:1.2; }}
  .callbook {{ font-size:.62rem; color:{MUTED}; letter-spacing:.4px;
      margin-top:2px; }}
  .callwhy {{ flex:1 1 auto; font-size:.8rem; color:{TEXT};
      line-height:1.45; }}
  .callnum {{ font-family:'IBM Plex Mono',monospace; font-size:.95rem;
      font-weight:600; flex:0 0 120px; text-align:right;
      white-space:nowrap; }}
  .callnumu {{ font-size:.52rem; color:{MUTED}; letter-spacing:.8px;
      text-align:right; text-transform:uppercase; white-space:nowrap; }}

  /* The "is this good or bad" band. Four fields, same four every time:
     what we assumed, what the data said, the verdict, the action. */
  .vb {{ border:1px solid {BORDER}; border-radius:3px; background:{SURFACE};
      padding:0; margin:10px 0 14px 0; overflow:hidden; display:flex;
      flex-wrap:wrap; }}
  .vb .seg {{ flex:1 1 210px; padding:10px 14px;
      border-right:1px solid {BORDER}; }}
  .vb .seg:last-child {{ border-right:none; }}
  .vb .sk {{ font-size:.53rem; letter-spacing:1.4px; color:{MUTED};
      text-transform:uppercase; margin-bottom:4px; }}
  .vb .sv {{ font-size:.8rem; color:{TEXT}; line-height:1.45; }}
  .vb .sv b {{ font-weight:600; }}
  .vb.good {{ border-left:3px solid {GOLD}; }}
  .vb.bad {{ border-left:3px solid {RED}; }}
  .vb.neutral {{ border-left:3px solid {NEUTRAL}; }}
  .vv {{ font-size:.9rem; font-weight:600; }}
  .vv.good {{ color:{GOLD}; }}
  .vv.bad {{ color:{RED_TXT}; }}
  .vv.neutral {{ color:{TEXT}; }}

  /* Entity page masthead: what this page is about, in one strip. */
  .ehead {{ border-bottom:1px solid {BORDER}; padding:2px 0 10px 0;
      margin-bottom:12px; }}
  .ekind {{ font-size:.54rem; letter-spacing:2px; color:{MUTED};
      text-transform:uppercase; }}
  .ename {{ font-size:1.45rem; font-weight:600; color:{TEXT};
      line-height:1.2; margin-top:1px; }}
  .emeta {{ font-size:.66rem; color:{MUTED}; margin-top:3px;
      font-family:'IBM Plex Mono',monospace; }}
  /* Numbered questions. Each section of an entity page answers one, and
     each uses a different chart form, so the reader tells them apart by
     shape rather than by reading the title every time. */
  .qsec {{ display:flex; align-items:baseline; gap:14px;
      margin:30px 0 0 0; border-top:1px solid {BORDER}; padding-top:16px; }}
  .qn {{ font-family:'IBM Plex Mono',monospace; font-size:1.5rem;
      font-weight:600; color:{GOLD_DIM}; min-width:30px; line-height:1; }}
  .qq {{ font-size:1.04rem; font-weight:600; color:{TEXT};
      line-height:1.25; }}
  .qa {{ font-size:.78rem; color:{MUTED}; margin:5px 0 12px 44px;
      line-height:1.55; }}
  .qa b {{ color:{TEXT}; font-weight:600; }}

  /* The strip that says whose numbers you are looking at. */
  .scopechip {{ border:1px solid {GOLD_DIM}; border-left:3px solid {GOLD};
      background:rgba(201,162,39,0.06); border-radius:3px;
      padding:8px 12px; font-size:.78rem; color:{TEXT};
      margin:2px 0 12px 0; }}
  .scopechip b {{ color:{GOLD}; font-weight:600; }}

  .deeper {{ font-size:.53rem; letter-spacing:1.6px; color:{MUTED};
      text-transform:uppercase; margin:18px 0 6px 0;
      border-top:1px solid {BORDER}; padding-top:10px; }}

  .tape {{ display:flex; flex-wrap:wrap; border:1px solid {BORDER};
      border-radius:3px; overflow:hidden; margin:10px 0 6px 0; background:{SURFACE}; }}
  .tape .cell {{ flex:1 1 150px; padding:10px 14px; border-right:1px solid {BORDER}; }}
  .tape .cell:last-child {{ border-right:none; }}
  .tape .k {{ font-size:.58rem; letter-spacing:1.4px; color:{MUTED};
      text-transform:uppercase; }}
  .tape .v {{ font-size:1.2rem; font-weight:600; margin-top:4px; }}
  .tape .u {{ font-size:.6rem; color:{MUTED}; margin-top:2px; line-height:1.35; }}

  .kpi {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:3px;
      padding:9px 12px; }}
  .kpi .k {{ font-size:.56rem; letter-spacing:1.3px; color:{MUTED};
      text-transform:uppercase; }}
  .kpi .v {{ font-size:1.04rem; font-weight:600; margin-top:3px; }}
  .kpi .u {{ font-size:.55rem; color:{MUTED}; margin-top:2px; }}

  .sect {{ font-size:.62rem; letter-spacing:1.8px; color:{MUTED};
      text-transform:uppercase; font-weight:600; border-bottom:1px solid {BORDER};
      padding-bottom:5px; margin:20px 0 4px 0; }}
  .lede {{ font-size:.76rem; color:{MUTED}; margin:6px 0 10px 0; line-height:1.5; }}
  .src {{ font-size:.6rem; color:{NEUTRAL}; margin:2px 0 14px 0;
      font-family:'IBM Plex Mono',monospace; line-height:1.4; }}

  .pill {{ display:inline-block; padding:2px 8px; border-radius:2px;
      font-size:.66rem; font-weight:500; margin:2px 3px 2px 0;
      font-family:'IBM Plex Mono',monospace; }}
  .p-ow {{ background:#2A2306; color:{GOLD}; border:1px solid {GOLD_DIM}; }}
  .p-uw {{ background:#2A1010; color:{RED_TXT}; border:1px solid #5A2020; }}
  .p-n  {{ background:{SURFACE2}; color:{MUTED}; border:1px solid {BORDER}; }}

  .note {{ background:{SURFACE}; border-left:2px solid {GOLD}; padding:10px 14px;
      font-size:.75rem; line-height:1.55; margin:10px 0; }}
  .tag {{ display:inline-block; font-size:.53rem; letter-spacing:1.1px;
      padding:1px 5px; border-radius:2px; text-transform:uppercase;
      font-weight:600; vertical-align:middle; font-family:'IBM Plex Mono',monospace; }}
  .t-off {{ background:#13240F; color:#8FBF6B; border:1px solid #2E4A22; }}
  .t-der {{ background:#2A2306; color:{GOLD}; border:1px solid {GOLD_DIM}; }}

  div[data-testid="stDataFrame"] {{ border:1px solid {BORDER}; border-radius:3px; }}
  .stSelectbox label, .stMultiSelect label, .stRadio label, .stCheckbox label,
  .stTextInput label, .stSlider label, .stDateInput label {{
      color:{MUTED} !important; font-size:.7rem !important;
      text-transform:uppercase; letter-spacing:.8px; }}
  div[data-testid="stExpander"] {{ border:1px solid {BORDER}; border-radius:3px;
      background:{SURFACE}; }}
  .stTabs [data-baseweb="tab"] {{ color:{MUTED}; font-size:.76rem; padding:6px 12px; }}
  .stTabs [aria-selected="true"] {{ color:{GOLD} !important; }}

  /* top navigation */
  div[data-testid="stSegmentedControl"] {{ margin:8px 0 2px 0; }}
  div[data-testid="stSegmentedControl"] button {{
      font-size:.74rem !important; letter-spacing:.4px; color:{MUTED};
      background:{SURFACE}; border-color:{BORDER}; }}
  div[data-testid="stSegmentedControl"] button[aria-checked="true"] {{
      background:{SURFACE2} !important; color:{GOLD} !important;
      border-color:{GOLD_DIM} !important; font-weight:600; }}
</style>
""", unsafe_allow_html=True)


# ── CACHED PIPELINE ──────────────────────────────────────────────────────────
@st.cache_data(show_spinner="Reading holdings")
def _load():
    return E.load_holdings()


@st.cache_data(show_spinner="Recovering stock returns from index weights")
def _market(_df):
    ir = E.index_returns(_df)
    return ir, E.stock_returns(_df, ir)


@st.cache_data(show_spinner="Looking through ETF holdings")
def _lookthrough(_df, _m, win):
    return E.look_through(_df, _m)


@st.cache_data(show_spinner="Scoring active bets")
def _analytics(_df, _sr, bench, win):
    caps = E.cap_classification(_df)
    fr = E.fund_period_returns(_df, _sr, bench)
    return (caps, fr, E.risk_metrics(fr),
            E.call_scorecard(_df, _sr, bench, caps),
            E.trade_outcomes(_df, _sr, caps),
            E.sector_returns(_df, _sr, bench),
            E.signals(_df, bench, caps))


@st.cache_data(show_spinner="Building momentum ribbon")
def _ribbon(_df, _sr, _mandate, default_bench, win):
    return E.excess_curves(_df, _sr, _mandate, default_bench)


@st.cache_data(show_spinner=False)
def _navmaster():
    return E.load_nav_master()


df_raw = _load()
ETF_MAP, ETF_UNMAPPED = E.etf_mapping(df_raw)
IDX_RETS, STK_RETS = _market(df_raw)
NAV_DF, NAV_STATUS = _navmaster()

INTEG = E.index_integrity(df_raw)
SCRAMBLED = (INTEG[INTEG["scrambled"]] if not INTEG.empty else INTEG)


FUND_DATES = sorted(df_raw[~df_raw["is_index"]]["Date"].unique())
LATEST, FIRST = FUND_DATES[-1], FUND_DATES[0]
# The one and only window anything derived here is allowed to cover.
WIN_FULL = (f"{pd.Timestamp(FIRST).strftime('%b %Y')} to "
            f"{pd.Timestamp(LATEST).strftime('%b %Y')}")
WIN = WIN_FULL   # reassigned below once the sidebar filter is known
ALL_FUNDS = sorted(df_raw[~df_raw["is_index"] &
                          (df_raw["Date"] == LATEST)]["Fund"].unique())
BENCH_ALL = sorted(df_raw[df_raw["is_index"]]["Fund"].unique())
MANDATE = R.mandate_map(set(BENCH_ALL))

# ── NAVIGATION: THREE DEPTHS, NOT TEN TABS ───────────────────────────────────
# Everyone shown the earlier build said the same two things: the content is
# right, and too much of it arrives at once. Ten equal tabs across the top
# make every page look equally urgent, so the reader has to decide where to
# start before he has learnt anything. That is the wrong order.
#
# So: the landing page is a ranked call list and nothing else. One click
# gets one page about one person or one name, on a shape that repeats. The
# full analytics suite still exists, every panel of it, parked in the
# sidebar for whoever goes looking. Depth is now something you choose,
# rather than something the screen imposes.
DEEP = ["Command Centre", "Fund Profile", "Compare", "Valuation",
        "Call List", "Research Coverage", "Stock Ownership",
        "Sector Ownership", "Positioning Map", "Data Desk", "Method"]
ENTITY = ["Manager", "Fund", "Stock", "Sector", "Index", "House"]

if "route" not in st.session_state:
    st.session_state.route = [("Today", None)]

# Streamlit needs a distinct key per widget per run. The script re-executes
# top to bottom on every interaction, so a counter reset at import time is
# both unique within a run and stable across runs.
_SEQ = {"n": 0}


def _wkey(prefix):
    _SEQ["n"] += 1
    return f"{prefix}_{_SEQ['n']}"


def goto(kind, key=None):
    """Move to a page, and keep the trail readable while doing it."""
    trail = st.session_state.route
    if trail[-1] == (kind, key):
        return
    if kind == "Today":
        st.session_state.route = [("Today", None)]
    elif (kind, key) in trail:
        # Clicking back onto something already behind you truncates the
        # trail instead of growing a loop nobody can read.
        st.session_state.route = trail[:trail.index((kind, key)) + 1]
    else:
        st.session_state.route = (trail + [(kind, key)])[-6:]
        if st.session_state.route[0][0] != "Today":
            st.session_state.route = ([("Today", None)]
                                      + st.session_state.route)[-6:]
    st.rerun()


def jump(label, kind, key, help=None, stretch=False, icon=None):
    """A drill-down. Dropped in wherever an entity gets named."""
    if st.button(label, key=_wkey("j"), help=help, icon=icon,
                 use_container_width=stretch):
        goto(kind, key)


# One flat index of everything nameable in the file, so a name that comes
# up on a call can be typed in and found without knowing which kind of
# thing it is. A broker asking "what about Trent" does not know whether
# Trent is held, benchmarked or neither, and should not have to.
_ALL_MGRS = sorted(df_raw[~df_raw["is_index"]]["FM"].dropna().unique())
_ALL_SECTORS = sorted(df_raw["Sector"].dropna().unique())
_ALL_STOCKS = sorted(df_raw[~df_raw["is_index"]]["Company"].dropna().unique())
_IDX_STOCKS = sorted(set(df_raw[df_raw["is_index"]]["Company"].dropna())
                     - set(_ALL_STOCKS))
LOOKUP = {"The house · ICICI Prudential Life": ("House", None)}
for _m in _ALL_MGRS:
    LOOKUP[f"Manager · {_m}"] = ("Manager", _m)
for _f in ALL_FUNDS:
    LOOKUP[f"Fund · {_f}"] = ("Fund", _f)
for _s in _ALL_SECTORS:
    # Carries the aliases so typing "energy", "financials", "defence" or
    # "pharma" finds the label the insurer actually used.
    LOOKUP[f"Sector · {E.sector_alias_label(_s)}"] = ("Sector", _s)
for _c in _ALL_STOCKS:
    LOOKUP[f"Stock · {_c}"] = ("Stock", _c)
for _c in _IDX_STOCKS:
    LOOKUP[f"Stock · {_c} (not held)"] = ("Stock", _c)
for _b in BENCH_ALL:
    LOOKUP[f"Index · {_b}"] = ("Index", _b)
LOOKUP_LABELS = list(LOOKUP)


# ── FORMATTING ───────────────────────────────────────────────────────────────
MISSING = "–"   # en dash: a gap we know about, not an error
STOCK_MONTH_HELP = (
    "Active positions counted per month: one overweight stock held for one month is one. A name carried for six months counts six times, so this measures position-time scored inside the analysis window, not the number of trades made.")


def fmt(v, unit="", dp=2, sign=False):
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return MISSING
    return (f"{v:+,.{dp}f}" if sign else f"{v:,.{dp}f}") + unit


def nifty_over(d0, d1):
    """Compound the published Nifty 50 monthly series across a window.

    Used only to state plainly what kind of market the selected window was,
    so nobody reads a negative derived return as a broken calculation.
    """
    try:
        a, b = pd.Timestamp(d0), pd.Timestamp(d1)
    except Exception:
        return None
    r, n = 1.0, 0
    for (y, m), v in sorted(E.NIFTY50_MONTHLY.items()):
        t = pd.Timestamp(year=y, month=m, day=1)
        if a < t <= (b + pd.offsets.MonthBegin(0)):
            r *= (1 + v / 100.0); n += 1
    return ((r - 1) * 100, n) if n else None


def money(v, dp=0, cr=False):
    """Rupee figures always carry the symbol, and crore always says Cr."""
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return MISSING
    return f"₹ {v:,.{dp}f}" + (" Cr" if cr else "")


def tone(txt):
    return GOLD if txt.startswith("+") else RED_TXT if txt.startswith("-") else TEXT


def kpi(col, k, v, u, colour=None):
    col.markdown(f'<div class="kpi"><div class="k">{k}</div>'
                 f'<div class="v" style="color:{colour or tone(v)};">{v}</div>'
                 f'<div class="u">{u}</div></div>', unsafe_allow_html=True)


def sect(title, tag=None):
    t = (f' <span class="tag t-{tag}">{"official" if tag=="off" else "derived"}</span>'
         if tag else "")
    st.markdown(f'<div class="sect">{title}{t}</div>', unsafe_allow_html=True)


def src(text):
    """Source footer. Every chart carries one."""
    st.markdown(f'<div class="src">Source: {text}</div>', unsafe_allow_html=True)


def lede(text):
    st.markdown(f'<div class="lede">{text}</div>', unsafe_allow_html=True)


def verdict(assume, found, label, vtone, action):
    """The band that sits at the top of every page.

    Four fields, the same four everywhere: what we were assuming, what the
    data actually says, whether that is good or bad, and what to do about
    it. A number with no "so what" attached is a number the reader has to
    interpret under time pressure, which is how desks end up ignoring
    dashboards. The verdict is stated, not implied by a colour.
    """
    st.markdown(f"""<div class="vb {vtone}">
      <div class="seg"><div class="sk">What we were assuming</div>
           <div class="sv">{assume}</div></div>
      <div class="seg"><div class="sk">What the data says</div>
           <div class="sv">{found}</div></div>
      <div class="seg"><div class="sk">Good or bad</div>
           <div class="sv vv {vtone}">{label}</div></div>
      <div class="seg"><div class="sk">So do this</div>
           <div class="sv">{action}</div></div>
    </div>""", unsafe_allow_html=True)


def ehead(kind, name, meta=""):
    """The one-strip masthead every entity page opens with."""
    st.markdown(f'<div class="ehead"><div class="ekind">{kind}</div>'
                f'<div class="ename">{name}</div>'
                f'<div class="emeta">{meta}</div></div>',
                unsafe_allow_html=True)


def bench_note(fund, used):
    """Say which index a book is being measured against, and whether that
    is the one it is actually mandated to.

    Two of these funds are benchmarked to a blend, and this file carries
    single-index constituent lists only. A blend cannot be matched to one
    of them, so those funds fall back to a stand-in. That is defensible and
    it is not the same thing, so it is said out loud on the page rather
    than left to be inferred from a column header.
    """
    p = R.perf(fund)
    official = (p or {}).get("bench_name")
    mandated = MANDATE.get(fund)
    if mandated:
        return
    if official and ("%" in official or "/" in official):
        st.caption(f"**Benchmark note.** {fund} is officially measured "
                   f"against **{official}**, a blend. The holdings file "
                   f"carries single-index constituent lists, so every "
                   f"derived figure on this page is computed against "
                   f"**{used}** as a stand-in. The published returns above "
                   f"still use the real blend. Treat the derived active "
                   f"weights here as indicative rather than exact.")
    else:
        st.caption(f"**Benchmark note.** No mandated index for {fund} could "
                   f"be matched to a constituent list in the file, so "
                   f"derived figures use **{used}**. Worth confirming "
                   f"before quoting an active weight for this book.")


def qhead(n, question, answer=""):
    """A numbered question, and the one-line answer underneath it."""
    st.markdown(f'<div class="qsec"><div class="qn">{n}</div>'
                f'<div class="qq">{question}</div></div>',
                unsafe_allow_html=True)
    if answer:
        st.markdown(f'<div class="qa">{answer}</div>',
                    unsafe_allow_html=True)


def deeper(title="Go deeper"):
    st.markdown(f'<div class="deeper">{title}</div>', unsafe_allow_html=True)


SRC_OFFICIAL = (f"ICICI Pru Life ULIP performance disclosure, as at {R.AS_AT} "
                f"(official, net of charges)")
SRC_HOLDINGS = ("monthly ULIP holdings disclosures, icici_data.csv "
                "(derived analytics)")
SRC_COVER = ("PL valuation sheet, 11 December 2026 "
             "(ratings, targets and estimates are PL Research)")
SRC_VAL = (f"NSE published index P/E, P/B and dividend yield, {R.VALUATION_AS_AT}; "
           f"5-year medians from indexpe.in")
SRC_DERIVED = ("stock returns derived from index weight drift, anchored to "
               "published NIFTY 50 monthly returns, see Method")


# ── SIDEBAR : FILTERS ONLY, NAVIGATION IS AT THE TOP ─────────────────────────
with st.sidebar:
    st.markdown(f'<div style="font-size:.94rem;font-weight:700;letter-spacing:3px;'
                f'color:{GOLD};">PL CAPITAL</div>'
                f'<div style="font-size:.55rem;letter-spacing:1.6px;color:{MUTED};'
                f'margin-bottom:14px;">ALPHA RADAR</div>', unsafe_allow_html=True)

    # KIND is settled further down, after the masthead. The route itself
    # lives in session state, so reading it here is safe and lets the
    # sidebar show which page is live.
    _K0 = st.session_state.route[-1][0]

    if st.button("Today's call list", use_container_width=True,
                 type="primary" if _K0 == "Today" else "secondary"):
        goto("Today")

    sect("Look anything up")
    _LOOK = st.selectbox(
        "Look up", ["—"] + LOOKUP_LABELS, index=0,
        label_visibility="collapsed", key="lookup",
        help="Type a few letters of any manager, fund, stock, sector or "
             "index. Names the desk has never held are in here too, marked "
             "as such, because the question still gets asked.")
    # Fires on change only. Left to fire every run it would pin the app to
    # whatever was last looked up and no other link would work.
    if _LOOK != "—" and st.session_state.get("_lookprev") != _LOOK:
        st.session_state._lookprev = _LOOK
        goto(*LOOKUP[_LOOK])
    elif _LOOK == "—":
        st.session_state._lookprev = None

    with st.expander("Full analytics", expanded=_K0 in DEEP):
        st.caption("Every panel the earlier build put across the top bar. "
                   "None of it was removed. It sits here so it stops "
                   "competing with the call list for the first ten seconds "
                   "of attention.")
        for _v in DEEP:
            if st.button(_v, key=_wkey("deep"), use_container_width=True,
                         type="primary" if _K0 == _v else "secondary"):
                goto(_v)

    sect("Fund in focus")
    if "fund_pick" not in st.session_state:
        st.session_state.fund_pick = ("Maximiser Fund V"
                                      if "Maximiser Fund V" in ALL_FUNDS
                                      else ALL_FUNDS[0])
    FUND = st.selectbox("Fund", ALL_FUNDS, key="fund_pick",
                        label_visibility="collapsed")
    _p = R.perf(FUND)
    if _p:
        st.caption(f"Mandated benchmark **{_p['bench_name']}** · {_p['sfin']} · "
                   f"since {_p['inception']}")

    sect("Date range")
    st.caption("This filter drives every tab. Stock-months, turnover, "
               "returns, attribution and the call list are all recomputed "
               "over whatever range is set here.")

    # The bounds come from the file, never from a constant, so dropping more
    # months into the CSV widens this control on its own.
    _lo, _hi = pd.Timestamp(FIRST).date(), pd.Timestamp(LATEST).date()
    if "rng" not in st.session_state:
        st.session_state.rng = (_lo, _hi)

    pcols = st.columns(4)
    for i, (lbl, months) in enumerate(
            [("All", None), ("1Y", 12), ("6M", 6), ("3M", 3)]):
        if pcols[i].button(lbl, use_container_width=True,
                           key=f"preset_{lbl}"):
            st.session_state.rng = (
                _lo if months is None
                else max(_lo, (pd.Timestamp(LATEST)
                               - pd.DateOffset(months=months)).date()), _hi)
            st.rerun()

    _picked = st.date_input(
        "From and to", value=st.session_state.rng,
        min_value=_lo, max_value=_hi, key="rng",
        label_visibility="collapsed",
        help="Pick a start and an end date. Everything on every tab is "
             "recalculated over the range you choose.")
    if isinstance(_picked, (tuple, list)) and len(_picked) == 2:
        D_FROM, D_TO = (pd.Timestamp(_picked[0]), pd.Timestamp(_picked[1]))
    else:   # mid-edit, only one end chosen
        D_FROM, D_TO = pd.Timestamp(FIRST), pd.Timestamp(LATEST)

    IN_RANGE = [d for d in FUND_DATES
                if D_FROM <= pd.Timestamp(d) <= D_TO]
    if len(IN_RANGE) < 2:          # a range too narrow to compute anything
        st.warning("That range holds fewer than two snapshots, so nothing "
                   "month-on-month can be computed. Showing the full "
                   "window instead.")
        IN_RANGE = list(FUND_DATES)
        D_FROM, D_TO = pd.Timestamp(FIRST), pd.Timestamp(LATEST)
    DATE = IN_RANGE[-1]
    _full = len(IN_RANGE) == len(FUND_DATES)
    st.caption(f"{len(IN_RANGE)} of {len(FUND_DATES)} snapshots · "
               f"{pd.Timestamp(IN_RANGE[0]).strftime('%b %Y')} to "
               f"{pd.Timestamp(IN_RANGE[-1]).strftime('%b %Y')}"
               + ("" if _full else " · filtered"))

    st.caption("Everything derived on every page follows this range: "
               "positions, active weights, active share, attribution, "
               "stock-months, turnover, buying and selling, the tilt "
               "charts and the call list. Three things cannot and are "
               "labelled **official** wherever they appear: the published "
               "fund and benchmark returns, which use ICICI's own 1Y, 3Y "
               "and 5Y windows; AUM and NAV; and index P/E. For two "
               "periods side by side, see Compare.")

    sect("Benchmark")
    use_own = st.toggle("Use each fund's own mandate", value=True)
    if use_own and MANDATE.get(FUND):
        BENCH = MANDATE[FUND]
        st.caption(f"Matched to **{BENCH}** in the holdings file.")
    else:
        broad = [b for b in BENCH_ALL if any(k in b.upper() for k in
                 ("NIFTY 50", "NIFTY 100", "NIFTY 200", "NIFTY 500", "BSE 100",
                  "BSE 200", "BSE 500", "SENSEX", "NEXT 50", "MIDCAP"))]
        opts = broad or BENCH_ALL
        dflt = "NIFTY 100" if "NIFTY 100" in opts else opts[0]
        BENCH = st.selectbox("Compare against", opts, index=opts.index(dflt))

    sect("ETF treatment")
    LOOK = st.toggle("Look through ETFs", value=True)
    _etfw = 0.0
    try:
        _lat = df_raw[~df_raw["is_index"] & (df_raw["Date"] == LATEST)]
        if ETF_MAP is not None and len(_lat):
            _etfw = (_lat[_lat["Company"].isin(list(ETF_MAP))]
                     .groupby("Fund")["Weight"].sum().mean() or 0.0)
    except Exception:
        _etfw = 0.0
    st.caption(f"These funds run about {_etfw:.0f}% in ETFs at the latest "
               f"snapshot. Looking through replaces each with the index it "
               f"tracks, so an ETF is scored against what is inside it "
               f"rather than counted as an off-benchmark bet.")

    st.markdown(f'<div style="margin-top:16px;padding-top:10px;'
                f'border-top:1px solid {BORDER};font-size:.6rem;color:{MUTED};'
                f'line-height:1.6;font-family:IBM Plex Mono,monospace;">'
                f'{len(ALL_FUNDS)} funds · {len(FUND_DATES)} snapshots<br>'
                f'{pd.Timestamp(FIRST).strftime("%b %Y")}–'
                f'{pd.Timestamp(LATEST).strftime("%b %Y")}<br>'
                f'<span class="tag t-off">official</span> {R.AS_AT}<br>'
                f'<span class="tag t-der">derived</span> see Method</div>',
                unsafe_allow_html=True)

# ── The global filter is applied here, once, and everything below inherits
# it. Only fund rows are clipped: index constituent lists are reference
# data, and the engine already picks the nearest published list at or
# before whatever date it needs, so clipping those would blind the
# benchmark lookup instead of narrowing it.
@st.cache_data(show_spinner=False)
def _clip(_d, lo, hi):
    keep = _d["is_index"] | ((_d["Date"] >= lo) & (_d["Date"] <= hi))
    return _d[keep]


# Every "derived covers X" label on every page reads this, so it must say
# the window actually in force, not the file's full span.
WIN = (f"{pd.Timestamp(IN_RANGE[0]).strftime('%b %Y')} to "
       f"{pd.Timestamp(IN_RANGE[-1]).strftime('%b %Y')}")
N_SNAPS = len(IN_RANGE)

# Every cached function below takes a DataFrame as a leading-underscore
# argument, which tells Streamlit not to hash it. Without something else in
# the key those caches were keyed on the benchmark alone, so moving the date
# filter re-clipped the data and then served the previous window's numbers
# straight back out of the cache. The filter looked live and was inert.
# WINKEY is that something else: the window and the ETF setting, which
# between them determine the frame the analytics see.
WINKEY = (pd.Timestamp(D_FROM).isoformat(), pd.Timestamp(D_TO).isoformat(),
          bool(LOOK and ETF_MAP))

df_win = _clip(df_raw, D_FROM, D_TO)
df = _lookthrough(df_win, ETF_MAP, WINKEY) if (LOOK and ETF_MAP) else df_win
# The same treatment applied to the whole file, for the one panel that has
# to reach outside the selected window: the two-period comparison.
df_all = (_lookthrough(df_raw, ETF_MAP, ("all", bool(LOOK)))
          if (LOOK and ETF_MAP) else df_raw)
CAPS, FUND_RETS, RISK, SCORE, TRADES, SECR, SIGS = _analytics(
    df, STK_RETS, BENCH, WINKEY)

# Computed on the filtered frame, so "its equity reporting falls to 37%"
# describes the window on screen rather than a month nobody is looking at.
SLEEVE = E.equity_sleeve(df)
SLEEVE_LUT = SLEEVE.set_index("Fund").to_dict("index") if not SLEEVE.empty else {}



@st.cache_data(show_spinner="Attributing by each fund's own benchmark")
def _secr_own(_df, _sr, mandate, default_bench, win):
    """Sector attribution against each fund's OWN mandate.

    sector_returns takes one benchmark, so calling it once for the whole
    board scored every fund against the same index. A midcap fund then
    showed its 8% in banks against a large-cap benchmark's 25% and came out
    17 pp "underweight banks" — a number that was really just the wrong
    benchmark, printed next to a column naming the right one. Funds are
    grouped by the index they are actually measured against and each group
    is attributed separately.
    """
    out, avail = [], set(_df[_df["is_index"]]["Fund"].unique())
    byb = {}
    for f in _df[~_df["is_index"]]["Fund"].unique():
        b = mandate.get(f, default_bench)
        if b not in avail:
            b = default_bench
        byb.setdefault(b, []).append(f)
    for b, fl in byb.items():
        sub = _df[_df["is_index"] | _df["Fund"].isin(fl)]
        r = E.sector_returns(sub, _sr, b)
        if not r.empty:
            r = r.copy()
            r["bench_used"] = b
            out.append(r)
    return (pd.concat(out, ignore_index=True) if out
            else pd.DataFrame(columns=list(SECR.columns) + ["bench_used"]))


@st.cache_data(show_spinner="Scoring every book against its own benchmark")
def _own_bench(_df, _sr, mandate, default_bench, win, _caps):
    """Returns, the call scorecard and last month's moves, per mandate.

    The same fault _secr_own fixes for sectors applied, unnoticed, to three
    more frames. fund_period_returns, call_scorecard and signals each take
    one benchmark, and each was called once for the whole board. Every
    active weight behind the hit rates, the conviction bets, the best and
    worst calls and the stance labels was therefore measured against one
    index, whatever the fund was actually mandated to.

    For a NIFTY 500 fund scored against NIFTY 100 that is not a rounding
    error. It is a different question, answered confidently, under a column
    naming the right benchmark.

    Funds are grouped by the index they are judged on and each group is run
    separately, so a book is only ever compared with its own mandate.
    """
    avail = set(_df[_df["is_index"]]["Fund"].unique())
    byb = {}
    for f in _df[~_df["is_index"]]["Fund"].unique():
        b = mandate.get(f, default_bench)
        if b not in avail:
            b = default_bench
        byb.setdefault(b, []).append(f)

    frs, scs, sgs = [], [], []
    for b, fl in byb.items():
        sub = _df[_df["is_index"] | _df["Fund"].isin(fl)]
        fr = E.fund_period_returns(sub, _sr, b)
        sc = E.call_scorecard(sub, _sr, b, _caps)
        sg = E.signals(sub, b, _caps)
        for frame, bucket in ((fr, frs), (sc, scs), (sg, sgs)):
            if frame is not None and not frame.empty:
                frame = frame.copy()
                frame["bench_used"] = b
                bucket.append(frame)

    def _cat(bucket):
        return (pd.concat(bucket, ignore_index=True) if bucket
                else pd.DataFrame())
    return _cat(frs), _cat(scs), _cat(sgs)


if use_own:
    SECR = _secr_own(df, STK_RETS, MANDATE, BENCH, WINKEY)
    _fr2, _sc2, _sg2 = _own_bench(df, STK_RETS, MANDATE, BENCH, WINKEY, CAPS)
    if not _fr2.empty:
        FUND_RETS = _fr2
        RISK = E.risk_metrics(FUND_RETS)
    if not _sc2.empty:
        SCORE = _sc2
    if not _sg2.empty:
        SIGS = _sg2
# Everything that counts periods — stock-months, turnover, cumulative
# return, hit rates, attribution — is derived from the frames above, so it
# recomputes with the filter rather than needing its own window argument.
BRINSON = E.brinson_attribution(SECR)
# ── Positions that are not calls ─────────────────────────────────────────────
# These are a life insurer's unit-linked funds, so IRDAI's investment rules
# cap exposure to the promoter group at 5% of investment assets. In practice
# these books hold none of it directly, and reach ICICI Bank only through a
# banking ETF, because ETF exposure is not reckoned against the stock-level
# norms.
#
# The arithmetic does not know that. ICICI Bank is nearly 8% of the index, so
# a near-zero direct position scores as the largest underweight in the book,
# month after month, and lands in the best and worst calls, the hit rate and
# the conviction list. A broker reading that would open a call by telling a
# manager he got wrong the one position he was never allowed to take.
#
# So these names are tagged and kept out of anything that scores judgement.
# They stay visible everywhere that shows positioning, because the exposure
# is real and the constraint is worth knowing. They are simply not counted
# as decisions.
_promo = df[~df["is_index"]].copy()
if "via_etf" not in _promo.columns:
    _promo["via_etf"] = 0.0
_promo["direct"] = (_promo["Weight"] - _promo["via_etf"]).clip(lower=0.0)
_dir_by_name = _promo.groupby("Company")["direct"].sum()
FORCED = {c for c in df["Company"].dropna().unique()
          if any(t in str(c).upper() for t in E.PROMOTER_TOKENS)
          and float(_dir_by_name.get(c, 0.0)) < 0.01}

if not SCORE.empty:
    SCORE = SCORE.copy()
    SCORE["forced"] = SCORE["Company"].isin(FORCED)
    SCORE_CALLS = SCORE[~SCORE["forced"]]
    FORCED_BPS = float(SCORE[SCORE["forced"]]["contrib_bps"].sum())
else:
    SCORE_CALLS, FORCED_BPS = SCORE, 0.0

HITS = E.hit_rates(SCORE_CALLS)
HITMISS = E.monthly_hit_miss(SCORE)
# Bound once here so the Call Sheet can assemble a whole manager without
# recomputing what other pages already built.
CONV = E.conviction_bets(SCORE_CALLS)
CAPEXP = E.cap_exposure(df, CAPS)
LASTACT = E.last_action(SIGS)
FAMS = E.fund_families(df)
FAM_OF = {f: i for i, fam in enumerate(FAMS) for f in fam}


@st.cache_data(show_spinner=False)
def _board(_df, _risk, _hits, _sigs, bench, _caps, win, asof):
    ss = E.signal_strength(_df, bench, _caps)
    b = ss.merge(_risk, on="Fund", how="outer").merge(_hits, on="Fund", how="outer")
    asown = E.active_share_own(_df, MANDATE, bench, asof)
    b = b.drop(columns=["active_share"], errors="ignore").merge(
        asown, on="Fund", how="left")
    la = E.last_action(_sigs)
    if not la.empty:
        la = la.rename(columns={"Company": "last_action_stock",
                                "chg_bps": "last_action_bps",
                                "signal": "last_action_type"})
        b = b.merge(la[["Fund", "last_action_stock", "last_action_bps",
                        "last_action_type"]], on="Fund", how="left")
    b["off_1y"] = b["Fund"].map(lambda f: R.official_return(f, "1Y"))
    b["alpha_1y"] = b["Fund"].map(lambda f: R.official_alpha(f, "1Y"))
    b["alpha_3y"] = b["Fund"].map(lambda f: R.official_alpha(f, "3Y"))
    b["bench_name"] = b["Fund"].map(lambda f: (R.perf(f) or {}).get("bench_name"))
    b["manager"] = b["Fund"].map(
        lambda f: next(iter(_df[(~_df["is_index"]) & (_df["Fund"] == f)]["FM"]), MISSING))
    b["nav"] = b["Fund"].map(R.nav)
    b["aum"] = b["Fund"].map(R.aum)
    return b


BOARD = _board(df, RISK, HITS, SIGS, BENCH, CAPS, WINKEY, DATE)
RIBBON = _ribbon(df, STK_RETS, MANDATE, BENCH, WINKEY)


# ── CHART HELPERS ────────────────────────────────────────────────────────────
def _pad_outside(fig):
    """Stop Plotly clipping value labels drawn outside a bar.

    The range has to be set through update_layout, not update_xaxes. Calling
    fig.update_xaxes() makes Streamlit emit the chart twice — once as an
    empty default-height frame and again at the real height — so every bar
    chart with outside labels appeared on the page in duplicate. Same range,
    different method, no ghost.
    """
    axes = {}
    for horiz in (True, False):
        vals, found = [], False
        for tr in fig.data:
            if tr.type != "bar" or getattr(tr, "text", None) is None:
                continue
            if str(getattr(tr, "textposition", "")) not in ("outside", "auto"):
                continue
            if (getattr(tr, "orientation", "v") == "h") != horiz:
                continue
            s = tr.x if horiz else tr.y
            if s is None:
                continue
            v = [float(x) for x in s if x is not None and np.isfinite(float(x))]
            if v:
                vals += v
                found = True
        if not found or not vals:
            continue
        lo, hi = min(min(vals), 0.0), max(max(vals), 0.0)
        span = (hi - lo) or (abs(hi) or 1.0)
        axes["xaxis" if horiz else "yaxis"] = dict(
            range=[lo - span * .18, hi + span * .18])
    if axes:
        fig.update_layout(**axes)
    return fig


def chart(fig, height=400, legend=True, source=None):
    fig.update_layout(
        height=height, template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=TEXT, size=11, family="IBM Plex Sans"),
        margin=dict(l=8, r=8, t=34, b=8),
        xaxis=dict(gridcolor=BORDER, zerolinecolor="#333", linecolor=BORDER),
        yaxis=dict(gridcolor=BORDER, zerolinecolor="#333", linecolor=BORDER),
        showlegend=legend,
        legend=dict(bgcolor="rgba(10,10,10,.6)", bordercolor=BORDER,
                    borderwidth=1, font=dict(size=10)),
        hoverlabel=dict(bgcolor=SURFACE2, bordercolor=GOLD,
                        font=dict(color=TEXT, size=11,
                                  family="IBM Plex Mono")))
    # After the styling pass, so the padded range is not overwritten.
    _pad_outside(fig)
    st.plotly_chart(fig, use_container_width=True)
    if source:
        src(source)


# Five flat steps instead of a smooth ramp. Reading a gradient means
# comparing a shade against a key; reading five blocks means recognising
# one of five things, which is what someone scanning a page can actually
# do. The cut points are fixed in percentage points so the same colour
# carries the same meaning on every chart.
BAND_EDGES = [-2.0, -0.5, 0.5, 2.0]
BAND_COLOURS = ["#8E2B2B", "#4A2222", "#1C1C1C", "#5A4A1E", GOLD]
BAND_WORDS = ["under by 2 pp+", "under", "at the index", "over",
              "over by 2 pp+"]


def banded_scale(lim):
    """A stepped plotly colorscale and the labels for its colour bar."""
    edges = [-lim] + [e for e in BAND_EDGES if -lim < e < lim] + [lim]
    scale, labels = [], []
    for i in range(len(edges) - 1):
        lo = (edges[i] + lim) / (2 * lim)
        hi = (edges[i + 1] + lim) / (2 * lim)
        colour = BAND_COLOURS[min(i, len(BAND_COLOURS) - 1)]
        scale.append([lo, colour])
        scale.append([hi, colour])
        mid = (edges[i] + edges[i + 1]) / 2
        labels.append((mid, BAND_WORDS[min(i, len(BAND_WORDS) - 1)]))
    return scale, labels


def chart_pick(fig, key, axis="y", height=400, legend=True, source=None):
    """A chart you can click through. Returns the label clicked, or None.

    No de-duplication guard is needed here because every caller navigates
    away on a hit, and Streamlit drops the state of a widget that stops
    being rendered. Clicking the bar for the page you are already on is a
    no-op in goto(), so the worst case is a highlighted bar and nothing else.
    """
    fig.update_layout(
        height=height, template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=TEXT, size=11, family="IBM Plex Sans"),
        margin=dict(l=8, r=8, t=34, b=8),
        xaxis=dict(gridcolor=BORDER, zerolinecolor="#333", linecolor=BORDER),
        yaxis=dict(gridcolor=BORDER, zerolinecolor="#333", linecolor=BORDER),
        showlegend=legend,
        legend=dict(bgcolor="rgba(10,10,10,.6)", bordercolor=BORDER,
                    borderwidth=1, font=dict(size=10)),
        hoverlabel=dict(bgcolor=SURFACE2, bordercolor=GOLD,
                        font=dict(color=TEXT, size=11,
                                  family="IBM Plex Mono")))
    _pad_outside(fig)
    ev = st.plotly_chart(fig, use_container_width=True, key=key,
                         on_select="rerun", selection_mode=("points",))
    if source:
        src(source)
    try:
        pts = (ev or {}).get("selection", {}).get("points", []) or []
    except Exception:
        return None
    if not pts:
        return None
    v = pts[0].get(axis)
    return None if v is None else str(v)


def table_pick(d, col, height=None, **kw):
    """A table you can click through. Returns the value in `col` of the
    row clicked, or None."""
    key = kw.pop("key", _wkey("tp"))
    kw.setdefault("use_container_width", True)
    kw.setdefault("hide_index", True)
    if height:
        kw["height"] = height
    ev = st.dataframe(d, on_select="rerun", selection_mode="single-row",
                      key=key, **kw)
    try:
        rows = (ev or {}).get("selection", {}).get("rows", []) or []
    except Exception:
        return None
    if not rows:
        return None
    i = rows[0]
    if i >= len(d):
        return None
    return str(d.iloc[i][col])


def table(d, height=None, **kw):
    kw.setdefault("use_container_width", True)
    kw.setdefault("hide_index", True)
    if height:
        kw["height"] = height
    st.dataframe(d, **kw)


def numeric(frame, cols):
    for c in cols:
        if c in frame:
            frame[c] = pd.to_numeric(frame[c], errors="coerce")
    return frame


def as_text(frame, cols, dp=0):
    """Render a sparse numeric column as text so gaps read as a dash.

    Streamlit prints a missing value in a number column as the word "None",
    which reads as a broken dashboard rather than a gap we know about. NAV
    and AUM are published for only some of these funds, so those columns are
    formatted here and a missing one shows a dash.
    """
    for c in cols:
        if c in frame:
            v = pd.to_numeric(frame[c], errors="coerce")
            frame[c] = [f"{x:,.{dp}f}" if pd.notna(x) else MISSING for x in v]
    return frame


def drop_empty(frame, cols=None, keep=None):
    """Drop any column that is entirely missing.

    A column of blanks reads as a broken dashboard. If we hold nothing for a
    measure, the measure does not get a column; what is missing is said once
    in words underneath instead. Returns (frame, list of dropped names).
    """
    keep = set(keep or [])
    gone = []
    for c in list(cols or frame.columns):
        if c not in frame or c in keep:
            continue
        v = frame[c]
        if pd.to_numeric(v, errors="coerce").notna().sum() == 0 and \
           not v.astype(str).str.strip().replace(
                {"": None, "nan": None, "None": None, MISSING: None}).notna().any():
            frame = frame.drop(columns=[c])
            gone.append(c)
    return frame, gone


def window_return(bench, dates=None):
    ps = IDX_RETS.get(bench, {})
    if not ps:
        return np.nan
    v = 1.0
    for (d0, d1), r in sorted(ps.items()):
        if dates and (d0 not in dates or d1 not in dates):
            continue
        v *= (1 + r / 100.0)
    return (v - 1) * 100


# ── MASTHEAD AND TOP NAVIGATION ──────────────────────────────────────────────
n50 = window_return("NIFTY 50")
mid = window_return("Nifty Midcap 100")
ctx = (f"Window {pd.Timestamp(FIRST).strftime('%b %Y')}–"
       f"{pd.Timestamp(LATEST).strftime('%b %Y')} &nbsp;|&nbsp; "
       f"Nifty 50 {n50:+.1f}% &nbsp;|&nbsp; Midcap 100 {mid:+.1f}% "
       f"&nbsp;|&nbsp; derived from holdings")

st.markdown(f"""
<div class="masthead">
  <div><div class="t2">Institutional Equity Sales &middot; Fund Positioning</div>
       <div class="t1">Alpha Radar</div>
       <div class="ctx">{ctx}</div></div>
  <div class="logo">PL CAPITAL<small>Prabhudas Lilladher</small></div>
</div>
<div class="winbar">
  <span>Holdings window <b>{WIN}</b> &middot; {N_SNAPS} monthly snapshot{"" if N_SNAPS == 1 else "s"}
  &middot; everything computed here covers this window and nothing longer{
  "" if N_SNAPS == len(FUND_DATES) else f" &middot; filtered from {WIN_FULL}"}</span>
  <span>Published fund and benchmark returns as at <b>{R.AS_AT}</b>
  &middot; index multiples as at <b>{R.VALUATION_AS_AT}</b></span>
</div>""", unsafe_allow_html=True)

# ── THE TRAIL ────────────────────────────────────────────────────────────────
# One line showing where you are and how you got here. Every crumb behind
# the current page is clickable, which is the whole back-navigation model:
# no browser back button, no dead ends, and the depth you are standing at
# is always visible.
def _crumb(kind, key):
    if kind == "Today":
        return "Today"
    if kind == "House":
        return "The house"
    if key is None:
        return kind
    k = str(key)
    return k if len(k) <= 32 else k[:30] + "…"


_trail = st.session_state.route
_labs = [("" if i == 0 else "› ") + _crumb(k, v)
         for i, (k, v) in enumerate(_trail)]
_w = [max(len(l) * 0.60 + 2.0, 4.5) for l in _labs]
_cols = st.columns(_w + [max(30.0 - sum(_w), 3.0)], gap="small",
                   vertical_alignment="center")
for _i, _lab in enumerate(_labs):
    if _i == len(_labs) - 1:
        _cols[_i].markdown(f'<div class="crumb cur">{_lab}</div>',
                           unsafe_allow_html=True)
    elif _cols[_i].button(_lab, key=_wkey("crumb"), type="tertiary"):
        st.session_state.route = _trail[:_i + 1]
        st.rerun()

KIND, KEY = st.session_state.route[-1]
# The nine analytics bodies further down still switch on VIEW, untouched.
VIEW = KIND


def talking_points(fund):
    out = []
    p = R.perf(fund)
    a1, a3 = R.official_alpha(fund, "1Y"), R.official_alpha(fund, "3Y")
    if p and a1 is not None:
        out.append(("Performance",
                    f"Officially {abs(a1):.2f} points "
                    f"{'ahead of' if a1 > 0 else 'behind'} {p['bench_name']} "
                    f"over 1 year ({p['fund']['1Y']:+.2f}% against "
                    f"{p['bench']['1Y']:+.2f}%)"
                    + (f", and {abs(a3):.2f} points "
                       f"{'ahead' if a3 > 0 else 'behind'} over 3 years."
                       if a3 is not None else ".")))
    bs = BRINSON[BRINSON["Fund"] == fund]
    if not bs.empty:
        al, se = bs["allocation_bps"].sum(), bs["selection_bps"].sum()
        if abs(al) > abs(se) * 1.3:
            w = "edge is" if al >= 0 else "biggest drag is"
            out.append(("What he responds to",
                        f"His {w} sector calls ({al:+,.0f} bps) against stock "
                        f"picking ({se:+,.0f} bps). Either way the sector call "
                        f"is what moves his book, so lead with the macro and "
                        f"the rotation, not single names."))
        elif abs(se) > abs(al) * 1.3:
            w = "edge is" if se >= 0 else "biggest drag is"
            out.append(("What he responds to",
                        f"His {w} stock selection ({se:+,.0f} bps) against "
                        f"sector calls ({al:+,.0f} bps). Single names are "
                        f"what move his book, so he wants bottom-up work "
                        f"and company access."))
        ow = bs.nlargest(3, "avg_active_wt")
        ow = ow[ow["avg_active_wt"] > 0.5]["Sector"].tolist()
        uw = bs.nsmallest(3, "avg_active_wt")
        uw = uw[uw["avg_active_wt"] < -0.5]["Sector"].tolist()
        if ow:
            out.append(("Open with", f"Overweight {', '.join(ow)}, already "
                                     f"positioned and looking to add."))
        if uw:
            out.append(("Do not open with",
                        f"Structurally light {', '.join(uw)}. A pitch here has "
                        f"to win the sector argument first."))
    if not TRADES.empty:
        tr = TRADES[TRADES["Fund"] == fund]
        if len(tr) >= 8:
            mom = 100 * (tr["style"] == "Momentum").mean()
            good = 100 * (tr["timing"] == "Good").mean()
            out.append(("Style",
                        f"{mom:.0f}% of his moves follow the prior trend, so he "
                        + ("chases strength, so bring upgrades and names "
                           "already working" if mom >= 58 else
                           "buys weakness, so bring de-rated names with a "
                           "catalyst" if mom <= 42 else
                           "is style-neutral, so either angle lands")
                        + f". Timing was right on {good:.0f}% of trades."))
    tilt, _ = E.valuation_tilt(df, fund, DATE, R.SECTOR_VALUATION_INDEX,
                               R.valuation, R.pe_vs_median)
    if tilt is not None:
        out.append(("Valuation stance",
                    f"His sector mix sits {abs(tilt):.1f}% "
                    f"{'below' if tilt < 0 else 'above'} those sectors' own "
                    f"5-year median P/E, a "
                    f"{'value' if tilt < -4 else 'growth' if tilt > 4 else 'neutral'}"
                    f" tilt."))
    sibs = [x for x in FAMS[FAM_OF[fund]] if x != fund] if fund in FAM_OF else []
    if sibs:
        out.append(("Covers", "Same book as " + ", ".join(sibs)
                    + ". One call covers all of them."))
    return out


def pitch_line(fund):
    """One sentence for the call list, built from attribution and valuation."""
    bs = BRINSON[BRINSON["Fund"] == fund]
    if bs.empty:
        return "Insufficient history for a pitch line."
    al, se = bs["allocation_bps"].sum(), bs["selection_bps"].sum()
    driver = ("Selection-driven" if abs(se) > abs(al) else "Allocation-driven")
    top = bs.nlargest(1, "avg_active_wt")
    if top.empty:
        return f"{driver} manager, no material sector tilt."
    sec_name = top["Sector"].iloc[0]
    tilt_pp = top["avg_active_wt"].iloc[0]
    idx = R.SECTOR_VALUATION_INDEX.get(sec_name)
    d = R.pe_vs_median(idx) if idx else None
    v = R.valuation(idx) if idx else None
    where = ""
    if d is not None:
        where = (f" at {v['pe']:.1f}x, {abs(d):.0f}% "
                 f"{'below' if d < 0 else 'above'} its 5-year median")
    elif v and v.get("pe"):
        where = f" at {v['pe']:.1f}x"
    ask = ("Pitch single names with company access"
           if driver == "Selection-driven" else
           "Pitch the sector call, not individual names")
    return (f"{driver} manager, overweight {sec_name} by {tilt_pp:+.1f} pp"
            f"{where}. {ask}.")


# ═════════════════════════════════════════════════════════════════════════════
#  1  COMMAND CENTRE
# ═════════════════════════════════════════════════════════════════════════════
#  0  CALL SHEET — one person, everything, in the order a call happens
# ═════════════════════════════════════════════════════════════════════════════
# Every number on this page already exists somewhere else in the app. The
# problem this page solves is not missing analysis, it is that a broker with
# ten minutes before a call had to visit five tabs and assemble the picture
# in his head. Here it is assembled for him, top to bottom, in the order the
# conversation actually goes: who he is, what to open with, how he has done,
# what he got right, where he is positioned, what he owns, what it costs,
# what he risks, what he just did.
# ── Entity-page caches ───────────────────────────────────────────────────────
# Same discipline as the pipeline above: the frame goes in unhashed and the
# window goes in hashed, so these recompute when the date filter moves.
@st.cache_data(show_spinner=False)
def _house(_d, _caps, bench, win):
    return E.house_view(_d, bench, _caps)


@st.cache_data(show_spinner=False)
def _sector_doss(_d, _sr, sector, _mandate, bench, win):
    return E.sector_dossier(_d, _sr, sector, _mandate, bench, CAPS)


@st.cache_data(show_spinner=False)
def _rotation(_d, sector, win):
    return E.sector_rotation(_d, sector)


@st.cache_data(show_spinner=False)
def _stock_doss(_d, company, _mandate, bench, win):
    return E.stock_dossier(_d, company, _mandate, bench, CAPS)


@st.cache_data(show_spinner=False)
def _index_doss(_d, name, win):
    return E.index_dossier(_d, name, CAPS)


@st.cache_data(show_spinner="Working out who owns which sector")
def _secown(_d, _mandate, bench, win):
    return E.sector_ownership(_d, _mandate, bench, CAPS)


@st.cache_data(show_spinner=False)
def _excl(_d, bench, win):
    return E.structural_exclusions(_d, bench)


# ── Shared entity-page blocks ────────────────────────────────────────────────
# A stock page and a sector page are asked the same three questions: who is
# in it, what it did, and what each book made on it. Building those three
# twice guarantees they drift apart, and then the reader has to learn two
# layouts instead of one. So they are built once here and called from both.
def _trail(kind):
    """The most recent entity of this kind behind the current page.

    Arriving at a stock from a fund means the first thing wanted is that
    fund's own dealing in it, not the desk average. The trail already
    records how the reader got here, so nothing extra has to be passed
    around to know that.
    """
    for k, v in reversed(st.session_state.route[:-1]):
        if k == kind and v:
            return v
    return None


def pick_go(label, mapping, kind, state_key, help=None):
    """A dropdown that navigates when you choose from it.

    Fires on change only. Left to fire on every run it would pin the app
    to whatever was last chosen and no other link on the page would work.
    """
    if not mapping:
        return
    sel = st.selectbox(label, ["—"] + list(mapping), index=0,
                       key=state_key, help=help)
    prev = f"_pg_{state_key}"
    if sel != "—" and st.session_state.get(prev) != sel:
        st.session_state[prev] = sel
        goto(kind, mapping[sel])
    elif sel == "—":
        st.session_state[prev] = None


@st.cache_data(show_spinner=False)
def _flows(_d, company, sector, win):
    return E.trade_history(_d, company=company, sector=sector)


@st.cache_data(show_spinner=False)
def _awh(_d, company, sector, _mandate, bench, win):
    return E.active_weight_history(_d, company=company, sector=sector,
                                   mandate_map=_mandate, default_bench=bench)


def dumbbell(pos, what, key):
    """Where each book sits against its own benchmark, as a dumbbell.

    Two dots joined by a line: the index weight and the book's weight. A
    bar chart of the difference hides the thing people ask next, which is
    how big the position is in absolute terms. Four per cent against three
    and forty against thirty-nine are both a point overweight and are not
    the same conversation.
    """
    if pos is None or pos.empty:
        st.caption(f"No book reports a position in {what}.")
        return
    t = pos.copy()
    t = t[(t["fund_wt"] > 0) | (t["bench_wt"] > 0)]
    if t.empty:
        st.caption(f"No book reports a position in {what}.")
        return
    t = t.sort_values("fund_wt")

    fig = go.Figure()
    for r in t.itertuples(index=False):
        fig.add_trace(go.Scatter(
            x=[r.bench_wt, r.fund_wt], y=[r.Fund, r.Fund], mode="lines",
            line=dict(color=GOLD_DIM if r.fund_wt >= r.bench_wt else "#5A2020",
                      width=2),
            showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(
        x=t["bench_wt"], y=t["Fund"], mode="markers", name="Its benchmark",
        marker=dict(color=NEUTRAL, size=9, symbol="circle"),
        hovertemplate="%{y}<br>benchmark %{x:.2f}%<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=t["fund_wt"], y=t["Fund"], mode="markers", name="What he holds",
        marker=dict(color=[GOLD if a >= 0 else RED for a in t["active_pp"]],
                    size=11, symbol="diamond"),
        customdata=t["active_pp"],
        hovertemplate="%{y}<br>holds %{x:.2f}%<br>"
                      "%{customdata:+.2f} pp active<extra></extra>"))
    fig.update_layout(title=f"What each book holds in {what}, against the "
                            f"weight in its own benchmark",
                      xaxis_title="% of portfolio")
    st.caption("Click a marker to open that fund.")
    hit = chart_pick(fig, key=key, axis="y",
                     height=max(320, 24 * len(t)), legend=True,
                     source=SRC_HOLDINGS)
    if hit:
        goto("Fund", hit)


def conviction_block(company=None, sector=None, focus=None, key="conv"):
    """How every book's active weight has moved, month by month.

    The heatmap is deliberately a different shape from everything else on
    the page. One row per book, one column per month, and the colour is
    the active weight: gold where he is above his benchmark, red below.
    Reading across a row shows one manager changing his mind. Reading down
    a column shows the desk moving together, which is the more interesting
    of the two and invisible in any single fund's chart.
    """
    what = company or sector
    h = _awh(df, company, sector, MANDATE, BENCH, WINKEY)
    if h.empty or h["Date"].nunique() < 3:
        st.caption(f"Fewer than three months of positioning in {what} "
                   f"within this range, so there is no path to show. "
                   f"Widen the date filter in the sidebar.")
        return

    piv = h.pivot_table(index="Fund", columns="Date", values="active_pp")
    piv = piv.reindex(piv.iloc[:, -1].sort_values().index)
    cols = [pd.Timestamp(c).strftime("%b %y") for c in piv.columns]

    # Five flat bands rather than a continuous gradient. A smooth ramp
    # asks the reader to judge a shade against a colour bar; five blocks
    # ask them to recognise one of five things, and the second is what a
    # person can do at a glance. The cut points are in percentage points,
    # not percentiles, so the same colour means the same position in every
    # chart on every page.
    lim = max(float(np.nanmax(np.abs(piv.values))) or 1.0, 2.5)
    scale, labels = banded_scale(lim)
    fig = go.Figure(go.Heatmap(
        z=piv.values, x=cols, y=list(piv.index),
        colorscale=scale, zmin=-lim, zmax=lim,
        colorbar=dict(thickness=14, outlinewidth=0,
                      tickfont=dict(size=9), tickmode="array",
                      tickvals=[v for v, _ in labels],
                      ticktext=[t for _, t in labels]),
        hovertemplate="%{y}<br>%{x}<br>%{z:+.2f} pp active<extra></extra>"))
    fig.update_layout(title=f"Active weight in {what}, book by book, month "
                            f"by month")
    st.caption("Five bands, not a gradient: strong gold is more than 2 pp "
               "overweight, pale gold is a small overweight, grey is "
               "roughly at the index, and the two reds are the same on the "
               "other side. Click a cell to open that fund.")
    hit = chart_pick(fig, key=key, axis="y",
                     height=max(340, 22 * len(piv)), legend=False,
                     source=SRC_HOLDINGS)
    if hit:
        goto("Fund", hit)

    first, last = piv.iloc[:, 0], piv.iloc[:, -1]
    delta = (last - first).dropna()
    if delta.empty:
        return
    up = int((delta > 0.1).sum())
    down = int((delta < -0.1).sum())
    mover = delta.abs().idxmax()
    flipped = [f for f in delta.index
               if pd.notna(first.get(f)) and pd.notna(last.get(f))
               and np.sign(first[f]) != np.sign(last[f])
               and abs(first[f]) > 0.1 and abs(last[f]) > 0.1]

    bits = [f"Since {pd.Timestamp(piv.columns[0]):%b %Y}, <b>{up} book"
            f"{'' if up == 1 else 's'} have moved further overweight "
            f"{what} and {down} further underweight</b>."]
    bits.append(f"The biggest change of mind is {mover}, from "
                f"{first[mover]:+.2f} pp to {last[mover]:+.2f} pp.")
    if flipped:
        bits.append(f"{len(flipped)} book{'' if len(flipped) == 1 else 's'} "
                    f"crossed the benchmark outright "
                    f"({', '.join(flipped[:3])}"
                    f"{', and others' if len(flipped) > 3 else ''}), which "
                    f"is a change of view rather than a change of size.")
    st.markdown(f'<div class="note">{" ".join(bits)}</div>',
                unsafe_allow_html=True)

    show = [f for f in [focus, mover] if f and f in piv.index]
    show += [f for f in delta.abs().sort_values(ascending=False).index
             if f not in show][:3 - len(show)]
    if show:
        f2 = go.Figure()
        for i, fd in enumerate(show):
            row = piv.loc[fd]
            f2.add_trace(go.Scatter(
                x=cols, y=row.values, mode="lines+markers", name=str(fd)[:26],
                line=dict(color=GOLD if fd == focus else CAT[i % len(CAT)],
                          width=2.6 if fd == focus else 2),
                marker=dict(size=6),
                hovertemplate="%{x}<br>%{y:+.2f} pp<extra>" + str(fd)
                              + "</extra>"))
        f2.add_hline(y=0, line=dict(color=NEUTRAL, width=1, dash="dot"))
        f2.update_layout(title="The books that changed their mind most"
                               + (f", and {focus}" if focus in show else ""),
                         yaxis_title="pp against own benchmark",
                         hovermode="x unified")
        chart(f2, 300, source=SRC_HOLDINGS)


@st.cache_data(show_spinner=False)
def _tilt(_d, funds, _mandate, bench, by, win):
    return E.tilt_history(_d, list(funds), _mandate, bench, by=by)


def tilt_block(funds, who, by="Sector", key="tilt", top=16, nlines=5):
    """Where he is tilted, and how each tilt has moved.

    The pair that works, and the one this whole app is built around: a
    ranked bar for where he stands now, and the paths beside it for how
    he got there. The bar answers what he believes. The lines answer
    whether he still believes it, which is the half a snapshot throws
    away and the half that tells you what to open a call with.

    Both charts carry the same units, basis points against his own
    benchmark, so the eye can move between them without rescaling.
    """
    t = _tilt(df, tuple(sorted(funds)), MANDATE, BENCH, by, WINKEY)
    thing = "sector" if by == "Sector" else "name"
    if t.empty:
        st.caption(f"No positioning for {who} in this range.")
        return
    last_d = t["Date"].max()
    cur = t[t["Date"] == last_d].set_index("key")
    if cur.empty:
        st.caption(f"No positioning for {who} at the latest snapshot.")
        return

    ranked = cur["active_pp"].abs().sort_values(ascending=False)
    picked = list(ranked.head(top).index)
    g = cur.loc[picked].sort_values("active_pp")

    c1, c2 = st.columns([1.15, 1])
    with c1:
        fig = go.Figure(go.Bar(
            x=g["active_pp"], y=g.index, orientation="h",
            marker_color=[GOLD if v >= 0 else RED for v in g["active_pp"]],
            customdata=np.stack([g["fund_wt"], g["bench_wt"]], axis=-1),
            hovertemplate="%{y}<br>holds %{customdata[0]:.2f}% vs "
                          "benchmark %{customdata[1]:.2f}%<br>"
                          "%{x:+.2f} pp<extra></extra>"))
        fig.update_layout(
            title=f"Where {who} is tilted by {thing}, against "
                  f"{'his own benchmark' if len(funds) > 1 else 'its benchmark'}",
            xaxis_title="pp")
        st.caption(f"Click a bar to open that {thing}.")
        hit = chart_pick(fig, key=f"{key}_bar", axis="y",
                         height=max(320, 24 * len(g)), legend=False,
                         source=SRC_HOLDINGS)
        if hit:
            goto("Sector" if by == "Sector" else "Stock", hit)

    with c2:
        default = list(ranked.head(nlines).index)
        chosen = st.multiselect(
            f"Which {thing}s to track", options=list(ranked.index),
            default=default, key=f"{key}_pick",
            help=f"Starts on his {nlines} largest tilts. Add or remove any "
                 f"{thing} to see its path instead.")
        if chosen:
            wide = t[t["key"].isin(chosen)]
            fig2 = go.Figure()
            for i, k in enumerate(chosen):
                sub = wide[wide["key"] == k].sort_values("Date")
                fig2.add_trace(go.Scatter(
                    x=sub["Date"], y=sub["active_pp"], mode="lines+markers",
                    name=str(k)[:26],
                    line=dict(color=CAT[i % len(CAT)], width=2.2),
                    marker=dict(size=5),
                    hovertemplate="%{x|%b %Y}<br>%{y:+.2f} pp<extra>"
                                  + str(k) + "</extra>"))
            fig2.add_hline(y=0, line=dict(color=NEUTRAL, width=1,
                                          dash="dot"))
            fig2.update_layout(title=f"How each of those {thing}s has "
                                     f"moved, for {who}",
                               yaxis_title="pp against benchmark",
                               hovermode="x unified")
            chart(fig2, max(320, 24 * len(g)) - 60, source=SRC_HOLDINGS)
            st.caption("Above the dotted line is overweight. A line that "
                       "crosses it is a change of view, not a change of "
                       "size.")

    first_d = t["Date"].min()
    f0 = t[t["Date"] == first_d].set_index("key")["active_pp"]
    delta = (cur["active_pp"] - f0.reindex(cur.index)).dropna()
    if not delta.empty:
        up, dn = delta.idxmax(), delta.idxmin()
        st.markdown(f"""<div class="note">
        Since {pd.Timestamp(first_d):%b %Y}, the biggest build is
        <b>{up}</b>, from {f0.get(up, float('nan')):+.2f} pp to
        {cur.loc[up, 'active_pp']:+.2f} pp. The biggest retreat is
        <b>{dn}</b>, from {f0.get(dn, float('nan')):+.2f} pp to
        {cur.loc[dn, 'active_pp']:+.2f} pp. Those two are usually the
        whole conversation.
        </div>""", unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def _coverage():
    return E.load_coverage()


COV = _coverage()


def _why(r):
    """One line a broker can read off the screen, all of it PL's own.

    The rating is left out because it already has a column of its own;
    what belongs here is the case behind it.
    """
    bits = []
    u = r.get("upside")
    if u == u and u is not None:
        bits.append(f"{u:+.0f}% to target")
    t, f = r.get("pe_trailing"), r.get("pe_forward")
    if t == t and f == f and t and f:
        bits.append(f"{t:.0f}x FY{E.FY_TRAILING % 100} to {f:.0f}x "
                    f"FY{E.FY_FORWARD % 100}")
    ro = r.get("roe_forward")
    if ro == ro and ro is not None:
        bits.append(f"RoE {ro:.0f}%")
    rel = r.get("rel_12m")
    if rel == rel and rel is not None:
        bits.append(f"{rel:+.0f}% vs index 12m")
    return " · ".join(b for b in bits if b and b != "nan")


@st.cache_data(show_spinner=False)
def bench_weights_safe(bench, date):
    """Benchmark weights, or an empty series when there is no such index."""
    try:
        return E.bench_weights(df, bench, date) if bench else pd.Series(
            dtype=float)
    except Exception:
        return pd.Series(dtype=float)


def scope_chip(fund=None, manager=None):
    """Say whose numbers these are, with one click to widen out.

    The drill-down used to drop the manager the moment you opened a sector,
    and then showed the whole desk's position in it. That is the wrong
    answer to the question that was asked: clicking Bank from inside his
    book means "his banks", not "everyone's banks". The context travels
    down with you now, and this strip is where you let go of it.
    """
    if not fund and not manager:
        return False
    c1, c2 = st.columns([6, 1.3], vertical_alignment="center")
    who = fund or manager
    with c1:
        st.markdown(
            f'<div class="scopechip">Showing <b>{who}</b> only. '
            f"Weights, active positions and our calls below are his, "
            f"not the whole desk's.</div>", unsafe_allow_html=True)
    with c2:
        if st.button("Show whole desk", key=_wkey("widen"),
                     use_container_width=True,
                     help="Drops the book from the trail and widens to "
                          "every fund."):
            kind, key = st.session_state.route[-1]
            st.session_state.route = [("Today", None), (kind, key)]
            st.rerun()
    return True


def rating_colour(r):
    """Gold for what we like, red for what we do not, grey for no view."""
    u = str(r).upper()
    if u in ("BUY", "ACCUMULATE"):
        return GOLD
    if u in ("REDUCE", "SELL"):
        return RED
    return NEUTRAL


def fund_sector_block(fund, sector, bench, date, key="fs"):
    """One sector, inside one book, with our view on every name in it.

    Three things on one screen: what he holds here, what he is missing
    that we like, and what we think of each. The bars are the page; the
    table underneath is for someone who wants to read the numbers off.
    """
    funds = df[~df["is_index"]]
    his = funds[(funds["Fund"] == fund) & (funds["Date"] == date)
                & (funds["Sector"] == sector)].copy()
    bw = bench_weights_safe(bench, date)

    # Every name the sector contains, from his book and from his index.
    in_bench = set()
    if len(bw):
        lab = df[df["is_index"] & (df["Fund"] == bench)].dropna(
            subset=["Sector"])
        if not lab.empty:
            d = lab["Date"].max()
            in_bench = set(lab[(lab["Date"] == d)
                               & (lab["Sector"] == sector)]["Company"])
    names = sorted(set(his["Company"]) | in_bench)
    if not names:
        st.caption(f"Neither {fund} nor its benchmark holds anything in "
                   f"{sector}.")
        return

    held = his.groupby("Company")["Weight"].sum()
    tick = (funds[funds["Company"].isin(names)]
            .dropna(subset=["BB code"])
            .drop_duplicates("Company").set_index("Company")["BB code"])
    rows = []
    for c in names:
        t = tick.get(c)
        r = {}
        if not COV.empty and t is not None:
            hit = COV[COV["ticker"] == t]
            if len(hit):
                r = hit.iloc[0].to_dict()
        w = float(held.get(c, 0.0))
        b = float(bw.get(c, 0.0)) if len(bw) else np.nan
        rows.append({
            "Company": c, "weight": w, "bench": b, "active": w - b,
            "rating": r.get("rating"), "upside": r.get("upside"),
            "pe_t": r.get("pe_trailing"), "pe_f": r.get("pe_forward"),
            "rel12": r.get("rel_12m"), "holds": w > 0.001,
            "constrained": c in FORCED})
    t = pd.DataFrame(rows)

    n_hold = int(t["holds"].sum())
    n_rated = int(t["rating"].notna().sum())
    miss = t[~t["holds"] & t["rating"].astype(str).str.upper()
             .isin(["BUY", "ACCUMULATE"]) & ~t["constrained"]]
    light = t[t["holds"] & (t["active"] < 0)
              & t["rating"].astype(str).str.upper()
              .isin(["BUY", "ACCUMULATE"]) & ~t["constrained"]]

    k = st.columns(4)
    kpi(k[0], f"His {sector} weight", fmt(float(t["weight"].sum()), "%", 2),
        f"across {n_hold} name{'' if n_hold == 1 else 's'}", TEXT)
    kpi(k[1], "His benchmark", fmt(float(t["bench"].sum()), "%", 2),
        bench or MISSING, TEXT)
    kpi(k[2], "Active", fmt(float(t["active"].sum()), " pp", 2, True),
        "his weight minus the index")
    kpi(k[3], "Where we see room", f"{len(miss) + len(light)}",
        f"{len(miss)} he owns none of, {len(light)} he is light in",
        GOLD if (len(miss) + len(light)) else TEXT)

    # ── What he holds, coloured by what we think of it ──────────────────
    h = t[t["holds"]].sort_values("active")
    if not h.empty:
        fig = go.Figure(go.Bar(
            x=h["active"], y=h["Company"], orientation="h",
            marker_color=[rating_colour(r) for r in h["rating"]],
            customdata=np.stack([h["weight"], h["bench"],
                                 h["rating"].fillna("no view"),
                                 h["upside"].fillna(np.nan)], axis=-1),
            hovertemplate="%{y}<br>holds %{customdata[0]:.2f}% vs index "
                          "%{customdata[1]:.2f}%<br>our call: "
                          "%{customdata[2]}<extra></extra>"))
        fig.update_layout(
            title=f"What {fund} holds in {sector}, against its own index",
            xaxis_title="pp active")
        st.caption("Gold is a name we rate Buy or Accumulate, red is Reduce "
                   "or Sell, grey is one we have no published view on. "
                   "Click a bar to open the name.")
        hit = chart_pick(fig, key=f"{key}_held", axis="y",
                         height=max(300, 24 * len(h)), legend=False,
                         source=f"{SRC_HOLDINGS}; {SRC_COVER}")
        if hit:
            goto("Stock", hit)

    # ── What he is missing that we like ─────────────────────────────────
    gap = pd.concat([miss, light]).sort_values("upside", ascending=False)
    if not gap.empty:
        g = gap.head(14).sort_values("upside")
        fig2 = go.Figure(go.Bar(
            x=g["upside"], y=g["Company"], orientation="h",
            marker_color=GOLD,
            customdata=np.stack([g["weight"], g["bench"],
                                 g["rating"].fillna(""),
                                 g["pe_f"].fillna(np.nan)], axis=-1),
            hovertemplate="%{y}<br>%{customdata[2]} · %{x:+.0f}% upside"
                          "<br>he holds %{customdata[0]:.2f}% vs index "
                          "%{customdata[1]:.2f}%<extra></extra>"))
        fig2.update_layout(
            title=f"Where we see room for him in {sector}",
            xaxis_title="our upside to target, %")
        st.caption("Names we rate positively that he owns none of, or less "
                   "of than the index. Click a bar to open the name.")
        hit2 = chart_pick(fig2, key=f"{key}_gap", axis="y",
                          height=max(260, 24 * len(g)), legend=False,
                          source=SRC_COVER)
        if hit2:
            goto("Stock", hit2)
    else:
        st.caption(f"Nothing we rate positively in {sector} that he is "
                   f"light in. Either he already owns our picks or we have "
                   f"not published here.")

    with st.expander("The numbers behind those bars", expanded=False):
        z = t[["Company", "weight", "bench", "active", "rating", "upside",
               "pe_t", "pe_f", "rel12"]].sort_values("weight",
                                                     ascending=False)
        z.columns = ["Company", "He holds (%)", "Index (%)", "Active (pp)",
                     "Our call", "Upside (%)",
                     f"P/E FY{E.FY_TRAILING % 100}",
                     f"P/E FY{E.FY_FORWARD % 100}", "vs index 12m (%)"]
        pick = table_pick(z, "Company", height=430, key=f"{key}_tbl",
                          column_config={
                              "He holds (%)": st.column_config.NumberColumn(
                                  format="%.2f"),
                              "Index (%)": st.column_config.NumberColumn(
                                  format="%.2f"),
                              "Active (pp)": st.column_config.NumberColumn(
                                  format="%+.2f"),
                              "Upside (%)": st.column_config.NumberColumn(
                                  format="%+.1f"),
                              f"P/E FY{E.FY_TRAILING % 100}":
                                  st.column_config.NumberColumn(
                                      format="%.1f"),
                              f"P/E FY{E.FY_FORWARD % 100}":
                                  st.column_config.NumberColumn(
                                      format="%.1f"),
                              "vs index 12m (%)":
                                  st.column_config.NumberColumn(
                                      format="%+.1f")})
        if pick:
            goto("Stock", pick)
        src(f"{SRC_HOLDINGS}; {SRC_COVER}")

    if int(t["constrained"].sum()):
        st.caption(f"{int(t['constrained'].sum())} name"
                   f"{'' if int(t['constrained'].sum()) == 1 else 's'} here "
                   f"are left out of the room chart: he is not free to act "
                   f"on them.")


def target_sectors_block(fund, bench, date, key="tg"):
    """Which sectors to take him on, ranked by where we have something to say.

    A sector is worth a call when two things are true at once: he is light
    in it, and we rate names inside it that he does not own enough of.
    Either alone is a weak call. He is light in plenty of places where we
    have no view, and we like plenty of names he already owns.
    """
    funds = df[~df["is_index"]]
    his = funds[(funds["Fund"] == fund) & (funds["Date"] == date)]
    if his.empty:
        return
    bw = bench_weights_safe(bench, date)
    lab = df[df["is_index"] & (df["Fund"] == bench)].dropna(subset=["Sector"])
    bsec = pd.Series(dtype=float)
    if not lab.empty and len(bw):
        d = lab["Date"].max()
        m = lab[lab["Date"] == d][["Company", "Sector"]]
        bsec = (m.set_index("Company").join(bw.rename("w"), how="inner")
                 .groupby("Sector")["w"].sum())

    tick = (funds.dropna(subset=["BB code"]).drop_duplicates("Company")
                 .set_index("Company")["BB code"])
    held = his.groupby("Sector")["Weight"].sum()
    held_names = set(his["Company"])
    his_wt = his.groupby("Company")["Weight"].sum()

    rows = []
    for sec in sorted(set(held.index) | set(bsec.index)):
        hw = float(held.get(sec, 0.0))
        b = float(bsec.get(sec, 0.0)) if len(bsec) else np.nan
        act = hw - b

        # Our positive-rated names in this sector that he is light in.
        in_sec = set(df[df["Sector"] == sec]["Company"].dropna())
        n_ideas, best = 0, 0.0
        if not COV.empty:
            for c in in_sec:
                if c in FORCED:
                    continue
                t = tick.get(c)
                if t is None:
                    continue
                hit = COV[(COV["ticker"] == t) & COV["is_positive"]]
                if not len(hit):
                    continue
                w = float(his_wt.get(c, 0.0))
                ibw = float(bw.get(c, 0.0)) if len(bw) else 0.0
                if c not in held_names or w < ibw:
                    n_ideas += 1
                    u = hit.iloc[0].get("upside")
                    if u == u and u is not None:
                        best = max(best, float(u))
        if n_ideas == 0:
            continue
        rows.append({"Sector": sec, "his_wt": hw, "bench_wt": b,
                     "active": act, "ideas": n_ideas, "best_upside": best,
                     # Light where we have ideas scores highest. An
                     # overweight sector still scores, just less, because
                     # a name he lacks is a name he lacks.
                     "score": n_ideas * (1.0 + max(-act, 0.0))})
    t = pd.DataFrame(rows)
    if t.empty:
        st.caption("No sector where we rate names he is light in.")
        return
    t = t.sort_values("score", ascending=False).head(14).sort_values("score")

    fig = go.Figure(go.Bar(
        x=t["ideas"], y=t["Sector"], orientation="h",
        marker_color=[GOLD if a < 0 else GOLD_DIM for a in t["active"]],
        customdata=np.stack([t["his_wt"], t["bench_wt"], t["active"],
                             t["best_upside"]], axis=-1),
        hovertemplate="%{y}<br>%{x} names we rate that he is light in"
                      "<br>he holds %{customdata[0]:.2f}% vs index "
                      "%{customdata[1]:.2f}% (%{customdata[2]:+.2f} pp)"
                      "<br>best upside on our list: "
                      "%{customdata[3]:+.0f}%<extra></extra>"))
    fig.update_layout(title=f"Sectors to take {fund} on, by how much we "
                            f"have to say",
                      xaxis_title="names we rate that he is light in")
    st.caption("Bright gold means he is underweight the sector as well, "
               "which is the stronger call. Click a bar to open that "
               "sector inside his book.")
    hit = chart_pick(fig, key=f"{key}_bar", axis="y",
                     height=max(300, 26 * len(t)), legend=False,
                     source=f"{SRC_HOLDINGS}; {SRC_COVER}")
    if hit:
        goto("Sector", hit)


def manager_funds_block(manager, books, key="mf"):
    """His books, side by side, as one picture.

    Clicking a bar opens that book and keeps him in the trail, so the
    sector and stock pages underneath stay inside the fund rather than
    widening out to the whole desk.
    """
    his = BOARD[BOARD["Fund"].isin(books)].copy()
    if his.empty:
        return
    his["aum"] = his["Fund"].map(R.aum)
    his = his.sort_values("alpha_1y")
    fig = go.Figure(go.Bar(
        x=his["alpha_1y"], y=his["Fund"], orientation="h",
        marker_color=[GOLD if v >= 0 else RED
                      for v in his["alpha_1y"].fillna(0.0)],
        customdata=np.stack([his["bench_name"].fillna(MISSING),
                             his["active_share"].fillna(np.nan),
                             his["aum"].fillna(np.nan)], axis=-1),
        hovertemplate="%{y}<br>%{customdata[0]}<br>"
                      "%{x:+.2f} pp 1Y excess<br>"
                      "active share %{customdata[1]:.1f}%"
                      "<extra></extra>"))
    fig.update_layout(title=f"Every book {manager} runs, against its own "
                            f"benchmark", xaxis_title="1Y excess, pp")
    st.caption("Published returns, each against the index that book is "
               "actually mandated to. Click a bar to open it.")
    hit = chart_pick(fig, key=f"{key}_bar", axis="y",
                     height=max(260, 34 * len(his)), legend=False,
                     source=SRC_OFFICIAL)
    if hit:
        goto("Fund", hit)


def coverage_block(fund, bench, date, key="cov"):
    """What PL can actually say about this book.

    Everything here is PL's own published view crossed with his current
    position. Nothing is invented: the rating is ours, the target is ours,
    the valuations are ours, and the only thing computed is whether his
    weight already agrees with us.
    """
    if COV.empty:
        st.caption("No coverage file loaded. Upload a PL valuation sheet "
                   "on the Data Desk and this fills in.")
        return

    j = E.coverage_join(df, COV, fund, date, bench, CAPS, FORCED)
    if j.empty:
        st.caption("No holdings to match against coverage for this book.")
        return
    acts = E.coverage_actions(j)
    val = E.book_valuation(j)
    held_unc, cov_unheld = E.coverage_gaps(df, COV, fund, date, 0.05, FORCED)

    k = st.columns(4)
    kpi(k[0], "Book we can speak to", fmt(val["covered_pct"], "%", 0),
        f"{val['names']} of his names are rated", TEXT)
    kpi(k[1], f"Trailing P/E", fmt(val["pe_trailing"], "x", 1),
        f"FY{E.FY_TRAILING % 100} actual &middot; weighted harmonic", TEXT)
    kpi(k[2], f"Forward P/E", fmt(val["pe_forward"], "x", 1),
        f"FY{E.FY_FORWARD % 100} estimate &middot; our numbers", TEXT)
    kpi(k[3], "Upside to our targets", fmt(val["upside"], "%", 1, True),
        "weighted across the rated book")

    _n = {a: int((acts["action"] == a).sum()) for a in
          ("Add", "Reinforce", "Trim")} if not acts.empty else {}
    tabs = [f"Add ({_n.get('Add', 0)})",
            f"Reinforce ({_n.get('Reinforce', 0)})",
            f"Trim ({_n.get('Trim', 0)})",
            f"We don't cover ({len(held_unc)})",
            f"He doesn't own ({len(cov_unheld)})"]
    pick = st.segmented_control("Coverage", tabs, default=tabs[0],
                                key=f"{key}_seg",
                                label_visibility="collapsed")
    pick = pick or tabs[0]

    def _acttab(name, lead):
        sub = acts[acts["action"] == name].copy()
        if sub.empty:
            st.caption(f"Nothing falls into {name.lower()} for this book.")
            return
        st.markdown(f'<div class="qa" style="margin-left:0;">{lead}</div>',
                    unsafe_allow_html=True)
        sub["why"] = [ _why(r) for _, r in sub.iterrows() ]
        z = sub[["Company", "Weight", "active_pp", "rating", "cmp", "tp",
                 "upside", "pe_trailing", "pe_forward", "why"]].copy()
        for _c in ("Weight", "active_pp", "cmp", "tp", "upside",
                   "pe_trailing", "pe_forward"):
            z[_c] = pd.to_numeric(z[_c], errors="coerce")
        z.columns = ["Company", "He holds (%)", "Active (pp)", "Our call",
                     "CMP", "Target", "Upside (%)",
                     f"P/E FY{E.FY_TRAILING % 100}",
                     f"P/E FY{E.FY_FORWARD % 100}", "Why"]
        hit = table_pick(z, "Company", height=min(460, 70 + 36 * len(z)),
                         key=f"{key}_{name}",
                         column_config={
                             "He holds (%)": st.column_config.NumberColumn(
                                 format="%.2f"),
                             "Active (pp)": st.column_config.NumberColumn(
                                 format="%+.2f",
                                 help="Against his own mandated benchmark. "
                                      "Negative means he is light versus "
                                      "the index, which is the opening."),
                             "CMP": st.column_config.NumberColumn(
                                 format="%.0f",
                                 help="Our price as at the valuation sheet "
                                      "date, not live."),
                             "Target": st.column_config.NumberColumn(
                                 format="%.0f"),
                             "Upside (%)": st.column_config.NumberColumn(
                                 format="%+.1f"),
                             f"P/E FY{E.FY_TRAILING % 100}":
                                 st.column_config.NumberColumn(
                                     format="%.1f",
                                     help="Last reported full year."),
                             f"P/E FY{E.FY_FORWARD % 100}":
                                 st.column_config.NumberColumn(
                                     format="%.1f",
                                     help="Our estimate. The gap between "
                                          "the two columns is the earnings "
                                          "growth we are underwriting."),
                             "Why": st.column_config.TextColumn(width=300)})
        if hit:
            goto("Stock", hit)
        src(SRC_COVER)

    if pick.startswith("Add"):
        _acttab("Add", "We rate these Buy or Accumulate and he is at or "
                       "below the index weight. Most room to move, so this "
                       "is the list to work down.")
    elif pick.startswith("Reinforce"):
        _acttab("Reinforce", "He is already overweight and we agree. No "
                             "persuading to do, so lead with supply, blocks "
                             "and corporate access rather than the thesis.")
    elif pick.startswith("Trim"):
        _acttab("Trim", "We rate these Reduce or Sell and he owns them above "
                        "the index. The hardest call of the four, and the "
                        "one that earns the most credit when it lands.")
    elif pick.startswith("We don't cover"):
        if held_unc.empty:
            st.caption("Every name in this book has a PL view.")
        else:
            st.markdown(f'<div class="qa" style="margin-left:0;">He owns '
                        f'these and we have no published view, so there is '
                        f'nothing to say if he asks. Each row is a '
                        f'candidate for the next initiation, ordered by how '
                        f'much he owns.</div>', unsafe_allow_html=True)
            z = held_unc[["Company", "Sector", "BB code", "weight",
                          "books"]].copy()
            z.columns = ["Company", "Sector", "Ticker", "Weight (%)",
                         "Books holding it"]
            hit = table_pick(z, "Company", height=min(460, 70 + 36 * len(z)),
                             key=f"{key}_unc", column_config={
                                 "Weight (%)":
                                     st.column_config.NumberColumn(
                                         format="%.2f"),
                                 "Books holding it":
                                     st.column_config.NumberColumn(
                                         format="%d")})
            if hit:
                goto("Stock", hit)
    else:
        if cov_unheld.empty:
            st.caption("He already owns everything we rate positively.")
        else:
            st.markdown('<div class="qa" style="margin-left:0;">We rate '
                        'these Buy or Accumulate and he owns none of them. '
                        'The easiest call to make, because there is no past '
                        'position to defend. Sorted by our own upside.</div>',
                        unsafe_allow_html=True)
            z = cov_unheld.head(40).copy()
            cols = {"company": "Company", "pl_sector": "Our sector",
                    "rating": "Our call", "cmp": "CMP", "tp": "Target",
                    "upside": "Upside (%)",
                    "pe_forward": f"P/E FY{E.FY_FORWARD % 100}",
                    "roe_forward": "RoE (%)", "rel_12m": "vs index 12m (%)",
                    "mcap_bn": "MCap (INR bn)"}
            z = z[[c for c in cols if c in z.columns]].rename(columns=cols)
            table(z, height=min(460, 70 + 36 * len(z)), column_config={
                "CMP": st.column_config.NumberColumn(format="%.0f"),
                "Target": st.column_config.NumberColumn(format="%.0f"),
                "Upside (%)": st.column_config.NumberColumn(format="%+.1f"),
                f"P/E FY{E.FY_FORWARD % 100}":
                    st.column_config.NumberColumn(format="%.1f"),
                "RoE (%)": st.column_config.NumberColumn(format="%.1f"),
                "vs index 12m (%)": st.column_config.NumberColumn(
                    format="%+.1f",
                    help="Share price against the index over 12 months, "
                         "from our own sheet. A big negative beside a Buy "
                         "is the pitch: we still like it and it has been "
                         "sold off."),
                "MCap (INR bn)": st.column_config.NumberColumn(
                    format="%,.0f")})
            src(SRC_COVER)

    if int(j["constrained"].sum()):
        st.caption(f"{int(j['constrained'].sum())} name"
                   f"{'' if int(j['constrained'].sum()) == 1 else 's'} in "
                   f"this book are left out of every list above, because "
                   f"IRDAI caps an insurer's exposure to its own promoter "
                   f"group and he is not free to act on a view there.")


def portfolio_block(fund, bench, date, chg=None, key="pf"):
    """The whole book, in one place, with the ETF split made visible.

    These funds cannot hold their own promoter group directly, so the
    exposure arrives inside a banking ETF instead. Collapsing that into one
    weight is right for every calculation and wrong for a conversation: a
    position somebody chose and a slice that came along inside a wrapper
    are different facts, and one of them is not a view at all.
    """
    pos = E.positions(df, fund, date, bench, CAPS)
    if pos.empty:
        st.caption("No holdings reported for this book at this snapshot.")
        return

    book = df[~df["is_index"] & (df["Fund"] == fund) & (df["Date"] == date)]
    via = book.groupby("Company")["via_etf"].sum()
    pos = pos.copy()
    pos["via"] = pos["Company"].map(via).fillna(0.0)
    pos["direct"] = (pos["fund_wt"] - pos["via"]).clip(lower=0.0)
    pos["chg"] = [(chg or {}).get(c, np.nan) for c in pos["Company"]]
    held = pos[pos["fund_wt"] > 0].sort_values("fund_wt", ascending=False)

    tot = float(held["fund_wt"].sum())
    top10 = float(held.head(10)["fund_wt"].sum())
    via_tot = float(held["via"].sum())
    n_via = int((held["via"] > 0.001).sum())

    k = st.columns(4)
    kpi(k[0], "Names held", f"{len(held)}", f"summing to {tot:.1f}% of the "
        f"book", TEXT)
    kpi(k[1], "Top ten", fmt(100 * top10 / tot if tot else None, "%", 1),
        "share of the equity book", TEXT)
    kpi(k[2], "Held through ETFs", fmt(via_tot, "%", 2),
        f"across {n_via} name{'' if n_via == 1 else 's'}", TEXT)
    _only = held[(held["via"] > 0.001) & (held["direct"] < 0.001)]
    kpi(k[3], "ETF only, no direct", f"{len(_only)}",
        "names reached only through a wrapper",
        GOLD if len(_only) else TEXT)

    if len(_only):
        st.markdown(f"""<div class="note">
        <b>{len(_only)} name{"" if len(_only) == 1 else "s"} in this book
        {"is" if len(_only) == 1 else "are"} held entirely through ETFs,
        with no direct position at all: {", ".join(_only["Company"].head(4))}
        {"and others" if len(_only) > 4 else ""}.</b> That is usually a
        constraint rather than a preference. An insurer's unit-linked funds
        cannot hold their own promoter group, so the exposure comes in
        inside a banking ETF, at whatever weight the index implies rather
        than at a weight anybody chose. Worth knowing before you read the
        active weight on those rows as a decision.
        </div>""", unsafe_allow_html=True)

    q = st.text_input("Find a name or a sector", key=f"{key}_q",
                      placeholder="Start typing, for example HDFC, or Bank",
                      help="Filters the table below. Leave it empty to see "
                           "the whole book.")
    view = held
    if q:
        ql = q.strip().lower()
        view = held[held["Company"].str.lower().str.contains(ql, na=False)
                    | held["Sector"].str.lower().str.contains(ql, na=False)]
        st.caption(f"{len(view)} of {len(held)} names match.")

    show = view[["Company", "Sector", "Cap", "direct", "via", "fund_wt",
                 "bench_wt", "active_wt", "chg", "Status"]].copy()
    show.columns = ["Company", "Sector", "Cap", "Direct (%)", "Via ETF (%)",
                    "Total (%)", "Index (%)", "Active (pp)",
                    "Bought/sold (bps)", "Stance"]
    hit = table_pick(show, "Company", height=460, key=f"{key}_tbl",
                     column_config={
                         "Direct (%)": st.column_config.NumberColumn(
                             format="%.2f",
                             help="Bought as a share, by this manager."),
                         "Via ETF (%)": st.column_config.NumberColumn(
                             format="%.2f",
                             help="Arrived inside an ETF the book holds. "
                                  "Switch off the ETF look-through in the "
                                  "sidebar and this column goes to zero, "
                                  "with the ETF showing as its own line."),
                         "Total (%)": st.column_config.NumberColumn(
                             format="%.2f",
                             help="Direct plus ETF. This is the economic "
                                  "exposure, and what every calculation in "
                                  "this app uses."),
                         "Index (%)": st.column_config.NumberColumn(
                             format="%.2f"),
                         "Active (pp)": st.column_config.NumberColumn(
                             format="%+.2f"),
                         "Bought/sold (bps)": st.column_config.NumberColumn(
                             format="%+,.0f",
                             help=f"Weight now minus weight at the first "
                                  f"snapshot in range, over {WIN}.")})
    if hit:
        goto("Stock", hit)
    st.download_button(
        "Download the whole book as CSV",
        held[["Company", "Sector", "Cap", "direct", "via", "fund_wt",
              "bench_wt", "active_wt"]].to_csv(index=False).encode(),
        file_name=f"{fund.replace(' ', '_')}_{pd.Timestamp(date):%Y_%m}.csv",
        mime="text/csv", key=f"{key}_dl")

    c1, c2 = st.columns(2)
    with c1:
        sec = (held.groupby("Sector")
                   .agg(w=("fund_wt", "sum"), n=("Company", "nunique"))
                   .sort_values("w", ascending=False).head(14)
                   .sort_values("w"))
        f1 = go.Figure(go.Bar(
            x=sec["w"], y=sec.index, orientation="h", marker_color=GOLD_DIM,
            customdata=sec["n"],
            hovertemplate="%{y}<br>%{x:.2f}% across %{customdata} "
                          "names<extra></extra>"))
        f1.update_layout(title="What the book is made of, by sector",
                         xaxis_title="% of portfolio")
        h1 = chart_pick(f1, key=f"{key}_sec", axis="y",
                        height=max(300, 24 * len(sec)), legend=False,
                        source=SRC_HOLDINGS)
        if h1:
            goto("Sector", h1)
    with c2:
        cap = (held.groupby("Cap")
                   .agg(w=("fund_wt", "sum"), n=("Company", "nunique"))
                   .sort_values("w"))
        f2 = go.Figure(go.Bar(
            x=cap["w"], y=cap.index, orientation="h", marker_color=NEUTRAL,
            customdata=cap["n"],
            hovertemplate="%{y}<br>%{x:.2f}% across %{customdata} "
                          "names<extra></extra>"))
        f2.update_layout(title="And by size of company",
                         xaxis_title="% of portfolio")
        chart(f2, max(300, 24 * len(sec)), legend=False, source=SRC_HOLDINGS)
        st.caption("Large, mid and small are read from index membership at "
                   "the latest published lists, not from a market-cap "
                   "cutoff.")


@st.cache_data(show_spinner="Reading the full history")
def _full_rets(_draw, _sr, bench, look):
    """Fund period returns over the whole file, not the filtered window.

    Everything else on this page deliberately obeys the sidebar filter.
    This one cannot: comparing two windows means reaching outside whichever
    one is currently selected.
    """
    return E.fund_period_returns(_draw, _sr, bench)


def _window_stats(frets, idx_rets, name, kind, d0, d1):
    """Compounded return and the shape of it, inside one window."""
    d0, d1 = pd.Timestamp(d0), pd.Timestamp(d1)
    if kind == "Fund":
        sub = frets[(frets["Fund"] == name)
                    & (frets["d0"] >= d0) & (frets["d1"] <= d1)]
        vals = sub.dropna(subset=["fund_ret"]).sort_values("d0")
        rets = list(vals["fund_ret"])
        dates = [vals["d0"].iloc[0]] + list(vals["d1"]) if len(vals) else []
    else:
        per = idx_rets.get(name, {})
        use = sorted(p for p in per if p[0] >= d0 and p[1] <= d1)
        rets = [per[p] for p in use]
        dates = ([use[0][0]] + [p[1] for p in use]) if use else []
    if len(rets) < 1:
        return None

    curve, v = [100.0], 100.0
    for r in rets:
        v *= (1 + r / 100.0)
        curve.append(v)
    arr = np.array(rets, dtype=float)
    return {"months": len(rets), "total": v - 100.0,
            "best": float(arr.max()), "worst": float(arr.min()),
            "vol": float(arr.std(ddof=1) * np.sqrt(12)) if len(arr) > 1
            else np.nan,
            "dates": dates, "curve": curve}


def two_window_block():
    """The same thing, over two periods you choose, side by side."""
    sect("Compare two periods", "der")
    lede("The sidebar filter drives every other number in this app, which "
         "means it can only ever show one window at a time. This panel is "
         "the exception, and the only one: pick two windows and read them "
         "against each other. Nothing here is affected by the sidebar.")

    opts = ([f"Fund · {f}" for f in ALL_FUNDS]
            + [f"Index · {b}" for b in BENCH_ALL])
    dflt = f"Fund · {FUND}" if f"Fund · {FUND}" in opts else opts[0]
    pick = st.selectbox("What to compare", opts, index=opts.index(dflt),
                        key="tw_what")
    kind, name = pick.split(" · ", 1)

    lo, hi = pd.Timestamp(FIRST).date(), pd.Timestamp(LATEST).date()
    mid = (pd.Timestamp(FIRST)
           + (pd.Timestamp(LATEST) - pd.Timestamp(FIRST)) / 2).date()
    c1, c2 = st.columns(2)
    with c1:
        a = st.date_input("First period", value=(lo, mid), min_value=lo,
                          max_value=hi, key="tw_a")
    with c2:
        b = st.date_input("Second period", value=(mid, hi), min_value=lo,
                          max_value=hi, key="tw_b")
    if not (isinstance(a, (tuple, list)) and len(a) == 2
            and isinstance(b, (tuple, list)) and len(b) == 2):
        st.caption("Pick a start and an end for both periods.")
        return

    frets = _full_rets(df_all, STK_RETS, BENCH, bool(LOOK and ETF_MAP))
    sa = _window_stats(frets, IDX_RETS, name, kind, a[0], a[1])
    sb = _window_stats(frets, IDX_RETS, name, kind, b[0], b[1])
    if sa is None or sb is None:
        st.warning("One of those periods holds no complete month for "
                   f"{name}. Widen it, or pick something with a longer "
                   "history.")
        return

    la = f"{pd.Timestamp(a[0]):%b %Y} to {pd.Timestamp(a[1]):%b %Y}"
    lb = f"{pd.Timestamp(b[0]):%b %Y} to {pd.Timestamp(b[1]):%b %Y}"

    k = st.columns(4)
    kpi(k[0], "First period", fmt(sa["total"], "%", 1, True),
        f"{la} &middot; {sa['months']} months")
    kpi(k[1], "Second period", fmt(sb["total"], "%", 1, True),
        f"{lb} &middot; {sb['months']} months")
    kpi(k[2], "Difference", fmt(sb["total"] - sa["total"], " pp", 1, True),
        "second minus first")
    _vd = sb["vol"] - sa["vol"] if (sa["vol"] == sa["vol"]
                                    and sb["vol"] == sb["vol"]) else np.nan
    kpi(k[3], "Volatility change", fmt(_vd, " pp", 1, True),
        "annualised, second minus first", TEXT)

    fig = go.Figure()
    for st_, lab, col in ((sa, la, GOLD), (sb, lb, NEUTRAL)):
        fig.add_trace(go.Scatter(
            x=list(range(len(st_["curve"]))), y=st_["curve"], mode="lines",
            name=lab, line=dict(color=col, width=2.4,
                                dash=None if col == GOLD else "dot"),
            customdata=[pd.Timestamp(d).strftime("%b %Y")
                        for d in st_["dates"]],
            hovertemplate="month %{x}<br>%{customdata}<br>"
                          "₹%{y:.2f}<extra>" + lab + "</extra>"))
    fig.update_layout(
        title=f"₹100 in {name}, each period rebased to its own start",
        xaxis_title="months into the period", yaxis_title="₹",
        hovermode="x unified")
    chart(fig, 360, source=SRC_DERIVED)
    st.caption("Both lines start at 100 on their own first month, so the "
               "shape is comparable even where the periods differ in "
               "length. The month counts above are the honest caveat: a "
               "total over nine months is not a total over fifteen.")

    tbl = pd.DataFrame([
        {"Period": la, "Months": sa["months"], "Total (%)": sa["total"],
         "Best month (%)": sa["best"], "Worst month (%)": sa["worst"],
         "Volatility (% p.a.)": sa["vol"],
         "Value of ₹100": sa["curve"][-1]},
        {"Period": lb, "Months": sb["months"], "Total (%)": sb["total"],
         "Best month (%)": sb["best"], "Worst month (%)": sb["worst"],
         "Volatility (% p.a.)": sb["vol"],
         "Value of ₹100": sb["curve"][-1]}])
    table(tbl, column_config={
        "Months": st.column_config.NumberColumn(format="%d"),
        "Total (%)": st.column_config.NumberColumn(format="%+.2f"),
        "Best month (%)": st.column_config.NumberColumn(format="%+.2f"),
        "Worst month (%)": st.column_config.NumberColumn(
            format="%+.2f",
            help="A broker gets asked about the drawdown more often than "
                 "about the average."),
        "Volatility (% p.a.)": st.column_config.NumberColumn(format="%.2f"),
        "Value of ₹100": st.column_config.NumberColumn(format="%.2f")})
    st.markdown("<div class='csrule'></div>", unsafe_allow_html=True)


def compare_block(pos, company=None, sector=None, focus=None,
                  chart_key="cmp"):
    """Who is in it, who is trading it, and what each of them has made.

    Three questions that were three separate tables, which meant reading
    one book's story across three places. They are one row per book here,
    and the same row by manager, because the desk rings people. Identical
    on a stock page and a sector page by design: the arithmetic underneath
    is the same, so the layout should be too.
    """
    what = company or sector
    mv, sm = _flows(df, company, sector, WINKEY)

    col = "Company" if company else "Sector"
    made = pd.DataFrame()
    if not SCORE.empty and col in SCORE.columns:
        _s = SCORE[SCORE[col] == what]
        if not _s.empty:
            made = (_s.assign(hit=(_s["verdict"] == "Hit").astype(float))
                      .groupby("Fund")
                      .agg(months=("hit", "size"),
                           worth=("contrib_bps", "sum"),
                           hits=("hit", "sum")).reset_index())
            made["right"] = 100 * made["hits"] / made["months"]

    if sm.empty and made.empty:
        st.caption(f"No book held {what} on two consecutive reporting dates "
                   f"in this range, so there is nothing to compare.")
        return

    buyers = int((sm["net_bps"] > 25).sum()) if not sm.empty else 0
    sellers = int((sm["net_bps"] < -25).sum()) if not sm.empty else 0
    netall = float(sm["net_bps"].sum()) if not sm.empty else 0.0
    bits = [f"<b>{buyers} book{'' if buyers == 1 else 's'} added to {what} "
            f"and {sellers} cut it</b> over {WIN}, a net "
            f"{abs(netall):,.0f} bps "
            f"{'bought' if netall >= 0 else 'sold'} across the desk."]
    if not made.empty:
        tot = float(made["worth"].sum())
        bst = made.loc[made["worth"].idxmax()]
        wst = made.loc[made["worth"].idxmin()]
        bits.append(f"The position is worth <b>{tot:+,.0f} bps</b> of active "
                    f"return in total, best for {bst['Fund']} at "
                    f"{bst['worth']:+,.0f} and worst for {wst['Fund']} at "
                    f"{wst['worth']:+,.0f}.")
    bits.append("Buying and selling are counted separately, because a book "
                "that bought 600 bps and sold 550 has been busy in a name "
                "even though it finished where it started. And what a book "
                "made is the position scored, not the share price: you can "
                "be up on a name that fell by being underweight it.")
    st.markdown(f'<div class="note">{" ".join(bits)}</div>',
                unsafe_allow_html=True)

    # ── one row per book ────────────────────────────────────────────────
    base = pd.DataFrame({"Fund": [], "Manager": [], "wt": [], "act": []})
    if pos is not None and not pos.empty:
        base = pos.rename(columns={"fund_wt": "wt", "active_pp": "act"})[
            ["Fund", "Manager", "wt", "act"]].copy()
    tbl = base
    if not sm.empty:
        tbl = (sm[["Fund", "first_wt", "last_wt", "net_bps", "bought_bps",
                   "sold_bps", "action"]]
               .merge(base, on="Fund", how="outer"))
    if not made.empty:
        tbl = tbl.merge(made[["Fund", "worth", "right", "months"]],
                        on="Fund", how="outer")
    if "Manager" not in tbl.columns:
        tbl["Manager"] = ""
    tbl["Manager"] = tbl["Manager"].fillna(
        tbl["Fund"].map(lambda f: str(BOARD[BOARD["Fund"] == f]["manager"]
                                      .iloc[0])
                        if (BOARD["Fund"] == f).any() else ""))

    if focus and focus in set(tbl["Fund"]):
        r = tbl[tbl["Fund"] == focus].iloc[0]
        line = []
        if r.get("action") == r.get("action") and pd.notna(r.get("action")):
            line.append(f"<b>{r['action']}.</b> Went from "
                        f"{r.get('first_wt', float('nan')):.2f}% to "
                        f"{r.get('last_wt', float('nan')):.2f}%, a net "
                        f"{r.get('net_bps', 0):+,.0f} bps: bought "
                        f"{r.get('bought_bps', 0):,.0f} and sold "
                        f"{abs(r.get('sold_bps', 0)):,.0f}.")
        if pd.notna(r.get("worth")):
            line.append(f"The position is worth {r['worth']:+,.0f} bps to "
                        f"him over {int(r['months'])} scored months, right "
                        f"{r['right']:.0f}% of the time.")
        if line:
            st.markdown(f"""<div class="openwith">
              <div class="owhead">{focus} in {what}</div>
              <div class="owline">{" ".join(line)}</div>
            </div>""", unsafe_allow_html=True)

    if not sm.empty:
        _g = sm.sort_values("net_bps")
        _f = go.Figure(go.Bar(
            x=_g["net_bps"], y=_g["Fund"], orientation="h",
            marker_color=[GOLD if v >= 0 else RED for v in _g["net_bps"]],
            customdata=np.stack([_g["first_wt"], _g["last_wt"],
                                 _g["bought_bps"],
                                 _g["sold_bps"].abs()], axis=-1),
            hovertemplate="%{y}<br>%{customdata[0]:.2f}% → "
                          "%{customdata[1]:.2f}%<br>net %{x:+,.0f} bps"
                          "<br>bought %{customdata[2]:,.0f}, sold "
                          "%{customdata[3]:,.0f}<extra></extra>"))
        _f.update_layout(title=f"Net bought or sold in {what} over {WIN}",
                         xaxis_title="bps of portfolio weight")
        st.caption("Click a bar to open that fund.")
        _h = chart_pick(_f, key=f"{chart_key}_{abs(hash(str(what))) % 9973}",
                        axis="y", height=max(300, 22 * len(_g)),
                        legend=False, source=SRC_HOLDINGS)
        if _h:
            goto("Fund", _h)

    gran = st.segmented_control(
        "Compare", ["By fund", "By manager"], default="By fund",
        key=f"gran_{chart_key}_{abs(hash(str(what))) % 9973}",
        label_visibility="collapsed",
        help="The desk rings people, not products, so the manager view "
             "adds his books together.")

    if gran == "By manager":
        agg = (tbl.groupby("Manager")
                  .agg(books=("Fund", "nunique"), wt=("wt", "mean"),
                       act=("act", "mean"), bought_bps=("bought_bps", "sum"),
                       sold_bps=("sold_bps", "sum"),
                       net_bps=("net_bps", "sum"), worth=("worth", "sum"))
                  .reset_index())
        agg = agg[agg["Manager"].astype(str) != ""]
        agg["sold_bps"] = agg["sold_bps"].abs()
        agg = agg.sort_values("worth", ascending=False)
        agg.columns = ["Manager", "Books", "Average holding (%)",
                       "Average active (pp)", "Bought (bps)", "Sold (bps)",
                       "Net (bps)", "Worth (bps)"]
        _hit = table_pick(agg, "Manager",
                          height=min(400, 60 + 36 * len(agg)),
                          column_config={
                              "Average holding (%)":
                                  st.column_config.NumberColumn(
                                      format="%.2f"),
                              "Average active (pp)":
                                  st.column_config.NumberColumn(
                                      format="%+.2f"),
                              "Bought (bps)": st.column_config.NumberColumn(
                                  format="%,.0f"),
                              "Sold (bps)": st.column_config.NumberColumn(
                                  format="%,.0f"),
                              "Net (bps)": st.column_config.NumberColumn(
                                  format="%+,.0f"),
                              "Worth (bps)": st.column_config.NumberColumn(
                                  format="%+,.0f",
                                  help="Summed across his books. Active "
                                       "weight times relative return, every "
                                       "month in range.")})
        if _hit:
            goto("Manager", _hit)
        return

    z = tbl.copy()
    for c in ["wt", "act", "bought_bps", "sold_bps", "net_bps", "worth",
              "right", "action"]:
        if c not in z.columns:
            z[c] = np.nan
    z["sold_bps"] = z["sold_bps"].abs()
    z = z[["Fund", "Manager", "wt", "act", "bought_bps", "sold_bps",
           "net_bps", "worth", "right", "action"]]
    z.columns = ["Fund", "Manager", "Holds (%)", "Active (pp)",
                 "Bought (bps)", "Sold (bps)", "Net (bps)", "Worth (bps)",
                 "Right (%)", "Over the window"]
    z = z.sort_values("Worth (bps)", ascending=False)
    _hit = table_pick(z, "Fund", height=min(440, 60 + 36 * len(z)),
                      column_config={
                          "Holds (%)": st.column_config.NumberColumn(
                              format="%.2f", help="Weight at the latest "
                                                  "snapshot."),
                          "Active (pp)": st.column_config.NumberColumn(
                              format="%+.2f",
                              help="Against each fund's own mandated "
                                   "benchmark, not one index applied to "
                                   "everyone."),
                          "Bought (bps)": st.column_config.NumberColumn(
                              format="%,.0f",
                              help="Every monthly increase added up."),
                          "Sold (bps)": st.column_config.NumberColumn(
                              format="%,.0f",
                              help="Every monthly decrease added up."),
                          "Net (bps)": st.column_config.NumberColumn(
                              format="%+,.0f"),
                          "Worth (bps)": st.column_config.NumberColumn(
                              format="%+,.0f",
                              help="Active weight times relative return, "
                                   "summed over every month in range. What "
                                   "this position added to or cost the fund "
                                   "against its own benchmark."),
                          "Right (%)": st.column_config.NumberColumn(
                              format="%.0f",
                              help="Share of scored months where the sign "
                                   "of the active weight matched the sign "
                                   "of the relative return.")})
    if _hit:
        goto("Fund", _hit)
    src(f"{SRC_HOLDINGS}; {SRC_DERIVED}")


def why_call(mgr, mrow, his, used=()):
    """The single strongest reason to ring this person, as one sentence.

    Every candidate below is true of the manager. Where more than one is
    true, the one nobody above him on the list has already used wins, so
    five rows read as five different situations instead of the same
    sentence with the names swapped. Variety here is a presentation
    choice, not a licence to stretch a fact: if only one reason holds, it
    gets used however many times it comes up.

    Returns (sentence, tone, tag).
    """
    a1 = his["alpha_1y"].dropna()
    turn = float(his["turnover"].mean()) if his["turnover"].notna().any() else 0.0
    la = his.dropna(subset=["last_action_bps"])
    cand = []

    if len(a1) > 1 and (a1 < 0).all():
        cand.append(("behind", "bad",
                     f"All {len(a1)} of his books are behind their mandate "
                     f"over 1 year, the worst by {abs(a1.min()):.1f} pp. He "
                     f"is the most likely buyer of a new idea on this desk."))
    if (mrow is not None and mrow.spread_pp == mrow.spread_pp
            and mrow.spread_pp > 2 and not mrow.one_book):
        cand.append(("spread", "neutral",
                     f"His own books disagree: {mrow.best_fund} is "
                     f"{mrow.best_excess:+.1f} pp against its benchmark "
                     f"while {mrow.worst_fund} is {mrow.worst_excess:+.1f} "
                     f"pp. Ask which book the next idea belongs in."))
    if len(la):
        r = la.loc[la["last_action_bps"].abs().idxmax()]
        cand.append(("move", "neutral",
                     f"His biggest move last month was to "
                     f"{'add to' if r['last_action_bps'] > 0 else 'cut'} "
                     f"{r['last_action_stock']} by "
                     f"{abs(r['last_action_bps']):,.0f} bps in {r['Fund']}. "
                     f"That is the live position to talk about."))
    if (mrow is not None and isinstance(mrow.top_overweight, str)
            and mrow.top_ow_pp == mrow.top_ow_pp):
        cand.append(("position", "neutral",
                     f"His largest active position is {mrow.top_overweight} "
                     f"at {mrow.top_ow_pp:+.1f} pp against the index, held "
                     f"across {mrow.books} book"
                     f"{'' if mrow.books == 1 else 's'}. Start there."))
    if mrow is not None and mrow.median_active_share == mrow.median_active_share:
        cand.append(("active", "neutral",
                     f"He runs {mrow.median_active_share:.0f}% active share "
                     f"across {mrow.books} book"
                     f"{'' if mrow.books == 1 else 's'} and holds "
                     f"{mrow.names_held} names. Plenty of room for "
                     f"something off-index."))
    if len(a1) and (a1 > 0).all():
        cand.append(("ahead", "good",
                     f"Every book is ahead of its mandate, the best by "
                     f"{a1.max():.1f} pp. He does not need rescuing, so "
                     f"lead with supply and access rather than ideas."))
    cand.append(("turnover", "neutral",
                 f"Turning over about {turn:.1f}% of the book a month, "
                 f"one way. Active enough to be worth the call."))

    for tag, tn, line in cand:
        if tag not in used:
            return line, tn, tag
    tag, tn, line = cand[0]
    return line, tn, tag


if KIND == "Today":
    MGR_T = E.manager_rollup(df, BOARD, MANDATE)
    rank = []
    for m in sorted(BOARD["manager"].dropna().unique()):
        his = BOARD[BOARD["manager"] == m]
        mr = MGR_T[MGR_T["Manager"] == m]
        mr = mr.iloc[0] if not mr.empty else None
        ss = float(his["signal_strength"].max()) \
            if his["signal_strength"].notna().any() else 0.0
        rank.append((m, mr, his, ss))
    rank.sort(key=lambda t: -t[3])

    _a1 = BOARD["alpha_1y"].dropna()
    _behind = int((_a1 < 0).sum())
    _turn = (float(SIGS["chg_bps"].abs().sum()) / max(SIGS["Fund"].nunique(), 1)
             if not SIGS.empty else 0.0)
    verdict(
        assume=("That the desk should ring whoever is most likely to "
                "transact, rather than whoever called last."),
        found=(f"{_behind} of {len(_a1)} books are behind their mandate over "
               f"1 year, and the average book moved {_turn:,.0f} bps of "
               f"weight last month."),
        label=("Buyers, not browsers" if _behind >= len(_a1) / 2
               else "A desk in good shape"),
        vtone=("good" if _behind >= len(_a1) / 2 else "neutral"),
        action=("Work down this list. Each name opens one page with "
                "everything you need for that call."))

    _used = set()
    st.markdown(f'<div class="deeper" style="border-top:none;margin-top:4px;">'
                f'{len(rank)} people run these {len(BOARD)} books · ranked '
                f'by how much they look like they need an idea</div>',
                unsafe_allow_html=True)

    for i, (m, mr, his, ss) in enumerate(rank, start=1):
        why, wt, _tag = why_call(m, mr, his, _used)
        _used.add(_tag)
        best = mr.best_excess if mr is not None else None
        _bs = fmt(best, " pp", 1, True)
        _bt = tone(_bs) if best is not None and best == best else TEXT
        nb = len(his)
        c1, c2 = st.columns([11, 1.5], vertical_alignment="center")
        with c1:
            st.markdown(f"""<div class="callrow {wt if wt != 'neutral' else ''}">
              <div class="callrank">{i}</div>
              <div class="callwho"><div class="callname">{m}</div>
                   <div class="callbook">{nb} book{"" if nb == 1 else "s"}
                   &middot; signal {ss:,.0f}/100</div></div>
              <div class="callwhy">{why}</div>
              <div><div class="callnum" style="color:{_bt};">
                   {_bs}</div>
                   <div class="callnumu">best book 1Y</div></div>
            </div>""", unsafe_allow_html=True)
        with c2:
            jump("Open", "Manager", m, stretch=True,
                 help=f"Everything on {m} in one page")

    with st.expander("Why this order", expanded=False):
        st.markdown(f"""<div class="note">
        Ranked on <b>signal strength</b>, the engine's 0&ndash;100 measure of
        how much a book looks like it needs ideas: how much weight it moved
        last month, how far it sits from its index, how many names it holds
        outside the index, and how concentrated it is. Each part is scaled
        across these {len(ALL_FUNDS)} books, so the score is relative to this
        peer group and not to any absolute threshold. A manager takes the
        score of his most active book, because that is the book he will talk
        about. <b>It does not rank skill.</b> A manager at the top of this
        list is busy, not good, and the two are different conversations.
        </div>""", unsafe_allow_html=True)
        st.caption(E.SIGNAL_FORMULA)

    with st.expander("By book instead of by person", expanded=False):
        st.caption("Click any row to open that fund.")
        _b = BOARD[["Fund", "manager", "bench_name", "alpha_1y",
                    "active_share", "signal_strength", "turnover",
                    "holdings"]].copy()
        _b.columns = ["Fund", "Manager", "Benchmark", "1Y excess (pp)",
                      "Active share (%)", "Signal", "Turnover (%/mo)",
                      "Holdings"]
        _b = _b.sort_values("Signal", ascending=False).reset_index(drop=True)
        _sel = st.dataframe(
            _b, hide_index=True, use_container_width=True, height=420,
            on_select="rerun", selection_mode="single-row", key="today_books",
            column_config={
                "1Y excess (pp)": st.column_config.NumberColumn(
                    format="%+.2f", help="Published fund return minus "
                    "published benchmark return over 1 year, net of charges."),
                "Active share (%)": st.column_config.NumberColumn(
                    format="%.1f", help="Share of the book that differs from "
                    "its own mandated benchmark."),
                "Signal": st.column_config.ProgressColumn(
                    format="%.0f", min_value=0, max_value=100,
                    help="How much this book looks like it needs ideas. "
                         "Not a measure of skill."),
                "Turnover (%/mo)": st.column_config.NumberColumn(
                    format="%.1f",
                    help="One-way weight change per month as a share of "
                         "the portfolio: half the sum of absolute weight "
                         "moves, because selling one name to buy another "
                         "shows up twice in the raw sum."),
            })
        _rows = (_sel.get("selection", {}) or {}).get("rows", []) \
            if isinstance(_sel, dict) else []
        if _rows:
            goto("Fund", str(_b.iloc[_rows[0]]["Fund"]))

    with st.expander("One thing to know before any of these calls",
                     expanded=False):
        # Measured on the raw book, before ETF look-through, because the
        # question is what they are allowed to hold directly. The window
        # filter is deliberately not applied: "never held" should mean
        # never, not never since the date you happen to have selected.
        _ex = _excl(df_raw, BENCH, "all-months-raw")
        _t0 = _ex.iloc[0] if not _ex.empty else None
        _ind = bool(_t0 is not None and
                    (df[~df["is_index"]]["Company"] == _t0["Company"]).any())
        _promoter = bool(_t0 is not None and "ICICI" in str(_t0["Company"]).upper())
        if _t0 is None:
            st.caption(f"Every {BENCH} member has been held directly by at "
                       f"least one book at some point.")
        else:
            st.markdown(f"""<div class="note">
            <b>{_t0['Company']} is {_t0['index_wt']:.2f}% of {BENCH}, and no
            book here has held it directly in any of the
            {len(FUND_DATES)} months in this file.</b>
            {"An insurer's unit-linked funds cannot hold their own promoter "
             "group, so this is a licence condition rather than a view."
             if _promoter else
             "Whether that is a constraint or a deliberate call is the "
             "first thing worth asking."}
            {"They are not without the exposure, though: it comes back "
             "through the bank ETFs they hold, which is visible here only "
             "because the ETF look-through is on."
             if _ind else ""}
            <br><br>
            It changes how you read every underweight on this desk.
            </div>""", unsafe_allow_html=True)
            jump("See the whole picture on the house page", "House", None,
                 stretch=True)

elif KIND == "Manager":
    MGRS = sorted(BOARD["manager"].dropna().unique())
    # The route carries who we came here to read about. The picker stays so
    # the page also works when someone lands on it from the sidebar.
    CS_M = KEY if KEY in MGRS else (MGRS[0] if MGRS else None)
    his = BOARD[BOARD["manager"] == CS_M].sort_values("Fund")
    hb = list(his["Fund"])
    c1, c2 = st.columns([1.1, 2])
    with c1:
        _pick = st.selectbox("Who are you calling?", MGRS,
                             index=MGRS.index(CS_M) if CS_M in MGRS else 0,
                             key="cs_mgr",
                             help="Pick the person. His books appear next.")
        if _pick != CS_M:
            goto("Manager", _pick)
    with c2:
        CS_F = st.radio("Which of his books?", hb, horizontal=True,
                        key=f"cs_fund_{CS_M}",
                        help="Everything below is for this book. His other "
                             "books are summarised at the bottom.")

    row = his[his["Fund"] == CS_F].iloc[0]
    p = R.perf(CS_F)
    bname = MANDATE.get(CS_F) or BENCH
    MR = E.manager_rollup(df, BOARD, MANDATE)
    mrow = MR[MR["Manager"] == CS_M]
    mrow = mrow.iloc[0] if not mrow.empty else None

    # ── Identity strip ──────────────────────────────────────────────────
    st.markdown(f"""<div class="csid">
      <div><span class="csname">{CS_M}</span>
           <span class="csmeta">{CS_F} &middot; benchmark {bname}
           {"&middot; since " + p["inception"] if p else ""}</span></div>
      <div class="csmeta">{len(hb)} book{"" if len(hb) == 1 else "s"} on this
           desk{" &middot; " + f"{mrow.distinct_strategies} distinct "
           f"{'strategy' if mrow.distinct_strategies == 1 else 'strategies'}"
           if mrow is not None else ""}</div>
    </div>""", unsafe_allow_html=True)

    bench_note(CS_F, bname)

    k = st.columns(4)
    kpi(k[0], "1Y excess", fmt(R.official_alpha(CS_F, "1Y"), " pp", 2, True),
        f"official &middot; vs {bname[:22]}")
    kpi(k[1], "Active share",
        fmt(row.get("active_share"), "%", 1),
        f"derived &middot; vs own mandate", TEXT)
    kpi(k[2], "AUM", money(R.aum(CS_F), 0, cr=True),
        "official &middot; rupees crore", TEXT)
    kpi(k[3], "Signal strength", fmt(row.get("signal_strength"), "", 0),
        "derived &middot; 0-100 across the peer group", TEXT)

    # ── The only thing he needs in the first ten seconds ────────────────
    st.markdown(f"""<div class="openwith">
      <div class="owhead">Open with this</div>
      <div class="owline">{pitch_line(CS_F)}</div>
    </div>""", unsafe_allow_html=True)

    tps = talking_points(CS_F)
    if tps:
        tcols = st.columns(min(3, len(tps)))
        for i, (h, b) in enumerate(tps[:3]):
            with tcols[i]:
                st.markdown(f'<div class="tpcard"><div class="tph">{h}</div>'
                            f'<div class="tpb">{b}</div></div>',
                            unsafe_allow_html=True)
    if len(tps) > 3:
        with st.expander("More talking points", expanded=False):
            for h, b in tps[3:]:
                st.markdown(f"**{h}** &nbsp; {b}")

    st.markdown("<div class='csrule'></div>", unsafe_allow_html=True)

    if len(hb) > 1:
        qhead(1, f"What does {CS_M} run?",
              f"{len(hb)} books, each measured against its own index. "
              f"Opening one from here keeps him in the trail, so the "
              f"sectors and names underneath stay inside that book.")
        manager_funds_block(CS_M, hb, key=f"mf_{abs(hash(CS_M)) % 9973}")

    qhead(2 if len(hb) > 1 else 1,
          f"Which sectors does {CS_M} back, and how has that moved?",
          (f"Across all {len(hb)} of his books, each counting once so the "
           f"largest does not speak for the rest. The bar is where he "
           f"stands today, the lines are how he got there."
           if len(hb) > 1 else
           "The bar is where he stands today. The lines beside it are how "
           "he got there, so a tilt he has been building reads very "
           "differently from one he has been quietly unwinding."))
    tilt_block(hb, CS_M, by="Sector", key=f"msecT_{abs(hash(CS_M)) % 9973}")

    qhead(3 if len(hb) > 1 else 2,
          f"Which names does {CS_M} back, and how has that moved?",
          "The same pair, one level down. Click any bar to open that name "
          "and see who else on the street is in it.")
    tilt_block(hb, CS_M, by="Company", key=f"mstkT_{abs(hash(CS_M)) % 9973}",
               top=18)

    qhead(4 if len(hb) > 1 else 3,
          f"So what can we actually tell him about {CS_F}?",
          "Our own published rating and target on every name in this book, "
          "crossed with how he is already positioned.")
    coverage_block(CS_F, bname, DATE, key=f"cvm_{abs(hash(CS_F)) % 9973}")

    deeper(f"The long detail on {CS_F}")

    # ── How he has done ─────────────────────────────────────────────────
    with st.expander("How he has done", expanded=False):
        pr = []
        for per in ["1M", "6M", "1Y", "2Y", "3Y", "5Y", "SI"]:
            fr_, br_ = R.official_return(CS_F, per), R.official_bench_return(CS_F, per)
            if fr_ is None and br_ is None:
                continue
            pr.append({"Period": per, "Fund (%)": fr_, "Benchmark (%)": br_,
                       "Excess (pp)": R.official_alpha(CS_F, per)})
        if pr:
            table(numeric(pd.DataFrame(pr),
                          ["Fund (%)", "Benchmark (%)", "Excess (pp)"]),
                  column_config={
                      "Period": st.column_config.TextColumn(width=80, pinned=True),
                      "Fund (%)": st.column_config.NumberColumn(format="%+.2f"),
                      "Benchmark (%)": st.column_config.NumberColumn(format="%+.2f"),
                      "Excess (pp)": st.column_config.NumberColumn(
                          format="%+.2f",
                          help="Fund minus benchmark. Published figures, "
                               "net of charges.")})
            st.caption(f"Published by ICICI Pru Life as at {R.AS_AT}. "
                       f"External data, not computed from the holdings file.")
        gc = E.growth_curves(FUND_RETS, [CS_F])
        if not gc.empty and gc[gc["Series"] == CS_F].shape[0] >= 4:
            fig = go.Figure()
            for s_, g in gc.groupby("Series"):
                g = g.sort_values("Date")
                isb = s_ == "Benchmark"
                fig.add_trace(go.Scatter(
                    x=g["Date"], y=g["value"], mode="lines",
                    name=bname if isb else s_,
                    line=dict(color=NEUTRAL if isb else GOLD, width=2.4,
                              dash="dot" if isb else None),
                    hovertemplate="%{x|%b %Y}<br>\u20b9%{y:.2f}<extra>"
                                  + (bname if isb else s_) + "</extra>"))
            fig.add_hline(y=100, line_dash="dot", line_color="#333")
            fig.update_layout(yaxis_title="Value of \u20b9100 (\u20b9)",
                              xaxis_title="Month end")
            chart(fig, 280, source=f"{SRC_HOLDINGS}; {SRC_DERIVED}. "
                                   f"Derived from holdings, {WIN}.")

    # ── 2. What he got right and wrong ──────────────────────────────────
    with st.expander("What he got right, and what he missed", expanded=False):
        bs = BRINSON[BRINSON["Fund"] == CS_F]
        if bs.empty:
            lede("Not enough history in this window to attribute.")
        else:
            al, se = bs["allocation_bps"].sum(), bs["selection_bps"].sum()
            a, b_ = st.columns([1, 1])
            with a:
                fig = go.Figure(go.Bar(
                    x=[al, se],
                    y=["Did he pick the right sectors?",
                       "Did he pick the right stocks inside them?"],
                    orientation="h",
                    marker_color=[GOOD if al >= 0 else BAD,
                                  GOOD if se >= 0 else BAD],
                    text=[f"{al:+,.0f}", f"{se:+,.0f}"],
                    textposition="outside"))
                fig.update_layout(showlegend=False,
                                  xaxis_title="Contribution to excess return (bps)",
                                  yaxis_title="")
                chart(fig, 210, source=f"{SRC_HOLDINGS}; {SRC_DERIVED}. "
                                       f"Brinson-Fachler, {WIN}.")
            with b_:
                bigger = al if abs(al) > abs(se) else se
                drv = "sector calls" if abs(al) > abs(se) else "stock picking"
                word = "edge" if bigger >= 0 else "biggest drag"
                lead = ("Lead with the macro and the rotation, not single "
                        "names." if drv == "sector calls" else
                        "Lead with single names and company access, not the "
                        "top-down view.")
                st.markdown(f"""<div class="note">
                <b>His {word} is {drv}.</b> Sector allocation contributed
                <b>{al:+,.0f} bps</b> and stock selection
                <b>{se:+,.0f} bps</b> over {WIN}.
                {"Both are negative, so this is where he is losing, not "
                 "winning, which is the opening, not a reason to avoid it."
                 if (al < 0 and se < 0) else ""} {lead}
                </div>""", unsafe_allow_html=True)
                hm = HITS[HITS["Fund"] == CS_F] if not HITS.empty else pd.DataFrame()
                if not hm.empty and "hit_pct" in hm:
                    kpi(st.container(), "Batting average",
                        fmt(float(hm["hit_pct"].iloc[0]), "%", 1),
                        "derived &middot; share of stock-months that beat "
                        "the benchmark", TEXT)
            sc_f = SCORE_CALLS[SCORE_CALLS["Fund"] == CS_F]
            if not sc_f.empty:
                # One row per name, not per name per month. Ranking the raw
                # scorecard put the same stock in the table three times for
                # three good months, which reads as a bug and buries four
                # other names that should have been on the list.
                _agg = (sc_f.groupby(["Company", "Sector"], as_index=False)
                            .agg(months=("contrib_bps", "size"),
                                 avg_active=("active_wt", "mean"),
                                 bps=("contrib_bps", "sum")))
                g1, g2 = st.columns(2)
                for col, d_, ttl in (
                        (g1, _agg.nlargest(6, "bps"),
                         f"His six best calls over {WIN}"),
                        (g2, _agg.nsmallest(6, "bps"),
                         f"His six worst calls over {WIN}")):
                    with col:
                        st.caption(ttl)
                        d_ = d_[["Company", "Sector", "avg_active", "months",
                                 "bps"]].copy()
                        d_.columns = ["Company", "Sector", "Avg active (pp)",
                                      "Months", "Worth (bps)"]
                        table(d_, column_config={
                            "Company": st.column_config.TextColumn(width=150),
                            "Avg active (pp)": st.column_config.NumberColumn(
                                format="%+.2f",
                                help="Averaged over the months he held the "
                                     "position, against his own benchmark."),
                            "Months": st.column_config.NumberColumn(
                                format="%d",
                                help="How many months this name was scored. "
                                     "The total below is summed over them, "
                                     "so a small edge held all year can "
                                     "outrank one big month."),
                            "Worth (bps)": st.column_config.NumberColumn(
                                format="%+.0f")})
                _fsc = SCORE[(SCORE["Fund"] == CS_F) & SCORE["forced"]]
                if not _fsc.empty:
                    st.caption(
                        f"{_fsc['Company'].nunique()} name"
                        f"{'' if _fsc['Company'].nunique() == 1 else 's'} "
                        f"worth {_fsc['contrib_bps'].sum():+,.0f} bps "
                        f"({', '.join(sorted(_fsc['Company'].unique())[:3])}) "
                        f"are left out of these tables and out of his hit "
                        f"rate. IRDAI caps an insurer's exposure to its own "
                        f"promoter group, so he holds none of it directly "
                        f"and the index weight scores as a permanent "
                        f"underweight. It is a licence condition, not a "
                        f"call, and he should not be asked to defend it. "
                        f"Note the sign: over this window the forced "
                        f"underweight has {'helped' if _fsc['contrib_bps'].sum() >= 0 else 'cost'} "
                        f"him, which is luck rather than skill either way.")

    # ── 3. Where he is positioned ───────────────────────────────────────
    with st.expander("Where he is positioned", expanded=False):
        bs = BRINSON[BRINSON["Fund"] == CS_F]
        if not bs.empty:
            st.caption("Sector tilts against his own benchmark, "
                       "averaged over the window")
            t = bs.nlargest(5, "avg_active_wt")[["Sector", "avg_active_wt"]]
            u = bs.nsmallest(5, "avg_active_wt")[["Sector", "avg_active_wt"]]
            tl = pd.concat([u, t]).drop_duplicates("Sector").sort_values("avg_active_wt")
            fig = go.Figure(go.Bar(
                y=tl["Sector"], x=tl["avg_active_wt"], orientation="h",
                marker_color=[GOOD if v >= 0 else BAD for v in tl["avg_active_wt"]],
                text=[f"{v:+.1f}" for v in tl["avg_active_wt"]],
                textposition="outside"))
            fig.update_layout(showlegend=False,
                              xaxis_title="Average active weight (pp of portfolio)",
                              yaxis_title="")
            chart(fig, max(260, 28 * len(tl) + 90),
                  source=f"{SRC_HOLDINGS}; {SRC_DERIVED}. Units: percentage points.")

        TE = E.theme_exposure(df, MANDATE, BENCH)
        te_f = TE[TE["Fund"] == CS_F].sort_values("active_pp", ascending=False) \
            if not TE.empty else pd.DataFrame()
        if not te_f.empty:
            st.caption("Thematic bets. These cut across sectors and cannot "
                       "be read off the table above")
            show = te_f[["Theme", "names_held", "fund_wt", "bench_wt",
                         "active_pp"]].copy()
            show.columns = ["Theme", "Names held (n)", "His weight (%)",
                            "Benchmark (%)", "Active (pp)"]
            table(show, column_config={
                "Theme": st.column_config.TextColumn(width=170, pinned=True),
                "Names held (n)": st.column_config.NumberColumn(format="%d"),
                "His weight (%)": st.column_config.NumberColumn(format="%.2f"),
                "Benchmark (%)": st.column_config.NumberColumn(format="%.2f"),
                "Active (pp)": st.column_config.NumberColumn(
                    format="%+.2f", help="His weight minus the same theme "
                                         "inside his own benchmark.")})
        ce = CAPEXP[(CAPEXP["Fund"] == CS_F) & (CAPEXP["Date"] == DATE)] \
            if not CAPEXP.empty else pd.DataFrame()
        if not ce.empty:
            st.caption("Large, mid and small cap split at the latest snapshot")
            cc = st.columns(len(ce))
            for i, r_ in enumerate(ce.sort_values("Cap").itertuples(index=False)):
                kpi(cc[i], r_.Cap, fmt(r_.pct, "%", 1),
                    "of the equity book", TEXT)

    # ── 4. What he actually owns ────────────────────────────────────────
    with st.expander("His biggest bets, and his whole book", expanded=False):
        cb = CONV[CONV["Fund"] == CS_F] if not CONV.empty else pd.DataFrame()
        if not cb.empty:
            st.caption("Conviction positions, held well above index weight, "
                       "for several months")
            show = cb[["Company", "Sector", "Cap", "periods", "avg_active_wt",
                       "contrib_bps", "win_pct"]].copy()
            show.columns = ["Company", "Sector", "Cap",
                            "Months held (n)", "Avg active (pp)",
                            "Contribution (bps)", "Win rate (%)"]
            table(show, column_config={
                "Company": st.column_config.TextColumn(width=190, pinned=True),
                "Months held (n)": st.column_config.NumberColumn(format="%d"),
                "Avg active (pp)": st.column_config.NumberColumn(format="%+.2f"),
                "Contribution (bps)": st.column_config.NumberColumn(format="%+.0f"),
                "Win rate (%)": st.column_config.ProgressColumn(
                    format="%.0f", min_value=0, max_value=100)})
        book = df[(~df["is_index"]) & (df["Fund"] == CS_F)
                  & (df["Date"] == DATE)].copy()
        if not book.empty:
            bw = E.bench_weights(df, bname, DATE)
            book["Index weight (%)"] = book["Company"].map(
                lambda c: float(bw.get(c, 0.0)))
            book["Active (pp)"] = book["Weight"] - book["Index weight (%)"]
            book["Cap"] = book["Company"].map(
                lambda c: CAPS.get(c, "Unlisted / Other"))
            show = (book[["Company", "Sector", "Cap", "Weight",
                          "Index weight (%)", "Active (pp)"]]
                    .rename(columns={"Weight": "His weight (%)"})
                    .sort_values("His weight (%)", ascending=False))
            st.caption(f"Every one of his {len(show)} holdings at "
                       f"{pd.Timestamp(DATE).strftime('%d %b %Y')}")
            table(show, height=420, column_config={
                "Company": st.column_config.TextColumn(width=210, pinned=True),
                "His weight (%)": st.column_config.NumberColumn(format="%.2f"),
                "Index weight (%)": st.column_config.NumberColumn(format="%.2f"),
                "Active (pp)": st.column_config.NumberColumn(format="%+.2f")})
            st.download_button(
                "Download his book (CSV)",
                show.to_csv(index=False).encode(),
                file_name=f"{CS_F.replace(' ', '_')}_holdings.csv",
                mime="text/csv")

    # ── 5. What his book costs ──────────────────────────────────────────
    with st.expander("How his book is priced", expanded=False):
        pv = E.portfolio_valuation(df, CS_F, DATE, R.SECTOR_VALUATION_INDEX,
                                   R.valuation)
        bv = E.benchmark_valuation(df, bname, DATE, R.SECTOR_VALUATION_INDEX,
                                   R.valuation)
        if pv and pv.get("pe"):
            prem = (100 * (pv["pe"] / bv["pe"] - 1)
                    if (bv and bv.get("pe")) else None)
            vk = st.columns(4)
            kpi(vk[0], "His trailing P/E", fmt(pv["pe"], "x", 2),
                "sector-implied, harmonic mean", TEXT)
            kpi(vk[1], "Benchmark trailing P/E",
                fmt(bv["pe"] if bv else None, "x", 2), bname[:24], TEXT)
            kpi(vk[2], "Premium / discount", fmt(prem, "%", 1, True),
                "positive means he is paying up")
            kpi(vk[3], "His trailing P/B", fmt(pv.get("pb"), "x", 2),
                "sector-implied", TEXT)
            st.caption("Sector-implied: built from the published P/E of each "
                       "sector index he is exposed to, aggregated as a "
                       "weighted harmonic mean. It shows his tilt, not "
                       "whether he owns the cheap bank or the dear one.")
        else:
            lede("Not enough of his book maps to a priced sector index.")

    # ── 6. Risk ─────────────────────────────────────────────────────────
    with st.expander("What he is being paid to take", expanded=False):
        rr = RISK[RISK["Fund"] == CS_F] if not RISK.empty else pd.DataFrame()
        if rr.empty:
            lede("Not enough periods to compute risk measures.")
        else:
            r0 = rr.iloc[0]
            rk = st.columns(4)
            for i, (lbl, key, unit, hlp) in enumerate([
                ("Beta", "beta", "", "Sensitivity to his benchmark. Above 1 "
                                     "means he amplifies index moves."),
                ("Tracking error", "tracking_error", "%",
                 "Annualised standard deviation of his excess return. How "
                 "far he strays from the index."),
                ("Information ratio", "information_ratio", "",
                 "Excess return per unit of tracking error. Skill per unit "
                 "of deviation."),
                ("Sharpe", "sharpe", "",
                 "Return above the risk-free rate per unit of total "
                 "volatility.")]):
                kpi(rk[i], lbl, fmt(r0.get(key), unit, 2),
                    f"derived &middot; {WIN}", TEXT)
            rk2 = st.columns(2)
            kpi(rk2[0], "Treynor", fmt(r0.get("treynor"), "", 2),
                "derived &middot; excess return per unit of beta", TEXT)
            kpi(rk2[1], "Jensen's alpha", fmt(r0.get("jensen"), "%", 2, True),
                "derived &middot; return beyond what his beta explains")
            st.caption("Annualised from monthly observations over the "
                       f"selected window, risk-free rate "
                       f"{E.RISK_FREE_ANNUAL:.2f}% a year.")

    # ── 7. What he just did ─────────────────────────────────────────────
    with st.expander("What he did last month", expanded=False):
        la = LASTACT[LASTACT["Fund"] == CS_F] if not LASTACT.empty else pd.DataFrame()
        if la.empty:
            lede("No position changes detected into the latest snapshot.")
        else:
            up = la[la["chg_bps"] > 0].nlargest(8, "chg_bps")
            dn = la[la["chg_bps"] < 0].nsmallest(8, "chg_bps")
            m1, m2 = st.columns(2)
            for col, d_, ttl in ((m1, up, "Adding to"), (m2, dn, "Cutting")):
                with col:
                    st.caption(ttl)
                    if d_.empty:
                        st.caption(MISSING)
                        continue
                    sh = d_[["Company", "chg_bps", "stance"]].copy()
                    sh.columns = ["Company", "Change (bps)", "Stance"]
                    table(sh, column_config={
                        "Company": st.column_config.TextColumn(width=170),
                        "Change (bps)": st.column_config.NumberColumn(
                            format="%+.0f",
                            help="Change in portfolio weight since the "
                                 "previous snapshot, in basis points.")})

    # ── 8. His other books ──────────────────────────────────────────────
    if len(hb) > 1:
        with st.expander(f"His other {len(hb) - 1} book"
                         f"{'' if len(hb) == 2 else 's'}", expanded=False):
            if mrow is not None and mrow.one_book:
                st.markdown(f"""<div class="note">
                <b>One book in {len(hb)} wrappers.</b> His funds hold the
                same names at the same sizes, so this is a single
                conversation. Which wrapper a client buys is a distribution
                question, not his investment decision.
                </div>""", unsafe_allow_html=True)
            oth = his[["Fund", "bench_name", "alpha_1y", "active_share", "aum"]].copy()
            oth.columns = ["Fund", "Benchmark", "1Y excess (pp)",
                           "Active share (%)", "AUM (\u20b9 Cr)"]
            table(as_text(oth, ["AUM (\u20b9 Cr)"], 0), column_config={
                "Fund": st.column_config.TextColumn(width=200, pinned=True),
                "1Y excess (pp)": st.column_config.NumberColumn(format="%+.2f"),
                "Active share (%)": st.column_config.NumberColumn(format="%.1f")})
            if mrow is not None and mrow.spread_pp and mrow.spread_pp > 1:
                st.markdown(f"""<div class="note">
                <b>His books are {mrow.spread_pp:.2f} pp apart on 1-year
                excess.</b> Best is {mrow.best_fund} at
                {mrow.best_excess:+.2f} pp, weakest is {mrow.worst_fund} at
                {mrow.worst_excess:+.2f} pp. Same person, same month. Worth
                asking what differs between the mandates.
                </div>""", unsafe_allow_html=True)

    deeper("Go deeper on this call")
    # Pickers rather than buttons. Fixing these to his single largest
    # sector answers one question and blocks every other one, and the
    # question on a real call is whichever sector the client just raised.
    _pos_d = E.positions(df, CS_F, DATE, bname, CAPS)
    _stkmap = {}
    if not _pos_d.empty:
        _hh = _pos_d[_pos_d["fund_wt"] > 0].sort_values("fund_wt",
                                                        ascending=False)
        _stkmap = {f"{r.Company}  ·  {r.fund_wt:.2f}%  "
                   f"({r.active_wt:+.2f} pp)": r.Company
                   for r in _hh.itertuples(index=False)}
    _sw = (df[~df["is_index"] & (df["Fund"] == CS_F) & (df["Date"] == DATE)]
           .groupby("Sector")["Weight"].sum().sort_values(ascending=False))
    _secmap = {f"{k}  ·  {v:.1f}%": k for k, v in _sw.items()}

    _d = st.columns([1.5, 1.5, 1, 1])
    with _d[0]:
        pick_go("Any sector in this book", _secmap, "Sector",
                f"mgrsec_{CS_F}",
                help="Every sector he holds, heaviest first, with his "
                     "weight. Opens the whole desk's position in it.")
    with _d[1]:
        pick_go("Any name in this book", _stkmap, "Stock", f"mgrstk_{CS_F}",
                help="Every name he holds, with his weight and how far it "
                     "sits from his benchmark.")
    with _d[2]:
        jump(f"The {CS_F} book", "Fund", CS_F, stretch=True,
             help="One page on this fund")
    with _d[3]:
        jump("The house as a whole", "House", None, stretch=True)

    _d2 = st.columns(4)
    with _d2[0]:
        jump("Full fund analytics", "Fund Profile", None, stretch=True)
    with _d2[1]:
        jump("How it is priced", "Valuation", None, stretch=True)
    with _d2[2]:
        jump("Sector attribution", "Positioning Map", None, stretch=True)
    with _d2[3]:
        jump("Chart against anything", "Compare", None, stretch=True)

    src(f"{SRC_OFFICIAL}; {SRC_HOLDINGS}; {SRC_DERIVED}; {SRC_VAL}")


# ═════════════════════════════════════════════════════════════════════════════
elif VIEW == "Command Centre":
    wavg = np.nan
    if BOARD["alpha_1y"].notna().any():
        w = BOARD["aum"].fillna(BOARD["aum"].median() if
                                BOARD["aum"].notna().any() else 1.0)
        mask = BOARD["alpha_1y"].notna()
        wavg = np.average(BOARD.loc[mask, "alpha_1y"], weights=w[mask])
    n_signals = int(len(SIGS)) if not SIGS.empty else 0

    k = st.columns(4)
    kpi(k[0], "Funds tracked", f"{len(ALL_FUNDS)}",
        f"{len(FAMS)} families · {len(FUND_DATES)} monthly snapshots", TEXT)
    kpi(k[1], "Aggregate AUM", fmt(BOARD["aum"].sum(skipna=True), "", 0),
        f"rupees crore · {int(BOARD['aum'].notna().sum())} of "
        f"{len(ALL_FUNDS)} funds priced", TEXT)
    kpi(k[2], "AUM-weighted 1Y excess", fmt(wavg, " pp", 2, True),
        "official, vs each fund's own benchmark")
    kpi(k[3], "Active signals this month", f"{n_signals}",
        f"position changes across {SIGS['Fund'].nunique() if not SIGS.empty else 0} funds",
        TEXT)

    # ── momentum ribbon, collapsed by default ───────────────────────────────
    if RIBBON.empty:
        st.info("Insufficient history to build the momentum ribbon.")
    else:
      with st.expander("Momentum ribbon: every fund against its own "
                       "benchmark, month by month", expanded=False):
        lede("One panel per fund. The line is cumulative excess return in "
             "percentage points: above the zero line he is ahead of his "
             "mandated benchmark, below it he is behind. Shape matters as "
             "much as level. A line rolling over is a manager losing his "
             "edge.")
        order = (RIBBON.sort_values("Date").groupby("Fund")["excess_cum"]
                 .last().sort_values(ascending=False))
        names = list(order.index)
        ncol = 6
        nrow = int(np.ceil(len(names) / ncol))
        fig = make_subplots(rows=nrow, cols=ncol, subplot_titles=[
            f"{n[:22]}  {order[n]:+.1f}pp" for n in names],
            vertical_spacing=0.09, horizontal_spacing=0.016)
        for i, n in enumerate(names):
            r_, c_ = divmod(i, ncol)
            g = RIBBON[RIBBON["Fund"] == n].sort_values("Date")
            pos = order[n] >= 0
            fig.add_trace(go.Scatter(
                x=g["Date"], y=g["excess_cum"], mode="lines",
                line=dict(color=GOLD if pos else RED, width=1.6),
                fill="tozeroy",
                fillcolor=("rgba(201,162,39,.18)" if pos else "rgba(179,58,58,.18)"),
                name=n, showlegend=False,
                customdata=g["bench_used"],
                hovertemplate=(f"<b>{n}</b><br>vs %{{customdata}}<br>"
                               "%{x|%b %Y}: %{y:+.2f} pp<extra></extra>")),
                row=r_ + 1, col=c_ + 1)
            fig.add_hline(y=0, line_color=NEUTRAL, line_width=1,
                          row=r_ + 1, col=c_ + 1)
        fig.update_xaxes(showticklabels=False, showgrid=False)
        fig.update_yaxes(showgrid=False, tickfont=dict(size=8), zeroline=False)
        for a in fig.layout.annotations:
            a.font.size = 8.5
            a.font.color = TEXT
        chart(fig, 128 * nrow + 40, legend=False,
              source=f"{SRC_HOLDINGS}; {SRC_DERIVED}. Benchmark per fund from "
                     f"{SRC_OFFICIAL}. Units: cumulative excess return, "
                     f"percentage points.")

    # ── signal heatmap, collapsed by default ────────────────────────────────
    @st.cache_data(show_spinner=False)
    def _heat(_df):
        funds = _df[~_df["is_index"]]
        dates = sorted(funds["Date"].unique())
        rows = []
        for d0, d1 in zip(dates, dates[1:]):
            a = funds[funds["Date"] == d0].set_index(["Fund", "Company"])["Weight"]
            b = funds[funds["Date"] == d1].set_index(["Fund", "Company"])["Weight"]
            uni = a.index.union(b.index)
            chg = (b.reindex(uni, fill_value=0) - a.reindex(uni, fill_value=0)) * 100
            chg = chg.reset_index().rename(columns={0: "bps"})
            chg.columns = ["Fund", "Company", "bps"]
            chg["abs"] = chg["bps"].abs()
            pick = chg.loc[chg.groupby("Fund")["abs"].idxmax()]
            for r_ in pick.itertuples(index=False):
                rows.append({"Fund": r_.Fund, "Month": pd.Timestamp(d1),
                             "Company": r_.Company, "bps": r_.bps,
                             "w0": float(a.get((r_.Fund, r_.Company), 0.0)),
                             "w1": float(b.get((r_.Fund, r_.Company), 0.0))})
        return pd.DataFrame(rows)

    heat = _heat(df)
    if heat.empty:
        st.info("Insufficient history for the signal heatmap.")
    else:
      with st.expander("Signal heatmap: the biggest position change each "
                       "fund made, each month", expanded=False):
        lede("Rows are funds, columns are months. Colour is the size of the "
             "biggest single position change that month: gold for a build, "
             "red for a cut. The label is the stock. Hover for the exact "
             "weight before and after.")
        months = sorted(heat["Month"].unique())[-6:]
        h = heat[heat["Month"].isin(months)]
        funds_sorted = list(order.index) if not RIBBON.empty \
            else sorted(h["Fund"].unique())
        funds_sorted = [f for f in funds_sorted if f in set(h["Fund"])]
        z, txt, cd = [], [], []
        for f in funds_sorted:
            zr, tr_, cr = [], [], []
            for mth in months:
                cell = h[(h["Fund"] == f) & (h["Month"] == mth)]
                if cell.empty:
                    zr.append(np.nan); tr_.append(""); cr.append(["", 0, 0])
                else:
                    r_ = cell.iloc[0]
                    zr.append(r_["bps"])
                    tr_.append(r_["Company"].replace(" Ltd.", "")[:15])
                    cr.append([r_["Company"], r_["w0"], r_["w1"]])
            z.append(zr); txt.append(tr_); cd.append(cr)
        fig = go.Figure(go.Heatmap(
            z=z, x=[pd.Timestamp(m).strftime("%b %y") for m in months],
            y=funds_sorted, text=txt, texttemplate="%{text}",
            textfont=dict(size=8, family="IBM Plex Mono"),
            colorscale=[[0, RED], [.5, SURFACE], [1, GOLD]], zmid=0,
            customdata=cd,
            colorbar=dict(title=dict(text="Change<br>bps", font=dict(size=9)),
                          thickness=10, tickfont=dict(size=9)),
            hovertemplate=("<b>%{y}</b> · %{x}<br>%{customdata[0]}<br>"
                           "weight %{customdata[1]:.2f}% to "
                           "%{customdata[2]:.2f}%<br>"
                           "change %{z:+.0f} bps<extra></extra>")))
        fig.update_layout(yaxis=dict(tickfont=dict(size=9), autorange="reversed"),
                          xaxis=dict(side="top"))
        chart(fig, max(420, 23 * len(funds_sorted) + 110), legend=False,
              source=f"{SRC_HOLDINGS}. Units: basis points of portfolio weight "
                     f"(100 bps = 1% of the fund).")

    # ── call priority ───────────────────────────────────────────────────────
    _sv = [f for f in ALL_FUNDS
           if (SLEEVE_LUT.get(f) or {}).get("is_sleeve")]
    if _sv:
        st.caption("Allocation fund" + ("s" if len(_sv) > 1 else "")
                   + " in this list — " + ", ".join(_sv)
                   + " — report only part of the book as equity, so every "
                     "derived figure for " + ("them" if len(_sv) > 1 else "it")
                   + " describes the equity sleeve, not the fund. Official "
                     "returns are unaffected.")

    sect("Call priority — top eight by signal strength", "der")
    lede(E.SIGNAL_FORMULA)
    top8 = BOARD.dropna(subset=["signal_strength"]).nlargest(8, "signal_strength")
    for _, r_ in top8.iterrows():
        f = r_["Fund"]
        a1 = r_["alpha_1y"]
        la = ""
        if pd.notna(r_.get("last_action_stock")):
            la = (f" &nbsp;|&nbsp; last action "
                  f"<b>{r_['last_action_stock']}</b> "
                  f"{r_['last_action_bps']:+.0f} bps")
        c1, c2 = st.columns([5.6, 1])
        with c1:
            st.markdown(
                f'<div style="background:{SURFACE};border:1px solid {BORDER};'
                f'border-left:2px solid {GOLD};padding:9px 14px;margin-bottom:6px;">'
                f'<div style="display:flex;justify-content:space-between;">'
                f'<span style="font-weight:600;font-size:.86rem;">{f}</span>'
                f'<span class="num" style="font-size:.72rem;color:{MUTED};">'
                f'signal {r_["signal_strength"]:.0f}/100 &nbsp;|&nbsp; '
                f'active share {r_["active_share"]:.1f}% &nbsp;|&nbsp; '
                f'1Y excess <span style="color:'
                f'{GOLD if (pd.notna(a1) and a1>0) else RED_TXT};">'
                f'{fmt(a1," pp",2,True)}</span>{la}</span></div>'
                f'<div style="font-size:.74rem;color:{MUTED};margin-top:4px;">'
                f'{pitch_line(f)}</div></div>', unsafe_allow_html=True)
        with c2:
            st.button("Open profile", key=f"go_{f}",
                      on_click=lambda x=f: st.session_state.update(
                          fund_pick=x, view="Fund Profile"))
    src(f"{SRC_HOLDINGS}; alpha from {SRC_OFFICIAL}; valuation in the pitch "
        f"line from {SRC_VAL}.")


# ═════════════════════════════════════════════════════════════════════════════
#  2  FUND PROFILE
# ═════════════════════════════════════════════════════════════════════════════
elif VIEW == "Fund Profile":
    p = R.perf(FUND)
    row = BOARD[BOARD["Fund"] == FUND]
    row = row.iloc[0] if len(row) else None
    mgr = row["manager"] if row is not None else MISSING

    st.markdown(
        f'<div style="border:1px solid {BORDER};border-left:2px solid {GOLD};'
        f'background:{SURFACE};padding:11px 16px;margin:8px 0 8px;">'
        f'<div style="display:flex;justify-content:space-between;align-items:baseline;">'
        f'<div><span style="font-size:1.14rem;font-weight:700;">{FUND}</span>'
        f'<span style="font-size:.78rem;color:{MUTED};margin-left:10px;">{mgr}</span></div>'
        f'<div class="num" style="font-size:.68rem;color:{MUTED};">'
        f'{p["sfin"] if p else ""} &middot; since {p["inception"] if p else MISSING} '
        f'&middot; benchmark <span style="color:{GOLD};">'
        f'{p["bench_name"] if p else BENCH}</span></div></div></div>',
        unsafe_allow_html=True)

    # Style DNA
    bs = BRINSON[BRINSON["Fund"] == FUND]
    tilt, tdet = E.valuation_tilt(df, FUND, DATE, R.SECTOR_VALUATION_INDEX,
                                  R.valuation, R.pe_vs_median)
    nh = int(len(df[(~df["is_index"]) & (df["Fund"] == FUND) &
                    (df["Date"] == DATE)]))
    ow_s = bs.nlargest(2, "avg_active_wt") if not bs.empty else pd.DataFrame()
    uw_s = bs.nsmallest(2, "avg_active_wt") if not bs.empty else pd.DataFrame()
    dna = []
    if row is not None and pd.notna(row.get("active_share")):
        dna.append(f"Runs <b>{row['active_share']:.1f}%</b> active share against "
                   f"{p['bench_name'] if p else BENCH}, holding <b>{nh}</b> names")
    if not ow_s.empty:
        dna.append("Tilts toward " + ", ".join(
            f"<b>{r_.Sector} {r_.avg_active_wt:+.1f} pp</b>"
            for r_ in ow_s.itertuples(index=False)))
    if not uw_s.empty:
        dna.append("Runs light " + ", ".join(
            f"<b>{r_.Sector} {r_.avg_active_wt:+.1f} pp</b>"
            for r_ in uw_s.itertuples(index=False)))
    if row is not None and pd.notna(row.get("turnover")):
        dna.append(f"Turnover <b>{row['turnover']:.1f}% per month</b>, "
                   f"concentration <b>{row['concentration']:.0f}%</b> in the top 10")
    st.markdown('<div class="note">' + "".join(
        f'<div style="padding:3px 0;">— {d}</div>' for d in dna) + "</div>",
        unsafe_allow_html=True)

    ba = E.batting_average(HITMISS)
    bav = ba[ba["Fund"] == FUND]["batting_pct"]

    st.markdown('<div class="sect">Headline numbers</div>',
                unsafe_allow_html=True)
    k = st.columns(4)
    kpi(k[0], "1Y return", fmt(R.official_return(FUND, "1Y"), "%", 2, True),
        f"official &middot; year to {R.AS_AT}")
    kpi(k[1], "1Y excess", fmt(R.official_alpha(FUND, "1Y"), " pp", 2, True),
        f"official &middot; vs {p['bench_name'] if p else BENCH}")
    kpi(k[2], "AUM", money(R.aum(FUND), 0, cr=True),
        "rupees crore &middot; official", TEXT)
    kpi(k[3], "Active share",
        fmt(row["active_share"] if row is not None else None, "%", 1),
        f"derived &middot; at {pd.Timestamp(DATE).strftime('%b %Y')}", TEXT)

    with st.expander("More measures", expanded=False):
        k2 = st.columns(4)
        kpi(k2[0], "NAV", money(R.nav(FUND), 2),
            "rupees per unit &middot; official", TEXT)
        kpi(k2[1], "Tracking error",
            fmt(row["tracking_error"] if row is not None
                and "tracking_error" in row else None, "%", 2),
            f"derived &middot; annualised, {WIN}", TEXT)
        kpi(k2[2], "Batting average",
            fmt(bav.iloc[0] if len(bav) else None, "%", 0),
            f"derived &middot; % of months in {WIN}", TEXT)
        kpi(k2[3], "Valuation tilt", fmt(tilt, "%", 1, True),
            "derived &middot; vs sectors' own 5-year median P/E")
        st.markdown(f"""<div class="note">
        <b>Two clocks on this page, and they do not line up.</b>
        <span class="tag t-off">official</span> is quoted straight from ICICI
        Pru Life's published disclosure, measured to <b>{R.AS_AT}</b>.
        <span class="tag t-der">derived</span> is computed here from the
        holdings file and covers <b>{WIN}</b> and nothing else. Nothing on
        this dashboard calculates a multi-year return from a one-year file.
        </div>""", unsafe_allow_html=True)

    with st.expander("Published multi-year record — external data, not "
                     "computed here", expanded=False):
        st.markdown(f"""<div class="note">
        <b>Every number below is published, not calculated.</b> It is lifted
        from ICICI Pru Life's own fund factsheet as at <b>{R.AS_AT}</b>. Our
        holdings file spans {WIN}, so no 2-year, 3-year or 5-year figure
        anywhere on this dashboard is derived from it. These are here because
        they are the only audited performance record that exists, and a sales
        desk will be asked for them on the call.
        </div>""", unsafe_allow_html=True)
        prows = []
        for per in ["1M", "6M", "1Y", "2Y", "3Y", "4Y", "5Y", "SI"]:
            fr_, br_ = R.official_return(FUND, per), R.official_bench_return(FUND, per)
            if fr_ is None and br_ is None:
                continue
            prows.append({"Period": per, "Fund return (%)": fr_,
                          "Benchmark return (%)": br_,
                          "Excess (pp)": R.official_alpha(FUND, per)})
        if prows:
            pf = numeric(pd.DataFrame(prows),
                         ["Fund return (%)", "Benchmark return (%)",
                          "Excess (pp)"])
            table(pf, column_config={
                "Period": st.column_config.TextColumn(
                    width=90, pinned=True,
                    help="1M and 6M are absolute. 1Y and longer are "
                         "annualised, per the factsheet convention. SI is "
                         "since inception."),
                "Fund return (%)": st.column_config.NumberColumn(
                    format="%+.2f", help="Published fund return, net of "
                                         "charges, from the factsheet."),
                "Benchmark return (%)": st.column_config.NumberColumn(
                    format="%+.2f",
                    help=f"Published return for {p['bench_name'] if p else BENCH}, "
                         f"the fund's own stated benchmark."),
                "Excess (pp)": st.column_config.NumberColumn(
                    format="%+.2f",
                    help="Fund minus benchmark, in percentage points. "
                         "Subtraction of two published figures, nothing more.")})
            src(f"{SRC_OFFICIAL}")
        else:
            lede("No published multi-year record on file for this fund.")

    # ── Start to end of the window ───────────────────────────────────────
    # The NAV line chart is deliberately gone. nav_master.csv currently holds
    # two dates for one fund, and two points draw a straight line that looks
    # like performance but is not one. A number that is true beats a line
    # that is not.
    sect("Start to end of the window", "der")
    gc = E.growth_curves(FUND_RETS, [FUND])
    fs = (gc[gc["Series"] == FUND].sort_values("Date")
          if not gc.empty else pd.DataFrame())
    bq = (gc[gc["Series"] == "Benchmark"].sort_values("Date")
          if not gc.empty else pd.DataFrame())
    f_ret = (float(fs["value"].iloc[-1]) - 100) if len(fs) >= 2 else None
    b_ret = (float(bq["value"].iloc[-1]) - 100) if len(bq) >= 2 else None
    exc = (f_ret - b_ret) if (f_ret is not None and b_ret is not None) else None
    k3 = st.columns(4)
    kpi(k3[0], "Start-to-end return", fmt(f_ret, "%", 2, True),
        f"derived &middot; {WIN}", TEXT)
    kpi(k3[1], "Benchmark, same window", fmt(b_ret, "%", 2, True),
        f"derived &middot; {BENCH}", TEXT)
    kpi(k3[2], "Excess over the window", fmt(exc, " pp", 2, True),
        "derived &middot; fund minus benchmark")
    kpi(k3[3], "Value of ₹100 invested",
        money(float(fs["value"].iloc[-1]) if len(fs) >= 2 else None, 2),
        "derived &middot; started at ₹100", TEXT)
    src(f"{SRC_HOLDINGS}; {SRC_DERIVED}. Units: per cent, percentage points "
        f"and rupees.")

    # The one number most likely to be misread on this page. The official 1Y
    # figure can be positive while the window figure above is deeply
    # negative, and both are right, because they cover different months.
    _o1 = R.official_return(FUND, "1Y")
    if _o1 is not None and f_ret is not None and abs(_o1 - f_ret) > 4:
        st.markdown(f"""<div class="note" style="border-left-color:{BAD};">
        <b>Read this before quoting either number.</b> The official 1Y return
        for this fund is <b>{_o1:+.2f}%</b>, measured over the twelve months
        to {R.AS_AT}. The start-to-end figure above is
        <b>{fmt(f_ret, "%", 2, True)}</b>, measured over {WIN}. Both are
        correct. They disagree because the two windows are not the same
        twelve months: ours contains the March 2026 and September 2026
        drawdowns and stops before the November 2026 rebound. Over our
        window {BENCH} itself did
        <b>{fmt(b_ret, "%", 2, True)}</b>, so the fund\u2019s
        <b>{fmt(exc, " pp", 2, True)}</b> against it is the part that is
        about the manager. <b>On a call, quote the official figure.</b> Use
        the window figures to talk about positioning, not performance.
        </div>""", unsafe_allow_html=True)

    _sl = SLEEVE_LUT.get(FUND)
    if _sl and _sl.get("is_sleeve"):
        st.markdown(f"""<div class="note" style="border-left-color:{BAD};">
        <b>This is an allocation fund, so every derived number on this page
        describes its equity sleeve, not the fund.</b> Its reported equity
        holdings fall to <b>{_sl["min_equity_wt"]:.1f}%</b> of the book at
        the low point and average
        <b>{_sl["mean_equity_wt"]:.1f}%</b>; the balance sits in debt and
        cash, which this file does not carry. Returns here are renormalised
        over the equity it does report, so they answer \u201chow did his
        stock selection do\u201d and not \u201chow did the fund do\u201d.
        Active share, beta and tracking error against an all-equity index
        are overstated for the same reason. The official return above is the
        whole fund and is unaffected.
        </div>""", unsafe_allow_html=True)

    if len(fs) >= 4:
        sect("Value of ₹100 invested, fund against benchmark", "der")
        lede("Built month-on-month from his holdings, <b>not</b> from NAV. It "
             f"tracks the shape of his book against {BENCH} across {WIN}. "
             "Published NAV is the better series and replaces this the moment "
             "<b>nav_master.csv</b> is filled in.")
        fig = go.Figure()
        for s_, g in gc.groupby("Series"):
            g = g.sort_values("Date")
            isb = s_ == "Benchmark"
            fig.add_trace(go.Scatter(
                x=g["Date"], y=g["value"], mode="lines+markers",
                name=BENCH if isb else s_,
                line=dict(color=NEUTRAL if isb else GOLD, width=2.4,
                          dash="dot" if isb else None),
                marker=dict(size=5),
                hovertemplate="%{x|%b %Y}<br>₹%{y:.2f}<extra>"
                              + (BENCH if isb else s_) + "</extra>"))
        fig.add_hline(y=100, line_dash="dot", line_color="#333")
        fig.update_layout(yaxis_title="Value of ₹100 invested (₹)",
                          xaxis_title="Month end")
        chart(fig, 320, source=f"{SRC_HOLDINGS}; {SRC_DERIVED}. Units: "
                               f"rupees, both series start at 100.")
    else:
        lede("Too few month-on-month observations for this fund to draw a "
             "curve that would mean anything, so none is drawn.")

    # ── Real NAV, the moment there is enough of it ───────────────────────
    # Four points is the bar. Two points draw a straight line that looks
    # like performance and is not, which is why the old version of this
    # chart had to go. The switch is automatic: fill nav_master.csv and the
    # published series appears here without a code change.
    _nav = (NAV_DF[NAV_DF["Fund"] == FUND].sort_values("Date")
            if (NAV_STATUS == "ok" and len(NAV_DF)) else pd.DataFrame())
    _nav = (_nav[(_nav["Date"] >= D_FROM) & (_nav["Date"] <= D_TO)]
            if len(_nav) else _nav)
    if len(_nav) >= 4:
        sect("Published NAV against benchmark", "off")
        lede("Real NAV from ICICI Pru Life, rebased to 100 at the first date "
             "in range, against the benchmark over the same dates. This is "
             "the series to quote.")
        base = float(_nav["nav"].iloc[0])
        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=_nav["Date"], y=100 * _nav["nav"] / base,
            mode="lines+markers", name=FUND,
            line=dict(color=GOLD, width=2.4), marker=dict(size=6),
            customdata=_nav["nav"],
            hovertemplate="%{x|%d %b %Y}<br>NAV \u20b9%{customdata:.2f}"
                          "<br>rebased %{y:.1f}<extra></extra>"))
        if not bq.empty:
            bb = bq[(bq["Date"] >= _nav["Date"].min())
                    & (bq["Date"] <= _nav["Date"].max())].sort_values("Date")
            if len(bb) >= 2:
                fig.add_trace(go.Scatter(
                    x=bb["Date"], y=100 * bb["value"] / float(bb["value"].iloc[0]),
                    mode="lines+markers", name=BENCH,
                    line=dict(color=NEUTRAL, width=2.4, dash="dot"),
                    marker=dict(size=5),
                    hovertemplate="%{x|%b %Y}<br>rebased %{y:.1f}"
                                  "<extra>" + BENCH + "</extra>"))
        fig.add_hline(y=100, line_dash="dot", line_color="#333")
        fig.update_layout(yaxis_title="Rebased to 100 at first date",
                          xaxis_title="Date")
        chart(fig, 320, source="nav_master.csv, NAV entered by the desk from "
                               "icicilife.com NAV History; benchmark from "
                               f"{SRC_HOLDINGS}. Units: index, 100 at start.")
        _n0, _n1 = float(_nav["nav"].iloc[0]), float(_nav["nav"].iloc[-1])
        kN = st.columns(3)
        kpi(kN[0], "NAV at start", money(_n0, 2),
            pd.Timestamp(_nav["Date"].iloc[0]).strftime("%d %b %Y"), TEXT)
        kpi(kN[1], "NAV at end", money(_n1, 2),
            pd.Timestamp(_nav["Date"].iloc[-1]).strftime("%d %b %Y"), TEXT)
        kpi(kN[2], "NAV return", fmt(100 * (_n1 / _n0 - 1), "%", 2, True),
            "official &middot; published NAV")
    else:
        _nrows = len(_nav)
        st.caption(f"Published NAV rows on file for this fund in range: "
                   f"{_nrows}. At four or more, this page swaps the derived "
                   f"curve above for a real NAV chart automatically — no "
                   f"code change needed, just rows in nav_master.csv.")

    c1, c2 = st.columns([1.25, 1])
    with c1:
        sect("Sector tilt", "der")
        if not bs.empty:
            t = bs[bs["avg_active_wt"].abs() > 0.25].sort_values("avg_active_wt")
            fig = go.Figure(go.Bar(
                x=t["avg_active_wt"], y=t["Sector"], orientation="h",
                marker_color=[GOLD if v > 0 else RED for v in t["avg_active_wt"]],
                text=[f"{v:+.1f}" for v in t["avg_active_wt"]],
                textposition="outside", textfont=dict(size=9),
                customdata=np.stack([t["avg_fund_wt"], t["avg_bench_wt"],
                                     t["total_bps"]], -1),
                hovertemplate=("<b>%{y}</b><br>His weight %{customdata[0]:.1f}%<br>"
                               "Index %{customdata[1]:.1f}%<br>"
                               "Active %{x:+.2f} pp<br>"
                               "Contribution %{customdata[2]:+.0f} bps<extra></extra>")))
            fig.add_vline(x=0, line_color=NEUTRAL)
            fig.update_layout(xaxis_title="Active weight vs benchmark (pp)",
                              yaxis=dict(tickfont=dict(size=9)))
            chart(fig, max(300, 21 * len(t) + 90), legend=False,
                  source=f"{SRC_HOLDINGS}. Units: percentage points of "
                         f"portfolio weight.")

        sect("Where his edge came from", "der")
        if not bs.empty:
            al, se = bs["allocation_bps"].sum(), bs["selection_bps"].sum()
            it = bs["interaction_bps"].sum()
            lede("Two separate skills, measured separately. Picking the right "
                 "<b>sectors</b> is one job; picking the right <b>stocks "
                 "inside</b> those sectors is a different one. A manager can "
                 "be good at either, both, or neither. Bars to the right of "
                 "zero added to return, bars to the left cost return.")
            labels = ["Did he pick the right sectors?",
                      "Did he pick the right stocks inside them?",
                      "Overlap between the two"]
            vals = [al / 100.0, se / 100.0, it / 100.0]
            fig = go.Figure(go.Bar(
                x=vals, y=labels, orientation="h",
                marker_color=[GOOD if v > 0 else BAD for v in vals],
                text=[f"{v:+.2f} pp" for v in vals], textposition="outside",
                textfont=dict(size=11),
                hovertemplate="<b>%{y}</b><br>%{x:+.2f} pp of "
                              "active return<extra></extra>"))
            fig.add_vline(x=0, line_color=NEUTRAL)
            fig.update_layout(
                xaxis_title="Contribution to return above the benchmark "
                            "(percentage points)",
                yaxis=dict(tickfont=dict(size=11), autorange="reversed"))
            chart(fig, 230, legend=False,
                  source=f"Brinson-Fachler (1985) attribution on "
                         f"{SRC_HOLDINGS}. Units: percentage points (pp).")
            total = (al + se + it) / 100
            driver = ("sector calls" if abs(al) > abs(se) else "stock picking")
            st.markdown(
                f'<div class="note"><b>In one line.</b> Over the window he '
                f'added <b>{total:+.2f} pp</b> against his benchmark, and the '
                f'bigger half of that came from <b>{driver}</b>. '
                + ("Sell him the macro and the rotation."
                   if driver == "sector calls" else
                   "Sell him bottom-up work and company access.")
                + "</div>", unsafe_allow_html=True)

    with c2:
        hist = df[(~df["is_index"]) & (df["Fund"] == FUND)]
        nper = hist["Date"].nunique()
        held = hist.groupby("Company")["Date"].nunique()
        always = sorted(held[held >= max(3, int(0.8 * nper))].index)
        bw = E.bench_weights(df, BENCH, DATE)
        never = sorted(set(bw[bw > 0.15].index) - set(held.index))

        sect("What he always owns", "der")
        lede(f"Held in at least 80% of the {nper} snapshots. Block interest in "
             f"these has a ready buyer.")
        st.markdown(" ".join(f'<span class="pill p-ow">{x}</span>'
                             for x in always[:16])
                    or f'<span style="color:{MUTED};font-size:.75rem;">'
                       f'Nothing held that consistently.</span>',
                    unsafe_allow_html=True)

        sect("What he never buys", "der")
        lede(f"In {BENCH} above 0.15% weight, never held in any snapshot. Each "
             f"is a view worth asking about, or a mandate limit worth knowing.")
        st.markdown(" ".join(f'<span class="pill p-n">{x}</span>'
                             for x in never[:16])
                    or f'<span style="color:{MUTED};font-size:.75rem;">'
                       f'Owns everything material in the index.</span>',
                    unsafe_allow_html=True)
        src(f"{SRC_HOLDINGS}")

        sect("How to pitch him")
        for head, line in talking_points(FUND):
            st.markdown(
                f'<div style="background:{SURFACE};border-left:2px solid {GOLD};'
                f'padding:7px 11px;margin-bottom:5px;">'
                f'<div style="font-size:.55rem;letter-spacing:1.3px;color:{GOLD};'
                f'text-transform:uppercase;">{head}</div>'
                f'<div style="font-size:.75rem;line-height:1.45;margin-top:2px;">'
                f'{line}</div></div>', unsafe_allow_html=True)

    # Conviction bets
    sect("Conviction bets — persistently overweight by 2 pp or more", "der")
    cb = E.conviction_bets(SCORE, min_active=2.0, min_periods=4)
    cbf = cb[cb["Fund"] == FUND] if not cb.empty else pd.DataFrame()
    if cbf.empty:
        lede("No position held more than 2 pp above index weight for four "
             "periods or more.")
    else:
        show = cbf[["Company", "Sector", "Cap", "periods", "avg_active_wt",
                    "contrib_bps", "win_pct"]].copy()
        # Price the sector each name sits in, so a reader can see at a glance
        # whether his biggest conviction sits in a cheap or a dear part of
        # the market. Per-stock P/E is not in our data, so we do not pretend.
        n50 = (R.valuation("NIFTY 50") or {}).get("pe")
        sec_pe, sec_med, sec_rel = [], [], []
        for sc in show["Sector"]:
            iv = R.SECTOR_VALUATION_INDEX.get(sc)
            v = R.valuation(iv) if iv else None
            pe = v.get("pe") if v else None
            sec_pe.append(pe)
            sec_med.append(v.get("med5") if v else None)
            sec_rel.append(100 * (pe / n50 - 1) if (pe and n50) else None)
        show["sec_pe"], show["sec_med"], show["sec_rel"] = sec_pe, sec_med, sec_rel
        show.columns = ["Company", "Sector", "Cap", "Months held (n)",
                        "Avg active weight (pp)", "Contribution (bps)",
                        "Win rate (%)", "Sector trailing P/E (x)",
                        "Sector 5-yr median P/E (x)",
                        "Sector P/E vs Nifty 50 (%)"]
        show, gone = drop_empty(show, ["Sector trailing P/E (x)",
                                       "Sector 5-yr median P/E (x)",
                                       "Sector P/E vs Nifty 50 (%)"])
        table(numeric(show, [c for c in show.columns
                             if c not in ("Company", "Sector", "Cap")]),
              column_config={
            "Company": st.column_config.TextColumn(width=190, pinned=True),
            "Months held (n)": st.column_config.NumberColumn(
                format="%d",
                help="Months he carried this name more than 2 pp above its "
                     "index weight, inside the analysis window."),
            "Avg active weight (pp)": st.column_config.NumberColumn(
                format="%+.2f",
                help="Average weight above the benchmark, in percentage "
                     "points of the portfolio."),
            "Contribution (bps)": st.column_config.NumberColumn(
                format="%+.1f",
                help="What the position added or cost, in basis points of "
                     "fund return, over the window."),
            "Win rate (%)": st.column_config.ProgressColumn(
                format="%.0f", min_value=0, max_value=100,
                help="Share of the months held in which the stock beat the "
                     "benchmark."),
            "Sector trailing P/E (x)": st.column_config.NumberColumn(
                format="%.2f",
                help="Trailing twelve-month P/E of the sector index this "
                     "name sits in, published by NSE. Not the stock's own "
                     "P/E, which is not in our data."),
            "Sector 5-yr median P/E (x)": st.column_config.NumberColumn(
                format="%.2f",
                help="NSE published external data: median trailing P/E of "
                     "that sector index over five years."),
            "Sector P/E vs Nifty 50 (%)": st.column_config.NumberColumn(
                format="%+.1f",
                help="Sector premium or discount to the broad market on "
                     "trailing P/E. Positive means the sector is dearer "
                     "than the Nifty 50.")})
        st.markdown(f"""<div class="note">
        <b>These are sector multiples, not stock multiples.</b> A stock-level
        trailing P/E would be the better column and it is the one a manager
        will quote at you, but <code>icici_data.csv</code> carries only fund,
        manager, company, sector, Bloomberg code, date and weight. There is
        no price and no earnings line in it for any of the
        {df[~df["is_index"]]["Company"].nunique()} names, so a per-stock P/E
        cannot be computed here and is not invented. One per-stock
        fundamentals export keyed on the Bloomberg code turns these three
        columns into real stock-versus-sector columns.
        </div>""", unsafe_allow_html=True)
        if gone:
            st.caption("Not shown because no value is published for any name "
                       "in this table: " + ", ".join(gone) + ".")
    src(f"{SRC_HOLDINGS}; {SRC_DERIVED}; sector multiples from {SRC_VAL}")

    # Hit / miss grid
    sect("Hit and miss — did his biggest overweight work, month by month", "der")
    lede("For each month we take the single largest overweight he was carrying "
         "and ask whether that stock beat the benchmark over the following "
         "period. Gold is a hit, red is a miss.")
    hmf = HITMISS[HITMISS["Fund"] == FUND] if not HITMISS.empty else pd.DataFrame()
    if hmf.empty:
        st.info("Insufficient history.")
    else:
        hmf = hmf.sort_values("d0")
        fig = go.Figure(go.Bar(
            x=[pd.Timestamp(d).strftime("%b %y") for d in hmf["d1"]],
            y=hmf["rel_ret"],
            marker_color=[GOLD if v == "Hit" else RED for v in hmf["verdict"]],
            text=[f"{c.replace(' Ltd.','')[:14]}" for c in hmf["Company"]],
            textposition="outside", textfont=dict(size=8),
            customdata=np.stack([hmf["Company"], hmf["active_wt"],
                                 hmf["verdict"]], -1),
            hovertemplate=("%{x}<br><b>%{customdata[0]}</b><br>"
                           "active weight %{customdata[1]:+.2f} pp<br>"
                           "stock vs benchmark %{y:+.2f} pp<br>"
                           "<b>%{customdata[2]}</b><extra></extra>")))
        fig.add_hline(y=0, line_color=NEUTRAL)
        fig.update_layout(yaxis_title="Largest overweight vs benchmark (pp)")
        chart(fig, 330, legend=False,
              source=f"{SRC_HOLDINGS}; {SRC_DERIVED}. Units: percentage points.")

        bysec = E.batting_by_sector(SCORE)
        bysec = bysec[bysec["Fund"] == FUND].nlargest(12, "bets")
        if not bysec.empty:
            show = bysec[["Sector", "bets", "win_pct", "contrib_bps",
                          "avg_active"]].copy()
            show.columns = ["Sector", "Active positions (stock-months)", "Win rate (%)",
                            "Contribution (bps)", "Avg active (pp)"]
            table(show, column_config={
                "Active positions (stock-months)": st.column_config.NumberColumn(
                    format="%d", help=STOCK_MONTH_HELP),
                "Win rate (%)": st.column_config.ProgressColumn(
                    format="%.0f", min_value=0, max_value=100),
                "Contribution (bps)": st.column_config.NumberColumn(format="%+.0f"),
                "Avg active (pp)": st.column_config.NumberColumn(format="%+.2f")})
            src(f"{SRC_HOLDINGS}; {SRC_DERIVED}")

    # Four panels: cap, trade quality, long/short, money curve
    sect("Size, trade quality, and the value of his money", "der")
    q1, q2 = st.columns(2)

    with q1:
        st.markdown('<div class="lede"><b>Cap movement.</b> Large, mid and '
                    'small cap weight over time, as a share of portfolio.</div>',
                    unsafe_allow_html=True)
        capx = E.cap_exposure(df, CAPS)
        t = capx[capx["Fund"] == FUND]
        ORDER = ["Large", "Mid", "Small", "Unlisted / Other"]
        # Cap buckets are categories, not outcomes, so they use the
        # categorical palette and leave gold and red to mean good and bad.
        CAPCOL = {"Large": CAT[0], "Mid": CAT[1], "Small": CAT[2],
                  "Unlisted / Other": NEUTRAL}
        fig = go.Figure()
        for b in ORDER:
            tb = t[t["Cap"] == b].sort_values("Date")
            if tb.empty:
                continue
            fig.add_trace(go.Scatter(
                x=tb["Date"], y=tb["pct"], name=b, mode="lines",
                stackgroup="one", line=dict(width=.5, color=CAPCOL[b]),
                fillcolor=CAPCOL[b],
                hovertemplate=f"<b>{b}</b><br>%{{y:.1f}}%<extra></extra>"))
        fig.update_layout(yaxis_title="% of portfolio weight",
                          yaxis=dict(range=[0, 100]))
        chart(fig, 300, source=f"{SRC_HOLDINGS}. Cap buckets from index "
                               f"membership. Units: % of portfolio.")

        st.markdown('<div class="lede"><b>Long book against short book.</b> '
                    'A long-only fund holds no shorts, so the honest analogue '
                    'is the overweight book against the '
                    'underweight-versus-benchmark book.</div>',
                    unsafe_allow_html=True)
        ls = E.long_short_split(SCORE)
        lsf = ls[ls["Fund"] == FUND] if not ls.empty else pd.DataFrame()
        if not lsf.empty:
            show = lsf[["side", "bets", "win_pct", "contrib_bps",
                        "avg_active_wt"]].copy()
            show.columns = ["Book", "Active positions (stock-months)", "Win rate (%)",
                            "Contribution (bps)", "Avg active (pp)"]
            show["Book"] = show["Book"].map({"Overweight": "Long (overweight)",
                                             "Underweight": "Short (underweight)"})
            table(show, column_config={
                "Active positions (stock-months)": st.column_config.NumberColumn(
                    format="%d", help=STOCK_MONTH_HELP),
                "Win rate (%)": st.column_config.NumberColumn(format="%.1f"),
                "Contribution (bps)": st.column_config.NumberColumn(format="%+.0f"),
                "Avg active (pp)": st.column_config.NumberColumn(format="%+.2f")})
            src(f"{SRC_HOLDINGS}; {SRC_DERIVED}")

    with q2:
        st.markdown('<div class="lede"><b>Buy and sell quality.</b> Every '
                    'position change, judged by what the stock did the next '
                    'period. "Sold and missed" is the play he gave up.</div>',
                    unsafe_allow_html=True)
        tq = E.trade_quality(TRADES)
        tqf = tq[tq["Fund"] == FUND] if not tq.empty else pd.DataFrame()
        if tqf.empty:
            st.info("Too few position changes.")
        else:
            QORDER = ["Bought and won", "Bought and lost",
                      "Sold and avoided", "Sold and missed"]
            # Two of these four are good calls and two are bad ones, so
            # they follow the same gold/red rule as everything else.
            QCOL = {"Bought and won": GOOD, "Bought and lost": BAD,
                    "Sold and avoided": GOOD, "Sold and missed": BAD}
            tqf = tqf.set_index("quadrant").reindex(QORDER).reset_index()
            fig = go.Figure(go.Bar(
                x=tqf["quadrant"], y=tqf["trades"].fillna(0),
                marker_color=[QCOL[q] for q in tqf["quadrant"]],
                text=[f"{int(v) if pd.notna(v) else 0}" for v in tqf["trades"]],
                textposition="outside", textfont=dict(size=10),
                customdata=np.stack([tqf["avg_next_ret"].fillna(0),
                                     tqf["total_bps"].fillna(0)], -1),
                hovertemplate=("<b>%{x}</b><br>%{y:.0f} trades<br>"
                               "avg next-period move %{customdata[0]:+.1f}%<br>"
                               "net %{customdata[1]:+.0f} bps<extra></extra>")))
            fig.update_layout(yaxis_title="Number of trades (n)",
                              xaxis=dict(tickfont=dict(size=9)))
            chart(fig, 300, legend=False,
                  source=f"{SRC_HOLDINGS}; {SRC_DERIVED}. Units: trade count; "
                         f"hover for basis points.")

        st.markdown('<div class="lede"><b>Value of his money.</b> 100 rupees '
                    'from the first snapshot to the last, against the '
                    'benchmark.</div>', unsafe_allow_html=True)
        gc = E.growth_curves(FUND_RETS, [FUND])
        if not gc.empty:
            fin = gc.sort_values("Date").groupby("Series")["value"].last()
            fig = go.Figure()
            for s_, g in gc.groupby("Series"):
                g = g.sort_values("Date")
                isb = s_ == "Benchmark"
                fig.add_trace(go.Scatter(
                    x=g["Date"], y=g["value"], mode="lines",
                    name=(BENCH if isb else s_),
                    line=dict(color=NEUTRAL if isb else GOLD, width=2.2,
                              dash="dot" if isb else None)))
            fig.add_hline(y=100, line_dash="dot", line_color="#333")
            fig.update_layout(yaxis_title="Value of 100 rupees")
            chart(fig, 300, source=f"{SRC_HOLDINGS}; {SRC_DERIVED}. "
                                   f"Units: rupees.")
            st.markdown(
                f'<div class="num" style="font-size:.75rem;color:{MUTED};">'
                + " &nbsp;|&nbsp; ".join(
                    f"{k}: <b style='color:{TEXT}'>{v:.1f}</b>"
                    for k, v in fin.items()) + "</div>",
                unsafe_allow_html=True)


# ═════════════════════════════════════════════════════════════════════════════
#  3  COMPARE
# ═════════════════════════════════════════════════════════════════════════════
elif VIEW == "Compare":
    two_window_block()

    sect("Chart anything against anything", "der")
    lede("Pick any mix of funds and indices and read them on one axis. "
         "Every line is the value of \u20b9100 invested at the start of the "
         "selected window, so the curves are directly comparable, and the "
         "same figures appear as numbers underneath. Funds are derived from "
         "their holdings; indices are derived from constituent weight "
         "drift, anchored to the published Nifty 50 series.")

    OPTS = ([f"Fund \u00b7 {f}" for f in ALL_FUNDS]
            + [f"Index \u00b7 {b}" for b in sorted(IDX_RETS)])
    _dflt = [f"Fund \u00b7 {FUND}"]
    for _b in ["NIFTY 50", "Nifty Midcap 100"]:
        if _b in IDX_RETS:
            _dflt.append(f"Index \u00b7 {_b}")
    picks = st.multiselect(
        "Series", OPTS, default=[o for o in _dflt if o in OPTS],
        help="Add as many as you like. Funds and indices can be mixed "
             "freely on the same chart.")

    if not picks:
        lede("Pick at least one series above.")
    else:
        _f = [p.split(" \u00b7 ", 1)[1] for p in picks if p.startswith("Fund")]
        _i = [p.split(" \u00b7 ", 1)[1] for p in picks if p.startswith("Index")]
        CURV, CSTAT = E.any_curves(FUND_RETS, IDX_RETS, _f, _i)
        if CURV.empty:
            st.warning("None of those series has enough history in this "
                       "window to chart.")
        else:
            fig = go.Figure()
            for i, (nm, g) in enumerate(CURV.groupby("Series")):
                g = g.sort_values("Date")
                isx = g["kind"].iloc[0] == "Index"
                fig.add_trace(go.Scatter(
                    x=g["Date"], y=g["value"], mode="lines", name=nm,
                    line=dict(color=SERIES[i % len(SERIES)], width=2.2,
                              dash="dot" if isx else None),
                    hovertemplate="%{x|%b %Y}<br>\u20b9%{y:.2f}"
                                  "<extra>" + nm + "</extra>"))
            fig.add_hline(y=100, line_dash="dot", line_color="#333")
            fig.update_layout(yaxis_title="Value of \u20b9100 invested (\u20b9)",
                              xaxis_title="Month end", hovermode="x unified")
            chart(fig, 400, source=f"{SRC_HOLDINGS}; {SRC_DERIVED}. "
                                   f"Units: rupees, every series starts at "
                                   f"\u20b9100 on the first date in range.")

            sh = CSTAT.copy()
            sh.columns = ["Series", "Type", "Months (n)", "Total return (%)",
                          "Best month (%)", "Worst month (%)",
                          "Volatility (% p.a.)", "Value of \u20b9100 (\u20b9)"]
            table(numeric(sh, ["Total return (%)", "Best month (%)",
                               "Worst month (%)", "Volatility (% p.a.)",
                               "Value of \u20b9100 (\u20b9)"]),
                  column_config={
                      "Series": st.column_config.TextColumn(width=210,
                                                            pinned=True),
                      "Type": st.column_config.TextColumn(width=80),
                      "Months (n)": st.column_config.NumberColumn(
                          format="%d",
                          help="Monthly observations inside the selected "
                               "window. A series with fewer months is not "
                               "directly comparable on total return."),
                      "Total return (%)": st.column_config.NumberColumn(
                          format="%+.2f"),
                      "Best month (%)": st.column_config.NumberColumn(
                          format="%+.2f"),
                      "Worst month (%)": st.column_config.NumberColumn(
                          format="%+.2f",
                          help="The worst single month. A broker gets asked "
                               "about drawdowns more often than averages."),
                      "Volatility (% p.a.)": st.column_config.NumberColumn(
                          format="%.2f",
                          help="Standard deviation of monthly returns, "
                               "annualised."),
                      "Value of \u20b9100 (\u20b9)":
                          st.column_config.NumberColumn(format="%.2f")})
            st.download_button(
                "Download these series (CSV)",
                CURV.to_csv(index=False).encode(),
                file_name="alpha_radar_series.csv", mime="text/csv")
            src(f"{SRC_HOLDINGS}; {SRC_DERIVED}")

    st.markdown("<div class='csrule'></div>", unsafe_allow_html=True)
    sect("Compare two funds")
    lede("Independent of the sidebar selection, so you can keep one fund open "
         "on the profile page and compare two others here.")
    c1, c2, c3 = st.columns([1.3, 1.3, 1.6])
    with c1:
        A = st.selectbox("Fund A", ALL_FUNDS, index=0)
    with c2:
        B = st.selectbox("Fund B", ALL_FUNDS,
                         index=min(1, len(ALL_FUNDS) - 1))
    with c3:
        per = st.selectbox("Official period",
                           ["1M", "6M", "1Y", "2Y", "3Y", "4Y", "5Y", "SI"],
                           index=2)

    pa, pb = R.perf(A), R.perf(B)
    rows = []
    for label, f, pp in [("Fund A", A, pa), ("Fund B", B, pp if False else R.perf(B))]:
        rows.append({
            "": label, "Fund": f,
            "Benchmark": (pp or {}).get("bench_name") if pp else None,
            f"Return {per} (%)": R.official_return(f, per),
            f"Benchmark {per} (%)": R.official_bench_return(f, per),
            f"Excess {per} (pp)": R.official_alpha(f, per),
            "NAV (₹)": R.nav(f), "AUM (₹ Cr)": R.aum(f)})
    cmp_off = numeric(pd.DataFrame(rows),
                      [f"Return {per} (%)", f"Benchmark {per} (%)",
                       f"Excess {per} (pp)"])
    cmp_off = as_text(cmp_off, ["NAV (₹)"], 2)
    cmp_off = as_text(cmp_off, ["AUM (₹ Cr)"])
    table(cmp_off, column_config={
        f"Return {per} (%)": st.column_config.NumberColumn(format="%+.2f"),
        f"Benchmark {per} (%)": st.column_config.NumberColumn(format="%+.2f"),
        f"Excess {per} (pp)": st.column_config.NumberColumn(format="%+.2f"),
        "NAV (₹)": st.column_config.TextColumn(width=110),
        "AUM (₹ Cr)": st.column_config.TextColumn(width=110)})
    src(SRC_OFFICIAL)

    sect("Every official period, side by side", "off")
    st.markdown(f"""<div class="note">
    <b>Published figures, not calculations.</b> Every cell below is quoted
    from ICICI Pru Life's factsheet as at {R.AS_AT}. The 2-year, 3-year,
    4-year and 5-year rows are external data covering those full periods.
    Our holdings file spans {WIN} and contributes nothing to them.
    </div>""", unsafe_allow_html=True)
    grid = []
    for q in ["1M", "6M", "1Y", "2Y", "3Y", "4Y", "5Y", "SI"]:
        grid.append({"Period": R.PERIOD_LABEL[q],
                     f"{A} (%)": R.official_return(A, q),
                     f"{A} excess (pp)": R.official_alpha(A, q),
                     f"{B} (%)": R.official_return(B, q),
                     f"{B} excess (pp)": R.official_alpha(B, q)})
    g = numeric(pd.DataFrame(grid), [c for c in
                [f"{A} (%)", f"{A} excess (pp)", f"{B} (%)", f"{B} excess (pp)"]])
    table(g, column_config={c: st.column_config.NumberColumn(format="%+.2f")
                            for c in g.columns if c != "Period"})
    src(SRC_OFFICIAL)

    sect("Derived curves over the selected range", "der")
    gc = E.growth_curves(FUND_RETS, [A, B])
    if gc.empty:
        st.info("Insufficient derived history for these two funds.")
    else:
        gc = gc[(gc["Date"] >= D_FROM) & (gc["Date"] <= D_TO)]
        fig = go.Figure()
        for j, s_ in enumerate([A, B]):
            gg = gc[gc["Series"] == s_].sort_values("Date")
            if gg.empty:
                continue
            base = gg["value"].iloc[0]
            fig.add_trace(go.Scatter(
                x=gg["Date"], y=100 * gg["value"] / base, mode="lines+markers",
                name=s_, line=dict(color=SERIES[j], width=2.4),
                marker=dict(size=5),
                hovertemplate=f"<b>{s_}</b><br>%{{y:.1f}}<extra></extra>"))
        gb = gc[gc["kind"] == "Benchmark"].sort_values("Date")
        if not gb.empty:
            base = gb["value"].iloc[0]
            fig.add_trace(go.Scatter(
                x=gb["Date"], y=100 * gb["value"] / base, mode="lines",
                name=BENCH, line=dict(color=NEUTRAL, width=2, dash="dot")))
        fig.add_hline(y=100, line_dash="dot", line_color="#333")
        fig.update_layout(yaxis_title="Indexed to 100 at range start")
        chart(fig, 400, source=f"{SRC_HOLDINGS}; {SRC_DERIVED}. "
                               f"Range {D_FROM:%b %Y} to {D_TO:%b %Y}.")

    sect("Where A is more aggressive than B", "der")
    lede("Difference in sector active weight, A minus B, in percentage points. "
         "Gold means A carries more of that sector than B does.")
    ba_ = BRINSON[BRINSON["Fund"] == A][["Sector", "avg_active_wt"]].set_index("Sector")
    bb_ = BRINSON[BRINSON["Fund"] == B][["Sector", "avg_active_wt"]].set_index("Sector")
    if ba_.empty or bb_.empty:
        st.info("Sector attribution unavailable for one of the two funds.")
    else:
        d = (ba_["avg_active_wt"].reindex(ba_.index.union(bb_.index)).fillna(0)
             - bb_["avg_active_wt"].reindex(ba_.index.union(bb_.index)).fillna(0))
        d = d[d.abs() > 0.2].sort_values()
        fig = go.Figure(go.Bar(
            x=d.values, y=d.index, orientation="h",
            marker_color=[GOLD if v > 0 else RED for v in d.values],
            text=[f"{v:+.1f}" for v in d.values], textposition="outside",
            textfont=dict(size=9),
            hovertemplate="<b>%{y}</b><br>%{x:+.2f} pp<extra></extra>"))
        fig.add_vline(x=0, line_color=NEUTRAL)
        fig.update_layout(xaxis_title=f"{A} minus {B}, active weight (pp)",
                          yaxis=dict(tickfont=dict(size=9)))
        chart(fig, max(320, 21 * len(d) + 100), legend=False,
              source=f"{SRC_HOLDINGS}. Units: percentage points.")

    sect("Risk, concentration and valuation side by side")
    rows = []
    for f in [A, B]:
        rr = RISK[RISK["Fund"] == f]
        bb2 = BOARD[BOARD["Fund"] == f]
        v = E.portfolio_valuation(df, f, DATE, R.SECTOR_VALUATION_INDEX,
                                  R.valuation)
        rows.append({
            "Fund": f,
            "Active share (%)": (bb2["active_share"].iloc[0] if len(bb2) else None),
            "Top-10 concentration (%)": (bb2["concentration"].iloc[0] if len(bb2) else None),
            "Holdings (n)": (bb2["holdings"].iloc[0] if len(bb2) else None),
            "Turnover (% per month)": (bb2["turnover"].iloc[0] if len(bb2) else None),
            "Beta (x)": (rr["beta"].iloc[0] if len(rr) else None),
            "Tracking error (% p.a.)": (rr["tracking_error"].iloc[0] if len(rr) else None),
            "Portfolio trailing P/E (x)": v["pe"] if v else None,
            "Portfolio trailing P/B (x)": v["pb"] if v else None,
            "Dividend yield (%)": v["dy"] if v else None})
    cmp2 = numeric(pd.DataFrame(rows), [c for c in rows[0] if c != "Fund"])
    table(cmp2, column_config={
        "Active share (%)": st.column_config.NumberColumn(format="%.1f"),
        "Top-10 concentration (%)": st.column_config.NumberColumn(format="%.1f"),
        "Turnover (% per month)": st.column_config.NumberColumn(format="%.2f"),
        "Beta (x)": st.column_config.NumberColumn(format="%.2f"),
        "Tracking error (% p.a.)": st.column_config.NumberColumn(format="%.2f"),
        "Portfolio trailing P/E (x)": st.column_config.NumberColumn(
            format="%.2f",
            help="Sector-implied, weighted harmonic mean of the sector indices' "
                 "trailing P/Es. Not a simple average."),
        "Portfolio trailing P/B (x)": st.column_config.NumberColumn(format="%.2f"),
        "Dividend yield (%)": st.column_config.NumberColumn(format="%.2f")})
    src(f"{SRC_HOLDINGS}; {SRC_DERIVED}; valuation from {SRC_VAL}")


# ═════════════════════════════════════════════════════════════════════════════
#  4  VALUATION
# ═════════════════════════════════════════════════════════════════════════════
elif VIEW == "Valuation":
    v1, v2 = st.tabs(["  Index valuations  ", "  Fund valuations  "])

    # ── INDEX LEVEL ─────────────────────────────────────────────────────────
    with v1:
        sect("What each index is trading on", "off")
        lede("NSE's published multiples for every index in the data. The "
             "colour and the verdict compare each index with its <b>own</b> "
             "five-year median, not with the other indices — a P/E of 20 is "
             "cheap for a consumer name and expensive for a bank, so ranking "
             "them against each other would be meaningless.")

        mode = st.radio(
            "Compare against",
            ["Its own 5-year median", "Absolute multiples", "Nifty 50"],
            horizontal=True,
            help="Own 5-year median is the one that answers 'is this cheap "
                 "right now'. Absolute shows the raw multiples. Nifty 50 "
                 "shows the premium or discount to the broad market.")

        rows = []
        for name in R.VALUATION_MATRIX_ORDER:
            v = R.valuation(name)
            if not v:
                continue
            rows.append({"Index": name, "pe": v.get("pe"), "pb": v.get("pb"),
                         "dy": v.get("dy"), "med5": v.get("med5"),
                         "vs5": R.pe_vs_median(name),
                         "read": R.valuation_label(name)})
        vm = pd.DataFrame(rows)
        n50v = R.valuation("NIFTY 50") or {}

        PE_HELP = ("Price divided by trailing twelve-month earnings, as "
                   "published by NSE for the index as a whole.")
        PB_HELP = "Price divided by book value, published by NSE."
        DY_HELP = ("Trailing dividend yield of the index, published by NSE. "
                   "Higher yield usually means a more mature, cheaper index.")

        if mode == "Its own 5-year median":
            # Only indices with a published median can answer this question,
            # so the rest are left out rather than printed as blanks.
            d = vm.dropna(subset=["vs5"]).sort_values("vs5")
            disp = d[["Index", "pe", "med5", "vs5", "read"]].copy()
            disp.columns = ["Index", "Trailing P/E now (x)",
                            "5-year median trailing P/E (x)",
                            "vs its own median (%)", "Verdict"]
            table(numeric(disp, disp.columns[1:4]), height=520, column_config={
                "Index": st.column_config.TextColumn(width=200, pinned=True),
                "Trailing P/E now (x)": st.column_config.NumberColumn(
                    format="%.2f", help=PE_HELP),
                "5-year median trailing P/E (x)": st.column_config.NumberColumn(
                    format="%.2f",
                    help="NSE published external data. Median trailing P/E of this index over the last five years, sourced from indexpe.in. Nothing in our one-year holdings file contributes to it."),
                "vs its own median (%)": st.column_config.NumberColumn(
                    format="%+.1f",
                    help="Negative means it trades below its own five-year "
                         "norm, which is the cheap case."),
                "Verdict": st.column_config.TextColumn(width=260)})
            missing = sorted(set(vm["Index"]) - set(d["Index"]))
            if missing:
                st.caption("No five-year median published for: "
                           + ", ".join(missing)
                           + ". They appear under Absolute multiples.")
            src(f"{SRC_VAL}")

            dd = d.sort_values("vs5")
            fig = go.Figure(go.Bar(
                x=dd["vs5"], y=dd["Index"], orientation="h",
                marker_color=[GOOD if v < 0 else BAD for v in dd["vs5"]],
                text=[f"{v:+.0f}%" for v in dd["vs5"]],
                textposition="outside", textfont=dict(size=9),
                customdata=np.stack([dd["pe"], dd["med5"]], -1),
                hovertemplate=("<b>%{y}</b><br>P/E now %{customdata[0]:.2f}x<br>"
                               "5-year median %{customdata[1]:.2f}x<br>"
                               "%{x:+.1f}% vs its own median<extra></extra>")))
            fig.add_vline(x=0, line_color=NEUTRAL)
            fig.update_layout(
                xaxis_title="Trailing P/E against its own five-year median "
                            "(%, negative is cheap)",
                yaxis=dict(tickfont=dict(size=9.5)))
            chart(fig, max(440, 19 * len(dd) + 110), legend=False,
                  source=f"{SRC_VAL}. Gold is below its own five-year median, "
                         f"red is above.")

        elif mode == "Absolute multiples":
            disp = vm[["Index", "pe", "pb", "dy"]].copy()
            disp.columns = ["Index", "Trailing P/E (x)", "Trailing P/B (x)",
                            "Dividend yield (%)"]
            table(numeric(disp, disp.columns[1:]), height=560, column_config={
                "Index": st.column_config.TextColumn(width=220, pinned=True),
                "Trailing P/E (x)": st.column_config.NumberColumn(
                    format="%.2f", help=PE_HELP),
                "Trailing P/B (x)": st.column_config.NumberColumn(
                    format="%.2f", help=PB_HELP),
                "Dividend yield (%)": st.column_config.NumberColumn(
                    format="%.2f", help=DY_HELP)})
            src(f"{SRC_VAL}. Units: multiples (x) and per cent.")

            metric = st.selectbox(
                "Chart", ["Trailing P/E (x)", "Trailing P/B (x)",
                          "Dividend yield (%)"])
            key = {"Trailing P/E (x)": "pe", "Trailing P/B (x)": "pb",
                   "Dividend yield (%)": "dy"}[metric]
            dd = vm.dropna(subset=[key]).sort_values(key)
            fig = go.Figure(go.Bar(
                x=dd[key], y=dd["Index"], orientation="h",
                marker_color=CAT[0],
                text=[f"{v:.2f}" for v in dd[key]], textposition="outside",
                textfont=dict(size=9),
                hovertemplate="<b>%{y}</b><br>" + metric +
                              " %{x:.2f}<extra></extra>"))
            fig.update_layout(xaxis_title=metric,
                              yaxis=dict(tickfont=dict(size=9.5)))
            chart(fig, max(440, 19 * len(dd) + 110), legend=False,
                  source=f"{SRC_VAL}. Units: {metric}.")

        else:
            d = vm.copy()
            for c, k in [("pe", "pe"), ("pb", "pb"), ("dy", "dy")]:
                base = n50v.get(k)
                d[c] = (100 * (d[c] / base - 1)) if base else np.nan
            d = d.dropna(subset=["pe"]).sort_values("pe")
            disp = d[["Index", "pe", "pb", "dy"]].copy()
            disp.columns = ["Index", "Trailing P/E vs Nifty 50 (%)",
                            "Trailing P/B vs Nifty 50 (%)",
                            "Dividend yield vs Nifty 50 (%)"]
            table(numeric(disp, disp.columns[1:]), height=560, column_config={
                "Index": st.column_config.TextColumn(width=220, pinned=True),
                **{c: st.column_config.NumberColumn(
                    format="%+.1f",
                    help="Premium or discount to the Nifty 50 on the same "
                         "measure. Positive means more expensive than the "
                         "broad market.")
                   for c in disp.columns[1:]}})
            src(f"{SRC_VAL}. Nifty 50 P/E {n50v.get('pe')}x, "
                f"P/B {n50v.get('pb')}x, yield {n50v.get('dy')}%.")

        st.markdown(f"""<div class="note" style="border-left-color:{BAD};">
        <b>EV/EBITDA and Price/Sales are not shown.</b> NSE publishes P/E,
        P/B and dividend yield for its indices but not those two, and there
        is no free per-stock feed covering all
        {df[~df["is_index"]]["Company"].nunique()} names in this file. Rather
        than print a column of blanks, they are left out. Supply a per-stock
        fundamentals export and both can be added.
        </div>""", unsafe_allow_html=True)

    # ── FUND LEVEL ──────────────────────────────────────────────────────────
    with v2:
        sect("What each fund is paying", "der")
        lede("This is a <b>different measure</b> from the index page and the "
             "two should not be read side by side. Each sector a manager "
             "holds is priced at its sector index, then aggregated across his "
             "weights. It answers whether he is tilted toward the expensive "
             "or the cheap parts of the market. It cannot tell you whether he "
             "owns the cheap bank or the dear one — that needs per-stock "
             "fundamentals we do not have.")

        pv = E.portfolio_valuation(df, FUND, DATE, R.SECTOR_VALUATION_INDEX,
                                   R.valuation)
        bv = E.benchmark_valuation(df, BENCH, DATE, R.SECTOR_VALUATION_INDEX,
                                   R.valuation)
        tilt, tdet = E.valuation_tilt(df, FUND, DATE,
                                      R.SECTOR_VALUATION_INDEX,
                                      R.valuation, R.pe_vs_median)
        if pv:
            bsrc = ("published by NSE" if (bv and bv.get("direct"))
                    else "sector-implied, same method")
            prem = (100 * (pv["pe"] / bv["pe"] - 1)
                    if bv and bv.get("pe") and pv.get("pe") else None)
            k = st.columns(6)
            kpi(k[0], f"{FUND[:18]} trailing P/E", fmt(pv["pe"], "x", 2),
                "sector-implied, harmonic mean", TEXT)
            kpi(k[1], f"{BENCH[:18]} trailing P/E",
                fmt(bv["pe"] if bv else None, "x", 2), bsrc, TEXT)
            kpi(k[2], "Premium / discount to benchmark",
                fmt(prem, "%", 1, True),
                "positive means he is paying up on trailing P/E")
            kpi(k[3], "Portfolio trailing P/B", fmt(pv["pb"], "x", 2),
                "sector-implied", TEXT)
            kpi(k[4], "Dividend yield", fmt(pv["dy"], "%", 2),
                "sector-implied", TEXT)
            kpi(k[5], "Weight priced", fmt(pv["coverage"], "%", 0),
                "% of portfolio covered", TEXT)

            st.markdown(f"""<div class="note">
            <b>How the portfolio P/E is calculated.</b> Not an average of the
            sector P/Es. A portfolio's earnings yield is the weighted average
            of its holdings' earnings yields, so the P/E is the weighted
            <b>harmonic</b> mean — invert each sector P/E, weight, average,
            invert back. Averaging P/Es directly overstates the multiple,
            badly whenever one sector is on a high number. Dividend yield is a
            straight weighted average, because yields do add up that way.
            </div>""", unsafe_allow_html=True)

        sect("Is he tilted cheap or expensive", "der")
        lede("Each sector he holds, weighted by how far that sector trades "
             "from its own five-year median P/E. Gold means his money sits in "
             "parts of the market that are cheap against their own history.")
        if tdet is not None and not tdet.empty:
            t = tdet.sort_values("pe_vs_median")
            fig = go.Figure(go.Bar(
                x=t["pe_vs_median"], y=t["Sector"], orientation="h",
                marker_color=[GOOD if v < 0 else BAD
                              for v in t["pe_vs_median"]],
                text=[f"{v:+.0f}%" for v in t["pe_vs_median"]],
                textposition="outside", textfont=dict(size=9),
                customdata=np.stack([t["weight"], t["index"]], -1),
                hovertemplate=("<b>%{y}</b><br>priced off %{customdata[1]}<br>"
                               "P/E %{x:+.1f}% vs its own 5-year median<br>"
                               "he holds %{customdata[0]:.1f}% of the book"
                               "<extra></extra>")))
            fig.add_vline(x=0, line_color=NEUTRAL)
            fig.update_layout(
                xaxis_title="Sector trailing P/E against its own five-year median "
                            "(%, negative is cheap)",
                yaxis=dict(tickfont=dict(size=9.5)))
            chart(fig, max(380, 21 * len(t) + 110), legend=False,
                  source=f"{SRC_VAL}; weights from {SRC_HOLDINGS}.")
            if tilt is not None:
                st.markdown(
                    f'<div class="note"><b>In one line.</b> Weighted across '
                    f'everything he owns, {FUND} sits <b>{abs(tilt):.1f}% '
                    f'{"below" if tilt < 0 else "above"}</b> those sectors\' '
                    f'own five-year norms — a '
                    f'<b>{"value" if tilt < -4 else "growth" if tilt > 4 else "neutral"}'
                    f'</b> posture.</div>', unsafe_allow_html=True)

        sect("Every fund, cheapest first", "der")
        allv = []
        for f in ALL_FUNDS:
            v = E.portfolio_valuation(df, f, DATE, R.SECTOR_VALUATION_INDEX,
                                      R.valuation)
            tl, _ = E.valuation_tilt(df, f, DATE, R.SECTOR_VALUATION_INDEX,
                                     R.valuation, R.pe_vs_median)
            if v:
                allv.append({"Fund": f, "Trailing P/E (x)": v["pe"],
                             "Trailing P/B (x)": v["pb"],
                             "Dividend yield (%)": v["dy"],
                             "Cheap/expensive tilt (%)": tl,
                             "1Y excess (pp)": R.official_alpha(f, "1Y"),
                             "Weight priced (%)": v["coverage"]})
        av = numeric(pd.DataFrame(allv),
                     ["Trailing P/E (x)", "Trailing P/B (x)", "Dividend yield (%)",
                      "Cheap/expensive tilt (%)", "1Y excess (pp)",
                      "Weight priced (%)"])
        table(av.sort_values("Trailing P/E (x)"), height=460, column_config={
            "Fund": st.column_config.TextColumn(width=200, pinned=True),
            "Trailing P/E (x)": st.column_config.NumberColumn(
                format="%.2f",
                help="Sector-implied, weighted harmonic mean of the trailing "
                     "P/Es of the sector indices he is exposed to. Never a "
                     "simple average, which overstates the multiple."),
            "Trailing P/B (x)": st.column_config.NumberColumn(format="%.2f"),
            "Dividend yield (%)": st.column_config.NumberColumn(format="%.2f"),
            "Cheap/expensive tilt (%)": st.column_config.NumberColumn(
                format="%+.1f",
                help="Weighted distance of his sectors from their own "
                     "five-year median P/E. Negative is a value tilt."),
            "1Y excess (pp)": st.column_config.NumberColumn(
                format="%+.2f",
                help="Official, from the published disclosure, against each "
                     "fund's own mandated benchmark."),
            "Weight priced (%)": st.column_config.NumberColumn(
                format="%.0f",
                help="Share of the portfolio weight we could attach a "
                     "published sector multiple to. A low number means the "
                     "P/E above covers only part of the book.")})
        src(f"{SRC_VAL}; weights from {SRC_HOLDINGS}; excess from "
            f"{SRC_OFFICIAL}.")


# ═════════════════════════════════════════════════════════════════════════════
#  5  CALL LIST
# ═════════════════════════════════════════════════════════════════════════════
elif VIEW == "Call List":
    # ── Who to ring, as opposed to which product to look at ─────────────
    sect("Who to ring today", "der")
    MGR = E.manager_rollup(df, BOARD, MANDATE)
    if not MGR.empty:
        lede(f"<b>{len(ALL_FUNDS)} funds, {len(MGR)} people.</b> A list of "
             "funds tells you to ring the same manager seven times. This is "
             "the same information arranged the way a desk actually works: "
             "one row per human being, with what he runs, how his books "
             "differ from each other, and the one thing worth opening with.")
        for r in MGR.itertuples(index=False):
            head = f"{r.Manager} — {r.books} book{'' if r.books == 1 else 's'}"
            if r.best_excess is not None:
                head += f", 1Y excess {r.worst_excess:+.2f} to {r.best_excess:+.2f} pp"
            with st.expander(head, expanded=False):
                c = st.columns(4)
                kpi(c[0], "Books run", f"{r.books}",
                    f"{r.distinct_strategies} distinct "
                    f"{'strategy' if r.distinct_strategies == 1 else 'strategies'}",
                    TEXT)
                kpi(c[1], "Names held", f"{r.names_held}",
                    "distinct listed companies, latest snapshot", TEXT)
                kpi(c[2], "Median active share",
                    fmt(r.median_active_share, "%", 1),
                    "derived &middot; across his books", TEXT)
                kpi(c[3], "Spread across his books",
                    fmt(r.spread_pp, " pp", 2),
                    "official &middot; best minus worst 1Y excess")

                if r.one_book:
                    st.markdown(f"""<div class="note">
                    <b>One book in {r.books} wrappers.</b> His funds hold the
                    same names at the same sizes, so this is a single
                    conversation, not {r.books}. Pitch the strategy once.
                    Which wrapper a client buys is a distribution question,
                    not his investment decision.
                    </div>""", unsafe_allow_html=True)
                elif r.distinct_strategies > 1:
                    st.markdown(f"""<div class="note">
                    <b>{r.distinct_strategies} genuinely different books.</b>
                    His holdings do not overlap enough to be one strategy in
                    several wrappers, so he has real discretion across
                    mandates. Worth a separate line of questioning for each
                    — and worth asking why the same person is positioned
                    differently in each.
                    </div>""", unsafe_allow_html=True)

                if r.best_fund and r.worst_fund and r.best_fund != r.worst_fund:
                    st.markdown(
                        f"**Best book** {r.best_fund} "
                        f"({r.best_excess:+.2f} pp) &nbsp;·&nbsp; "
                        f"**Weakest book** {r.worst_fund} "
                        f"({r.worst_excess:+.2f} pp) &nbsp;·&nbsp; "
                        f"official 1Y excess to {R.AS_AT}")
                st.caption("Runs: " + r.funds)
        src(f"{SRC_HOLDINGS}; {SRC_DERIVED}; excess from {SRC_OFFICIAL}")

    sect("Daily target sheet, by fund")
    lede(E.SIGNAL_FORMULA)

    rows = []
    for _, r_ in BOARD.iterrows():
        f = r_["Fund"]
        bs = BRINSON[BRINSON["Fund"] == f]
        ow = bs.nlargest(1, "avg_active_wt") if not bs.empty else pd.DataFrame()
        uw = bs.nsmallest(1, "avg_active_wt") if not bs.empty else pd.DataFrame()
        la = ""
        if pd.notna(r_.get("last_action_stock")):
            la = (f"{r_['last_action_type']}: {r_['last_action_stock']} "
                  f"{r_['last_action_bps']:+.0f} bps")
        rows.append({
            "Fund": f, "Manager": r_["manager"],
            "Benchmark": r_["bench_name"],
            "AUM (₹ Cr)": r_["aum"],
            "1Y excess (pp)": r_["alpha_1y"],
            "Active share (%)": r_["active_share"],
            "Largest OW sector (pp)": (f"{ow['Sector'].iloc[0]} "
                                       f"{ow['avg_active_wt'].iloc[0]:+.1f}"
                                       if not ow.empty else MISSING),
            "Largest UW sector (pp)": (f"{uw['Sector'].iloc[0]} "
                                       f"{uw['avg_active_wt'].iloc[0]:+.1f}"
                                       if not uw.empty else MISSING),
            "Signal strength (0-100)": r_["signal_strength"],
            "Last action": la or "none",
            "Pitch line": pitch_line(f),
            "Why this call": (
                f"Signal {r_['signal_strength']:.0f}/100 from active share "
                f"{r_['active_share']:.1f}%, largest sector tilt "
                f"{r_['largest_tilt']:.1f} pp and turnover "
                f"{r_['turnover']:.1f}% per month."
                + (f" Data flag: {r_['flag']}." if r_.get("flag") else ""))})
    cl = numeric(pd.DataFrame(rows),
                 ["1Y excess (pp)", "Active share (%)",
                  "Signal strength (0-100)"])
    cl = as_text(cl, ["AUM (₹ Cr)"])
    cl = cl.sort_values("Signal strength (0-100)", ascending=False)
    table(cl, height=560, column_config={
        "Fund": st.column_config.TextColumn(width=175, pinned=True),
        "Manager": st.column_config.TextColumn(width=130),
        "Benchmark": st.column_config.TextColumn(width=130),
        "AUM (₹ Cr)": st.column_config.TextColumn(width=110),
        "1Y excess (pp)": st.column_config.NumberColumn(format="%+.2f"),
        "Active share (%)": st.column_config.NumberColumn(format="%.1f"),
        "Signal strength (0-100)": st.column_config.ProgressColumn(
            format="%.0f", min_value=0, max_value=100),
        "Pitch line": st.column_config.TextColumn(width=420),
        "Why this call": st.column_config.TextColumn(
            width=320, help="The components behind the signal score"),
        "Last action": st.column_config.TextColumn(width=230)})
    src(f"{SRC_HOLDINGS}; excess from {SRC_OFFICIAL}; valuation in the pitch "
        f"line from {SRC_VAL}.")

    st.download_button("Download call list (CSV)", cl.to_csv(index=False),
                       file_name=f"pl_call_list_"
                                 f"{pd.Timestamp(DATE).strftime('%Y_%m')}.csv",
                       mime="text/csv")

    sect("Expand a fund for its full signal table")
    for f in cl["Fund"].head(12):
        r_ = BOARD[BOARD["Fund"] == f].iloc[0]
        a1 = r_["alpha_1y"]
        with st.expander(f"{f}   signal {r_['signal_strength']:.0f}/100   "
                         f"1Y excess {fmt(a1,' pp',2,True)}"):
            hmf = HITMISS[HITMISS["Fund"] == f] if not HITMISS.empty else pd.DataFrame()
            if not hmf.empty:
                hh = hmf.copy()
                hh["Month"] = [pd.Timestamp(d).strftime("%b %Y") for d in hh["d1"]]
                show = hh[["Month", "Company", "active_wt", "rel_ret", "verdict"]]
                show.columns = ["Month", "Largest overweight",
                                "Active weight (pp)",
                                "Stock vs benchmark (pp)", "Result"]
                table(numeric(show, ["Active weight (pp)",
                                     "Stock vs benchmark (pp)"]),
                      column_config={
                          "Active weight (pp)": st.column_config.NumberColumn(format="%+.2f"),
                          "Stock vs benchmark (pp)": st.column_config.NumberColumn(format="%+.2f")})
            s = SIGS[SIGS["Fund"] == f] if not SIGS.empty else pd.DataFrame()
            if not s.empty:
                show = s[["Company", "Sector", "signal", "chg_bps", "cur_wt",
                          "prev_wt", "bench_wt", "active_wt", "stance"]].copy()
                show.columns = ["Company", "Sector", "Signal", "Change (bps)",
                                "Weight now (%)", "Weight before (%)",
                                "Index weight (%)", "Active (pp)", "Stance"]
                table(show, height=min(300, 60 + 32 * len(show)),
                      column_config={
                          "Change (bps)": st.column_config.NumberColumn(format="%+.0f"),
                          "Weight now (%)": st.column_config.NumberColumn(format="%.2f"),
                          "Weight before (%)": st.column_config.NumberColumn(format="%.2f"),
                          "Index weight (%)": st.column_config.NumberColumn(format="%.2f"),
                          "Active (pp)": st.column_config.NumberColumn(format="%+.2f")})


# ═════════════════════════════════════════════════════════════════════════════
#  6  STOCK OWNERSHIP
# ═════════════════════════════════════════════════════════════════════════════
elif VIEW == "Stock Ownership":
    SV = st.segmented_control(
        "Stock view", ["Held by the desk", "Owned by nobody", "Themes"],
        default="Held by the desk", key="stockview",
        label_visibility="collapsed")

    # ── Themes: the groupings a desk talks in, which sectors cannot see ──
    if SV == "Themes":
        sect("Thematic positioning", "der")
        TE = E.theme_exposure(df, MANDATE, BENCH)
        if TE.empty:
            lede("No thematic exposure could be measured on this snapshot.")
        else:
            lede("A theme cuts across sectors, so none of these can be read "
                 "off a sector table. Defence is the clearest case: BEL and "
                 "HAL sit in Capital Goods, Mazagon and Cochin Shipyard in "
                 "Ship Building, Bharat Forge in Automobile, Solar "
                 "Industries in Chemicals. The theme is real and most of "
                 "the desk holds it, and the sector view is blind to it. "
                 "Each fund is measured against the same theme inside its "
                 "<b>own</b> benchmark, so this is a real active bet and "
                 "not just a reflection of what the index holds.")
            tsel = st.multiselect(
                "Themes", sorted(TE["Theme"].unique()),
                default=sorted(TE["Theme"].unique()),
                help="Membership is by company name. A name can sit in two "
                     "themes on purpose — Bharat Forge is genuinely both "
                     "defence and auto.")
            TEf = TE[TE["Theme"].isin(tsel)] if tsel else TE
            for t, g in TEf.groupby("Theme"):
                g = g.sort_values("active_pp", ascending=False)
                hi, lo = g.iloc[0], g.iloc[-1]
                with st.expander(
                        f"{t} — {g['Fund'].nunique()} funds · most overweight "
                        f"{hi['Fund']} {hi['active_pp']:+.2f} pp · most "
                        f"underweight {lo['Fund']} {lo['active_pp']:+.2f} pp",
                        expanded=False):
                    fig = go.Figure()
                    gg = g.sort_values("active_pp")
                    fig.add_trace(go.Bar(
                        y=gg["Fund"], x=gg["active_pp"], orientation="h",
                        marker_color=[GOOD if v >= 0 else BAD
                                      for v in gg["active_pp"]],
                        text=[f"{v:+.2f}" for v in gg["active_pp"]],
                        textposition="outside",
                        customdata=np.stack([gg["fund_wt"], gg["bench_wt"],
                                             gg["names_held"]], axis=-1),
                        hovertemplate="%{y}<br>fund %{customdata[0]:.2f}%"
                                      "<br>benchmark %{customdata[1]:.2f}%"
                                      "<br>%{customdata[2]} names held"
                                      "<extra></extra>"))
                    fig.update_layout(
                        showlegend=False,
                        xaxis_title=f"Active weight in {t} "
                                    f"(pp of portfolio, vs own benchmark)",
                        yaxis_title="")
                    chart(fig, max(240, 30 * len(gg) + 90),
                          source=f"{SRC_HOLDINGS}; {SRC_DERIVED}. Units: "
                                 f"percentage points of portfolio weight.")
                    show = g[["Fund", "Benchmark", "names_held", "fund_wt",
                              "bench_wt", "active_pp"]].copy()
                    show.columns = ["Fund", "Benchmark", "Names held (n)",
                                    "Fund weight (%)", "Benchmark weight (%)",
                                    "Active (pp)"]
                    table(show, column_config={
                        "Fund": st.column_config.TextColumn(width=190,
                                                            pinned=True),
                        "Names held (n)": st.column_config.NumberColumn(
                            format="%d",
                            help="How many of the theme's companies this "
                                 "fund actually holds."),
                        "Fund weight (%)": st.column_config.NumberColumn(
                            format="%.2f"),
                        "Benchmark weight (%)": st.column_config.NumberColumn(
                            format="%.2f",
                            help="The same theme inside this fund's own "
                                 "mandated benchmark."),
                        "Active (pp)": st.column_config.NumberColumn(
                            format="%+.2f",
                            help="Fund minus benchmark. This is the bet.")})
            src(f"{SRC_HOLDINGS}; {SRC_DERIVED}. Latest snapshot "
                f"{pd.Timestamp(DATE).strftime('%d %b %Y')}.")

    # ── The half of the universe nobody owns ────────────────────────────
    elif SV == "Owned by nobody":
        sect("In the benchmark, held by no one", "der")
        UO = E.unowned_universe(df, CAPS)
        if UO.empty:
            lede("Every index name is held by at least one fund.")
        else:
            _uni = UO.shape[0] + df[(~df["is_index"])
                                    & (df["Date"] == DATE)]["Company"].nunique()
            lede(f"<b>{len(UO)} of roughly {_uni} index names are owned by "
                 f"not one of the {len(ALL_FUNDS)} funds.</b> A screen that "
                 "only lists what somebody already holds hides half the "
                 "universe, and the hidden half is the interesting one. A "
                 "name carrying real index weight that every manager in the "
                 "house has declined is either an opportunity or a "
                 "consensus avoid. Both are a call.")
            u1, u2 = st.columns([2, 1.3])
            with u1:
                uq = st.text_input("Search company", key="uq",
                                   placeholder="Tata Motors, MRF, NSE")
            with u2:
                ucap = st.selectbox("Cap", ["All", "Large", "Mid", "Small",
                                            "Unlisted / Other"], key="ucap")
            U = UO.copy()
            if uq:
                U = U[U["Company"].str.contains(uq, case=False, na=False)]
            if ucap != "All":
                U = U[U["Cap"] == ucap]
            if U.empty:
                st.warning("Nothing matches those filters.")
            else:
                show = U.copy()
                show.columns = ["Company", "Sector", "Cap",
                                "Largest index weight (%)", "Appears in"]
                table(show, height=560, column_config={
                    "Company": st.column_config.TextColumn(width=260,
                                                           pinned=True),
                    "Largest index weight (%)":
                        st.column_config.NumberColumn(
                            format="%.3f",
                            help="Its weight in whichever index carries it "
                                 "heaviest. A large number here is a large "
                                 "name the whole desk has passed on."),
                    "Appears in": st.column_config.TextColumn(width=240)})
                st.caption(f"{len(U)} names shown. Sorted by index weight, "
                           f"heaviest first.")
            src(f"{SRC_HOLDINGS}; {SRC_DERIVED}. Universe is the union of "
                f"every index constituent list in the file, at "
                f"{pd.Timestamp(DATE).strftime('%d %b %Y')}.")

    else:
        sect("Who owns what")
        q1, q2, q3 = st.columns([2, 1.3, 1.3])
        with q1:
            qs = st.text_input("Search company", placeholder="HDFC, Infosys, Reliance")
        with q2:
            qsec = st.selectbox("Sector", ["All"] + sorted(
                df[~df["is_index"]]["Sector"].dropna().unique()))
        with q3:
            qcap = st.selectbox("Cap", ["All", "Large", "Mid", "Small",
                                        "Unlisted / Other"])

        cur = df[(~df["is_index"]) & (df["Date"] == DATE)].copy()
        cur["Cap"] = cur["Company"].map(lambda c: CAPS.get(c, "Unlisted / Other"))
        if qs:
            cur = cur[cur["Company"].str.contains(qs, case=False, na=False)]
        if qsec != "All":
            cur = cur[cur["Sector"] == qsec]
        if qcap != "All":
            cur = cur[cur["Cap"] == qcap]

        if cur.empty:
            st.warning("Nothing matches those filters.")
        else:
            bw = E.bench_weights(df, BENCH, DATE)
            prev_dates = [d for d in FUND_DATES if d < DATE]
            prev = (df[(~df["is_index"]) & (df["Date"] == prev_dates[-1])]
                    if prev_dates else pd.DataFrame())
            rows = []
            for c, g in cur.groupby("Company"):
                b = float(bw.get(c, 0.0))
                pw = (prev[prev["Company"] == c]["Weight"].mean()
                      if len(prev) else np.nan)
                sec_name = g["Sector"].iloc[0]
                idx = R.SECTOR_VALUATION_INDEX.get(sec_name)
                d = R.pe_vs_median(idx) if idx else None
                v = R.valuation(idx) if idx else None
                rows.append({
                    "Company": c, "Sector": sec_name,
                    "Cap": g["Cap"].iloc[0],
                    "Holders (n)": int(len(g)),
                    "Avg weight (%)": g["Weight"].mean(),
                    "Max weight (%)": g["Weight"].max(),
                    "Index weight (%)": b,
                    "Avg active (pp)": g["Weight"].mean() - b,
                    "Change vs prior month (pp)": (g["Weight"].mean() - pw
                                                   if pd.notna(pw) else None),
                    "Sector trailing P/E (x)": v.get("pe") if v else None,
                    "Sector vs 5-yr median (%)": d})
            own = numeric(pd.DataFrame(rows),
                          ["Avg weight (%)", "Max weight (%)", "Index weight (%)",
                           "Avg active (pp)", "Change vs prior month (pp)",
                           "Sector trailing P/E (x)", "Sector vs 5-yr median (%)"])
            own = own.sort_values("Holders (n)", ascending=False)
            st.markdown(f'<div class="lede">{len(own)} names.</div>',
                        unsafe_allow_html=True)
            table(own, height=440, column_config={
                "Company": st.column_config.TextColumn(width=220, pinned=True),
                "Avg weight (%)": st.column_config.NumberColumn(format="%.2f"),
                "Max weight (%)": st.column_config.NumberColumn(format="%.2f"),
                "Index weight (%)": st.column_config.NumberColumn(format="%.2f"),
                "Avg active (pp)": st.column_config.NumberColumn(format="%+.2f"),
                "Change vs prior month (pp)": st.column_config.NumberColumn(format="%+.3f"),
                "Sector trailing P/E (x)": st.column_config.NumberColumn(
                    format="%.2f",
                    help="Trailing P/E of the sector index this name sits in, "
                         "published by NSE. Not the stock's own P/E, which our "
                         "data does not carry."),
                "Sector vs 5-yr median (%)": st.column_config.NumberColumn(
                    format="%+.0f",
                    help="NSE published external data. Sector trailing P/E "
                         "against its own five-year median. Negative is cheap "
                         "against its own history.")})
            src(f"{SRC_HOLDINGS}; sector valuation from {SRC_VAL}")

            with st.expander("Fund-by-stock grid (% of each fund)"):
                piv = cur.pivot_table(index="Company", columns="Fund",
                                      values="Weight", aggfunc="first")
                table(piv.reindex(own["Company"]).round(2).reset_index(), height=460)

        sect("Who just bought, who just sold", "der")
        lede("Largest position changes across every fund in the latest month. This "
             "is the block-trade list: a name several managers are building has "
             "demand, a name several are cutting has supply.")
        if SIGS.empty:
            st.info("Need two snapshots.")
        else:
            agg = (SIGS.groupby(["Company", "Sector"])
                   .agg(net_bps=("chg_bps", "sum"), funds=("Fund", "nunique"),
                        buyers=("chg_bps", lambda x: int((x > 0).sum())),
                        sellers=("chg_bps", lambda x: int((x < 0).sum())))
                   .reset_index())
            c1, c2 = st.columns(2)
            for col, (title, t, colr, asc) in zip([c1, c2], [
                    ("Being bought", agg.nlargest(14, "net_bps"), GOLD, True),
                    ("Being sold", agg.nsmallest(14, "net_bps"), RED, False)]):
                t = t.sort_values("net_bps", ascending=asc)
                fig = go.Figure(go.Bar(
                    x=t["net_bps"], y=t["Company"], orientation="h",
                    marker_color=colr,
                    text=[f"{v:+.0f}" for v in t["net_bps"]],
                    textposition="outside", textfont=dict(size=9),
                    customdata=np.stack([t["buyers"], t["sellers"], t["funds"]], -1),
                    hovertemplate=("<b>%{y}</b><br>net %{x:+.0f} bps<br>"
                                   "%{customdata[0]} buying, %{customdata[1]} selling"
                                   "<extra></extra>")))
                fig.update_layout(title=dict(text=title, font=dict(size=12, color=colr)),
                                  xaxis_title="Net weight change across funds (bps)",
                                  yaxis=dict(tickfont=dict(size=9)))
                with col:
                    chart(fig, 440, legend=False,
                          source=f"{SRC_HOLDINGS}. Units: basis points.")


    # ═════════════════════════════════════════════════════════════════════════════
    #  7  POSITIONING MAP
    # ═════════════════════════════════════════════════════════════════════════════
elif VIEW == "Positioning Map":
    sect("Positioning map")
    lede("Pick what sits on each axis. The default puts how far the book sits "
         "from its benchmark on the horizontal and how concentrated it is on "
         "the vertical. Bubble size is AUM, colour is 1-year excess return.")

    AXES = {
        "Active share (%)": ("active_share", "Active share (%) — distance from benchmark"),
        "Top-10 concentration (%)": ("concentration", "Top-10 weight (% of portfolio)"),
        "Turnover (% per month)": ("turnover", "Turnover (% of portfolio per month)"),
        "1Y excess (pp)": ("alpha_1y", "Excess return over 1 year (pp)"),
        "3Y excess (pp, published)": ("alpha_3y",
                                     "Excess return over 3 years, pp per year, as published by ICICI Pru Life. External data, not computed here."),
        "Largest sector tilt (pp)": ("largest_tilt", "Largest sector tilt (pp)"),
        "Holdings (n)": ("holdings", "Number of holdings (n)"),
        "AUM (₹ Cr)": ("aum", "AUM in ₹ crore"),
        "Signal strength (0-100)": ("signal_strength", "Signal strength (0-100)"),
    }
    a1, a2, a3 = st.columns(3)
    with a1:
        xk = st.selectbox("Horizontal axis", list(AXES), index=0)
    with a2:
        yk = st.selectbox("Vertical axis", list(AXES), index=1)
    with a3:
        lab = st.selectbox("Labels", ["Outliers only", "All funds", "None"])

    xc, xlab = AXES[xk]
    yc, ylab = AXES[yk]
    q = BOARD.dropna(subset=[xc, yc]).copy()
    if q.empty:
        st.info("Not enough data for that pair of axes.")
    else:
        q["_d"] = (((q[xc] - q[xc].mean()) / (q[xc].std() or 1)) ** 2 +
                   ((q[yc] - q[yc].mean()) / (q[yc].std() or 1)) ** 2)
        if lab == "All funds":
            names = q["Fund"]
        elif lab == "None":
            names = [""] * len(q)
        else:
            cut = q["_d"].nlargest(7).min()
            names = [f if d >= cut else "" for f, d in zip(q["Fund"], q["_d"])]
        short = [s.replace(" Fund", "").replace("Pension ", "P.") if s else ""
                 for s in names]
        col_v = q["alpha_1y"].fillna(0)
        fig = go.Figure()
        fig.add_vline(x=q[xc].median(), line_dash="dot", line_color="#333")
        fig.add_hline(y=q[yc].median(), line_dash="dot", line_color="#333")
        fig.add_trace(go.Scatter(
            x=q[xc], y=q[yc], mode="markers+text", text=short,
            textposition="top center", textfont=dict(size=9, color=TEXT),
            marker=dict(
                size=np.clip(q["aum"].fillna(q["aum"].median() if
                             q["aum"].notna().any() else 500) ** 0.33 * 2.4, 11, 34),
                color=col_v, colorscale=[[0, RED], [.5, NEUTRAL], [1, GOLD]],
                cmid=0, line=dict(color=GOLD_DIM, width=1),
                colorbar=dict(title=dict(text="1Y excess<br>pp", font=dict(size=9)),
                              thickness=9, len=.72, tickfont=dict(size=9))),
            customdata=np.stack([
                q["Fund"], q["bench_name"].fillna(MISSING),
                q["alpha_1y"].fillna(0), q["active_share"].fillna(0),
                q["concentration"].fillna(0), q["aum"].fillna(-1)], -1),
            hovertemplate=("<b>%{customdata[0]}</b><br>vs %{customdata[1]}<br>"
                           + xk + ": %{x:,.2f}<br>" + yk + ": %{y:,.2f}<br>"
                           "1Y excess %{customdata[2]:+.2f} pp<br>"
                           "Active share %{customdata[3]:.1f}%<br>"
                           "Top-10 %{customdata[4]:.1f}%<br>"
                           "AUM %{customdata[5]:,.0f} cr<extra></extra>"),
            showlegend=False))
        fig.update_layout(xaxis_title=xlab, yaxis_title=ylab,
                          margin=dict(l=10, r=10, t=46, b=10))
        chart(fig, 560, legend=False,
              source=f"{SRC_HOLDINGS}; excess from {SRC_OFFICIAL}. Dotted "
                     f"lines are peer medians. Bubble size is AUM.")

    sect("The same table behind the map")
    show = BOARD[["Fund", "bench_name", "active_share", "concentration",
                  "turnover", "holdings", "largest_tilt", "alpha_1y",
                  "alpha_3y", "aum", "signal_strength"]].copy()
    show.columns = ["Fund", "Benchmark", "Active share (%)",
                    "Top-10 concentration (%)", "Turnover (% per month)",
                    "Holdings (n)", "Largest sector tilt (pp)",
                    "1Y excess (pp)", "3Y excess (pp, published)",
                    "AUM (₹ Cr)",
                    "Signal strength (0-100)"]
    show = numeric(show, [c for c in show.columns
                          if c not in ("Fund", "Benchmark",
                                       "AUM (₹ Cr)")])
    show = as_text(show, ["AUM (₹ Cr)"])
    table(show.sort_values("Signal strength (0-100)", ascending=False),
          height=520, column_config={
              "Fund": st.column_config.TextColumn(width=185, pinned=True),
              "Benchmark": st.column_config.TextColumn(width=130),
              "Active share (%)": st.column_config.NumberColumn(format="%.1f"),
              "Top-10 concentration (%)": st.column_config.NumberColumn(format="%.1f"),
              "Turnover (% per month)": st.column_config.NumberColumn(format="%.2f"),
              "Largest sector tilt (pp)": st.column_config.NumberColumn(format="%.2f"),
              "1Y excess (pp)": st.column_config.NumberColumn(format="%+.2f"),
              "3Y excess (pp, published)": st.column_config.NumberColumn(
                  format="%+.2f", help="Published by ICICI Pru Life, external data. Annualised excess over three years to the factsheet date. Not computed from this one-year holdings file."),
              "AUM (₹ Cr)": st.column_config.TextColumn(width=110),
              "Signal strength (0-100)": st.column_config.ProgressColumn(
                  format="%.0f", min_value=0, max_value=100)})
    src(f"{SRC_HOLDINGS}; {SRC_OFFICIAL}")


# ═════════════════════════════════════════════════════════════════════════════
#  9  DATA DESK — feeding it new months, forever, without me
# ═════════════════════════════════════════════════════════════════════════════
elif VIEW == "Data Desk":
    sect("Load a new valuation sheet", "der")
    lede("Drop in the next PL valuation workbook and the ratings, targets "
         "and estimates behind every coverage panel refresh. It reads the "
         "PLValuation sheet by name and the price performance from the "
         "second tab. Nothing is saved until you download the file below "
         "and commit it, so a bad upload cannot break the live app.")
    _vx = st.file_uploader("PL valuation workbook (.xlsx)", type=["xlsx"],
                           key="covup",
                           help="The same sheet the research desk "
                                "circulates. 122 columns is fine, it only "
                                "reads the ones it needs.")
    if _vx is not None:
        try:
            import parse_coverage as PC
            _new = PC.parse(_vx)
        except Exception as _e:
            st.error(f"Could not read that workbook. {_e}")
            _new = pd.DataFrame()
        if not _new.empty:
            _c = st.columns(4)
            kpi(_c[0], "Stocks covered", f"{len(_new)}",
                f"across {_new['pl_sector'].nunique()} sectors", TEXT)
            kpi(_c[1], "Buy or Accumulate", f"{int(_new['is_positive'].sum())}",
                f"{100 * _new['is_positive'].mean():.0f}% of the universe",
                TEXT)
            kpi(_c[2], "Median upside",
                fmt(float(_new["upside"].median()), "%", 1, True),
                "to our own targets")
            kpi(_c[3], "Median forward P/E",
                fmt(float(_new["pe_forward"].median()), "x", 1),
                f"FY{E.FY_FORWARD % 100} estimate", TEXT)

            if not COV.empty:
                _j = _new[["ticker", "rating", "tp"]].merge(
                    COV[["ticker", "rating", "tp"]], on="ticker",
                    how="inner", suffixes=("_new", "_old"))
                _chg = _j[_j["rating_new"].astype(str).str.upper()
                          != _j["rating_old"].astype(str).str.upper()]
                if not _chg.empty:
                    st.warning(f"**{len(_chg)} ratings changed since the "
                               f"sheet currently loaded.** Those are the "
                               f"calls worth ringing round about first.",
                               icon=":material/campaign:")
                    _n = _chg.merge(_new[["ticker", "company"]], on="ticker",
                                    how="left")[["company", "rating_old",
                                                 "rating_new", "tp_old",
                                                 "tp_new"]]
                    _n.columns = ["Company", "Was", "Now", "Old target",
                                  "New target"]
                    table(_n, height=min(360, 60 + 36 * len(_n)),
                          column_config={
                              "Old target": st.column_config.NumberColumn(
                                  format="%.0f"),
                              "New target": st.column_config.NumberColumn(
                                  format="%.0f")})
                else:
                    st.info("No rating changes against the sheet currently "
                            "loaded.")

            table(_new[["company", "pl_sector", "rating", "cmp", "tp",
                        "upside", "pe_trailing", "pe_forward"]].head(12),
                  height=330)
            st.download_button(
                "Download pl_coverage.csv", _new.to_csv(index=False).encode(),
                file_name="pl_coverage.csv", mime="text/csv",
                key="covdl", type="primary")
            st.caption("Commit that file to the repo next to app.py and the "
                       "coverage panels pick it up on the next restart.")
    st.markdown("<div class='csrule'></div>", unsafe_allow_html=True)

    sect("Add a month")
    lede("Drop in next month's holdings workbook and this checks it against "
         "every trap that has actually bitten this data before, tells you "
         "what it found in plain words, and hands back a merged "
         "<code>icici_data.csv</code> to commit. Nothing is written "
         "automatically and nothing is changed until you download the new "
         "file, so a bad upload cannot break the live dashboard.")

    up = st.file_uploader(
        "Monthly holdings workbook or CSV",
        type=["xlsx", "xlsm", "csv"], accept_multiple_files=True,
        help="The same monthly file you already download from ICICI. The "
             "sheet can be called Sheet1, Data or data — it is found by "
             "its column headers, not its name.")

    if not up:
        st.markdown(f"""<div class="note">
        <b>What this checks, and why each check exists.</b><br><br>
        <b>Weight scale.</b> April 2025 stores weights as per cent (8.35);
        May to October 2025 store them as fractions (0.0835) and let Excel's
        formatting do the display. Appended untouched those months would be
        100x too small and every month-on-month ratio across the join would
        be nonsense. Scale is judged per book per date, so a genuinely small
        book is never rescaled by accident.<br><br>
        <b>Duplicate months.</b> A date already in the file is skipped
        rather than appended twice.<br><br>
        <b>Ticker drift.</b> Reliance has been both <code>RIL IN</code> and
        <code>RELIANCE IN</code>. Existing tickers win.<br><br>
        <b>Book sums.</b> Anything under 50% or over 115% is flagged. Low
        usually means an allocation fund holding debt this file does not
        carry; high usually means two portfolios stacked in one sheet.<br><br>
        <b>Sector relabelling and scrambled index blocks</b> are handled
        automatically on load, so they need nothing from you here. See
        Method.
        </div>""", unsafe_allow_html=True)
    else:
        raw_existing = pd.read_csv(E.DATA_PATH, encoding="utf-8-sig")
        frames, allnotes = [], []
        for f in up:
            st.markdown(f"**{f.name}**")
            got, note = E.read_monthly_file(f.getvalue(), f.name)
            if got is None:
                st.error(note)
                continue
            clean, notes = E.ingest_month(got, raw_existing)
            st.caption(note)
            for n in notes:
                (st.warning if ("unusual" in n or "Skipped" in n)
                 else st.info)(n)
            if not clean.empty:
                frames.append(clean)
                allnotes += notes

        if frames:
            add = pd.concat(frames, ignore_index=True)
            sect("What you are about to add", "der")
            k = st.columns(4)
            kpi(k[0], "Rows", f"{len(add):,}", "new holdings lines", TEXT)
            kpi(k[1], "Months", f"{add['Date'].nunique()}",
                "snapshots not already in the file", TEXT)
            kpi(k[2], "Funds and indices", f"{add['Fund'].nunique()}",
                "distinct books", TEXT)
            kpi(k[3], "File becomes",
                f"{len(raw_existing) + len(add):,}",
                f"rows, up from {len(raw_existing):,}", TEXT)

            prev = E.to_csv_rows(add).head(12)
            st.caption("First twelve rows, formatted exactly as the master "
                       "file stores them")
            table(prev)

            merged = pd.concat([raw_existing, E.to_csv_rows(add)],
                               ignore_index=True)
            st.download_button(
                "Download merged icici_data.csv",
                merged.to_csv(index=False).encode("utf-8-sig"),
                file_name="icici_data.csv", mime="text/csv",
                type="primary")
            st.caption("Commit this over the existing icici_data.csv in the "
                       "repo. The loader sorts by date on read, so it does "
                       "not matter that the new rows sit at the bottom.")

    sect("What is in the file now")
    fd = df_raw[~df_raw["is_index"]]
    cov = (fd.groupby(fd["Date"].dt.to_period("M"))
             .agg(funds=("Fund", "nunique"), rows=("Company", "size"))
             .reset_index())
    cov["Date"] = cov["Date"].astype(str)
    cov.columns = ["Month", "Funds reporting (n)", "Holding rows (n)"]
    c1, c2 = st.columns([1.4, 1])
    with c1:
        fig = go.Figure(go.Bar(
            x=cov["Month"], y=cov["Funds reporting (n)"],
            marker_color=GOLD,
            hovertemplate="%{x}<br>%{y} funds<extra></extra>"))
        fig.update_layout(showlegend=False, xaxis_title="Month",
                          yaxis_title="Funds reporting (n)")
        chart(fig, 300, source=f"{SRC_HOLDINGS}")
    with c2:
        table(cov, height=300, column_config={
            "Month": st.column_config.TextColumn(width=90, pinned=True),
            "Funds reporting (n)": st.column_config.NumberColumn(format="%d"),
            "Holding rows (n)": st.column_config.NumberColumn(format="%d")})

    gaps = []
    fdates = sorted(fd["Date"].unique())
    for a, b in zip(fdates, fdates[1:]):
        if (pd.Timestamp(b).to_period("M") - pd.Timestamp(a).to_period("M")).n > 1:
            gaps.append(f"{pd.Timestamp(a).strftime('%b %Y')} to "
                        f"{pd.Timestamp(b).strftime('%b %Y')}")
    if gaps:
        st.warning("Missing months, worth filling when you can: "
                   + ", ".join(gaps) + ". Returns still annualise correctly "
                   "across a gap, but monthly attribution over one is "
                   "coarser than over a single month.")
    else:
        st.success("The monthly series runs unbroken.")

    sect("NAV file")
    _nn = len(NAV_DF) if NAV_STATUS == "ok" else 0
    st.caption(f"nav_master.csv currently holds {_nn} row"
               f"{'' if _nn == 1 else 's'}. Any fund with four or more "
               f"month-end rows gets a real published NAV chart on its Fund "
               f"Profile in place of the derived curve, automatically.")
    src(f"{SRC_HOLDINGS}")


# ═════════════════════════════════════════════════════════════════════════════
#  8  METHOD
# ═════════════════════════════════════════════════════════════════════════════
elif VIEW == "Method":
    _dropped = df_raw.attrs.get("dropped_index_blocks", [])
    if _dropped:
        sect("What was removed from the file before anything was computed")
        st.markdown(f"""<div class="note">
        <b>{len(_dropped)} index constituent block
        {"was" if len(_dropped) == 1 else "were"} dropped at load,
        {df_raw.attrs.get("dropped_index_rows", 0):,} rows in total:
        {", ".join(f"{b} {d}" for b, d in _dropped)}.</b>
        <br><br>
        In {_dropped[0][1]}, that list puts 4.1% of the index in banks
        where every neighbouring month puts 21%. The weights have come
        loose from the companies they belong to. It is caught by ranking
        each name's weight against the next month's and measuring the
        correlation: a healthy month scores above 0.9, and this one scores
        0.12.
        <br><br>
        A block that cannot be trusted for returns cannot be trusted for
        active weights either, so it is removed once at the door rather
        than guarded against in a dozen places. Where a benchmark weight is
        needed for that month, the previous published list is used instead.
        Nothing is fabricated to fill the gap, and nothing is deleted
        quietly, which is why it is written here.
        </div>""", unsafe_allow_html=True)

    sect("Two kinds of number")
    c1, c2 = st.columns(2)
    c1.markdown(f"""<div class="note">
    <span class="tag t-off">official</span> &nbsp;<b>Quoted, not computed.</b>
    Fund returns, benchmark returns, SFIN and inception dates come from ICICI
    Pru Life's published ULIP disclosure at {R.AS_AT}. Index P/E, P/B and
    dividend yield are NSE's own published figures. NAV and AUM are from
    PolicyBazaar and are indicative. <b>Safe to repeat to a client.</b>
    </div>""", unsafe_allow_html=True)
    c2.markdown(f"""<div class="note" style="border-left-color:{GOLD_DIM};">
    <span class="tag t-der">derived</span> &nbsp;<b>Computed here.</b>
    Active weights, active share, attribution, hit rates, turnover and the
    growth curves are built from the holdings file plus returns recovered from
    index weight drift. Good for ranking and attributing bets.
    <b>Not an official performance record.</b>
    </div>""", unsafe_allow_html=True)

    sect("How returns are recovered from weights")
    st.markdown(f"""<div class="note">
    <b>The problem.</b> The holdings file carries weights, not prices.<br><br>
    <b>The identity.</b> In a market-cap weighted index that is not being
    rebalanced, a constituent's weight moves only because its price moved
    relative to the index:<br>
    <code style="color:{GOLD};">w(t+1) / w(t) = (1 + stock return) / (1 + index return)</code>
    <br>So the weight ratio is the stock's relative return. One published
    series — NIFTY 50 monthly returns — anchors the chain, and every other
    index is pinned to it through shared constituents.<br><br>
    <b>Careful with the direction.</b> For a stock in two indices the ratio of
    the two weight ratios equals <code>(1+R_source)/(1+R_target)</code>, so the
    target return is <code>(1+R_source)/k - 1</code>. Multiplying instead of
    dividing inverts every cross-index return. That bug was in an earlier
    build and is why the checks below exist.
    </div>""", unsafe_allow_html=True)

    sect("Checked against the official figures", "off")
    st.markdown(f"""<div class="note">
    <b>Index returns.</b> The disclosure gives the 1-month return at 31 Aug
    2026 for eight benchmark indices. Against the derived values the
    correlation is <b>+0.98</b>, mean error <b>-0.15 pp</b>, worst error
    <b>0.55 pp</b>.<br><br>
    <b>Fund returns.</b> Same test across all 24 funds: correlation
    <b>+0.90</b>, mean difference <b>-0.46 pp</b>, standard deviation of the
    difference <b>0.41 pp</b>, regression slope <b>0.89</b>. The error is a
    small consistent level bias, not noise, and the near-unit slope means the
    spread between funds is right.<br><br>
    <b>Why any gap at all.</b> ULIP returns are net of fund management charges
    and the funds hold some cash and debt, which cushions a falling month.
    Derived returns are gross and equity-only.<br><br>
    <b>What this justifies.</b> Derived numbers are used for ranking and
    attribution. Every performance headline uses the official figures.
    </div>""", unsafe_allow_html=True)

    sect("Four data problems found and fixed")
    _gaps = []
    for a, b in zip(FUND_DATES, FUND_DATES[1:]):
        if (pd.Timestamp(b).to_period("M") - pd.Timestamp(a).to_period("M")).n > 1:
            _gaps.append(f"{pd.Timestamp(a).strftime('%b %Y')} to "
                         f"{pd.Timestamp(b).strftime('%b %Y')}")
    _gap_txt = (f"{len(_gaps)} gap{'' if len(_gaps) == 1 else 's'} in the "
                f"monthly series: " + ", ".join(_gaps) + "."
                if _gaps else "The monthly series runs unbroken.")
    _cov = (FUND_RETS["coverage"].mean()
            if ("coverage" in FUND_RETS and not FUND_RETS.empty) else float("nan"))
    _alloc = [f for f in ALL_FUNDS if (SLEEVE_LUT.get(f) or {}).get("is_sleeve")]
    _alloc_txt = (" ".join(
        f"{f} is different: its reported equity falls to "
        f"{SLEEVE_LUT[f]['min_equity_wt']:.1f}% of the book, because it moves "
        f"between equity and debt and this file carries only the equity."
        for f in _alloc) if _alloc
        else "No fund in the current selection reports a materially "
             "part-equity book.")
    if len(SCRAMBLED):
        _scr_txt = (
            "One or more index constituent blocks in the source export are "
            "scrambled, and are excluded rather than used. "
            + "; ".join(
                f"{r.Fund} between "
                f"{pd.Timestamp(r.d0).strftime('%b %Y')} and "
                f"{pd.Timestamp(r.d1).strftime('%b %Y')} "
                f"(rank correlation {r.rho:.2f})"
                for r in SCRAMBLED.itertuples(index=False))
            + ". Two consecutive constituent lists for the same index should "
              "rank their members almost identically, because index weights "
              "are market-cap driven and move a few per cent a month. When "
              "that correlation collapses, the two lists are not describing "
              "the same index in the same order and the export is broken. "
              "Pinning across such a pair produced a derived index return "
              "near minus seventy per cent before this check existed. Those "
              "periods now return nothing at all, which costs one "
              "observation and protects every index that reaches the anchor "
              "through them.")
    else:
        _scr_txt = ("Every index constituent block passes the consistency "
                    "check: consecutive lists rank their members almost "
                    "identically, as real index weights do.")
    _nf = nifty_over(IN_RANGE[0], IN_RANGE[-1])
    _mkt_txt = (f"Over {WIN} the Nifty 50 moved "
                f"{_nf[0]:+.1f}% across {_nf[1]} months, on NSE's published "
                f"monthly series." if _nf else
                "The published Nifty series does not cover this window.")
    st.markdown(f"""<div class="note" style="border-left-color:{RED};">
    <b>1. Stacked books.</b> On ten fund-dates the export lists a fund's
    holdings twice in a row, giving weight sums near 195%. The two books are
    separable because each is written in descending weight order, so the
    second begins at the single point where the weight jumps back up. The
    first book is kept — its holding count matches the surrounding months
    exactly. Weight sums now run 96% to 100%.<br><br>
    <b>2. Corporate actions.</b> A demerger moves an index weight without
    moving shareholder value, and the weight identity cannot tell the
    difference. Vedanta's NIFTY 100 weight fell from 0.90% to 0.34% in April
    2026 while "Vedanta Aluminium Metal Ltd." appeared as a new constituent —
    which reads as a 59% collapse. Moves beyond
    {E.CORPORATE_ACTION_THRESHOLD:.0f}% in one period are excluded from return
    aggregation and reported as unpriced weight instead. That is
    {100 * E.stock_returns(df_raw, IDX_RETS)["extreme"].mean():.1f}% of
    observations.<br><br>
    <b>3. Wrong benchmark.</b> Measuring a midcap fund against a largecap
    index reported 97% active share and said nothing about the manager. Every
    fund is now compared with the benchmark it is actually mandated against,
    which puts active share in the 8% to 40% range where Indian large-cap
    funds genuinely sit.<br><br>
    <b>4. A phantom rotation into banks.</b> NIFTY BANK is only snapshotted
    from June 2026, so for every earlier month the ETF look-through found no
    constituent list and quietly left the ETFs unexploded. Bank weight then
    appeared to leap from 17.8% to 28.3% in a single month — a ten-point
    sector rotation that never happened, and exactly the sort of thing that
    would wreck a pitch. Where a date predates every snapshot the earliest
    one is now used instead; composition drifts slowly, so June's list is a
    fair stand-in for the previous November. Bank weight now moves smoothly
    from about two points underweight to two points overweight across the
    year, which is a real and gradual rotation.
    </div>""", unsafe_allow_html=True)

    sect("ETF look-through")
    if ETF_MAP:
        etfw = (df_raw[~df_raw["is_index"] &
                       df_raw["Company"].isin(ETF_MAP) &
                       (df_raw["Date"] == LATEST)]
                .groupby("Fund")["Weight"].sum())
        st.markdown(f"""<div class="note">
        These funds hold about <b>{etfw.mean():.0f}%</b> of the book in
        {len(ETF_MAP)} banking and technology ETFs. As single line items each
        reads as a large off-benchmark position in a security no index
        contains, no return can be derived for it, and the bank exposure it
        represents is invisible to the sector numbers.<br><br>
        <b>The treatment.</b> Each ETF is replaced by the index it tracks,
        scaled to the position size. Where a fund owns a stock both directly
        and inside an ETF the weights are added.<br><br>
        <b>What it fixes.</b> Portfolio weights unchanged to six decimal
        places. The share of the book that can be priced rises from 82% to
        93%. ICICI Bank goes from held by nobody to held by 22 of
        {len(ALL_FUNDS)} funds at about 3.3% — these are ICICI Pru Life's own
        funds, so direct exposure is restricted and they take it through the
        ETFs.<br><br>
        <b>The approximation.</b> The file has no Nifty Private Bank index and
        BSE Top 10 Banks is not quite Nifty Bank, so both map to Nifty Bank as
        the closest available proxy.
        </div>""", unsafe_allow_html=True)

    sect("NAV history")
    msg = {"ok": "loaded", "missing": "not found", "empty": "present but empty",
           "too_few": "present but with too few dates to compute a return",
           "bad_columns": "present but the column names do not match",
           "unreadable": "present but could not be read"}.get(NAV_STATUS, NAV_STATUS)
    st.markdown(f"""<div class="note"
         style="border-left-color:{GOLD if NAV_STATUS=='ok' else RED};">
    <b>nav_master.csv is {msg}.</b><br><br>
    ICICI Pru Life publishes a NAV History page for every fund, but the table
    is drawn by JavaScript, so no program can read it — it has to be copied by
    hand, once. The file has the links and the format at the top. Even three
    or four funds with twelve month-end rows each is enough to switch the
    performance charts over to real NAV and make any custom date range work.
    Until then the dashboard uses the published period returns, which are
    official but fixed at 1M, 6M, 1Y, 2Y, 3Y, 4Y, 5Y and since inception.
    </div>""", unsafe_allow_html=True)

    sect("Remaining limits")
    st.markdown(f"""<div class="note" style="border-left-color:{RED};">
    <b>1. Two different windows.</b> Holdings run
    {pd.Timestamp(FIRST).strftime('%b %Y')} to
    {pd.Timestamp(LATEST).strftime('%b %Y')}; official returns are measured to
    {R.AS_AT}. They do not line up, and the Nifty rose 13.4% in November 2026,
    after both. Never present a derived curve and an official return as the
    same thing.<br><br>
    <b>2. Valuation is sector-implied, and trailing.</b> Every multiple on
    this dashboard is trailing twelve-month, built from the published index
    P/E of each sector a manager holds, aggregated as a weighted harmonic
    mean. It shows his tilt, not his stock picking: it cannot tell you
    whether he owns the cheap bank or the dear one, because there is no
    per-stock price or earnings line anywhere in the file. No forward P/E is
    shown because we hold no estimates. EV/EBITDA and Price/Sales are not
    published at index level, so they are left out altogether rather than
    printed as empty columns.<br><br>
    <b>2b. Allocation funds are flagged, not hidden.</b> Weight sums sit in
    the nineties for every ordinary equity book, which is reporting noise
    plus a few unlisted names. {_alloc_txt} Every derived number for such a
    fund describes its equity sleeve rather than the whole fund, and the
    dashboard says so on its page and on the call list. Its official return
    is the whole fund and is unaffected.<br><br>
    <b>2c. The selected window may have been a worse market than the
    official one, and that is not an error.</b> {_mkt_txt} The official
    return window ends at the factsheet date, {R.AS_AT}. So a fund can show
    a deeply negative start-to-end figure here and a positive official
    figure, and both are right. Quote the official figure for performance;
    use ours for positioning.<br><br>
    <b>3. Coverage is about {_cov:.0f}% of weight.</b> Unlisted, newly
    listed and off-index names carry no derivable return. Every table
    reports it.<br><br>
    <b>4. {_gap_txt}</b> Annualisation accounts for the real month count;
    monthly attribution across a gap is coarser.<br><br>
    <b>4b. The derived engine has now been checked against published
    returns on a matched window, and it holds.</b> With the data running
    from April 2025 the file finally covers the same twelve months as the
    official 1Y disclosure (Aug 2025 to Aug 2026), so the two can be
    compared like for like. Across all 24 funds the holdings-derived return
    correlates <b>+0.90</b> with the published figure, with a mean gap of
    <b>-1.9 pp</b> and 19 of 24 funds inside 3 pp. The small negative gap is
    the expected direction: published ULIP returns are net of the fund
    management charge and ours are gross of it, and a charge of roughly
    1.35% a year accounts for most of the difference. Before the 2025 months
    arrived this test was impossible, because the file and the disclosure
    covered different periods.<br><br>
    <b>4c. The 2025 months arrived on a different scale, and were
    rescaled.</b> In the source workbooks April 2025 stores weights as per
    cent (8.35) while May to October 2025 store them as fractions (0.0835)
    and let Excel's formatting do the display. Appended untouched, every
    weight in those months would have been 100 times too small and every
    month-on-month ratio across the join would have been nonsense. The scale
    is detected per book per date and normalised to per cent, so a genuinely
    small book is never rescaled by accident. Fifteen Bloomberg tickers also
    changed convention between the two vintages and were aligned to the
    existing file.<br><br>
    <b>4d. {_scr_txt}</b><br><br>
    <b>5. The file is appended to, not rewritten.</b> New months arrive at
    the bottom of <code>icici_data.csv</code>, so the rows are not in date
    order on disk. The loader sorts by date before anything reads one period
    against the next, and every window label on every page is read from the
    file rather than typed into the code, so adding months widens the
    dashboard on its own.
    </div>""", unsafe_allow_html=True)

    sect("Sources")
    srcs = pd.DataFrame(
        [{"What": v["what"], "Source": v["who"], "Link": v["url"],
          "Detail": v["detail"]} for v in R.SOURCES.values()]
        + [{"What": "Fund holdings and index constituent weights",
            "Source": "icici_data.csv, monthly ULIP portfolio disclosures",
            "Link": "https://www.icicilife.com/",
            "Detail": f"{len(FUND_DATES)} monthly snapshots; "
                      f"{len(BENCH_ALL)} benchmark indices"},
           {"What": "NAV history entered by the desk",
            "Source": "nav_master.csv", "Link": "https://www.icicilife.com/",
            "Detail": f"Status: {msg}"},
           {"What": "Attribution methodology",
            "Source": "Brinson-Fachler (1985); Cremers & Petajisto (2009) "
                      "for active share",
            "Link": "—",
            "Detail": "Allocation, selection and interaction effects; "
                      "harmonic aggregation for portfolio P/E"}])
    table(srcs, column_config={
        "What": st.column_config.TextColumn(width=250),
        "Source": st.column_config.TextColumn(width=220),
        "Link": st.column_config.LinkColumn(width=230),
        "Detail": st.column_config.TextColumn(width=430)})

    c1, c2 = st.columns(2)
    with c1:
        sect("Snapshot coverage")
        d = (df[~df["is_index"]].groupby("Date")
             .agg(Funds=("Fund", "nunique"), Rows=("Weight", "size"),
                  Stocks=("Company", "nunique")).reset_index())
        d["Weight sum (%)"] = (df[~df["is_index"]].groupby(["Date", "Fund"])
                               ["Weight"].sum().groupby("Date").median().values)
        d["Date"] = [pd.Timestamp(x).strftime("%d %b %Y") for x in d["Date"]]
        table(d, column_config={
            "Weight sum (%)": st.column_config.NumberColumn(format="%.1f")})
    with c2:
        sect("Continuity check on the latest snapshot")
        cont = E.holdings_continuity(df)
        if not cont.empty:
            cc = cont.copy()
            cc["prev_date"] = [pd.Timestamp(x).strftime("%b %Y")
                               for x in cc["prev_date"]]
            cc = cc[["Fund", "prev_date", "months_gap", "retention_pct", "flag"]]
            cc.columns = ["Fund", "Compared with", "Gap (months)",
                          "Retention (%)", "Flag"]
            table(cc.sort_values("Retention (%)"), height=300, column_config={
                "Retention (%)": st.column_config.NumberColumn(
                    format="%.0f",
                    help="Share of last month's names still in the book this "
                         "month. Low retention usually means the fund did "
                         "not report, not that it sold everything."),
                "Flag": st.column_config.TextColumn(width=240)})

    
# ═════════════════════════════════════════════════════════════════════════════
# LEVEL 2 — ONE PAGE PER THING
#
# Same shape on all five: what this is, a verdict, four numbers, what to say,
# one picture. Everything heavier sits in closed blocks beneath, and the last
# row is where to go next. Learn the shape once and every entity reads the
# same way, which is the whole point of a terminal over a report.
# ═════════════════════════════════════════════════════════════════════════════
elif KIND == "Fund":
    FV = KEY if KEY in ALL_FUNDS else FUND
    _p, _bn = R.perf(FV), (MANDATE.get(FV) or BENCH)
    _r = BOARD[BOARD["Fund"] == FV]
    _r = _r.iloc[0] if not _r.empty else None
    _mgr = str(_r["manager"]) if _r is not None else MISSING
    _a1 = R.official_alpha(FV, "1Y")
    _held = int(df[~df["is_index"] & (df["Fund"] == FV)
                   & (df["Date"] == DATE)]["Company"].nunique())

    ehead("Fund", FV,
          f"{_mgr} &nbsp;·&nbsp; benchmark {_bn} &nbsp;·&nbsp; {_held} names"
          + (f" &nbsp;·&nbsp; since {_p['inception']}" if _p else "")
          + (f" &nbsp;·&nbsp; {_p['sfin']}" if _p else ""))

    bench_note(FV, _bn)

    _slv = SLEEVE_LUT.get(FV, {})
    if _slv.get("is_sleeve"):
        st.warning(f"This is an allocation fund. Its equity reporting falls "
                   f"to {_slv.get('min_equity_wt', 0):.0f}% of the book at "
                   f"the low and averages "
                   f"{_slv.get('mean_equity_wt', 0):.0f}%, so everything "
                   f"derived below describes the equity sleeve and not the "
                   f"fund a client actually holds.", icon=":material/info:")

    _dex = np.nan
    if not FUND_RETS.empty:
        _fr = FUND_RETS[FUND_RETS["Fund"] == FV].dropna(subset=["fund_ret"])
        if len(_fr):
            _v = _m = 1.0
            for _x in _fr.sort_values("d0").itertuples(index=False):
                _v *= (1 + _x.fund_ret / 100.0)
                _m *= (1 + (_x.bench_ret if _x.bench_ret == _x.bench_ret
                            else 0.0) / 100.0)
            _dex = (_v - _m) * 100

    verdict(
        assume="That this book is judged against the benchmark in its own "
               "mandate, not against the index you happen to follow.",
        found=(f"Published 1-year excess {fmt(_a1, ' pp', 2, True)} against "
               f"{_bn}."
               + (f" Over the {N_SNAPS} months in this file the holdings "
                  f"imply {fmt(_dex, ' pp', 1, True)}."
                  if _dex == _dex else "")),
        label=("Ahead of mandate" if (_a1 or 0) > 0.25 else
               "Behind mandate" if (_a1 or 0) < -0.25 else "In line"),
        vtone=("good" if (_a1 or 0) > 0.25 else
               "bad" if (_a1 or 0) < -0.25 else "neutral"),
        action=("Lead with supply and access. He is not looking to be "
                "rescued." if (_a1 or 0) > 0.25 else
                "He is the buyer for a new idea. Lead with the thesis."
                if (_a1 or 0) < -0.25 else
                "Nothing is forcing his hand, so pitch the idea on its "
                "own merits."))

    _k = st.columns(4)
    kpi(_k[0], "1Y excess", fmt(_a1, " pp", 2, True),
        f"official &middot; vs {_bn[:20]}")
    kpi(_k[1], "Active share",
        fmt(_r.get("active_share") if _r is not None else None, "%", 1),
        "derived &middot; vs own mandate", TEXT)
    kpi(_k[2], "AUM", money(R.aum(FV), 0, cr=True),
        "official &middot; rupees crore", TEXT)
    kpi(_k[3], "Names held", f"{_held}", "latest snapshot", TEXT)

    st.markdown(f"""<div class="openwith">
      <div class="owhead">Open with this</div>
      <div class="owline">{pitch_line(FV)}</div>
    </div>""", unsafe_allow_html=True)

    qhead(1, "How has the book done against its benchmark?",
          (f"Published 1-year excess <b>{fmt(_a1, ' pp', 2, True)}</b> "
           f"against {_bn}. The line below is derived from the holdings "
           f"over {WIN}, which is a different window from the published "
           f"figure and will not match it."))
    _gc = E.growth_curves(FUND_RETS, [FV])
    if not _gc.empty and _gc[_gc["Series"] == FV].shape[0] >= 4:
        _f = go.Figure()
        for _s, _g in _gc.groupby("Series"):
            _g = _g.sort_values("Date")
            _isb = _s == "Benchmark"
            _f.add_trace(go.Scatter(
                x=_g["Date"], y=_g["value"], mode="lines",
                name=_bn if _isb else _s,
                line=dict(color=NEUTRAL if _isb else GOLD, width=2.4,
                          dash="dot" if _isb else None),
                hovertemplate="%{x|%b %Y}<br>₹%{y:.2f}<extra>"
                              + (_bn if _isb else str(_s)) + "</extra>"))
        _f.update_layout(title=f"₹100 in the book against ₹100 in "
                               f"{_bn}, {WIN}",
                         yaxis_title="₹", hovermode="x unified")
        chart(_f, 330, source=SRC_DERIVED)
    else:
        st.caption("Too few months in range to draw a line for this book. "
                   "Widen the date filter in the sidebar.")


    qhead(2, "Which sectors is he betting on, and how has that moved?",
          "The bar is where he stands today. The lines beside it are how "
          "he got there, so a tilt he has been building reads differently "
          "from one he has been quietly unwinding.")
    tilt_block([FV], FV, by="Sector", key=f"fsecT_{abs(hash(FV)) % 9973}")

    qhead(3, "Which names is he betting on, and how has that moved?",
          "The same pair, one level down. Click any bar to open that name "
          "and see who else is in it.")
    tilt_block([FV], FV, by="Company", key=f"fstkT_{abs(hash(FV)) % 9973}",
               top=18)

    # What he has done with each position over the window, so the holdings
    # table reads as a direction of travel and not only a snapshot. A name
    # at 2% that was 0.5% is a different conversation from one that was 4%.
    _mine_f = df[~df["is_index"] & (df["Fund"] == FV)]
    _dts_f = sorted(_mine_f["Date"].unique())
    _chg_f = {}
    if len(_dts_f) >= 2:
        _w0 = (_mine_f[_mine_f["Date"] == _dts_f[0]]
               .groupby("Company")["Weight"].sum())
        _w1 = (_mine_f[_mine_f["Date"] == _dts_f[-1]]
               .groupby("Company")["Weight"].sum())
        _uni_f = _w0.index.union(_w1.index)
        _chg_f = ((_w1.reindex(_uni_f, fill_value=0.0)
                   - _w0.reindex(_uni_f, fill_value=0.0)) * 100).to_dict()

    _CHG_HELP = (f"Weight now minus weight at the first snapshot in range, "
                 f"in basis points. Covers {WIN}. Positive means he has "
                 f"been building the position over the window.")


    qhead(4, "What is actually in the book?",
          "Every holding, searchable, with the part he bought directly "
          "separated from the part that arrived inside an ETF. Click any "
          "row to open that name.")
    portfolio_block(FV, _bn, DATE, chg=_chg_f, key=f"pf_{abs(hash(FV)) % 9973}")

    qhead(5, "So what can we actually tell him?",
          f"Our own published view on every name he owns, as at the "
          f"valuation sheet of 11 December 2026. Nothing here is invented: "
          f"the rating, the target and the estimates are PL Research. The "
          f"only thing worked out is whether his weight already agrees "
          f"with us.")
    coverage_block(FV, _bn, DATE, key=f"cv_{abs(hash(FV)) % 9973}")

    qhead(6, "Which sectors should we take him on?",
          "Where he is light and we have names to put in front of him. "
          "Clicking a bar opens that sector inside his book, not across "
          "the desk.")
    target_sectors_block(FV, _bn, DATE, key=f"tg_{abs(hash(FV)) % 9973}")

    deeper("The long detail")
    with st.expander("His biggest active positions", expanded=False):
        _pos = E.positions(df, FV, DATE, _bn, CAPS)
        if not _pos.empty:
            _t = _pos.reindex(_pos["active_wt"].abs().sort_values(
                ascending=False).index).head(20).copy()
            _t["chg"] = [_chg_f.get(c, 0.0) for c in _t["Company"]]
            _t = _t[["Company", "Sector", "Cap", "fund_wt", "bench_wt",
                     "active_wt", "chg", "Status"]]
            _t.columns = ["Company", "Sector", "Cap", "Fund (%)",
                          "Index (%)", "Active (pp)", "Bought/sold (bps)",
                          "Stance"]
            st.caption("Click any row to open that stock.")
            _hit = table_pick(_t, "Company", height=430, column_config={
                "Fund (%)": st.column_config.NumberColumn(format="%.2f"),
                "Index (%)": st.column_config.NumberColumn(format="%.2f"),
                "Active (pp)": st.column_config.NumberColumn(
                    format="%+.2f",
                    help="Fund weight minus the weight in this fund's own "
                         "mandated benchmark."),
                "Bought/sold (bps)": st.column_config.NumberColumn(
                    format="%+,.0f", help=_CHG_HELP)})
            if _hit:
                goto("Stock", _hit)
            src(SRC_HOLDINGS)

    with st.expander("What he did last month", expanded=False):
        if not SIGS.empty:
            _sg = SIGS[SIGS["Fund"] == FV].copy()
            if not _sg.empty:
                _sg = _sg.reindex(_sg["chg_bps"].abs().sort_values(
                    ascending=False).index).head(25)
                _sg = _sg[["Company", "Sector", "prev_wt", "cur_wt",
                           "chg_bps", "signal", "stance"]]
                _sg.columns = ["Company", "Sector", "Was (%)", "Now (%)",
                               "Change (bps)", "What", "Stance"]
                st.caption("Click any row to open that stock.")
                _h2 = table_pick(_sg, "Company", height=400, column_config={
                    "Was (%)": st.column_config.NumberColumn(format="%.2f"),
                    "Now (%)": st.column_config.NumberColumn(format="%.2f"),
                    "Change (bps)": st.column_config.NumberColumn(
                        format="%+.0f")})
                if _h2:
                    goto("Stock", _h2)
                src(SRC_HOLDINGS)
        else:
            st.caption("Only one snapshot in range, so there is no "
                       "month-on-month change to show.")

    deeper("Go deeper on this book")
    _pos_d = E.positions(df, FV, DATE, _bn, CAPS)
    _stkmap = {}
    if not _pos_d.empty:
        _hh = _pos_d[_pos_d["fund_wt"] > 0].sort_values("fund_wt",
                                                        ascending=False)
        _stkmap = {f"{r.Company}  ·  {r.fund_wt:.2f}%  "
                   f"({r.active_wt:+.2f} pp)": r.Company
                   for r in _hh.itertuples(index=False)}
    _sw = (df[~df["is_index"] & (df["Fund"] == FV) & (df["Date"] == DATE)]
           .groupby("Sector")["Weight"].sum().sort_values(ascending=False))
    _secmap = {f"{k}  ·  {v:.1f}%": k for k, v in _sw.items()}

    _d = st.columns([1.5, 1.5, 1, 1])
    with _d[0]:
        pick_go("Any sector in this book", _secmap, "Sector", f"fsec_{FV}",
                help="Every sector this book holds, heaviest first.")
    with _d[1]:
        pick_go("Any name in this book", _stkmap, "Stock", f"fstk_{FV}",
                help="Every name this book holds, with its weight and how "
                     "far it sits from the benchmark.")
    with _d[2]:
        jump(f"Call {_mgr}", "Manager", _mgr, stretch=True,
             help="The call sheet for the person who runs it")
    with _d[3]:
        jump(f"Benchmark: {_bn[:16]}", "Index", _bn, stretch=True)

    _d2 = st.columns(4)
    with _d2[0]:
        jump("Full fund analytics", "Fund Profile", None, stretch=True)
    with _d2[1]:
        jump("How it is priced", "Valuation", None, stretch=True)
    with _d2[2]:
        jump("Chart against anything", "Compare", None, stretch=True)
    with _d2[3]:
        jump("The house as a whole", "House", None, stretch=True)

    src(f"{SRC_OFFICIAL}; {SRC_HOLDINGS}; {SRC_DERIVED}")


# ═════════════════════════════════════════════════════════════════════════════
elif KIND == "Stock":
    SKEY = KEY
    _dos = _stock_doss(df, SKEY, MANDATE, BENCH, WINKEY)
    _mt = _dos["meta"]
    _hold, _hist, _desk = _dos["holders"], _dos["history"], _dos["desk"]
    _rp = E.repitch(df, SCORE, SIGS, STK_RETS, SKEY, BENCH)

    _nidx = len(_mt["indices"])
    _iw = _mt["indices"][0][1] if _nidx else np.nan
    ehead("Stock", SKEY,
          f"{_mt['Sector']} &nbsp;·&nbsp; {_mt['Cap']} &nbsp;·&nbsp; "
          + (f"in {_nidx} of the index lists here" if _nidx
             else "not in any index list here")
          + (f" &nbsp;·&nbsp; held by the desk for {_mt['months_held']} of "
             f"{N_SNAPS} months" if _mt["months_held"]
             else " &nbsp;·&nbsp; never held by any of these books"))

    _is_forced = SKEY in FORCED
    if _is_forced:
        verdict(
            assume="That a large underweight is a view the manager holds "
                   "and can be argued with.",
            found=(f"No book holds {SKEY} directly in any month in this "
                   f"file. What exposure exists arrives inside a banking "
                   f"ETF."),
            label="Not a call", vtone="neutral",
            action=("Do not open with this position. IRDAI caps an "
                    "insurer's exposure to its own promoter group at 5% of "
                    "investment assets, and ETF exposure is not reckoned "
                    "against the stock-level norms, which is why the "
                    "wrapper is there. The underweight is a licence "
                    "condition. Everything below still shows the exposure, "
                    "because it is real."))
    else:
        verdict(
            assume="That a name worth raising is one the desk is doing "
                   "something about, not one that merely looks cheap.",
            found=" ".join(_rp["grounds"]) or "No activity recorded in range.",
            label=_rp["verdict"], vtone=_rp["tone"], action=_rp["action"])

    _wr = np.nan
    _sub = STK_RETS[STK_RETS["Company"] == SKEY]
    if not _sub.empty:
        _v = 1.0
        for _x in _sub.sort_values("d1").itertuples(index=False):
            _v *= (1 + _x.ret_pct / 100.0)
        _wr = (_v - 1) * 100

    _k = st.columns(4)
    kpi(_k[0], "Books holding it", f"{_rp['holders']} of {len(ALL_FUNDS)}",
        "latest snapshot", TEXT)
    kpi(_k[1], "Desk weight",
        fmt(float(_desk["desk_wt"].iloc[-1]) if len(_desk) else None, "%", 2),
        "averaged across the books", TEXT)
    kpi(_k[2], "Index weight", fmt(_iw, "%", 2),
        f"heaviest list: {_mt['indices'][0][0][:18] if _nidx else MISSING}",
        TEXT)
    kpi(_k[3], f"Return over {N_SNAPS}m", fmt(_wr, "%", 1, True),
        "derived from index weight drift")

    _focus = _trail("Fund")
    _ow_n = int((_hold["active_pp"] > 0.1).sum()) if not _hold.empty else 0
    _uw_n = int((_hold["active_pp"] < -0.1).sum()) if not _hold.empty else 0

    qhead(1, f"What has {SKEY} actually done?",
          (f"Over the {N_SNAPS} months in range it returned "
           f"<b>{fmt(_wr, '%', 1, True)}</b>. The grey line is the "
           f"benchmark over the same months, so the gap between them is "
           f"the part a manager was paid to get right."
           if _wr == _wr else
           "No return can be derived for this name, because it does not "
           "sit in any index list in this file and the estimates come "
           "from index weight drift."))
    _cur, _nm = E.stock_vs_bench_curve(STK_RETS, IDX_RETS, SKEY, BENCH)
    if not _cur.empty:
        _f = go.Figure()
        for _s, _g in _cur.groupby("Series"):
            _g = _g.sort_values("Date")
            _isb = _s == BENCH
            _f.add_trace(go.Scatter(
                x=_g["Date"], y=_g["value"], mode="lines",
                name=str(_s),
                line=dict(color=NEUTRAL if _isb else GOLD, width=2.4,
                          dash="dot" if _isb else None),
                hovertemplate="%{x|%b %Y}<br>\u20b9%{y:.2f}<extra>"
                              + str(_s) + "</extra>"))
        _f.update_layout(title=f"\u20b9100 in {SKEY} against \u20b9100 in "
                               f"{BENCH}, {_nm} months",
                         yaxis_title="\u20b9", hovermode="x unified")
        chart(_f, 330, source=SRC_DERIVED)
    else:
        st.caption("Not enough overlapping months to draw this name against "
                   "the index.")

    qhead(2, "Where does every book sit on it today?",
          (f"<b>{_ow_n} overweight, {_uw_n} underweight</b> at the latest "
           f"snapshot, each against the benchmark it is actually mandated "
           f"to. The diamond is what he holds, the grey dot is the index."
           if (_ow_n or _uw_n) else
           "No book carries a position, and no benchmark in range carries "
           "it either."))
    dumbbell(_hold, SKEY, "stk_db")

    # How much of each book's position the manager actually bought, and how
    # much arrived inside an ETF. For a name an insurer may not hold
    # directly, the whole position can be the second kind, and reading that
    # active weight as a decision would be wrong.
    _bk = df[~df["is_index"] & (df["Company"] == SKEY)
             & (df["Date"] == DATE)]
    _viamap = _bk.groupby("Fund")["via_etf"].sum()
    if not _hold.empty:
        _hold = _hold.copy()
        _hold["via"] = _hold["Fund"].map(_viamap).fillna(0.0)
        _hold["direct"] = (_hold["fund_wt"] - _hold["via"]).clip(lower=0.0)
        _nd = _hold[(_hold["via"] > 0.001) & (_hold["direct"] < 0.001)]
        if len(_nd):
            st.markdown(f"""<div class="note">
            <b>{len(_nd)} of the {int(_hold['held'].sum())} books holding
            {SKEY} reach it only through an ETF, with no direct position.</b>
            An insurer's unit-linked funds cannot hold their own promoter
            group, so where that applies the exposure arrives inside a
            banking ETF at whatever weight the index implies, rather than at
            a weight anybody chose. The active weight on those rows is a
            licence condition showing through, not a view, and it is the
            single most useful thing to know before discussing this name
            with them.
            </div>""", unsafe_allow_html=True)

    if not _hold.empty:
        _t = _hold[["Fund", "Manager", "Benchmark", "direct", "via",
                    "fund_wt", "bench_wt", "active_pp", "stance"]].copy()
        _t.columns = ["Fund", "Manager", "Benchmark", "Direct (%)",
                      "Via ETF (%)", "Holds (%)", "Index (%)",
                      "Active (pp)", "Stance"]
        _h = table_pick(_t, "Fund", height=min(420, 60 + 36 * len(_t)),
                        column_config={
                            "Direct (%)": st.column_config.NumberColumn(
                                format="%.2f",
                                help="Bought as a share by this manager."),
                            "Via ETF (%)": st.column_config.NumberColumn(
                                format="%.2f",
                                help="Arrived inside an ETF the book holds, "
                                     "at whatever weight that index "
                                     "implies."),
                            "Holds (%)": st.column_config.NumberColumn(
                                format="%.2f",
                                help="Direct plus ETF: the economic "
                                     "exposure, and what every calculation "
                                     "here uses."),
                            "Index (%)": st.column_config.NumberColumn(
                                format="%.2f"),
                            "Active (pp)": st.column_config.NumberColumn(
                                format="%+.2f",
                                help="A book can be underweight a name it "
                                     "holds, and that is usually the more "
                                     "useful fact.")})
        if _h:
            goto("Fund", _h)

    qhead(3, "How has that changed, month by month?",
          "A position tells you where he stands. The path tells you "
          "whether he walked there slowly, arrived last month, or has been "
          "backing away all year, and those are three different calls.")
    conviction_block(company=SKEY, focus=_focus, key="stk_conv")

    qhead(4, "Who is buying, who is selling, and what have they made?",
          "Buying and selling are counted separately from what the "
          "position was worth, because being busy in a name and being "
          "right about it are different things.")
    compare_block(_hold, company=SKEY, focus=_focus, chart_key="stkcmp")

    deeper("The long detail")
    with st.expander("How the position has moved, month by month",
                     expanded=False):
        if not _hist.empty and _hist["Date"].nunique() >= 2:
            _top = (_hist.groupby("Fund")["Weight"].max()
                         .sort_values(ascending=False).head(8).index)
            _f2 = go.Figure()
            for _i, _fd in enumerate(_top):
                _g = _hist[_hist["Fund"] == _fd].sort_values("Date")
                _f2.add_trace(go.Scatter(
                    x=_g["Date"], y=_g["Weight"], mode="lines+markers",
                    name=str(_fd)[:28],
                    line=dict(color=CAT[_i % len(CAT)], width=2),
                    marker=dict(size=5),
                    hovertemplate="%{x|%b %Y}<br>%{y:.2f}%<extra>"
                                  + str(_fd) + "</extra>"))
            _f2.update_layout(title=f"Weight in {SKEY}, by book",
                              yaxis_title="% of portfolio",
                              hovermode="x unified")
            chart(_f2, 340, source=SRC_HOLDINGS)
            if len(_desk) >= 2:
                _f3 = go.Figure(go.Bar(
                    x=_desk["Date"], y=_desk["holders"],
                    marker_color=NEUTRAL,
                    hovertemplate="%{x|%b %Y}<br>%{y} books<extra></extra>"))
                _f3.update_layout(
                    title="How many books held it each month",
                    yaxis_title="books")
                chart(_f3, 230, legend=False, source=SRC_HOLDINGS)
        else:
            st.caption("Fewer than two months of history for this name in "
                       "the current range.")

    with st.expander("Every call made on this name, and how it turned out",
                     expanded=False):
        _cl = E.stock_calls(SCORE, SKEY)
        if not _cl.empty:
            _best, _worst = _cl.iloc[0], _cl.iloc[-1]
            _c = st.columns(2)
            _c[0].markdown(f"""<div class="tpcard">
              <div class="tph">Best call on this name</div>
              <div class="tpb"><b>{_best['Fund']}</b> was
              {_best['active_wt']:+.2f} pp against the index into
              {pd.Timestamp(_best['d1']):%b %Y}, when it moved
              {_best['rel_ret']:+.1f}% relative. Worth
              {_best['contrib_bps']:+,.0f} bps.</div></div>""",
                           unsafe_allow_html=True)
            _c[1].markdown(f"""<div class="tpcard">
              <div class="tph">Worst call on this name</div>
              <div class="tpb"><b>{_worst['Fund']}</b> was
              {_worst['active_wt']:+.2f} pp against the index into
              {pd.Timestamp(_worst['d1']):%b %Y}, when it moved
              {_worst['rel_ret']:+.1f}% relative. Worth
              {_worst['contrib_bps']:+,.0f} bps.</div></div>""",
                           unsafe_allow_html=True)
            _z = _cl[["Fund", "d1", "active_wt", "rel_ret", "contrib_bps",
                      "side", "verdict"]].copy()
            _z["d1"] = [pd.Timestamp(x).strftime("%b %Y") for x in _z["d1"]]
            _z.columns = ["Fund", "Month", "Active (pp)", "Relative (%)",
                          "Worth (bps)", "Side", "Hit or miss"]
            st.caption(f"All {len(_z)} fund-months, best first. Click a row "
                       f"to open that fund.")
            _h3 = table_pick(_z, "Fund", height=380, column_config={
                "Active (pp)": st.column_config.NumberColumn(format="%+.2f"),
                "Relative (%)": st.column_config.NumberColumn(
                    format="%+.1f",
                    help="The stock's return minus its benchmark's return "
                         "over that month."),
                "Worth (bps)": st.column_config.NumberColumn(
                    format="%+.0f",
                    help="Active weight times relative return: what this "
                         "position added to or cost the fund that month.")})
            if _h3:
                goto("Fund", _h3)
            src(SRC_DERIVED)
        else:
            st.caption("No scored active position in this name over the "
                       "window.")

    with st.expander("Did their buying and selling work?", expanded=False):
        _to = E.stock_outcome(TRADES, SKEY)
        if not _to.empty:
            _good = int((_to["timing"] == "Good").sum())
            st.markdown(f"""<div class="note">
            Across {len(_to)} recorded decisions on this name,
            <b>{_good} were followed by the stock moving their way</b> and
            {len(_to) - _good} were not. Each row looks at a weight change
            and then at what the stock did in the <i>following</i> month, so
            it scores the timing of the decision rather than the position.
            </div>""", unsafe_allow_html=True)
            _y = _to[["Fund", "decision_date", "chg_bps", "prior_ret",
                      "next_ret", "action", "timing", "style"]].copy()
            _y["decision_date"] = [pd.Timestamp(x).strftime("%b %Y")
                                   for x in _y["decision_date"]]
            _y.columns = ["Fund", "Decided", "Change (bps)", "Before (%)",
                          "After (%)", "Action", "Timing", "Style"]
            table(_y, height=360, column_config={
                "Change (bps)": st.column_config.NumberColumn(format="%+.0f"),
                "Before (%)": st.column_config.NumberColumn(format="%+.1f"),
                "After (%)": st.column_config.NumberColumn(
                    format="%+.1f",
                    help="Relative move in the month after the decision. "
                         "This is the column that scores the timing.")})
            src(SRC_DERIVED)
        else:
            st.caption("No weight changes in this name with a following "
                       "month to score them against.")

    with st.expander("Which index lists carry it", expanded=False):
        if _nidx:
            _ix = pd.DataFrame(_mt["indices"], columns=["Index", "Weight (%)"])
            st.caption("Click a row to open that index.")
            _h4 = table_pick(_ix, "Index", height=min(380, 40 + 36 * _nidx),
                             column_config={"Weight (%)":
                                            st.column_config.NumberColumn(
                                                format="%.3f")})
            if _h4:
                goto("Index", _h4)
        else:
            st.caption("This name does not appear in any index constituent "
                       "list in the file, which is why no relative return "
                       "can be derived for it.")
        st.caption(E.REPITCH_FORMULA)

    deeper("Go deeper on this name")
    _fmap = {}
    if not _hold.empty:
        _fmap = {f"{r.Fund}  ·  {r.fund_wt:.2f}%  ({r.active_pp:+.2f} pp)":
                 r.Fund for r in _hold.itertuples(index=False) if r.held}
    _mmap = {}
    if not _hold.empty:
        for _r in _hold.itertuples(index=False):
            if _r.Manager:
                _mmap.setdefault(_r.Manager, _r.Manager)
    _d = st.columns([1.5, 1.2, 1, 1])
    with _d[0]:
        pick_go("Any book holding it", _fmap, "Fund", f"stkf_{SKEY}",
                help="Every book with a position, largest first, with how "
                     "far each sits from its own benchmark.")
    with _d[1]:
        pick_go("Any manager holding it", _mmap, "Manager", f"stkm_{SKEY}",
                help="Opens that person's call sheet.")
    with _d[2]:
        jump(f"{_mt['Sector'][:18]} sector", "Sector", _mt["Sector"],
             stretch=True, help="Everything the desk owns in this sector")
    with _d[3]:
        jump("The house as a whole", "House", None, stretch=True)

    _d2 = st.columns(3)
    with _d2[0]:
        jump("Crowding across the desk", "Stock Ownership", None,
             stretch=True)
    with _d2[1]:
        jump("Chart against anything", "Compare", None, stretch=True)
    with _d2[2]:
        if _nidx:
            jump(f"Its index: {_mt['indices'][0][0][:16]}", "Index",
                 _mt["indices"][0][0], stretch=True)

    src(f"{SRC_HOLDINGS}; {SRC_DERIVED}")


# ═════════════════════════════════════════════════════════════════════════════
elif KIND == "Sector":
    SEC = KEY
    _sd = _sector_doss(df, STK_RETS, SEC, MANDATE, BENCH, WINKEY)
    _stk, _fnd, _m = _sd["stocks"], _sd["funds"], _sd["meta"]
    _rot = _rotation(df, SEC, WINKEY)

    _bw = float(_fnd["bench_wt"].median()) if not _fnd.empty \
        and _fnd["bench_wt"].notna().any() else np.nan
    _dw = _m.get("desk_wt", np.nan)
    _act = _dw - _bw if _bw == _bw else np.nan

    _drift = np.nan
    if len(_rot) >= 2:
        _drift = float(_rot["desk_wt"].iloc[-1] - _rot["desk_wt"].iloc[0])

    _sfoc = _trail("Fund")
    _al = E.SECTOR_ALIASES.get(SEC, [])
    ehead("Sector", SEC + (f"  ·  inside {_sfoc}" if _sfoc else ""),
          f"{_m.get('n_names_held', 0)} of {_m.get('n_names', 0)} names in "
          f"this sector are held &nbsp;·&nbsp; "
          f"{_m.get('index') or 'no matching sector index'}"
          + (f"<br>also called: {' / '.join(_al[:6])}" if _al else ""))

    verdict(
        assume="That a sector the desk is adding to is a sector where it "
               "wants supply, and one it is leaving is not.",
        found=(f"The average book holds {fmt(_dw, '%', 2)} here against "
               f"{fmt(_bw, '%', 2)} in the benchmark, "
               f"{fmt(_act, ' pp', 2, True)} active."
               + (f" Over the window the desk weight has moved "
                  f"{fmt(_drift, ' pp', 2, True)}."
                  if _drift == _drift else "")),
        label=("Rotating in" if _drift == _drift and _drift > 0.4 else
               "Rotating out" if _drift == _drift and _drift < -0.4 else
               "Overweight, steady" if _act == _act and _act > 0 else
               "Underweight, steady"),
        vtone=("good" if (_drift == _drift and _drift > 0.4)
               or (_act == _act and _act > 0.5) else
               "bad" if (_drift == _drift and _drift < -0.4) else "neutral"),
        action=("Money is moving in. Bring names, blocks and corporate "
                "access here first." if _drift == _drift and _drift > 0.4
                else "Money is leaving. Expect to be selling into this, not "
                     "buying." if _drift == _drift and _drift < -0.4
                else "No rotation to trade off. Pitch individual names on "
                     "their own merits."))

    _k = st.columns(4)
    kpi(_k[0], "Desk weight", fmt(_dw, "%", 2), "average across the books",
        TEXT)
    kpi(_k[1], "Benchmark weight", fmt(_bw, "%", 2),
        "median across the mandates", TEXT)
    kpi(_k[2], "Active", fmt(_act, " pp", 2, True), "desk minus benchmark")
    kpi(_k[3], "Drift over window", fmt(_drift, " pp", 2, True),
        f"{N_SNAPS} months")

    if _sfoc:
        scope_chip(fund=_sfoc)
        fund_sector_block(_sfoc, SEC, MANDATE.get(_sfoc) or BENCH, DATE,
                          key=f"fs_{abs(hash(_sfoc + SEC)) % 9973}")
        deeper(f"The whole desk in {SEC}")
        st.caption("Everything below widens out to all the books, for "
                   "context on where he sits against his peers.")

    _focus = _trail("Fund")
    _sc, _nsc = E.sector_curve(SECR, SEC)
    _ow_n = int((_fnd["active_pp"] > 0.1).sum()) if not _fnd.empty else 0
    _uw_n = int((_fnd["active_pp"] < -0.1).sum()) if not _fnd.empty else 0
    _secret = np.nan
    if not _sc.empty:
        _ss = _sc[_sc["Series"] == SEC].sort_values("Date")
        _bb = _sc[_sc["Series"] == "Benchmark"].sort_values("Date")
        if len(_ss) >= 2:
            _secret = float(_ss["value"].iloc[-1] / _ss["value"].iloc[0]
                            - 1) * 100

    qhead(1, f"What has {SEC} actually done?",
          (f"Over {_nsc} months the sector returned "
           f"<b>{fmt(_secret, '%', 1, True)}</b>. This is the sector's own "
           f"return taken from the benchmark side, not from any one book, "
           f"so it describes {SEC} itself rather than how one manager "
           f"played it."
           if _secret == _secret else
           "Not enough months in range to draw this sector against its "
           "benchmark. Widen the date filter in the sidebar."))
    if not _sc.empty:
        _f = go.Figure()
        for _s, _g in _sc.groupby("Series"):
            _g = _g.sort_values("Date")
            _isb = _s == "Benchmark"
            _f.add_trace(go.Scatter(
                x=_g["Date"], y=_g["value"], mode="lines", name=str(_s),
                line=dict(color=NEUTRAL if _isb else GOLD, width=2.4,
                          dash="dot" if _isb else None),
                hovertemplate="%{x|%b %Y}<br>\u20b9%{y:.2f}<extra>"
                              + str(_s) + "</extra>"))
        _f.update_layout(title=f"\u20b9100 in {SEC} against \u20b9100 in "
                               f"the benchmark, {_nsc} months",
                         yaxis_title="\u20b9", hovermode="x unified")
        chart(_f, 330, source=SRC_DERIVED)

    qhead(2, f"Where does every book sit on {SEC} today?",
          (f"<b>{_ow_n} overweight, {_uw_n} underweight</b>, each against "
           f"the benchmark it is actually mandated to. The diamond is the "
           f"sleeve he holds, the grey dot is the sector's weight in his "
           f"index."
           if (_ow_n or _uw_n) else
           "No book reports a position in this sector in range."))
    dumbbell(_fnd, SEC, "sec_db")
    if not _fnd.empty:
        _z = _fnd[["Fund", "Manager", "Benchmark", "fund_wt", "bench_wt",
                   "active_pp", "names_held"]].sort_values(
                       "fund_wt", ascending=False).copy()
        _z.columns = ["Fund", "Manager", "Benchmark", "Holds (%)",
                      "Index (%)", "Active (pp)", "Names"]
        _h2 = table_pick(_z, "Fund", height=min(420, 60 + 36 * len(_z)),
                         column_config={
                             "Holds (%)": st.column_config.NumberColumn(
                                 format="%.2f"),
                             "Index (%)": st.column_config.NumberColumn(
                                 format="%.2f"),
                             "Active (pp)": st.column_config.NumberColumn(
                                 format="%+.2f"),
                             "Names": st.column_config.NumberColumn(
                                 format="%d",
                                 help="How many separate names he uses to "
                                      "hold the sector. Two books at the "
                                      "same weight through five names and "
                                      "through twenty are running "
                                      "different risks.")})
        if _h2:
            goto("Fund", _h2)

    qhead(3, "How has that changed, month by month?",
          "Reading across a row shows one manager changing his mind. "
          "Reading down a column shows the whole desk moving together, "
          "which is the more interesting of the two and invisible in any "
          "single fund's chart.")
    conviction_block(sector=SEC, focus=_focus, key="sec_conv")
    if len(_rot) >= 2:
        _f2 = go.Figure(go.Scatter(
            x=_rot["Date"], y=_rot["desk_wt"], mode="lines+markers",
            line=dict(color=GOLD, width=2.4), marker=dict(size=6),
            fill="tozeroy", fillcolor="rgba(201,162,39,0.07)",
            hovertemplate="%{x|%b %Y}<br>%{y:.2f}%<extra></extra>"))
        _f2.update_layout(title="What the whole desk holds here, month by "
                                "month", yaxis_title="% of the average book")
        chart(_f2, 280, legend=False, source=SRC_HOLDINGS)
        st.caption("Averaged across the books reporting each month, so a "
                   "month where fewer funds filed does not read as the "
                   "desk cutting the sector.")

    qhead(4, "Who is buying, who is selling, and what have they made?",
          "The sector sleeve is treated exactly like a single position "
          "here, so this reads the same way as it does on a stock page.")
    compare_block(_fnd, sector=SEC, focus=_focus, chart_key="seccmp")

    deeper("The long detail")
    with st.expander(f"Every name in {SEC}", expanded=False):
        if not _stk.empty:
            _z = _stk.copy()
            _z.columns = ["Company", "Cap", "Books", "Desk (%)",
                          "Index (%)", "Active (pp)", f"Return {N_SNAPS}m (%)"]
            st.caption("Held and unheld together. Click a row to open the "
                       "stock.")
            _h2 = table_pick(_z, "Company", height=440, column_config={
                "Desk (%)": st.column_config.NumberColumn(format="%.3f"),
                "Index (%)": st.column_config.NumberColumn(format="%.3f"),
                "Active (pp)": st.column_config.NumberColumn(format="%+.3f"),
                f"Return {N_SNAPS}m (%)": st.column_config.NumberColumn(
                    format="%+.1f",
                    help="Compounded from the monthly estimates, which are "
                         "derived from index weight drift. Blank where the "
                         "name is in no index list here."),
                "Books": st.column_config.NumberColumn(
                    format="%d", help="How many of the funds hold it at the "
                                      "latest snapshot.")})
            if _h2:
                goto("Stock", _h2)
            src(f"{SRC_HOLDINGS}; {SRC_DERIVED}")

    with st.expander("Names in this sector nobody owns", expanded=False):
        if not _stk.empty:
            _un = _stk[(_stk["holders"] == 0) & (_stk["bench_wt"] > 0)]
            if not _un.empty:
                st.caption(f"{len(_un)} names sit in a benchmark here and in "
                           f"no book. Each one is either a call the desk has "
                           f"made or a gap it has not noticed.")
                _u = _un[["Company", "Cap", "bench_wt", "window_ret"]].copy()
                _u.columns = ["Company", "Cap", "Index (%)",
                              f"Return {N_SNAPS}m (%)"]
                _h3 = table_pick(_u.sort_values("Index (%)", ascending=False),
                                 "Company", height=320, column_config={
                                     "Index (%)":
                                         st.column_config.NumberColumn(
                                             format="%.3f"),
                                     f"Return {N_SNAPS}m (%)":
                                         st.column_config.NumberColumn(
                                             format="%+.1f")})
                if _h3:
                    goto("Stock", _h3)
            else:
                st.caption("Every benchmarked name in this sector is held "
                           "somewhere on the desk.")

    deeper(f"Go deeper on {SEC}")
    _nmap = {}
    if not _stk.empty:
        for _r in _stk.itertuples(index=False):
            _tag = (f"{_r.Company}  ·  desk {_r.desk_wt:.2f}%"
                    if _r.holders else f"{_r.Company}  ·  held by nobody")
            _nmap[_tag] = _r.Company
    _fmap = {}
    if not _fnd.empty:
        for _r in _fnd.sort_values("fund_wt", ascending=False).itertuples(
                index=False):
            if _r.fund_wt > 0:
                _fmap[f"{_r.Fund}  ·  {_r.fund_wt:.2f}%"] = _r.Fund
    _d = st.columns([1.5, 1.5, 1, 1])
    with _d[0]:
        pick_go(f"Any name in {SEC}", _nmap, "Stock", f"secn_{SEC}",
                help="Held and unheld together, heaviest on the desk first.")
    with _d[1]:
        pick_go("Any book holding it", _fmap, "Fund", f"secf_{SEC}",
                help="Every book with a position in this sector.")
    with _d[2]:
        if _m.get("index") and _m["index"] in BENCH_ALL:
            jump(f"{_m['index'][:16]} index", "Index", _m["index"],
                 stretch=True)
    with _d[3]:
        jump("The house as a whole", "House", None, stretch=True)

    _d2 = st.columns(3)
    with _d2[0]:
        jump("Sector attribution in full", "Positioning Map", None,
             stretch=True, help="Allocation against selection, by sector")
    with _d2[1]:
        jump("Every book side by side", "Command Centre", None, stretch=True)
    with _d2[2]:
        jump("Chart against anything", "Compare", None, stretch=True)

    src(f"{SRC_HOLDINGS}; {SRC_DERIVED}")


# ═════════════════════════════════════════════════════════════════════════════
elif KIND == "Index":
    IX = KEY if KEY in BENCH_ALL else BENCH
    _cons, _im = _index_doss(df, IX, WINKEY)
    _ir = IDX_RETS.get(IX, {})
    _iret = np.nan
    if _ir:
        _v = 1.0
        for _p2 in sorted(_ir):
            _v *= (1 + _ir[_p2] / 100.0)
        _iret = (_v - 1) * 100

    _users = [f for f in ALL_FUNDS if MANDATE.get(f) == IX]
    ehead("Index", IX,
          f"{_im.get('members', 0)} members as published "
          f"{pd.Timestamp(_im['as_at']):%b %Y}" if _im else IX)

    verdict(
        assume="That the desk's gaps against an index are decisions, and "
               "that every gap is therefore worth a question.",
        found=(f"{_im.get('held', 0)} of {_im.get('members', 0)} members are "
               f"held somewhere on the desk, covering "
               f"{fmt(_im.get('covered_pct'), '%', 1)} of the index by "
               f"weight."
               + (f" {len(_users)} book"
                  f"{'' if len(_users) == 1 else 's'} are mandated to it."
                  if _users else " No book here is mandated to it.")),
        label=("Well covered" if (_im.get("covered_pct") or 0) > 85 else
               "Patchy coverage"),
        vtone=("neutral" if (_im.get("covered_pct") or 0) > 85 else "bad"),
        action=("The gaps are small and deliberate. Work the active weights "
                "rather than the absences."
                if (_im.get("covered_pct") or 0) > 85 else
                "A meaningful slice of this index is owned by nobody here. "
                "Those names are the easiest first conversation."))

    _k = st.columns(4)
    kpi(_k[0], "Members", f"{_im.get('members', 0)}",
        f"as published {pd.Timestamp(_im['as_at']):%b %Y}" if _im else "",
        TEXT)
    kpi(_k[1], "Held somewhere", f"{_im.get('held', 0)}",
        "by at least one book", TEXT)
    kpi(_k[2], "Index weight covered", fmt(_im.get("covered_pct"), "%", 1),
        "by weight, not by count", TEXT)
    kpi(_k[3], f"Return over {N_SNAPS}m", fmt(_iret, "%", 1, True),
        "derived &middot; anchored to NIFTY 50")

    if not _cons.empty:
        _g = _cons.reindex(_cons["active_pp"].abs().sort_values(
            ascending=False).index).head(18).sort_values("active_pp")
        _f = go.Figure(go.Bar(
            x=_g["active_pp"], y=_g["Company"], orientation="h",
            marker_color=[GOLD if v >= 0 else RED for v in _g["active_pp"]],
            customdata=np.stack([_g["desk_wt"], _g["index_wt"],
                                 _g["holders"]], axis=-1),
            hovertemplate="%{y}<br>desk %{customdata[0]:.2f}% vs index "
                          "%{customdata[1]:.2f}%<br>"
                          "%{customdata[2]} books hold it<extra></extra>"))
        _f.update_layout(title=f"The eighteen biggest gaps between this desk "
                               f"and {IX}", xaxis_title="pp")
        st.caption("Click a bar to open that stock.")
        _h = chart_pick(_f, key="idx_pick", axis="y", height=520,
                        legend=False, source=SRC_HOLDINGS)
        if _h:
            goto("Stock", _h)

    with st.expander(f"All {_im.get('members', 0)} members", expanded=False):
        if not _cons.empty:
            _z = _cons.copy()
            _z.columns = ["Company", "Sector", "Cap", "Index (%)",
                          "Desk (%)", "Active (pp)", "Books"]
            st.caption("Click a row to open the stock.")
            _h2 = table_pick(_z, "Company", height=440, column_config={
                "Index (%)": st.column_config.NumberColumn(format="%.2f"),
                "Desk (%)": st.column_config.NumberColumn(format="%.2f"),
                "Active (pp)": st.column_config.NumberColumn(format="%+.2f"),
                "Books": st.column_config.NumberColumn(format="%d")})
            if _h2:
                goto("Stock", _h2)
            src(SRC_HOLDINGS)

    with st.expander("Which books are mandated to this index",
                     expanded=False):
        if _users:
            _u = BOARD[BOARD["Fund"].isin(_users)][
                ["Fund", "manager", "alpha_1y", "active_share"]].copy()
            _u.columns = ["Fund", "Manager", "1Y excess (pp)",
                          "Active share (%)"]
            _h3 = table_pick(_u.sort_values("1Y excess (pp)",
                                            ascending=False),
                             "Fund", height=260, column_config={
                                 "1Y excess (pp)":
                                     st.column_config.NumberColumn(
                                         format="%+.2f"),
                                 "Active share (%)":
                                     st.column_config.NumberColumn(
                                         format="%.1f")})
            if _h3:
                goto("Fund", _h3)
        else:
            st.caption("No fund in this file names this index as its "
                       "mandate. It is here as a reference list and as a "
                       "source for the derived return estimates.")

    deeper(f"Go deeper on {IX}")
    _nmap = {}
    if not _cons.empty:
        for _r in _cons.itertuples(index=False):
            _nmap[f"{_r.Company}  ·  index {_r.index_wt:.2f}%  "
                  f"({_r.active_pp:+.2f} pp)"] = _r.Company
    _fmap = {f"{f}": f for f in _users}
    _d = st.columns([1.6, 1.4, 1, 1])
    with _d[0]:
        pick_go(f"Any member of {IX}", _nmap, "Stock", f"idxn_{IX}",
                help="Every constituent, heaviest first, with how far the "
                     "desk sits from the index weight.")
    with _d[1]:
        pick_go("Any book mandated to it", _fmap, "Fund", f"idxf_{IX}",
                help="The books that are measured against this index.")
    with _d[2]:
        jump("What nobody owns", "Stock Ownership", None, stretch=True)
    with _d[3]:
        jump("The house as a whole", "House", None, stretch=True)

    src(f"{SRC_HOLDINGS}; {SRC_DERIVED}")


# ═════════════════════════════════════════════════════════════════════════════
elif KIND == "House":
    _hv = _house(df, CAPS, BENCH, WINKEY)
    _hs, _hf, _hm = _hv["sectors"], _hv["flows"], _hv["meta"]
    _ex = _excl(df, BENCH, WINKEY)

    _wavg = np.nan
    if BOARD["alpha_1y"].notna().any():
        _wavg = float(BOARD["alpha_1y"].mean())
    _nbehind = int((BOARD["alpha_1y"].dropna() < 0).sum())
    _ntot = int(BOARD["alpha_1y"].notna().sum())

    ehead("The house", "ICICI Prudential Life",
          f"{_hm.get('books', 0)} books &nbsp;·&nbsp; "
          f"{_hm.get('managers', 0)} managers &nbsp;·&nbsp; "
          f"{_hm.get('names', 0)} listed names &nbsp;·&nbsp; "
          f"measured against {BENCH}")

    verdict(
        assume="That one insurer's funds share a house view, so the desk "
               "can pitch the house once rather than the books one at a "
               "time.",
        found=(f"{_nbehind} of {_ntot} books are behind their own mandate "
               f"over 1 year, averaging "
               f"{fmt(_wavg, ' pp', 2, True)}."
               + (f" The house is most overweight "
                  f"{_hs.iloc[0]['Sector']} at "
                  f"{_hs.iloc[0]['active_pp']:+.1f} pp and most underweight "
                  f"{_hs.iloc[-1]['Sector']} at "
                  f"{_hs.iloc[-1]['active_pp']:+.1f} pp."
                  if not _hs.empty else "")),
        label=("House is behind" if _nbehind > _ntot / 2 else
               "House is ahead"),
        vtone=("bad" if _nbehind > _ntot / 2 else "good"),
        action=("Pitch the house view once, then place the idea in whichever "
                "book has room for it. The sector tilts below are shared "
                "across the managers, so one argument lands with all five."))

    _k = st.columns(4)
    kpi(_k[0], "Books", f"{_hm.get('books', 0)}",
        f"{_hm.get('managers', 0)} people run them", TEXT)
    kpi(_k[1], "Average 1Y excess", fmt(_wavg, " pp", 2, True),
        "official &middot; each against its own mandate")
    kpi(_k[2], "Distinct names", f"{_hm.get('names', 0)}",
        "across every book, latest snapshot", TEXT)
    kpi(_k[3], "Out of reach", fmt(_ex["index_wt"].sum() if not _ex.empty
                                   else None, " pp", 1),
        f"of {BENCH}, never held &middot; see below", RED_TXT)

    if not _hs.empty:
        _g = _hs.reindex(_hs["active_pp"].abs().sort_values(
            ascending=False).index).head(16).sort_values("active_pp")
        _f = go.Figure(go.Bar(
            x=_g["active_pp"], y=_g["Sector"], orientation="h",
            marker_color=[GOLD if v >= 0 else RED for v in _g["active_pp"]],
            customdata=np.stack([_g["desk_wt"], _g["bench_wt"],
                                 _g["names"]], axis=-1),
            hovertemplate="%{y}<br>house %{customdata[0]:.2f}% vs index "
                          "%{customdata[1]:.2f}%<br>"
                          "%{customdata[2]} names<extra></extra>"))
        _f.update_layout(title=f"Where the house as a whole sits against "
                               f"{BENCH}", xaxis_title="pp")
        st.caption("Click a bar to open that sector.")
        _h = chart_pick(_f, key="house_pick", axis="y", height=480,
                        legend=False, source=SRC_HOLDINGS)
        if _h:
            goto("Sector", _h)

    with st.expander("What the house bought and sold last month",
                     expanded=False):
        if not _hf.empty:
            _c = st.columns(2)
            with _c[0]:
                sect("Added")
                _a = _hf.head(12)[["Company", "Sector", "chg_bps",
                                   "holders"]].copy()
                _a.columns = ["Company", "Sector", "Added (bps)", "Books"]
                _h2 = table_pick(_a, "Company", height=430, column_config={
                    "Added (bps)": st.column_config.NumberColumn(
                        format="%+.0f",
                        help="Summed across every book and divided by the "
                             "number reporting, so this is the move in the "
                             "average book, not the total.")})
                if _h2:
                    goto("Stock", _h2)
            with _c[1]:
                sect("Sold")
                _s2 = _hf.tail(12).sort_values("chg_bps")[
                    ["Company", "Sector", "chg_bps", "holders"]].copy()
                _s2.columns = ["Company", "Sector", "Cut (bps)", "Books"]
                _h3 = table_pick(_s2, "Company", height=430, column_config={
                    "Cut (bps)": st.column_config.NumberColumn(
                        format="%+.0f")})
                if _h3:
                    goto("Stock", _h3)
            src(SRC_HOLDINGS)
        else:
            st.caption("Only one snapshot in range, so there is no "
                       "month-on-month flow to show.")

    with st.expander("Every sector, house against benchmark", expanded=False):
        if not _hs.empty:
            _z = _hs.copy()
            _z.columns = ["Sector", "House (%)", "Index (%)", "Active (pp)",
                          "Names", "Books"]
            st.caption("Click a row to open that sector.")
            _h4 = table_pick(_z, "Sector", height=440, column_config={
                "House (%)": st.column_config.NumberColumn(format="%.2f"),
                "Index (%)": st.column_config.NumberColumn(format="%.2f"),
                "Active (pp)": st.column_config.NumberColumn(format="%+.2f"),
                "Names": st.column_config.NumberColumn(format="%d"),
                "Books": st.column_config.NumberColumn(
                    format="%d", help="How many books hold anything in this "
                                      "sector.")})
            if _h4:
                goto("Sector", _h4)
            src(SRC_HOLDINGS)

    with st.expander("The part of the benchmark they do not hold directly",
                     expanded=False):
        # Measured on the raw book, before ETF look-through, because the
        # question is what they are allowed to hold directly. The window
        # filter is deliberately not applied: "never held" should mean
        # never, not never since the date you happen to have selected.
        _ex = _excl(df_raw, BENCH, "all-months-raw")
        _t0 = _ex.iloc[0] if not _ex.empty else None
        _ind = bool(_t0 is not None and
                    (df[~df["is_index"]]["Company"] == _t0["Company"]).any())
        _promoter = bool(_t0 is not None and "ICICI" in str(_t0["Company"]).upper())
        if _t0 is None:
            st.caption(f"Every {BENCH} member has been held directly by at "
                       f"least one book at some point in this file.")
        else:
            st.markdown(f"""<div class="note">
            <b>{_t0['Company']} is {_t0['index_wt']:.2f}% of {BENCH} and not
            one of these books has held it directly in any of the
            {len(FUND_DATES)} months in this file.</b>
            {"An insurer's unit-linked funds cannot hold their own promoter "
             "group, so this is a licence condition rather than an "
             "investment view, and the same logic covers a directly "
             "competing insurer further down the list."
             if _promoter else
             "Nothing in the data says whether that is a constraint or a "
             "call, which makes it the first question to ask."}
            <br><br>
            {fmt(_ex['index_wt'].sum(), ' pp', 2)} of the benchmark sits in
            names held by nobody here. Any reading of these funds as
            underweight that part of the market is therefore part
            constraint and part call, and the manager only answers for the
            second part.
            </div>""", unsafe_allow_html=True)

            if _ind:
                st.markdown(f"""<div class="note">
                <b>They are not actually without the exposure.</b>
                {_t0['Company']} comes back into the book through the
                banking ETFs these funds hold, which is why it shows as
                held once the ETF look-through is switched on in the
                sidebar. So the restriction bites on owning the share
                itself, not on the exposure, and the books carry it at
                whatever weight the ETF implies rather than at a weight
                anyone chose.
                <br><br>
                That is the version of this fact worth having on a call.
                The simple version, that they cannot own it, is wrong, and
                somebody on the other end may well know it.
                </div>""", unsafe_allow_html=True)

            _e = _ex.rename(columns={"index_wt": "Index weight (%)"})
            _h5 = table_pick(_e, "Company",
                             height=min(400, 60 + 36 * len(_e)),
                             column_config={
                                 "Index weight (%)":
                                     st.column_config.NumberColumn(
                                         format="%.2f")})
            if _h5:
                goto("Stock", _h5)
            src(SRC_HOLDINGS)

    with st.expander("Who runs what", expanded=False):
        _mr = E.manager_rollup(df, BOARD, MANDATE)
        if not _mr.empty:
            _z = _mr[["Manager", "books", "distinct_strategies",
                      "median_active_share", "best_excess", "worst_excess",
                      "top_overweight"]].copy()
            _z.columns = ["Manager", "Books", "Distinct strategies",
                          "Median active share (%)", "Best book (pp)",
                          "Worst book (pp)", "Largest active position"]
            st.caption("Click a row to open that call sheet.")
            _h6 = table_pick(_z, "Manager", height=260, column_config={
                "Median active share (%)": st.column_config.NumberColumn(
                    format="%.1f"),
                "Best book (pp)": st.column_config.NumberColumn(
                    format="%+.2f"),
                "Worst book (pp)": st.column_config.NumberColumn(
                    format="%+.2f"),
                "Distinct strategies": st.column_config.NumberColumn(
                    format="%d",
                    help="Measured by overlapping each pair of his books' "
                         "latest holdings, not assumed from the names.")})
            if _h6:
                goto("Manager", _h6)

    deeper("Go deeper on the house")
    _d = st.columns(4)
    with _d[0]:
        jump("Every book side by side", "Command Centre", None, stretch=True)
    with _d[1]:
        jump("Who to ring, in full", "Call List", None, stretch=True)
    with _d[2]:
        jump("Crowding and the unowned", "Stock Ownership", None,
             stretch=True)
    with _d[3]:
        jump("How it is all priced", "Valuation", None, stretch=True)
    src(f"{SRC_OFFICIAL}; {SRC_HOLDINGS}; {SRC_DERIVED}")




# ═════════════════════════════════════════════════════════════════════════════
elif VIEW == "Sector Ownership":
    SO = _secown(df, MANDATE, BENCH, WINKEY)
    sect("Sector ownership across the desk", "der")
    lede("The stock view answers what the desk crowds into. This is the "
         "same question one level up, which is the level most client "
         "conversations actually happen at: nobody rings about a single "
         "mid-cap, plenty ring about financials. Every book is scored "
         "against its own mandated benchmark, so the same weight can be an "
         "overweight in one book and an underweight in another.")

    if SO.empty:
        st.caption("No sector data in this range.")
    else:
        SOV = st.segmented_control(
            "View", ["Where the desk sits", "What it has been doing",
                     "Sectors nobody is in"],
            default="Where the desk sits", key="soview",
            label_visibility="collapsed")

        if SOV == "Where the desk sits":
            _g = SO[SO["books_in"] > 0].copy()
            _g = _g.reindex(_g["active_pp"].abs().sort_values(
                ascending=False).index).head(18).sort_values("active_pp")
            _f = go.Figure(go.Bar(
                x=_g["active_pp"], y=_g["Sector"], orientation="h",
                marker_color=[GOLD if v >= 0 else RED
                              for v in _g["active_pp"]],
                customdata=np.stack([_g["desk_wt"], _g["bench_wt"],
                                     _g["books_ow"], _g["books_uw"]],
                                    axis=-1),
                hovertemplate="%{y}<br>desk %{customdata[0]:.2f}% vs "
                              "benchmark %{customdata[1]:.2f}%<br>"
                              "%{customdata[2]} books overweight, "
                              "%{customdata[3]} underweight<extra></extra>"))
            _f.update_layout(title="Where the average book sits against its "
                                   "own benchmark", xaxis_title="pp")
            st.caption("Click a bar to open that sector.")
            _h = chart_pick(_f, key="soactive", axis="y", height=560,
                            legend=False, source=SRC_HOLDINGS)
            if _h:
                goto("Sector", _h)

            _z = SO[SO["books_in"] > 0][
                ["Sector", "names", "desk_wt", "bench_wt", "active_pp",
                 "books_in", "books_ow", "books_uw"]].copy()
            _z.columns = ["Sector", "Names", "Desk (%)", "Benchmark (%)",
                          "Active (pp)", "Books in it", "Overweight",
                          "Underweight"]
            st.caption("Click a row to open that sector.")
            _h2 = table_pick(_z, "Sector", height=440, column_config={
                "Desk (%)": st.column_config.NumberColumn(
                    format="%.2f",
                    help="Averaged across the books reporting, so each "
                         "book counts once rather than the biggest book "
                         "speaking for the desk."),
                "Benchmark (%)": st.column_config.NumberColumn(
                    format="%.2f",
                    help="Averaged across the benchmarks the books are "
                         "actually mandated to, which differ."),
                "Active (pp)": st.column_config.NumberColumn(format="%+.2f"),
                "Names": st.column_config.NumberColumn(format="%d"),
                "Books in it": st.column_config.NumberColumn(format="%d"),
                "Overweight": st.column_config.NumberColumn(
                    format="%d", help="Books more than 0.1 pp above their "
                                      "own benchmark weight."),
                "Underweight": st.column_config.NumberColumn(format="%d")})
            if _h2:
                goto("Sector", _h2)
            src(SRC_HOLDINGS)

            _split = SO[(SO["books_ow"] >= 3) & (SO["books_uw"] >= 3)]
            if not _split.empty:
                st.markdown(f"""<div class="note">
                <b>{len(_split)} sectors split the desk</b>, with at least
                three books on each side. Those are the ones where a house
                view does not exist and the conversation has to be had book
                by book: {", ".join(_split["Sector"].head(6))}.
                </div>""", unsafe_allow_html=True)

        elif SOV == "What it has been doing":
            _g = SO[SO["books_in"] > 0].copy()
            _g = _g.reindex(_g["drift_bps"].abs().sort_values(
                ascending=False).index).head(18).sort_values("drift_bps")
            _f = go.Figure(go.Bar(
                x=_g["drift_bps"], y=_g["Sector"], orientation="h",
                marker_color=[GOLD if v >= 0 else RED
                              for v in _g["drift_bps"]],
                customdata=np.stack([_g["bought_bps"],
                                     _g["sold_bps"].abs()], axis=-1),
                hovertemplate="%{y}<br>net %{x:+,.0f} bps<br>"
                              "bought %{customdata[0]:,.0f}, sold "
                              "%{customdata[1]:,.0f}<extra></extra>"))
            _f.update_layout(
                title=f"Net added or cut per sector over {WIN}, "
                      f"in the average book", xaxis_title="bps")
            st.caption("Click a bar to open that sector.")
            _h = chart_pick(_f, key="sodrift", axis="y", height=560,
                            legend=False, source=SRC_HOLDINGS)
            if _h:
                goto("Sector", _h)

            _z = SO[SO["books_in"] > 0][
                ["Sector", "desk_wt", "bought_bps", "sold_bps", "drift_bps",
                 "books_in"]].copy()
            _z["sold_bps"] = _z["sold_bps"].abs()
            _z.columns = ["Sector", "Desk (%)", "Bought (bps)",
                          "Sold (bps)", "Net (bps)", "Books in it"]
            _z = _z.sort_values("Net (bps)", ascending=False)
            st.caption("Click a row to open that sector.")
            _h2 = table_pick(_z, "Sector", height=440, column_config={
                "Desk (%)": st.column_config.NumberColumn(format="%.2f"),
                "Bought (bps)": st.column_config.NumberColumn(
                    format="%,.0f",
                    help="Every monthly increase across every book, added "
                         "up and divided by the number of books. Heavy "
                         "buying and heavy selling at once is activity, "
                         "not a contradiction."),
                "Sold (bps)": st.column_config.NumberColumn(format="%,.0f"),
                "Net (bps)": st.column_config.NumberColumn(format="%+,.0f"),
                "Books in it": st.column_config.NumberColumn(format="%d")})
            if _h2:
                goto("Sector", _h2)
            src(SRC_HOLDINGS)

        else:
            _none = SO[SO["books_in"] == 0]
            if _none.empty:
                st.caption("Every sector in the file is held by at least "
                           "one book.")
            else:
                st.markdown(f"""<div class="note">
                <b>{len(_none)} sectors are held by nobody on this desk.</b>
                Most will be tiny corners of the market that no large-cap
                book would carry, and a couple will be live questions. The
                benchmark column is what separates the two: a sector with
                weight in the index and nothing in any book is a decision
                somebody made.
                </div>""", unsafe_allow_html=True)
                _z = _none[["Sector", "names", "bench_wt"]].copy()
                _z.columns = ["Sector", "Names in it", "Benchmark (%)"]
                _z = _z.sort_values("Benchmark (%)", ascending=False)
                _h = table_pick(_z, "Sector",
                                height=min(440, 60 + 36 * len(_z)),
                                column_config={
                                    "Benchmark (%)":
                                        st.column_config.NumberColumn(
                                            format="%.3f"),
                                    "Names in it":
                                        st.column_config.NumberColumn(
                                            format="%d")})
                if _h:
                    goto("Sector", _h)
                src(SRC_HOLDINGS)

    deeper("Go deeper")
    _d = st.columns(4)
    with _d[0]:
        pick_go("Open any sector",
                {f"{E.sector_alias_label(r.Sector, 3)}": r.Sector
                 for r in SO.itertuples(index=False)} if not SO.empty else {},
                "Sector", "soany",
                help="Every sector in the file, with the words people "
                     "actually use for it.")
    with _d[1]:
        jump("Stock-level crowding", "Stock Ownership", None, stretch=True)
    with _d[2]:
        jump("Sector attribution", "Positioning Map", None, stretch=True)
    with _d[3]:
        jump("The house as a whole", "House", None, stretch=True)




# ═════════════════════════════════════════════════════════════════════════════
elif VIEW == "Research Coverage":
    sect("What we cover, against what they own", "der")
    lede("Two universes meet here. They hold whatever they like; we have "
         "published a view on 248 names. Where the two overlap we can have "
         "a conversation, and where they do not we either have nothing to "
         "say or nobody to say it to. This page is the overlap, measured.")

    if COV.empty:
        st.caption("No coverage file loaded. Upload a PL valuation sheet on "
                   "the Data Desk.")
    else:
        _ct = set(COV["ticker"].dropna())
        _cur = df[~df["is_index"] & (df["Date"] == DATE)].copy()
        _cur["covd"] = _cur["BB code"].isin(_ct)
        _w = _cur.groupby("Fund")["Weight"].sum()
        _mw = _cur[_cur["covd"]].groupby("Fund")["Weight"].sum()
        _pct = (100 * _mw / _w).dropna()

        _k = st.columns(4)
        kpi(_k[0], "Names we rate", f"{len(_ct)}",
            f"{int(COV['is_positive'].sum())} of them Buy or Accumulate",
            TEXT)
        kpi(_k[1], "Of what they own", fmt(_pct.mean(), "%", 0),
            "of the average book, by weight", TEXT)
        kpi(_k[2], "Their names we rate",
            f"{int(_cur[_cur['covd']]['Company'].nunique())} of "
            f"{int(_cur['Company'].nunique())}", "at the latest snapshot",
            TEXT)
        _unowned = len(_ct - set(df[~df["is_index"]]["BB code"].dropna()))
        kpi(_k[3], "We rate, nobody owns", f"{_unowned}",
            "names with no position anywhere on this desk", GOLD)

        _v = st.segmented_control(
            "View", ["Coverage by book", "What they own that we rate",
                     "What they own that we don't", "Our ideas nobody owns"],
            default="Coverage by book", key="rcv",
            label_visibility="collapsed")

        if _v == "Coverage by book":
            _g = _pct.sort_values()
            _f = go.Figure(go.Bar(
                x=_g.values, y=_g.index, orientation="h",
                marker_color=[GOLD if v >= 60 else RED for v in _g.values],
                hovertemplate="%{y}<br>%{x:.1f}% of the book "
                              "covered<extra></extra>"))
            _f.update_layout(title="How much of each book we can speak to",
                             xaxis_title="% of the book we have a view on")
            st.caption("Click a bar to open that fund. Gold is above 60%, "
                       "which is roughly where a call stops running into "
                       "questions we cannot answer.")
            _h = chart_pick(_f, key="rc_bar", axis="y",
                            height=max(320, 22 * len(_g)), legend=False,
                            source=f"{SRC_HOLDINGS}; {SRC_COVER}")
            if _h:
                goto("Fund", _h)

        elif _v == "What they own that we rate":
            _m = (_cur[_cur["covd"]]
                  .groupby(["Company", "BB code"], as_index=False)
                  .agg(weight=("Weight", "sum"), books=("Fund", "nunique")))
            _m["weight"] = _m["weight"] / max(_cur["Fund"].nunique(), 1)
            _m = _m.merge(COV[["ticker", "rating", "upside", "pe_trailing",
                               "pe_forward", "rel_12m"]],
                          left_on="BB code", right_on="ticker", how="left")
            _m = _m.sort_values("weight", ascending=False).head(60)
            _z = _m[["Company", "books", "weight", "rating", "upside",
                     "pe_trailing", "pe_forward", "rel_12m"]].copy()
            _z.columns = ["Company", "Books", "Desk weight (%)", "Our call",
                          "Upside (%)", f"P/E FY{E.FY_TRAILING % 100}",
                          f"P/E FY{E.FY_FORWARD % 100}", "vs index 12m (%)"]
            st.caption("The desk's biggest positions that we have a view "
                       "on. Click a row to open the name.")
            _h = table_pick(_z, "Company", height=460, key="rc_rated",
                            column_config={
                                "Books": st.column_config.NumberColumn(
                                    format="%d"),
                                "Desk weight (%)":
                                    st.column_config.NumberColumn(
                                        format="%.2f"),
                                "Upside (%)": st.column_config.NumberColumn(
                                    format="%+.1f"),
                                f"P/E FY{E.FY_TRAILING % 100}":
                                    st.column_config.NumberColumn(
                                        format="%.1f"),
                                f"P/E FY{E.FY_FORWARD % 100}":
                                    st.column_config.NumberColumn(
                                        format="%.1f"),
                                "vs index 12m (%)":
                                    st.column_config.NumberColumn(
                                        format="%+.1f")})
            if _h:
                goto("Stock", _h)
            src(f"{SRC_HOLDINGS}; {SRC_COVER}")

        elif _v == "What they own that we don't":
            _u = (_cur[~_cur["covd"]]
                  .groupby(["Company", "Sector", "BB code"], as_index=False)
                  .agg(weight=("Weight", "sum"), books=("Fund", "nunique")))
            _u["weight"] = _u["weight"] / max(_cur["Fund"].nunique(), 1)
            _u = _u[~_u["Company"].isin(ETF_MAP)]
            _u = _u.sort_values("weight", ascending=False).head(60)
            st.markdown(f"""<div class="note">
            <b>{len(_u)} names the desk holds and we have published nothing
            on.</b> Every one is a question a broker cannot answer on the
            phone. Ranked by how much of the desk's money sits in them, so
            the top of this list is where the next initiation earns most.
            </div>""", unsafe_allow_html=True)
            _z = _u[["Company", "Sector", "BB code", "weight",
                     "books"]].copy()
            _z.columns = ["Company", "Sector", "Ticker", "Desk weight (%)",
                          "Books holding it"]
            _h = table_pick(_z, "Company", height=430, key="rc_gap",
                            column_config={
                                "Desk weight (%)":
                                    st.column_config.NumberColumn(
                                        format="%.2f"),
                                "Books holding it":
                                    st.column_config.NumberColumn(
                                        format="%d")})
            if _h:
                goto("Stock", _h)
            src(SRC_HOLDINGS)

        else:
            _owned = set(df[~df["is_index"]]["BB code"].dropna())
            _idea = COV[~COV["ticker"].isin(_owned)
                        & COV["is_positive"]].copy()
            st.markdown(f"""<div class="note">
            <b>{len(_idea)} names we rate Buy or Accumulate that no book on
            this desk holds, in any month of the file.</b> These are the
            cleanest calls available: our own view, and no past position for
            anyone to defend. Sorted by the upside we ourselves published.
            </div>""", unsafe_allow_html=True)
            _cols = {"company": "Company", "pl_sector": "Our sector",
                     "rating": "Our call", "cmp": "CMP", "tp": "Target",
                     "upside": "Upside (%)",
                     "pe_forward": f"P/E FY{E.FY_FORWARD % 100}",
                     "roe_forward": "RoE (%)", "rel_12m": "vs index 12m (%)",
                     "mcap_bn": "MCap (INR bn)"}
            _z = (_idea.sort_values("upside", ascending=False)
                  [[c for c in _cols if c in _idea.columns]]
                  .rename(columns=_cols).head(60))
            table(_z, height=460, column_config={
                "CMP": st.column_config.NumberColumn(format="%.0f"),
                "Target": st.column_config.NumberColumn(format="%.0f"),
                "Upside (%)": st.column_config.NumberColumn(format="%+.1f"),
                f"P/E FY{E.FY_FORWARD % 100}":
                    st.column_config.NumberColumn(format="%.1f"),
                "RoE (%)": st.column_config.NumberColumn(format="%.1f"),
                "vs index 12m (%)": st.column_config.NumberColumn(
                    format="%+.1f"),
                "MCap (INR bn)": st.column_config.NumberColumn(
                    format="%,.0f")})
            src(SRC_COVER)

    deeper("Go deeper")
    _d = st.columns(3)
    with _d[0]:
        jump("Who to ring", "Call List", None, stretch=True)
    with _d[1]:
        jump("The house as a whole", "House", None, stretch=True)
    with _d[2]:
        jump("Load a new valuation sheet", "Data Desk", None, stretch=True)


st.caption("PL Alpha Radar · Prabhudas Lilladher institutional sales desk · "
               "official figures are quoted, derived figures are estimates")
