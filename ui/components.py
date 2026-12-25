"""HTML building blocks and unit formatters.

Every function returns a string; the page decides where it goes. HTML is
emitted on one line on purpose: Streamlit's Markdown renderer turns an
indented line inside an HTML block into a code block.

Units are enforced here and nowhere else:
    %   weights           bps  deltas (1pp = 100 bps)          x  multiples
    ₹ cr AUM               bps P&L impact
"""
from __future__ import annotations

import html as _html

import numpy as np
import pandas as pd

import shares as SH
from ui.theme import GOLD, GREEN, RED

POSITIVE = {"BUY", "ACCUMULATE"}
NEGATIVE = {"REDUCE", "SELL"}


# ── formatters ───────────────────────────────────────────────────────────────
def nz(x):
    try:
        return x is not None and pd.notna(x) and not (isinstance(x, float) and np.isnan(x))
    except (TypeError, ValueError):
        return False


def esc(s):
    s = str(s)
    if "S&P B" in s:                                 # the holdings files still use the name BSE dropped in 2024
        s = s.replace("S&P Bse ", "BSE ").replace("S&P BSE ", "BSE ")
    return _html.escape(s)


def pct(x, d=2):
    return f"{x:.{d}f}%" if nz(x) else "n/a"


def pp(x, d=2):
    """A percentage-point difference shown in basis points (1pp = 100 bps). d is kept for old callers."""
    return f"{x * 100:+,.0f} bps" if nz(x) else "n/a"


def mult(x, d=1):
    return f"{x:.{d}f}x" if nz(x) and x > 0 else "n/a"


def cr(x):
    return f"₹{x:,.0f} cr" if nz(x) else "n/a"


def bps(x):
    return f"{x:+.0f} bps" if nz(x) else "n/a"


def rupee(x):
    return f"₹{x:,.0f}" if nz(x) else "n/a"


def mon(d):
    return pd.Timestamp(d).strftime("%b %Y")


def sign_cls(x):
    return "up" if nz(x) and x > 0 else "dn" if nz(x) and x < 0 else "mu"


def _one(s):
    return " ".join(str(s).split())


# ── blocks ──────────────────────────────────────────────────────────────────
SEC_N = [0]          # reset at the start of every page render (app.py)


def section(title, caption="", shut=False):
    """A numbered section head: 01, 02 ... in mono, then the title. ui/fold.js folds what follows it; shut=True starts folded."""
    SEC_N[0] += 1
    cap = f'<span class="cap">{esc(caption)}</span>' if caption else ""
    return f'<div class="sec{" shut0" if shut else ""}"><span class="no">{SEC_N[0]:02d}</span><h2>{esc(title)}</h2>{cap}</div>'


def page_header(title, accent, sub):
    return f'<div class="page-h">{esc(title)} <em>{esc(accent)}</em></div><div class="page-sub">{sub}</div>'


def spark(values, color=GOLD, w=160, h=30):
    """Inline SVG sparkline. Empty string when there is nothing to draw."""
    v = [float(x) for x in values if nz(x)]
    if len(v) < 2:
        return ""
    lo, hi = min(v + [0.0]), max(v + [0.0])
    rng = (hi - lo) or 1.0
    xs = [i * w / (len(v) - 1) for i in range(len(v))]
    ys = [h - (y - lo) / rng * h for y in v]
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    z = h - (0 - lo) / rng * h
    return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<line x1="0" y1="{z:.1f}" x2="{w}" y2="{z:.1f}" stroke="rgba(31,27,22,.15)" stroke-width="1"/>'
            f'<polyline fill="none" stroke="{color}" stroke-width="1.6" points="{pts}"/>'
            f'<circle cx="{xs[-1]:.1f}" cy="{ys[-1]:.1f}" r="2.6" fill="{color}"/></svg>')


def kpi(label, value, sub="", cls="", small=False, extra=""):
    return (f'<div class="glass kpi"><div class="l">{esc(label)}</div>'
            f'<div class="v {"sm" if small else ""} {cls}">{value}</div>'
            f'<div class="s">{sub}</div>{extra}</div>')


def kpi_row(cards, cls="kpi-row"):
    """A row of cards: equal width (one grid column each) and equal height."""
    return f'<div class="{cls}" style="--n:{max(1, len(cards))}">{"".join(cards)}</div>'


def rating_badge(r):
    if not nz(r):
        return '<span class="badge b-na">NOT COVERED</span>'
    u = str(r).upper()
    cls = "b-buy" if u in POSITIVE else "b-sell" if u in NEGATIVE else "b-hold"
    return f'<span class="badge {cls}">PL {esc(u)}</span>'


