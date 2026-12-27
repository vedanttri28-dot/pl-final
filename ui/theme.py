"""The terminal's look: one CSS injection and one Plotly style.

Direction (unslop pass, Dec 2026)
  Product    the morning call desk for PL's institutional sales team
             covering ICICI Pru Life's fund managers
  Character  exact, unhurried, ledger-like
  World      the broker's printed ledger and the market wire: warm paper,
             ink, hairline rules, figures set in a mono
  Moments    the market map, the sector chart, THE ASK
  Signature  mono section numerals (01, 02 ...) and a live dot that
             appears only on data that is actually live

Rules
  * One warm neutral ramp for every surface; navy is the one action
    colour; gold marks PL's own figures and the section numerals only;
    green and red carry meaning only.
  * Fraunces for page titles and the few display moments, Plus Jakarta
    Sans for the interface, IBM Plex Mono for figures and meta.
  * Hairlines, not shadows. Sentence-case labels. No glows, no hover
    lifts, no looping motion except the live dot.
  * Spacing on a 4px grid.

Streamlit 1.68 puts a `st-key-<key>` class on every keyed element, which is
how the nav, the clickable cards and the pills are styled.
"""
from __future__ import annotations

import plotly.graph_objects as go
import os

import streamlit as st

# ── ramp: warm paper and ink ────────────────────────────────────────────────
BG = "#F6F3EC"          # page
CARD = "#FDFBF7"        # raised surface
RAISED = "#EFE9DF"      # input, active row
INK = "#1F1B16"         # primary text
MUTED = "#5A6270"       # secondary text
DIM = "#7B7266"         # meta, captions
HAIR = "rgba(31,27,22,.10)"
HAIR_SOFT = "rgba(31,27,22,.06)"
# ── meaning ─────────────────────────────────────────────────────────────────
NAVY = "#0B1F3A"        # the one action colour; ICICI series
GOLD = "#8A6A2F"        # PL's figures and numerals, as text (4.9:1 on BG)
GOLD_FILL = "#B8934A"   # PL as a fill (bars, marks)
GOLD_SOFT = "rgba(184,147,74,.14)"
BLUE = NAVY
GREEN = "#0E7C5B"
RED = "#C0392B"
SIDEBAR_W = 272
TOPBAR_H = 56

# Distinct series for multi-line charts (navy, bronze, teal, rust, violet, rose, olive, slate)
SERIES = [NAVY, GOLD_FILL, "#0E9384", "#C2652B", "#6E4BC2", "#C2416F", "#6B7A2A", "#5B6577"]
CAP_COLORS = {"Large": NAVY, "Mid": GOLD_FILL, "Small": "#9C5B2E", "Unlisted / Other": "#C9C1B4"}
CAP_BUCKETS = ("Large", "Mid", "Small", "Unlisted / Other")      # the only order the cap donut is ever drawn in


def cap_donut(mix):
    """The cap-mix donut for every house and page. Buckets always Large -> Mid -> Small -> Unlisted / Other with
    missing ones as 0 (a zero slice keeps its place, so the others never shift), colour by bucket name not
    position, Large starting at 12 o'clock going clockwise, and no transition between months or houses."""
    import pandas as pd
    import plotly.graph_objects as pgo
    m = pd.Series(mix, dtype=float).groupby(level=0).sum()
    extra = sorted(k for k in m.index if k not in CAP_BUCKETS)       # Cash, Debt... appended in a fixed order
    m = m.reindex(list(CAP_BUCKETS) + extra).fillna(0.0)
    fig = pgo.Figure(pgo.Pie(labels=list(m.index), values=list(m.values), hole=.72, sort=False, direction="clockwise",
                             rotation=0, textinfo="none", ids=list(m.index),
                             marker=dict(colors=[CAP_COLORS.get(c, "#9AA3B2") for c in m.index],
                                         line=dict(color="#FFFFFF", width=3)),
                             hovertemplate="%{label}: %{value:.1f}%<extra></extra>"))
    fig.update_layout(transition=dict(duration=0), uirevision="cap-donut",
                      legend=dict(traceorder="normal", orientation="h", y=-0.05, x=0.5, xanchor="center"))
    return fig

SERIF = "'Fraunces', Georgia, serif"
SANS = "'Plus Jakarta Sans', 'Segoe UI', system-ui, sans-serif"
MONO = "'IBM Plex Mono', ui-monospace, Consolas, monospace"
SERIF_PLOT = "Fraunces, Georgia, serif"
EASE = "cubic-bezier(0.22, 1, 0.36, 1)"

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,400;0,9..144,500;1,9..144,400&family=IBM+Plex+Mono:wght@400;500&family=Plus+Jakarta+Sans:wght@400;500;600&display=swap');

:root {{
  --bg:{BG}; --card:{CARD}; --raised:{RAISED}; --ink:{INK}; --muted:{MUTED}; --dim:{DIM};
  --hair:{HAIR}; --hair-soft:{HAIR_SOFT}; --navy:{NAVY}; --gold:{GOLD}; --gold-fill:{GOLD_FILL};
  --gold-soft:{GOLD_SOFT}; --green:{GREEN}; --red:{RED};
  --serif:{SERIF}; --sans:{SANS}; --mono:{MONO}; --ease:{EASE};
}}

/* ── 1. Reset ─────────────────────────────────────────────────────────── */
html, body, .stApp, [data-testid="stAppViewContainer"] {{
  background: var(--bg) !important; color: var(--ink); font-family: var(--sans); font-size: 15px;
  font-feature-settings: "tnum" 1, "lnum" 1;
}}
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"],
[data-testid="stStatusWidget"], [data-testid="stHeaderActionElements"] {{ display:none !important; }}
/* Streamlit's own header strip swallowed clicks on the tabs: removed. */
header[data-testid="stHeader"], .stAppHeader {{ display: none !important; pointer-events: none !important; }}
[data-testid="stMainBlockContainer"], .block-container {{
  max-width: 1600px !important; padding: 0 32px 64px 32px !important;
}}
h1, h2, h3, h4 {{ font-family: var(--serif) !important; color: var(--ink) !important;
  font-weight: 400 !important; letter-spacing: 0; }}
p, li, label, span, div {{ font-family: var(--sans); }}
a {{ color: var(--navy) !important; text-decoration-color: rgba(11,31,58,.3); text-underline-offset: 3px; }}
a:hover {{ text-decoration-color: var(--navy); }}
::selection {{ background: rgba(11,31,58,.14); }}
.num, td.num, .mono {{ font-family: var(--mono); font-variant-numeric: tabular-nums; }}

/* ── 2. No Streamlit boxes ────────────────────────────────────────────── */
[data-testid="stVerticalBlockBorderWrapper"], [data-testid="stVerticalBlock"],
[data-testid="stHorizontalBlock"], [data-testid="stColumn"], [data-testid="stElementContainer"],
[data-testid="stPlotlyChart"], [data-testid="stMarkdownContainer"], [data-testid="stForm"] {{
  border: none !important; background: transparent !important; box-shadow: none !important;
}}
[data-testid="stExpander"] details {{ border: none !important; background: transparent !important;
  border-bottom: 1px solid var(--hair) !important; border-radius: 0 !important; }}
[data-testid="stExpander"] summary {{ padding: 12px 0 !important; color: var(--muted) !important; }}
[data-testid="stExpander"] summary:hover {{ color: var(--ink) !important; }}
[data-testid="stExpander"] summary p {{ font-size: .87rem !important; }}
[data-testid="stExpanderDetails"] {{ padding: 4px 0 16px 0 !important; }}
hr {{ border-color: var(--hair) !important; }}

/* ── 3. Sidebar rail ──────────────────────────────────────────────────── */
section[data-testid="stSidebar"] {{
  width:{SIDEBAR_W}px !important; min-width:{SIDEBAR_W}px !important; max-width:{SIDEBAR_W}px !important;
  background: var(--card) !important; border-right: 1px solid var(--hair) !important;
}}
section[data-testid="stSidebar"] > div {{ background: transparent !important; }}
[data-testid="stSidebarCollapseButton"], [data-testid="stExpandSidebarButton"],
[data-testid="stSidebarResizeHandle"], div[data-testid="stSidebarHeader"] {{ display:none !important; }}
[data-testid="stSidebarUserContent"] {{ padding: 24px 20px 32px 20px !important; }}
.rail-h {{ font-family: var(--serif); color: var(--ink); font-size: 1.3rem; margin: 0; }}
.rail-sub {{ color: var(--dim); font-size: .8rem; margin: 4px 0 20px 0; }}
.rail-k {{ color: var(--muted); font-size: .8rem; margin: 24px 0 8px 0; }}
.rail-live {{ white-space: nowrap; display:flex; align-items:center; gap: 8px; font-family: var(--mono); font-size: .75rem;
  color: var(--green); margin: 0 0 8px 0; }}