def moved(n):
    """' · +12,50,000 shares' beside a trade; nothing where the house prints no count."""
    return f" · {SH.text(n, True)} shares" if nz(n) and n else ""


def call_card(rank, r, short):
    buy = (f'<span class="up">{esc(short(r.top_buy[0]))} {pp(r.top_buy[1])}{moved(r.top_buy[2])}</span>'
           if r.top_buy else '<span class="mu">—</span>')
    sell = (f'<span class="dn">{esc(short(r.top_sell[0]))} {pp(r.top_sell[1])}{moved(r.top_sell[2])}</span>'
            if r.top_sell else '<span class="mu">—</span>')
    aum = cr(r.aum_cr) if r.aum_cr else "AUM n/a"
    return _one(f"""
<div class="glass call"><div class="top"><span class="rank">N° {rank} · CALL</span>
<span class="urg">{r.call_score:.0f}<small>URGENCY</small></span></div>
<div class="nm">{esc(r.FM)}</div>
<div class="meta">{esc(r.lead_fund)} · {r.n_funds} funds · {aum}</div>
<div class="meta bm">Benchmark · {esc(getattr(r, "bench_txt", "") or "n/a")}</div>
<div class="acts"><div class="act"><div class="k">Bought</div><div class="x">{buy}</div></div>
<div class="act"><div class="k">Sold</div><div class="x">{sell}</div></div></div>
<div class="why">“{esc(r.sentence)}”</div>
<div class="go">Open X-Ray →</div></div>""")


def pitch_pill(r, short):
    tag = "PITCH" if r["action"] == "PITCH" else "WARN"
    cls = "pitch" if tag == "PITCH" else "warn"
    why = r.get("why") or ""
    why_html = f'<span class="why">{esc(why)}</span>' if why else ""
    return (f'<span class="pill {cls}"><span class="tag">{tag}</span>'
            f'<span><span class="n">{esc(short(r["Company"]))}</span> '
            f'<span class="d">PL {esc(str(r["rating"]).title())} · {pp(r["active_wt"])} vs index</span>'
            f'{why_html}</span></span>')


def why_html(text, kind):
    """The factual one-liner under a rating. kind 'note' = analyst's verbatim."""
    if not text:
        return ""
    label = "PL NOTE" if kind == "note" else "FACTS"
    return (f'<div class="whyline"><span class="wl">{label}</span>{esc(text)}</div>')


def hm_row(r, short):
    hit = r.verdict == "Hit"
    return _one(f"""
<div class="hm"><div style="display:flex;gap:10px;align-items:flex-start">
<span class="ic {"up" if hit else "dn"}">{"✓" if hit else "✗"}</span>
<div><div class="n">{esc(short(r.Company))}</div>
<div class="d">{r.action} {pp(r.trade_pp)}{moved(r.change)} · {mon(r.d1)} · then {r.next_rel:+.1f}% vs benchmark</div></div></div>
<div class="v {"up" if hit else "dn"}">{bps(r.pnl_bps)}<small>P&amp;L IMPACT</small></div></div>""")


def lux_table(df, columns, fmt=None, css=None):
    """Borderless zebra table.

    columns: list of (header, column name)
    fmt:     {column name: callable(value, row) -> str (already escaped/HTML)}
    css:     {column name: callable(value, row) -> class/style string}
    """
    fmt, css = fmt or {}, css or {}
    columns = [c if len(c) == 3 else (c[0], c[1], "") for c in columns]
    head = "".join(f'<th title="{esc(t)}">{esc(h)}</th>' if t else f"<th>{esc(h)}</th>" for h, _, t in columns)
    body = []
    for _, row in df.iterrows():
        cells = []
        for i, (_, c, _t) in enumerate(columns):
            v = row[c]
            txt = fmt[c](v, row) if c in fmt else (esc(v) if nz(v) else "n/a")
            st_ = css[c](v, row) if c in css else ""
            cls = ' class="co"' if i == 0 else ""
            cells.append(f'<td{cls} style="{st_}">{txt}</td>')
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f'<div class="lux-wrap"><table class="lux"><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def pe_vs_median_style(v):
    """Green text when cheaper than the sector median, red when dearer."""
    if not nz(v):
        return "color:#5A6378"
    return f"color:{GREEN};font-weight:600" if v < 0 else f"color:{RED};font-weight:600"