/* ── 4. Header: tabs + brand (normal flow, sticky; never position:fixed) ── */
/* the wrapper sticks, not the bar inside it: a wrapper exactly as tall as its bar scrolls away and takes the bar along */
[data-testid="stLayoutWrapper"]:has(> .st-key-pl_head) {{ position: sticky; top: 0; z-index: 50; }}
.pl-fold-all, .pl-side {{ cursor: pointer; white-space: nowrap; font-size: .8rem; opacity: .9; border: 1px solid currentColor;
  border-radius: 999px; padding: 5px 12px; }}
.pl-fold-all:hover {{ opacity: 1; }}
.st-key-pl_head p:has(> .pl-fold-all) {{ white-space: nowrap; margin: 0; }}
.pl-side {{ display: none; margin-right: 6px; }}
.st-key-pl_head .pl-fold-all, .st-key-pl_head .pl-side {{ color: #fff !important; }}
[data-pl-hide] {{ display: none !important; }}
.sec, .lp-sec {{ cursor: pointer; }}
.lp-sec::after {{ margin-left: auto; }}
.sec::after, .lp-sec::after {{ content: "−"; font-family: var(--mono); font-size: 1.1rem; line-height: 1; color: var(--muted); align-self: center;
  width: 26px; height: 26px; display: inline-flex; align-items: center; justify-content: center; border: 1px solid var(--hair);
  border-radius: 50%; flex: none; }}
.sec.pl-shut::after, .lp-sec.pl-shut::after {{ content: "+"; }}
.sec:hover::after, .lp-sec:hover::after {{ color: var(--ink); border-color: var(--ink); }}
.sec.pl-shut {{ margin: 14px 0 0 0; }}
.sec:focus-visible, .lp-sec:focus-visible, .pl-fold-all:focus-visible, .pl-side:focus-visible {{ outline: 2px solid var(--navy); outline-offset: 3px; }}
@media (max-width: 768px) {{                      /* the width at which Streamlit tucks the sidebar away */
  [data-testid="stSidebarCollapseButton"], div[data-testid="stSidebarHeader"] {{ display: flex !important; visibility: visible !important; }}
  .pl-side {{ display: inline-block; }}
  [data-testid="stMainBlockContainer"], .block-container {{ padding: 0 16px 48px 16px !important; }}
  .stApp div.st-key-pl_head {{ margin: 0 -16px !important; min-width: calc(100% + 32px) !important; width: calc(100% + 32px) !important;
    min-height: 50px !important; padding: 0 10px 0 0 !important; gap: 0 8px !important; }}
  .stApp div.st-key-pl_head div.st-key-pl_find {{ padding: 0 6px 8px 16px; box-sizing: border-box; }}
  .tape {{ margin: 0 -16px 16px -16px; padding: 8px 16px; }}
  /* one line of tabs that slides sideways, always in reach of the thumb */
  .st-key-pl_head > div:not(:has(.pl-fold-all)) {{ min-width: 0 !important; flex: 1 1 0 !important; }}
  .st-key-pl_nav {{ flex-wrap: nowrap !important; overflow-x: auto; scrollbar-width: none; padding-left: 16px; width: 100% !important; }}
  .st-key-pl_nav::-webkit-scrollbar {{ display: none; }}
  .st-key-pl_head > div:has(.pl-brand) {{ display: none !important; }}
  .pl-fold-all, .pl-side {{ font-size: .72rem; padding: 4px 9px; }}
  .st-key-pl_head > div:has(.pl-fold-all) {{ flex: none !important; }}
  .st-key-pl_head p .pl-fold-all {{ font-size: 0; padding: 0; width: 28px; height: 28px; display: inline-flex; align-items: center; justify-content: center; vertical-align: middle; }}
  .pl-fold-all::after {{ content: attr(data-sign); font-size: .9rem; font-weight: 700; }}
  .sec {{ flex-wrap: wrap; margin-top: 28px; }}
  .sec h2, .lp-sec h3 {{ font-size: 1.2rem !important; flex: 1; }}
  .lp-sec {{ flex-wrap: wrap; }}
  .sec .cap, .lp-sec .m {{ order: 3; flex-basis: 100%; max-width: 100%; margin-left: 0; text-align: left; }}
}}
.st-key-pl_head {{
  margin: 0 -32px 0 -32px !important; padding: 0 32px !important;
  min-height: {TOPBAR_H}px; width: calc(100% + 64px) !important;
  background: rgba(246,243,236,.96) !important; border-bottom: 1px solid var(--hair) !important;
  display: flex !important; flex-direction: row !important; align-items: center !important;
  justify-content: space-between !important; flex-wrap: wrap; gap: 8px 24px !important;
}}
.st-key-pl_head > div {{ width: auto !important; }}
/* the search box: its own line under the tabs, the same on every page, always on screen */
.stApp div.st-key-pl_head > div:has(.st-key-pl_find) {{ flex: 1 0 100% !important; width: 100% !important; order: 9; }}
.stApp div.st-key-pl_find, .stApp div.st-key-pl_find > div, .stApp div.st-key-pl_find [data-testid="stSelectbox"] {{ width: 100% !important; }}
.stApp div.st-key-pl_find {{ padding: 0 0 10px 0; }}
.st-key-pl_find [data-baseweb="select"] > div {{ background: #FFFFFF !important; }}
/* Streamlit pins block width to 100%, which undid the -32px bleed on the right: min-width wins over width */
.st-key-pl_head {{ min-width: calc(100% + 64px) !important; max-width: none !important; box-sizing: border-box !important; }}
/* the brand's wrapper was 9px tall, so the text hung below the tab labels' centre line */
.st-key-pl_head [data-testid="stElementContainer"] {{ height: auto !important; display: flex; align-items: center; }}
.st-key-pl_head [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
.st-key-pl_head [data-testid="stMarkdown"], .st-key-pl_head [data-testid="stMarkdown"] > div {{ height: auto !important; min-height: 0 !important; }}
.st-key-pl_head [data-testid="stMarkdownContainer"] p.pl-brand {{ margin: 0 !important; line-height: 1.2; }}
.pl-brand {{ font-family: var(--serif); color: var(--ink); font-size: 1.05rem; white-space: nowrap; margin: 0; }}
.pl-brand .sep {{ color: var(--dim); margin: 0 12px; }}
.pl-brand .sub {{ font-family: var(--sans); font-size: .8rem; color: var(--muted); }}
.st-key-pl_nav {{ display:flex !important; flex-direction: row !important; flex-wrap: wrap;
  gap: 2px !important; width: auto !important; align-items: center; }}
.st-key-pl_nav > div {{ width: auto !important; }}
.st-key-pl_nav button {{
  background: transparent !important; border: none !important; border-radius: 0 !important;
  box-shadow: none !important; padding: 16px 8px 14px 8px !important; min-height: 0 !important;
  border-bottom: 2px solid transparent !important; cursor: pointer !important;
  transition: color .16s var(--ease), border-color .16s var(--ease);
}}
.st-key-pl_nav button p {{ font-family: var(--sans) !important; font-size: .9rem !important;
  color: var(--muted); font-weight: 500; white-space: nowrap; letter-spacing: 0; }}
.st-key-pl_nav button:hover {{ border-bottom-color: var(--hair) !important; }}
.st-key-pl_nav button:hover p {{ color: var(--ink); }}
.st-key-pl_nav button[data-testid="stBaseButton-primary"] {{ border-bottom-color: var(--ink) !important; }}
.st-key-pl_nav button[data-testid="stBaseButton-primary"] p {{ color: var(--ink) !important; }}
@media (max-width: 1500px) {{ .pl-brand {{ display: none; }} }}

/* ── 5. Tape (every page) ─────────────────────────────────────────────── */
.tape {{ display:flex; align-items:center; gap: 16px; margin: 0 -32px 24px -32px; padding: 8px 32px;
  border-bottom: 1px solid var(--hair); background: var(--card); font-family: var(--mono); font-size: .78rem; }}
.tp-live {{ display:flex; align-items:center; gap: 8px; color: var(--green); white-space: nowrap; }}
.tp-live.off {{ color: var(--red); }}
.tp-i {{ display:inline-flex; gap: 8px; align-items: baseline; }}
.tp-i b {{ font-family: var(--sans); font-weight: 500; color: var(--muted); font-size: .76rem; }}
.tp-p {{ color: var(--ink); }}
.tp-t {{ color: var(--dim); white-space: nowrap; }}
.marquee {{ overflow: hidden; flex: 1; mask-image: linear-gradient(90deg, transparent, #000 3%, #000 97%, transparent); }}
.marquee .track {{ display: inline-flex; gap: 32px; white-space: nowrap; animation: scroll 120s linear infinite; }}
.marquee:hover .track {{ animation-play-state: paused; }}
@keyframes scroll {{ from {{ transform: translateX(0); }} to {{ transform: translateX(-50%); }} }}
.note.measure {{ background: var(--card); border-left: 3px solid var(--gold, #B08D57); padding: 8px 12px;
  border-radius: 0 8px 8px 0; margin: 6px 0 18px; }}
.pf-h {{ font-size: 1.15rem; margin: 2px 0 10px; }}
.pf-h span {{ font-size: .8rem; color: var(--dim); font-weight: 400; margin-left: 8px; }}
.ot-key {{ display: flex; flex-wrap: wrap; gap: 6px 22px; padding: 10px 14px; margin: 6px 0 14px; background: var(--card);
  border: 1px solid var(--hair); border-radius: 10px; font-size: .8rem; color: var(--muted); }}
.ot-key b {{ color: var(--ink); font-weight: 600; margin-right: 4px; }}
.ot-key i {{ display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin: 0 4px 0 6px; vertical-align: -1px; }}
.ot-key i.g {{ background: #0E7C5B; }} .ot-key i.r {{ background: #C8373D; }}
.about-box {{ background: var(--card); border-radius: 12px; padding: 14px 18px; margin: 4px 0 16px;
  box-shadow: 0 0 0 1px rgba(31,27,22,.07), 0 1px 2px rgba(31,27,22,.05); }}
.about-box p {{ margin: 0 0 6px; line-height: 1.55; color: var(--ink); text-wrap: pretty; }}
.about-box span {{ font-size: .72rem; color: var(--dim); }}
@media (prefers-reduced-motion: reduce) {{ .marquee .track {{ animation: none; }} }}
.live-dot {{ width: 6px; height: 6px; border-radius: 50%; background: var(--green); flex: 0 0 6px;
  display: inline-block; animation: live 2.4s var(--ease) infinite; }}
@keyframes live {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: .35; }} }}

/* ── 6. Page titles, sections (signature: mono numerals) ──────────────── */
.page-h {{ font-family: var(--serif); font-size: 2.4rem; color: var(--ink); margin: 8px 0 4px 0; line-height: 1.1;
  font-weight: 400; letter-spacing: -.02em; }}
.page-h em {{ color: var(--ink); font-style: italic; }}
.page-sub {{ color: var(--muted); font-size: .87rem; margin-bottom: 20px; }}
.sec {{ display:flex; align-items:baseline; gap: 12px; margin: 48px 0 16px 0; padding-top: 12px;
  border-top: 1px solid var(--ink); }}
.sec .no {{ font-family: var(--mono); font-size: .8rem; color: var(--gold); }}
.sec h2 {{ font-size: 1.45rem !important; margin: 0 !important; padding: 0 !important; line-height: 1.2 !important; }}
.sec .rule {{ display: none; }}
.sec .cap {{ color: var(--dim); font-size: .8rem; margin-left: auto; text-align: right; max-width: 60%; }}
.col-k {{ color: var(--muted); font-size: .8rem; font-weight: 500; margin: 0 0 8px 0; padding-bottom: 8px;
  border-bottom: 1px solid var(--hair); }}
.col-k .mu {{ font-family: var(--mono); margin-left: 4px; }}
.note {{ color: var(--dim); font-size: .8rem; line-height: 1.55; }}
.up {{ color: var(--green) !important; }} .dn {{ color: var(--red) !important; }}
.gd {{ color: var(--gold) !important; }} .mu {{ color: var(--dim) !important; }}

/* ── 7. Masthead (Command Centre) ─────────────────────────────────────── */
.mast {{ display:flex; justify-content: space-between; align-items: flex-end; gap: 32px;
  padding: 8px 0 20px 0; border-bottom: 1px solid var(--hair); }}
.kicker {{ font-size: .8rem; color: var(--muted); margin-bottom: 8px; }}
.mast-h {{ font-family: var(--serif) !important; font-size: 3.4rem !important; line-height: 1.04 !important;
  margin: 0 !important; padding: 0 !important; letter-spacing: -.03em; }}
.mast-h em {{ font-style: italic; padding-right: .14em; }}  /* the italic overhang ate the space before the year */
.mast-sub {{ color: var(--muted); font-size: .87rem; margin-top: 12px; }}
.mast-r {{ display:flex; flex-direction: column; align-items: flex-end; gap: 8px; font-size: .8rem; }}
.mh-st {{ display:flex; align-items:center; gap: 8px; color: var(--muted); }}
.mh-st.closed .live-dot, .mh-st.pre .live-dot {{ background: var(--dim); animation: none; }}
.mh-time {{ font-family: var(--mono); font-size: 1.6rem; color: var(--ink); }}
.mh-chk {{ font-size: .8rem; }} .mh-chk.ok {{ color: var(--green); }} .mh-chk.bad {{ color: var(--red); }}

/* Market pulse */
.lead {{ font-family: var(--serif); font-size: 1.25rem; line-height: 1.5; color: var(--ink); margin: 0 0 20px 0; }}
.lead b {{ font-family: var(--mono); font-weight: 400; font-size: 1.05rem; }}
.st-key-pl_keep_place {{ position: absolute; width: 0; height: 0; overflow: hidden; }}  /* script-only frame */
.gapnote {{ margin: 6px 0 14px; padding: 8px 12px; border-left: 3px solid #C98A1B; background: rgba(201,138,27,.07);
  border-radius: 4px; font-size: 13px; }}
.gapnote summary {{ cursor: pointer; color: var(--ink); }}
.gapnote ul {{ margin: 6px 0 0 18px; padding: 0; columns: 2; column-gap: 28px; }}
.gapnote li {{ margin: 2px 0; color: var(--muted); break-inside: avoid; }}
.board ul, .themes, .wire, .alerts, .also {{ list-style: none; margin: 0; padding: 0; }}
.board li {{ display:grid; grid-template-columns: minmax(0,1fr) auto 64px; gap: 8px; align-items: baseline;
  padding: 8px 0; border-bottom: 1px solid var(--hair-soft); font-size: .87rem; }}
.board li span {{ color: var(--muted); white-space: normal; overflow-wrap: anywhere; line-height: 1.25; }}  /* wrap, never cut a name */
.board li b {{ font-family: var(--mono); font-weight: 400; color: var(--ink); text-align: right; }}
.board li em {{ font-family: var(--mono); font-style: normal; text-align: right; }}

/* The wire */
.wire li {{ display:grid; grid-template-columns: 40px minmax(0,1fr); gap: 12px; padding: 12px 0;
  border-bottom: 1px solid var(--hair-soft); }}
.wire a {{ color: var(--ink) !important; text-decoration: none; font-size: .93rem; line-height: 1.45; }}
.wire a:hover {{ text-decoration: underline; text-decoration-color: var(--hair); }}
.nw-t {{ font-family: var(--mono); font-size: .75rem; color: var(--dim); padding-top: 2px; }}
.nw-m {{ display:flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 4px; }}
.nw-s {{ font-size: .75rem; color: var(--dim); }}
.tag {{ font-size: .72rem; padding: 2px 6px; border-radius: 4px; border: 1px solid var(--hair); color: var(--muted); }}
.tag.co {{ color: var(--navy); border-color: rgba(11,31,58,.25); }}
.themes li {{ display:flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid var(--hair-soft);
  font-size: .87rem; color: var(--muted); }}
.themes li b {{ font-family: var(--mono); font-weight: 400; color: var(--ink); }}
.innews {{ margin: 16px 0; padding: 16px 20px; background: var(--card); border: 1px solid var(--hair); border-radius: 12px; }}
.innews li.plr {{ grid-template-columns: 96px minmax(0,1fr) auto; }} .innews li.plr .nw-t {{ white-space: nowrap; }}
.innews ul {{ list-style: none; margin: 8px 0; padding: 0; }}
.innews li {{ display:grid; grid-template-columns: 40px minmax(0,1fr) auto; gap: 12px; padding: 8px 0;
  border-bottom: 1px solid var(--hair-soft); font-size: .9rem; }}
.innews li a {{ color: var(--ink) !important; text-decoration: none; }}
.in-k {{ display:flex; align-items:center; gap: 8px; font-size: .8rem; color: var(--green); font-weight: 500; }}

/* Call of the day (feature) + stacked modules */
.feature {{ background: var(--card); border: 1px solid var(--hair); border-radius: 16px; padding: 28px 32px; height: 100%; }}
.ft-top {{ display:flex; justify-content: space-between; align-items: baseline; }}
.ft-k {{ font-family: var(--mono); font-size: .78rem; color: var(--gold); }}
.ft-urg {{ font-size: .8rem; color: var(--muted); }} .ft-urg b {{ font-family: var(--mono); font-weight: 500;
  font-size: 1.3rem; color: var(--ink); margin-right: 4px; }}
.ft-nm {{ font-family: var(--serif); font-size: 3rem; line-height: 1.05; margin: 16px 0 8px 0; letter-spacing: -.02em; }}
.ft-meta {{ color: var(--muted); font-size: .87rem; }}
.ft-acts {{ display:flex; gap: 32px; margin: 20px 0; font-size: .95rem; }}
.ft-acts span {{ display:block; font-size: .78rem; color: var(--dim); margin-bottom: 4px; }}
.ft-why {{ font-family: var(--serif); font-size: 1.2rem; line-height: 1.5; color: var(--ink);
  border-left: 2px solid var(--gold-fill); padding-left: 16px; }}
.stack {{ display:grid; grid-template-columns: 1fr 1fr; border-top: 1px solid var(--hair); border-left: 1px solid var(--hair);
  margin-bottom: 20px; }}
.mod {{ display:flex; flex-direction: column; gap: 4px; padding: 16px 20px; border-right: 1px solid var(--hair);
  border-bottom: 1px solid var(--hair); min-width: 0; }}
.mod-k {{ font-size: .78rem; color: var(--muted); }}
.mod-v {{ font-family: var(--serif); font-size: 1.6rem; line-height: 1.15; overflow-wrap: anywhere; }}
.mod-s {{ font-size: .78rem; color: var(--dim); }}
.also li {{ display:grid; grid-template-columns: 28px auto 40px; gap: 4px 12px; padding: 8px 0;
  border-bottom: 1px solid var(--hair-soft); align-items: baseline; }}
.also .no {{ font-family: var(--mono); font-size: .78rem; color: var(--gold); }}
.also b {{ font-weight: 500; }} .also em {{ font-family: var(--mono); font-style: normal; color: var(--muted); text-align: right; }}
.also .mu {{ grid-column: 2 / 4; font-size: .8rem; }}
.st-key-ft_go {{ gap: 8px !important; margin-top: 12px; }}

/* Alerts */
.alerts li {{ display:flex; flex-direction: column; gap: 2px; padding: 8px 0 8px 12px; border-left: 2px solid var(--dim);
  margin-bottom: 8px; font-size: .87rem; }}
.alerts li.hot {{ border-left-color: var(--red); }} .alerts li.warm {{ border-left-color: var(--gold-fill); }}
.alerts li span {{ color: var(--dim); font-size: .8rem; }}

/* ── 8. Cards and stats ───────────────────────────────────────────────── */
.glass {{ background: var(--card); border: 1px solid var(--hair); border-radius: 12px; padding: 20px;
  display: flex; flex-direction: column; justify-content: space-between; height: 100%; box-sizing: border-box;
  transition: border-color .16s var(--ease); }}
.glass:hover {{ border-color: rgba(31,27,22,.2); }}
.kpi-row, .call-row, .quad-row {{ display: grid !important; gap: 12px; align-items: stretch; grid-auto-rows: 1fr;
  grid-template-columns: repeat(var(--n, 4), minmax(0, 1fr)); margin: 4px 0 12px 0; }}
.kpi-row.k3 {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}   /* half a page wide: six in a row would be unreadable */
.kpi-row > .glass, .call-row > .glass, .quad-row > .glass {{ min-width: 0; height: 100%; }}
@media (max-width: 1100px) {{ .kpi-row, .kpi-row.k3, .call-row, .quad-row {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
.kpi .l {{ font-size: .8rem; color: var(--muted); min-height: 1.1em; }}
.kpi .v {{ font-family: var(--mono); font-size: 1.75rem; line-height: 1.15; margin-top: 8px; color: var(--ink);
  font-weight: 400; white-space: normal; }}
.kpi .v.sm {{ font-size: 1.35rem; }}
.kpi .v.long {{ font-family: var(--serif); font-size: 1rem; line-height: 1.25; overflow-wrap: anywhere; }}
.kpi .s {{ font-size: .8rem; color: var(--dim); margin-top: 8px; line-height: 1.45; flex: 1 1 auto; }}
.kpi svg {{ display:block; margin-top: auto !important; padding-top: 8px; }}
.glass, .glass * {{ overflow-wrap: anywhere; word-break: normal; }}

/* Legacy call cards (Explorer, X-Ray) */
.call {{ min-height: 280px; }}
.call .top {{ display:flex; justify-content:space-between; align-items:baseline; }}
.call .rank {{ font-family: var(--mono); font-size: .78rem; color: var(--gold); }}
.call .urg {{ font-family: var(--mono); font-size: 1.3rem; color: var(--ink); }}
.call .urg small {{ font-family: var(--sans); font-size: .75rem; color: var(--dim); margin-left: 4px; }}
.call .nm {{ font-family: var(--serif); font-size: 1.6rem; margin: 8px 0 4px 0; color: var(--ink); }}
.call .meta {{ font-size: .8rem; color: var(--muted); }}
.call .meta.bm {{ color: var(--muted); margin-top: 2px; }}
.call .acts {{ display:flex; gap: 20px; margin: 16px 0 12px 0; }}
.call .act .k {{ font-size: .78rem; color: var(--dim); }}
.call .act .x {{ font-size: .9rem; margin-top: 4px; }}
.call .why {{ font-family: var(--serif); font-size: 1rem; line-height: 1.5; color: var(--ink);
  border-left: 2px solid var(--gold-fill); padding-left: 12px; margin-top: auto;
  display: -webkit-box; -webkit-line-clamp: 4; -webkit-box-orient: vertical; overflow: hidden; }}
.call .go {{ display: none; }}
.st-key-callgo [data-testid="stHorizontalBlock"] {{ gap: 12px !important; }}

/* Quadrant cards under the skill matrix */
.quad .qn {{ font-family: var(--serif); font-size: 1.15rem; }}
.quad .qp {{ color: var(--muted); font-size: .8rem; margin: 8px 0 12px 0; line-height: 1.45; }}
.quad .qf {{ flex: 1 1 auto; font-size: .82rem; color: var(--ink); line-height: 1.6; }}
.quad-key {{ display:flex; flex-wrap: wrap; gap: 8px 20px; margin: 0 0 8px 0; font-size: .8rem; color: var(--muted); }}
.quad-key i {{ display:inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 8px; }}
.quad-key em {{ color: var(--dim); font-style: normal; margin-left: 4px; }}

/* Pills / badges: small radius, quiet */
.pills {{ display:grid; grid-template-columns: repeat(3, minmax(0, 1fr)); grid-auto-rows: 1fr; gap: 12px; }}
.pill {{ display:inline-flex; align-items:center; gap: 8px; padding: 8px 12px; border-radius: 8px;
  background: var(--card); border: 1px solid var(--hair); font-size: .84rem; }}
.pill .tag {{ font-family: var(--mono); font-size: .72rem; padding: 2px 6px; border-radius: 4px; }}
.pill.pitch .tag {{ background: rgba(14,124,91,.1); color: var(--green); }}
.pill.warn .tag {{ background: rgba(192,57,43,.1); color: var(--red); }}
.pill .n {{ color: var(--ink); font-weight: 500; }} .pill .d {{ color: var(--muted); font-size: .8rem; }}
.pill .why {{ display:block; color: var(--dim); font-size: .76rem; margin-top: 2px; }}
.whyline {{ color: var(--muted); font-size: .84rem; margin: 8px 0 4px 0; }}
.whyline .wl {{ font-family: var(--mono); font-size: .72rem; color: var(--gold); border: 1px solid var(--gold-soft);
  border-radius: 4px; padding: 2px 6px; margin-right: 8px; }}
.badge {{ display:inline-block; font-family: var(--mono); font-size: .72rem; padding: 2px 8px; border-radius: 4px;
  vertical-align: middle; border: 1px solid transparent; }}
.b-buy {{ background: rgba(14,124,91,.08); color: var(--green); border-color: rgba(14,124,91,.25); }}
.b-sell {{ background: rgba(192,57,43,.08); color: var(--red); border-color: rgba(192,57,43,.25); }}
.b-hold {{ background: var(--gold-soft); color: var(--gold); border-color: rgba(138,106,47,.25); }}
.b-na {{ background: var(--raised); color: var(--muted); }}

/* Hit / miss rows */
.hm {{ display:flex; justify-content:space-between; align-items:center; padding: 12px 4px;
  border-bottom: 1px solid var(--hair-soft); }}
.hm .ic {{ font-size: .95rem; width: 24px; }}
.hm .n {{ font-weight: 500; }} .hm .d {{ color: var(--dim); font-size: .8rem; margin-top: 4px; }}
.hm .v {{ font-family: var(--mono); font-size: 1.05rem; text-align:right; }}
.hm .v small {{ display:block; font-family: var(--sans); font-size: .72rem; color: var(--dim); }}

/* ── 9. Ledger tables ─────────────────────────────────────────────────── */
.lux-wrap {{ max-height: 640px; overflow: auto; border-top: 1px solid var(--ink); margin-bottom: 14px; }}
table.lux {{ border-collapse: collapse; width: 100%; font-size: .87rem; }}
table.lux th {{ position: sticky; top: 0; z-index: 2; background: var(--bg); color: var(--muted);
  font-weight: 500; font-size: .78rem; text-align: right; padding: 12px 8px 8px 8px; vertical-align: bottom;
  border-bottom: 1px solid var(--hair); white-space: normal; min-width: 56px; letter-spacing: 0; text-transform: none; }}
table.lux th[title] {{ cursor: help; text-decoration: underline dotted var(--dim); text-underline-offset: 4px; }}
table.lux th:first-child, table.lux td:first-child {{ text-align: left; }}
table.lux td {{ padding: 11px 8px; border-bottom: 1px solid var(--hair-soft); text-align: right; white-space: nowrap;
  color: var(--ink); font-family: var(--mono); font-size: .84rem; }}
table.lux td:first-child {{ font-family: var(--sans); font-size: .87rem; }}
table.lux tbody tr:hover td {{ background: rgba(31,27,22,.03); }}
table.lux td.co {{ font-weight: 500; }}
table.lux td.co small {{ display:block; color: var(--dim); font-size: .76rem; font-weight: 400; margin-top: 2px;
  white-space: normal; }}
[data-testid="stDataFrame"], [data-testid="stDataEditor"] {{ border: none !important; border-top: 1px solid var(--ink) !important;
  border-radius: 0 !important; }}

/* Call sheet tables */
.cs-wrap {{ max-height: 760px; }}
table.cs td {{ vertical-align: top; }}
table.cs tr.cs-sec td {{ background: var(--raised) !important; font-family: var(--sans); font-size: .84rem;
  padding: 8px 12px; color: var(--muted); }}
table.cs tr.cs-sec td .gd {{ font-family: var(--serif); font-size: 1rem; }}
.cs-co {{ color: var(--ink); font-weight: 500; font-family: var(--sans); }}
.cs-why {{ color: var(--muted); font-size: .8rem; margin-top: 4px; line-height: 1.4; max-width: 520px;
  font-family: var(--sans); white-space: normal; }}
.cs-sub {{ color: var(--dim); font-size: .76rem; margin-top: 2px; font-family: var(--sans); }}
.gapbar {{ position: relative; width: 120px; height: 8px; background: var(--raised); border-radius: 2px;
  display: inline-block; vertical-align: middle; margin-right: 8px; }}
.gapbar .mid {{ position: absolute; left: 50%; top: -2px; bottom: -2px; width: 1px; background: var(--muted); }}
.gapbar b {{ position: absolute; top: 0; bottom: 0; border-radius: 2px; }}
.ask {{ display: inline-block; font-family: var(--mono); font-size: .72rem; padding: 2px 8px; border-radius: 4px;
  white-space: nowrap; border: 1px solid transparent; }}
.b-ask-buy {{ background: rgba(14,124,91,.1); color: var(--green); border-color: rgba(14,124,91,.3); }}
.b-ask-acc {{ background: rgba(14,124,91,.05); color: var(--green); border-color: rgba(14,124,91,.2); }}
.b-ask-hold {{ background: var(--gold-soft); color: var(--gold); border-color: rgba(138,106,47,.25); }}
.b-ask-red {{ background: rgba(192,57,43,.05); color: var(--red); border-color: rgba(192,57,43,.2); }}
.b-ask-sell {{ background: rgba(192,57,43,.1); color: var(--red); border-color: rgba(192,57,43,.3); }}
.b-ask-avoid {{ background: transparent; color: var(--muted); border-color: var(--hair); }}

/* ── 10. Live quote strip ─────────────────────────────────────────────── */
.quote {{ display:flex; flex-wrap: wrap; align-items:center; gap: 12px 24px; padding: 12px 0; margin: 0 0 16px 0;
  border-top: 1px solid var(--hair); border-bottom: 1px solid var(--hair); font-size: .87rem; }}
.q-k {{ font-family: var(--mono); font-size: .78rem; color: var(--muted); }}
.q-px {{ font-family: var(--mono); font-size: 1.5rem; color: var(--ink); }}
.q-ch {{ font-family: var(--mono); }}
.q-cell {{ display:flex; flex-direction: column; gap: 2px; }}
.q-l {{ font-size: .74rem; color: var(--dim); }}
.q-n {{ font-family: var(--mono); font-size: .9rem; color: var(--ink); }}
.q-meta {{ margin-left: auto; color: var(--dim); font-family: var(--mono); font-size: .74rem; }}
.rng {{ position: relative; display:block; width: 120px; height: 2px; background: var(--hair); margin: 6px 0; }}
.rng i {{ position: absolute; top: -4px; width: 2px; height: 10px; background: var(--ink); }}

/* ── 11. Five things / model / ask ────────────────────────────────────── */
.tp5 {{ padding: 20px 24px; margin: 4px 0 16px 0; }}
.tp5 .l {{ font-family: var(--serif); font-size: 1.3rem; color: var(--ink); }}
.tp5 ol {{ list-style: none; margin: 12px 0 0 0; padding: 0; display: grid; gap: 0; }}
.tp5 li {{ display: grid; grid-template-columns: 180px minmax(0,1fr); gap: 16px; align-items: baseline;
  padding: 12px 0; border-bottom: 1px solid var(--hair-soft); }}
.tp5 li:last-child {{ border-bottom: 0; }}
.tp5 .k {{ color: var(--gold); font-family: var(--mono); font-size: .78rem; }}
.tp5 .t {{ color: var(--ink); font-size: 1rem; line-height: 1.5; overflow-wrap: anywhere; }}
.tp5 li.na .t {{ color: var(--dim); }}
.tp5 .src {{ color: var(--dim); font-size: .76rem; margin-top: 12px; }}
.model-line {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 16px 0; }}
.model-line .m {{ padding: 4px 8px; border-radius: 4px; background: var(--raised); font-size: .82rem; color: var(--ink);
  font-family: var(--mono); }}
.model-line .m b {{ font-family: var(--sans); color: var(--muted); font-weight: 500; margin-right: 8px; }}
.mblock {{ margin: 0 0 16px 0; padding: 16px 0; border-top: 1px solid var(--hair); border-bottom: 1px solid var(--hair); }}
.mb-k {{ font-size: .8rem; color: var(--gold); margin-bottom: 8px; }}
.mb-out {{ color: var(--muted); font-size: .93rem; }}
.mb-grid {{ display:flex; flex-wrap: wrap; gap: 8px 32px; }}
.mb-grid div {{ display:flex; flex-direction: column; gap: 2px; }}
.mb-grid span {{ font-size: .76rem; color: var(--dim); }}
.mb-grid b {{ font-family: var(--mono); font-weight: 400; font-size: 1.05rem; }}
.mb-sec {{ font-size: .84rem; color: var(--muted); margin-top: 12px; }}
.mb-sec b {{ color: var(--ink); font-weight: 500; }}
.the-ask {{ margin: 24px 0 16px 0; padding: 24px 28px; border-radius: 16px; background: var(--card);
  border: 1px solid var(--hair); border-left: 4px solid var(--ask); }}
.the-ask .k {{ color: var(--ask); font-family: var(--mono); font-size: .82rem; }}
.the-ask .s {{ font-family: var(--serif); font-size: 1.9rem; line-height: 1.3; color: var(--ink);
  margin-top: 12px; overflow-wrap: anywhere; letter-spacing: -.01em; }}
.the-ask .src {{ color: var(--dim); font-size: .78rem; margin-top: 12px; }}
.recon {{ font-family: var(--mono); font-size: .8rem; color: var(--muted); margin-top: 8px; }}
.recon b {{ font-family: var(--sans); color: var(--ink); font-weight: 500; }}
.restrict {{ margin: 12px 0; padding: 12px 16px; border-left: 2px solid var(--navy); background: var(--card);
  font-size: .84rem; }}
.restrict span {{ color: var(--muted); }}

/* ── 12. Benchmarks, result season ────────────────────────────────────── */
.bm-row {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 20px 0; }}
.bm-tag {{ display: inline-flex; align-items: baseline; gap: 8px; padding: 4px 8px; border-radius: 4px;
  border: 1px solid var(--hair); background: var(--card); color: var(--ink); font-size: .87rem; max-width: 100%;
  overflow-wrap: anywhere; }}
.bm-tag .k {{ color: var(--muted); font-size: .76rem; }}
.bench-banner {{ margin: 0 0 16px 0; padding: 12px 16px; border-radius: 8px; font-size: .87rem;
  background: rgba(192,57,43,.06); border: 1px solid rgba(192,57,43,.3); color: var(--ink); }}
.rs-row {{ display: grid; grid-template-columns: 140px minmax(0,1fr); gap: 16px; align-items: center;
  padding: 12px 16px; border-radius: 8px; background: var(--card); border: 1px solid var(--hair);
  border-left: 2px solid var(--rs); }}
.rs-row.hot {{ --rs: {RED}; }} .rs-row.warm {{ --rs: {GOLD_FILL}; }} .rs-row.cool {{ --rs: {DIM}; }}
.rs-tag {{ color: var(--rs); font-family: var(--mono); font-size: .78rem; }}
.rs-h {{ font-family: var(--serif); font-size: 1.12rem; color: var(--ink); overflow-wrap: anywhere; }}
.rs-b {{ color: var(--muted); font-size: .87rem; margin-top: 2px; overflow-wrap: anywhere; }}

/* Company logo chip */
.co-head {{ display:flex; align-items:center; gap: 16px; }}
.logo {{ display:inline-flex; align-items:center; justify-content:center; flex: 0 0 auto; border-radius: 12px;
  background: #FFFFFF; border: 1px solid var(--hair); overflow: hidden; }}
.logo img {{ width: 72%; height: 72%; object-fit: contain; }}
.logo.mono {{ background: var(--raised); color: var(--ink); font-family: var(--serif); }}

/* ── 13. Widgets ──────────────────────────────────────────────────────── */
[data-testid="stWidgetLabel"] p {{ color: var(--muted) !important; font-size: .8rem !important; }}
[data-baseweb="select"] > div, [data-baseweb="input"], [data-baseweb="base-input"], textarea {{
  background: var(--card) !important; border: 1px solid var(--hair) !important; border-radius: 8px !important;
  color: var(--ink) !important; }}
[data-baseweb="select"] > div:hover, [data-baseweb="input"]:hover {{ border-color: rgba(31,27,22,.25) !important; }}
[data-baseweb="popover"] ul, [data-baseweb="menu"] {{ background: var(--card) !important; border: 1px solid var(--hair) !important; }}
[data-baseweb="popover"] li {{ color: var(--ink) !important; }}
[data-baseweb="popover"] li:hover {{ background: var(--raised) !important; }}
[data-baseweb="tag"] {{ background: var(--raised) !important; color: var(--ink) !important; }}
[data-testid="stSlider"] [role="slider"] {{ background: var(--navy) !important; box-shadow: none !important; border: none !important; }}
[data-testid="stSliderThumbValue"] {{ color: var(--ink) !important; font-family: var(--mono); font-size: .75rem; }}
[data-testid="stSliderTickBarMin"], [data-testid="stSliderTickBarMax"] {{ color: var(--dim) !important; font-size: .75rem;
  font-family: var(--mono); }}
.stButton button, .stDownloadButton button, [data-testid="stFormSubmitButton"] button {{
  background: var(--card) !important; color: var(--ink) !important; border: 1px solid var(--hair) !important;
  border-radius: 8px !important; padding: 8px 16px !important; min-height: 36px;
  transition: background-color .16s var(--ease), border-color .16s var(--ease); }}
.stButton button:hover, .stDownloadButton button:hover {{ background: var(--raised) !important;
  border-color: rgba(31,27,22,.25) !important; }}
.stButton button:active {{ transform: scale(.98); }}
.stButton button[data-testid="stBaseButton-primary"], [data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"] {{
  background: var(--navy) !important; border-color: var(--navy) !important; }}
.stButton button[data-testid="stBaseButton-primary"] p {{ color: #FFFFFF !important; }}
.st-key-pl_nav .stButton button[data-testid="stBaseButton-primary"] {{ background: transparent !important;
  border-color: transparent !important; border-bottom-color: var(--ink) !important; }}
.st-key-pl_nav .stButton button[data-testid="stBaseButton-primary"] p {{ color: var(--ink) !important; }}
.stButton button p, .stDownloadButton button p {{ font-size: .87rem !important; }}
[data-testid="stFileUploaderDropzone"] {{ background: var(--card) !important; border: 1px dashed rgba(31,27,22,.25) !important;
  border-radius: 12px !important; padding: 24px !important; }}
[data-testid="stAlert"] {{ background: var(--card) !important; border: 1px solid var(--hair) !important; border-radius: 8px !important; }}
[data-testid="stButtonGroup"] {{ flex-wrap: wrap !important; row-gap: 8px; max-width: 100%; }}
[data-testid="stButtonGroup"] > div {{ flex-wrap: wrap !important; }}
[data-testid="stButtonGroup"] button {{ background: var(--card) !important; border: 1px solid var(--hair) !important;
  color: var(--muted) !important; border-radius: 8px !important; }}
[data-testid="stButtonGroup"] button[aria-checked="true"], [data-testid="stButtonGroup"] button[kind*="Active"] {{
  border-color: var(--ink) !important; color: var(--ink) !important; background: var(--raised) !important; }}
[class*="st-key-np_"] [data-testid="stButtonGroup"] {{ gap: 8px !important; }}
[class*="st-key-np_"] [data-testid="stButtonGroup"] button {{ color: var(--ink) !important; padding: 4px 12px !important;
  transition: border-color .16s var(--ease), background-color .16s var(--ease); }}
[class*="st-key-np_"] [data-testid="stButtonGroup"] button:hover {{ border-color: var(--navy) !important;
  background: var(--raised) !important; }}
[class*="st-key-np_"] [data-testid="stButtonGroup"] button p {{ font-size: .84rem !important; }}
.pill-k {{ color: var(--muted); font-size: .8rem; margin: 16px 0 8px 0; }}
.st-key-x_trail {{ gap: 8px !important; flex-wrap: wrap; margin-bottom: 12px; }}
.st-key-x_trail button {{ border-radius: 4px !important; padding: 4px 12px !important; min-height: 0 !important; }}
[data-testid="stToggle"] label p, .stRadio label p {{ color: var(--muted) !important; }}
:focus-visible {{ outline: 2px solid var(--navy) !important; outline-offset: 2px; }}
/* ── 12. New blocks: top moves, sources, urgency parts, symbols, corporate actions ── */
.sx {{ font-family: var(--sans); font-size: .68rem; font-weight: 500; padding: 1px 6px; border-radius: 4px;
  border: 1px solid; margin-left: 4px; white-space: nowrap; vertical-align: 1px; cursor: help; }}
.sx-pl, .sx-rpt {{ color: var(--navy); border-color: rgba(11,31,58,.22); background: rgba(11,31,58,.05); }}
.sx-book {{ color: var(--gold); border-color: rgba(184,147,74,.4); background: var(--gold-soft); }}
.sx-calc {{ color: var(--green); border-color: rgba(14,124,91,.3); background: rgba(14,124,91,.06); }}
.mv-row {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin: 4px 0 8px 0; }}
@media (max-width: 1100px) {{ .mv-row {{ grid-template-columns: minmax(0, 1fr); }} }}
.mv {{ background: var(--card); border: 1px solid var(--hair); border-radius: 14px; padding: 20px 22px; min-width: 0; }}
.mv-h {{ font-family: var(--serif); font-size: 1.25rem; }}
.mv-s {{ color: var(--dim); font-size: .8rem; margin: 2px 0 8px 0; }}
.mv ol {{ list-style: none; margin: 0; padding: 0; }}
.mv li {{ display: grid; grid-template-columns: 28px minmax(0, 1fr); gap: 12px; padding: 12px 0;
  border-top: 1px solid var(--hair-soft); }}
.mv-n {{ font-family: var(--mono); color: var(--gold); font-size: .85rem; padding-top: 2px; }}
.mv-co {{ font-weight: 600; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}
.mv-why {{ margin-top: 6px; display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: .82rem; color: var(--muted); }}
.ft-score {{ margin-top: 20px; padding-top: 16px; border-top: 1px solid var(--hair); }}
.us-h {{ font-size: .78rem; color: var(--dim); margin-bottom: 8px; }}
.us {{ display: grid; grid-template-columns: 150px minmax(0, 1fr) 36px; gap: 12px; align-items: center; padding: 4px 0;
  font-size: .82rem; cursor: help; }}
.us em {{ font-style: normal; font-family: var(--mono); color: var(--dim); margin-left: 4px; }}
.us i {{ height: 6px; background: var(--raised); border-radius: 3px; overflow: hidden; display: block; }}
.us u {{ display: block; height: 100%; background: var(--navy); border-radius: 3px; text-decoration: none;
  transform-origin: left; animation: plGrow .7s var(--ease) both; }}
.us b {{ font-family: var(--mono); font-weight: 500; text-align: right; }}
@keyframes plGrow {{ from {{ transform: scaleX(0); }} }}
.keys {{ margin: 0; font-size: .8rem; }}
.keys dt {{ font-weight: 600; color: var(--ink); margin-top: 10px; }}
.keys dd {{ margin: 2px 0 0 0; color: var(--muted); line-height: 1.45; }}
.ca {{ margin: 20px 0; }}
.ca ul {{ list-style: none; margin: 0; padding: 0; }}
.ca li {{ display: grid; grid-template-columns: 128px 190px 150px minmax(0, 1fr) 150px; gap: 12px; padding: 8px 6px;
  border-bottom: 1px solid var(--hair-soft); font-size: .86rem; align-items: baseline; }}
.ca-d {{ font-family: var(--mono); color: var(--dim); font-size: .78rem; }}
.ca-k {{ color: var(--gold); font-size: .8rem; }}
.ca a {{ color: var(--ink) !important; text-decoration: none; }}

/* ── 13. Motion and depth (interruptible transitions; all off under reduced motion) ── */
.st-key-pl_fx, [data-testid="stElementContainer"]:has(> [data-testid="stMarkdown"] [data-testid="stMarkdownContainer"] > style:only-child) {{
  display: none !important; }}
.st-key-pl_head {{ background: rgba(246,243,236,.97) !important; backdrop-filter: blur(14px) saturate(1.4);
  -webkit-backdrop-filter: blur(14px) saturate(1.4); }}
.st-key-pl_nav {{ position: relative; }}
.stApp div.st-key-pl_head div.st-key-pl_nav .stButton button {{ padding: 10px 11px !important; }}
.st-key-pl_nav .stButton button {{ background: transparent !important; border: none !important;
  border-bottom: 2px solid transparent !important; border-radius: 6px 6px 0 0 !important;
  transition: background-color .18s var(--ease), color .18s var(--ease), transform .12s var(--ease) !important; }}
.st-key-pl_nav .stButton button:hover {{ background: rgba(31,27,22,.04) !important; }}
.st-key-pl_nav:has(.pl-ind) .stButton button[data-testid="stBaseButton-primary"] {{ border-bottom-color: transparent !important; }}
.pl-ind {{ position: absolute; left: 0; top: 0; width: 1px; height: 2px; background: var(--ink); transform-origin: 0 0;
  pointer-events: none; transition: transform .34s var(--ease); }}
.glass, .feature, .mv, .tp5, .mblock {{ position: relative; isolation: isolate;
  box-shadow: 0 1px 2px rgba(31,27,22,.04), 0 10px 28px -18px rgba(31,27,22,.18);
  transition: transform .22s var(--ease), box-shadow .22s var(--ease), border-color .22s var(--ease); }}
.glass:hover, .feature:hover, .mv:hover {{ transform: translateY(-2px);
  box-shadow: 0 2px 4px rgba(31,27,22,.05), 0 18px 40px -20px rgba(31,27,22,.28); border-color: rgba(31,27,22,.18); }}
.glass::after, .feature::after, .mv::after, .tp5::after, .mblock::after, .mod::after {{ content: ""; position: absolute; inset: 0;
  border-radius: inherit; pointer-events: none; opacity: 0; z-index: -1; transition: opacity .25s var(--ease);
  background: radial-gradient(260px circle at var(--mx, 50%) var(--my, 50%), rgba(184,147,74,.13), transparent 70%); }}
.glass:hover::after, .feature:hover::after, .mv:hover::after, .tp5:hover::after, .mblock:hover::after, .mod:hover::after {{ opacity: 1; }}
.mod {{ position: relative; isolation: isolate; }}
.stButton button, .stDownloadButton button {{ transition: background-color .16s var(--ease), border-color .16s var(--ease),
  transform .14s var(--ease), box-shadow .16s var(--ease) !important; }}
.stButton button:active, .stDownloadButton button:active {{ transform: scale(.96) !important; transition-duration: .06s !important; }}
.stButton button[data-testid="stBaseButton-primary"]:hover {{ box-shadow: 0 8px 20px -10px rgba(11,31,58,.55); }}
table.lux tbody tr td {{ transition: background-color .14s var(--ease); }}
.mv li, .also li, .wire li, .alerts li {{ transition: background-color .14s var(--ease); }}
.mv li:hover, .also li:hover {{ background: rgba(184,147,74,.06); }}
@keyframes plSlideR {{ from {{ opacity: 0; transform: translateX(28px); }} to {{ opacity: 1; transform: none; }} }}
@keyframes plSlideL {{ from {{ opacity: 0; transform: translateX(-28px); }} to {{ opacity: 1; transform: none; }} }}
.pl-slide-r > div > [data-testid]:not(:has(.st-key-pl_head)):not(.st-key-pl_head):not(:has(.tape)) {{ animation: plSlideR .42s var(--ease) both; }}
.pl-slide-l > div > [data-testid]:not(:has(.st-key-pl_head)):not(.st-key-pl_head):not(:has(.tape)) {{ animation: plSlideL .42s var(--ease) both; }}
* {{ scrollbar-width: thin; scrollbar-color: rgba(31,27,22,.22) transparent; }}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ animation: none !important; transition: none !important; }}
  .glass:hover, .feature:hover, .mv:hover {{ transform: none; }}
}}

/* ── 14. Macro alerts ─────────────────────────────────────────────────── */
.mt-banner {{ display: grid; grid-template-columns: auto repeat(2, minmax(0, 1fr)); gap: 12px; align-items: stretch;
  margin: -8px 0 20px 0; }}
.mt-k {{ display: flex; align-items: center; gap: 8px; font-size: .8rem; font-weight: 600; color: var(--red);
  padding-right: 8px; white-space: nowrap; }}
.mt-k .live-dot {{ background: var(--red); }}
.mt-grid {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }}
@media (max-width: 1200px) {{ .mt-grid, .mt-banner {{ grid-template-columns: minmax(0, 1fr); }} }}
.mt-card {{ background: var(--card); border: 1px solid var(--hair); border-left: 3px solid var(--gold-fill);
  border-radius: 10px; padding: 12px 16px; display: flex; flex-direction: column; gap: 6px; min-width: 0;
  transition: transform .2s var(--ease), box-shadow .2s var(--ease); }}
.mt-card.major {{ border-left-color: var(--red); background: linear-gradient(90deg, rgba(192,57,43,.05), var(--card) 40%); }}
.mt-card:hover {{ transform: translateY(-2px); box-shadow: 0 14px 30px -20px rgba(31,27,22,.35); }}
.mt-top {{ display: flex; gap: 8px; align-items: baseline; font-size: .76rem; flex-wrap: wrap; }}
.mt-major {{ color: #FFFFFF; background: var(--red); border-radius: 4px; padding: 1px 6px; font-weight: 600; }}
.mt-th {{ color: var(--gold); font-weight: 600; }}
.mt-ago {{ color: var(--dim); margin-left: auto; font-family: var(--mono); font-size: .72rem; }}
.mt-h {{ color: var(--ink) !important; text-decoration: none; font-weight: 500; line-height: 1.4; }}
.mt-h:hover {{ text-decoration: underline; }}
.mt-touch {{ display: flex; flex-direction: column; gap: 2px; font-size: .78rem; color: var(--muted); }}
.mt-sec b {{ color: var(--ink); font-weight: 600; margin-right: 4px; }}

/* ── 15. NSE: IPOs, announced actions, result source ─────────────────── */
.ipo-row {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }}
@media (max-width: 1200px) {{ .ipo-row {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
.ipo {{ background: var(--card); border: 1px solid var(--hair); border-radius: 10px; padding: 12px 16px;
  display: flex; flex-direction: column; gap: 4px; min-width: 0; transition: transform .2s var(--ease), box-shadow .2s var(--ease); }}
.ipo:hover {{ transform: translateY(-2px); box-shadow: 0 14px 30px -20px rgba(31,27,22,.35); }}
.ipo.live {{ border-top: 3px solid var(--green); }}
.ipo-t {{ display: flex; justify-content: space-between; font-size: .74rem; }}
.ipo-s {{ color: var(--muted); font-weight: 600; }} .ipo.live .ipo-s {{ color: var(--green); }}
.ipo-b {{ color: var(--dim); }}
.ipo-n {{ font-weight: 600; line-height: 1.3; overflow-wrap: anywhere; }}
.ipo-m {{ font-family: var(--mono); font-size: .76rem; color: var(--ink); }}
.ipo-k {{ font-size: .74rem; color: var(--dim); }}
.ca li.ca-next {{ background: rgba(14,124,91,.05); }} .ca li.ca-next .ca-k {{ color: var(--green); font-weight: 600; }}
.rs-src {{ font-size: .7rem; color: var(--dim); border: 1px solid var(--hair); border-radius: 4px; padding: 0 5px;
  margin-left: 6px; font-weight: 400; }}
.ca li.ca-h {{ font-size: .7rem; text-transform: uppercase; letter-spacing: .06em; color: var(--dim); padding-top: 4px; }}
.ca-c {{ font-weight: 600; font-size: .84rem; overflow-wrap: anywhere; }}
.ca-tk {{ display: block; font-family: var(--mono); font-weight: 400; font-size: .72rem; color: var(--dim); }}
.ca-s {{ font-size: .74rem; color: var(--dim); }}
/* the table reflows by the width it is given (a column, a panel), not by the window */
.ca {{ container-type: inline-size; }}
@container (max-width: 900px) {{
  .ca li {{ grid-template-columns: 104px minmax(0, 1fr) !important; row-gap: 2px; }}
  .ca li.ca-h {{ display: none; }}
  .ca li > :nth-child(n+3) {{ grid-column: 2; }}
  .ca-s {{ font-size: .72rem; }}
}}
.mw {{ margin: 10px 0 4px; padding: 10px 14px; border-left: 3px solid var(--gold); background: rgba(176,128,52,.06);
  border-radius: 0 8px 8px 0; font-size: .84rem; }}
.pt {{ margin: 10px 0 4px; padding: 10px 14px; border-radius: 0 8px 8px 0; font-size: .84rem; border-left: 3px solid; }}
.pt ul {{ margin: 6px 0 2px; padding-left: 18px; }} .pt li {{ margin: 3px 0; }}
.pt-go {{ border-color: #067647; background: rgba(6,118,71,.06); }} .pt-go b {{ color: #067647; }}
.pt-caution {{ border-color: #B07D0A; background: rgba(176,125,10,.08); }} .pt-caution b {{ color: #8A6100; }}
.pt-wait {{ border-color: #B42318; background: rgba(180,35,24,.07); }} .pt-wait b {{ color: #B42318; }}
.pt-none {{ border-color: var(--hair); color: var(--dim); }}
.pt-chip {{ display: inline-block; font-size: .68rem; font-weight: 700; letter-spacing: .04em; padding: 1px 7px;
  border-radius: 999px; margin-left: 6px; border: 1px solid; }}
.pt-chip.pt-caution {{ color: #8A6100; }} .pt-chip.pt-wait {{ color: #B42318; }}
.mw.mw-none {{ border-left-color: var(--hair); background: transparent; color: var(--dim); }}
.mw ul {{ margin: 6px 0 2px; padding-left: 18px; }} .mw li {{ margin: 3px 0; }}
.mw a {{ color: var(--ink) !important; }}
.mw-chip {{ margin-left: 6px; font-size: .7rem; padding: 1px 6px; border-radius: 4px; border: 1px solid var(--gold);
  color: var(--gold); white-space: nowrap; }}
.mw-chip.major {{ border-color: var(--red); color: var(--red); }}
table.method {{ width: 100%; border-collapse: collapse; font-size: .84rem; }}
table.method th {{ text-align: left; font-size: .7rem; text-transform: uppercase; letter-spacing: .06em; color: var(--dim);
  border-bottom: 1px solid var(--hair); padding: 6px 8px; }}
table.method td {{ vertical-align: top; padding: 8px; border-bottom: 1px solid var(--hair-soft); line-height: 1.45; }}
table.method td:first-child {{ font-weight: 600; width: 190px; }} table.method td:last-child {{ color: var(--dim); width: 230px; }}
/* ── 16. News by week, history ─────────────────────────────────────────── */
.wk-list {{ display: flex; flex-direction: column; gap: 8px; margin-top: 6px; }}
details.wk {{ background: var(--card); border-radius: 10px; padding: 2px 14px;
  box-shadow: 0 0 0 1px rgba(31,27,22,.07), 0 1px 2px rgba(31,27,22,.05); }}
details.wk summary {{ display: grid; grid-template-columns: 170px 1fr auto; gap: 12px; align-items: baseline;
  padding: 10px 0; cursor: pointer; list-style: none; font-variant-numeric: tabular-nums; }}
details.wk summary::-webkit-details-marker {{ display: none; }}
details.wk summary span {{ color: var(--dim); font-size: .8rem; }}
details.wk summary em {{ font-style: normal; font-size: .76rem; color: var(--gold); font-weight: 600; }}
details.wk[open] summary {{ border-bottom: 1px solid var(--hair-soft); }}
details.wk ul.wire {{ margin: 6px 0 10px; }}
.perf-row {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; margin: 4px 0 18px; }}
.perf-row div {{ background: var(--card); border-radius: 10px; padding: 10px 14px; display: flex; flex-direction: column;
  box-shadow: 0 0 0 1px rgba(31,27,22,.07), 0 1px 2px rgba(31,27,22,.05); font-variant-numeric: tabular-nums; }}
.perf-row span {{ font-size: .7rem; letter-spacing: .06em; text-transform: uppercase; color: var(--dim); }}
.perf-row b {{ font-family: var(--mono); font-size: 1.05rem; }} .perf-row em {{ font-style: normal; font-size: .74rem; }}
/* ── 17. Finish: type rendering, wrapping, figures that do not jiggle ───── */
html, body, [class*="st-"] {{ -webkit-font-smoothing: antialiased; -moz-osx-font-smoothing: grayscale; }}
.sec h2, .rs-h, .ph-t {{ text-wrap: balance; }}
.note, .rs-b, .why, .sec .cap {{ text-wrap: pretty; }}
[data-testid="stSlider"] *, [data-testid="stSliderThumbValue"], [data-testid="stSliderTickBarMin"],
[data-testid="stSliderTickBarMax"] {{ white-space: nowrap !important; text-wrap: nowrap !important; }}
.rail-range {{ font-family: var(--mono); font-size: .72rem; color: var(--ink); margin: 2px 0 0 0;
  font-variant-numeric: tabular-nums; }}
.rail-range span {{ display: block; color: var(--dim); font-family: var(--sans, inherit); font-size: .7rem; }}
.kpi, .kpi b, .kpi .v, .rs-row, .lux td, [data-testid="stMetricValue"], [data-testid="stDataFrame"] {{ font-variant-numeric: tabular-nums; }}
/* tabs: a quiet underline that slides, not a jump */
.stTabs [data-baseweb="tab-highlight"] {{ transition: transform .22s cubic-bezier(.2,.8,.2,1), width .22s cubic-bezier(.2,.8,.2,1); }}
.stTabs [data-baseweb="tab"] {{ min-height: 40px; }}
/* the rating-update action: findable at a glance */
.st-key-sb_add_rating button {{ box-shadow: 0 1px 0 rgba(255,255,255,.18) inset, 0 6px 16px -6px rgba(138,106,47,.55); letter-spacing: .01em; }}
[class*="st-key-add_rating_"] button {{ border: 1px dashed var(--gold) !important; color: var(--gold) !important; background: var(--gold-soft, rgba(184,147,74,.08)) !important; }}
[class*="st-key-add_rating_"] button:hover {{ background: rgba(184,147,74,.16) !important; }}
/* heatmap / chart cards breathe the same as the rest */
[data-testid="stPlotlyChart"] {{ border-radius: 12px; }}
@media (prefers-reduced-motion: reduce) {{ *, *::before, *::after {{ transition-duration: .01ms !important; animation-duration: .01ms !important; }} }}
</style>
"""


_FX = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fx.js"), encoding="utf-8").read()


def inject():
    with st.container(key="pl_fx"):
        st.markdown(CSS, unsafe_allow_html=True)
        st.html(f"<script>{_FX}</script>", unsafe_allow_javascript=True)


BRAND = ('<p class="pl-brand">Fund Dashboard<span class="sep">/</span>'
         '<span class="sub">Institutional Sales</span></p>')


# ─────────────────────────────────────────────────────────────────────────────
#  Plotly: paper, thin ink axes, faint grid, mono figures
# ─────────────────────────────────────────────────────────────────────────────
PLOT_CONFIG = {"displayModeBar": False, "scrollZoom": False}


def polish(fig: go.Figure, height=380, legend=True, title=None) -> go.Figure:
    fig.update_layout(
        height=height, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Plus Jakarta Sans, Segoe UI, sans-serif", size=12, color=MUTED),
        margin=dict(l=8, r=8, t=48 if title else 16, b=8), showlegend=legend,
        legend=dict(orientation="h", y=1.1, x=0, bgcolor="rgba(0,0,0,0)", font=dict(size=12, color=MUTED)),
        hoverlabel=dict(bgcolor=CARD, bordercolor="rgba(31,27,22,.2)",
                        font=dict(family="IBM Plex Mono, monospace", color=INK, size=12)),
        title=dict(text=title, x=0, xanchor="left",
                   font=dict(family=SERIF_PLOT, size=17, color=INK)) if title else None,
    )
    if title and legend:   # title on top, legend on its own row under it: they never overlap
        fig.update_layout(margin=dict(t=96), title=dict(y=1, yref="container", yanchor="top", pad=dict(t=10)),
                          legend=dict(y=1.02, yanchor="bottom"))
    axis = dict(showgrid=True, gridcolor="rgba(31,27,22,.06)", gridwidth=1, zeroline=False, showline=False,
                tickfont=dict(family="IBM Plex Mono, monospace", color=DIM, size=11), title_font=dict(color=MUTED))
    fig.update_xaxes(**axis)
    fig.update_yaxes(**axis)
    return fig


def zero_line(fig, axis="x"):
    """A single ink hairline at zero, the only line a diverging chart needs."""
    if axis == "x":
        fig.add_vline(x=0, line=dict(color="rgba(31,27,22,.35)", width=1))
    else:
        fig.add_hline(y=0, line=dict(color="rgba(31,27,22,.35)", width=1))
    return fig
