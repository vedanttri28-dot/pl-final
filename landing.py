"""Page 1 of the PL Capital Dashboard: pick a fund house, with the market live underneath.

Both houses get equal billing at the top: real figures from each house's own files (equity funds,
managers, months on file, equity AUM). Below them, the live board: Indian indices, NSE sector moves,
macro (rupee, crude, gold, US yields), overnight markets, and macro headlines from the last 18 hours.
Every live call goes through webdata, which never raises; a failed feed shows a dash, never a crash.
"""
from __future__ import annotations

import os

import pandas as pd
import streamlit as st

import provider_ctx as PC
import webdata as W

ss = st.session_state
ACCENT = {"icici": ("#B02A2F", "#004A80", "#E06336"), "sbi": ("#003DA5", "#CC0000", "#6FA8FF")}
TAG = {"icici": "ICICI Prudential Life Insurance", "sbi": "SBI Life Insurance"}


def html(s):
    st.markdown(s, unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def house_stats(key, mtime):
    """Equity funds, managers, months and AUM for one house, read from its own files. Nothing estimated."""
    info = PC.PROVIDERS[key]
    out = dict(funds=None, managers=None, months=None, first=None, last=None, aum_cr=None, aum_month=None)
    try:
        df = pd.read_csv(info["data"], encoding="utf-8-sig", usecols=["Fund", "FM", "Date"], dtype=str)
        df = df[df["Date"] != "Date"]
        df["Fund"], df["FM"] = df["Fund"].str.strip(), df["FM"].str.strip()
        df = df[(df["Fund"] != df["FM"]) & df["Fund"].notna()]   # index rows carry FM == Fund
        from engine import FUND_SPELLINGS
        df["Fund"] = df["Fund"].replace(FUND_SPELLINGS)
        d = pd.to_datetime(df["Date"], format="mixed", dayfirst=True, errors="coerce")
        # as the app counts them: each fund's latest manager line, a co-managed pair being one desk
        mgr = set(df.assign(d=d).sort_values("d").drop_duplicates("Fund", keep="last")["FM"].dropna())
        out.update(funds=df["Fund"].nunique(), managers=len(mgr), months=d.dt.to_period("M").nunique(),
                   first=d.min(), last=d.max())
    except Exception:
        pass
    try:
        fs = pd.read_csv(info["factsheet"])
        held = set(df["Fund"].unique()) if out["funds"] else set(fs["Fund"])
        m = pd.to_datetime(fs["Month"], format="%b %Y", errors="coerce")
        last = fs[(m == m.max()) & fs["Fund"].isin(held)]
        out.update(aum_cr=float(last["AUM_mn"].sum()) / 10 if len(last) else None, aum_month=m.max())
    except Exception:
        pass
    return out


def _mtime(key):
    try:
        return os.path.getmtime(PC.PROVIDERS[key]["data"])
    except OSError:
        return 0


def _open(key):
    ss["provider"] = key
    st.query_params.clear()
    st.query_params["provider"] = key


def _fmt(lab, q):
    p = q["price"]
    if lab == "US 10Y":
        return f"{p:.2f}%"
    if lab == "USD/INR":
        return f"₹{p:.2f}"
    if lab in ("BRENT", "GOLD", "SILVER"):
        return f"${p:,.2f}"
    return f"{p:,.0f}" if p >= 1000 else f"{p:,.2f}"


CSS = """<style>
.stApp:has([data-stale="false"] .lp-top) div[data-testid="stMainBlockContainer"] { padding-top: 1.2rem; max-width: 1320px; }
/* only while the landing page is live: a faded copy left behind during a switch must not hide the app's sidebar */
.stApp:has([data-stale="false"] .lp-top) [data-testid="stSidebar"],
.stApp:has([data-stale="false"] .lp-top) [data-testid="collapsedControl"] { display: none; }
.lp-top { display:flex; align-items:baseline; justify-content:space-between; margin: 4px 0 18px; }
.lp-brand { font-family:'Fraunces',Georgia,serif; font-size:15px; letter-spacing:.14em; text-transform:uppercase; color:#1F1B16; font-weight:600; }
.lp-brand span { color:#8A8172; font-weight:400; }
.lp-clock { font-size:12.5px; color:#8A8172; font-variant-numeric:tabular-nums; }
.lp-h { font-weight:600; font-family:'Fraunces',Georgia,serif; font-size:44px; line-height:1.05; color:#1F1B16; margin:0 0 6px; letter-spacing:-.01em; }
.lp-s { color:#5A6270; font-size:15px; margin:0 0 22px; }
.hc { position:relative; overflow:hidden; border-radius:20px; padding:26px 28px 22px; color:#fff; min-height:250px;
      background: radial-gradient(120% 140% at 100% 0%, var(--c3) 0%, transparent 46%),
                  linear-gradient(135deg, var(--c1) 0%, var(--c2) 100%);
      box-shadow: 0 18px 40px -18px var(--c1); }
.hc::after { content:""; position:absolute; right:-60px; bottom:-90px; width:260px; height:260px; border-radius:50%;
             border:38px solid rgba(255,255,255,.07); }
.hc .k { font-size:11.5px; letter-spacing:.16em; text-transform:uppercase; opacity:.8; }
.hc .hn { font-family:'Fraunces',Georgia,serif; font-size:40px; margin:4px 0 4px; color:#fff !important; line-height:1.05; font-weight:600; }
.hc .t { font-size:13.5px; opacity:.85; }
.hc .g { display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin-top:22px; position:relative; z-index:1; }
.hc .g > div { background:rgba(255,255,255,.11); border:1px solid rgba(255,255,255,.16); border-radius:12px; padding:10px 12px; }
.hc .g b { display:block; font-size:22px; font-variant-numeric:tabular-nums; font-weight:700; }
.hc .g span { font-size:11.5px; opacity:.8; }
.hc .w { margin-top:14px; font-size:12px; opacity:.75; position:relative; z-index:1; }
div.st-key-lp_go_icici button, div.st-key-lp_go_sbi button { height:48px; border-radius:12px !important; font-weight:700 !important;
      font-size:15px !important; color:#fff !important; margin-top:10px; }
.stApp div.st-key-lp_go_icici .stButton button[data-testid="stBaseButton-primary"] { background:linear-gradient(90deg,#B02A2F,#8E1F24) !important; border-color:#B02A2F !important; }
.stApp div.st-key-lp_go_sbi .stButton button[data-testid="stBaseButton-primary"] { background:linear-gradient(90deg,#003DA5,#002A73) !important; border-color:#003DA5 !important; }
div.st-key-lp_go_icici button:hover, div.st-key-lp_go_sbi button:hover { filter:brightness(1.08); }
.lp-sec { display:flex; align-items:center; gap:10px; margin:34px 0 12px; }
.lp-sec h3 { font-family:'Fraunces',Georgia,serif; font-size:22px; margin:0; color:#1F1B16; }
.lp-sec .m { font-size:12.5px; color:#8A8172; }
.dot { width:8px; height:8px; border-radius:50%; background:#12B76A; box-shadow:0 0 0 0 rgba(18,183,106,.6); animation:pulse 2s infinite; }
.dot.off { background:#C9C1B4; animation:none; }
@keyframes pulse { 0% { box-shadow:0 0 0 0 rgba(18,183,106,.55);} 70% { box-shadow:0 0 0 8px rgba(18,183,106,0);} 100% { box-shadow:0 0 0 0 rgba(18,183,106,0);} }
@media (prefers-reduced-motion: reduce) { .dot { animation:none; } }
.ix { display:grid; grid-template-columns:repeat(5,1fr); gap:12px; }
.ix > div { background:#FDFBF7; border:1px solid rgba(31,27,22,.09); border-radius:14px; padding:14px 16px; }
.ix .n { font-size:11.5px; letter-spacing:.08em; text-transform:uppercase; color:#8A8172; }
.ix .p { font-size:24px; font-weight:700; color:#1F1B16; font-variant-numeric:tabular-nums; margin:4px 0 2px; }
.up { color:#067647; } .dn { color:#B42318; } .mu { color:#8A8172; }
.ix .c { font-size:13px; font-weight:600; font-variant-numeric:tabular-nums; }
.hm { display:grid; grid-template-columns:repeat(11,1fr); gap:6px; }
.hm > div { border-radius:10px; padding:10px 8px; text-align:center; font-size:11px; font-weight:600; color:#1F1B16; }
.hm b { display:block; font-size:14px; font-variant-numeric:tabular-nums; margin-top:2px; }
.mc { display:grid; grid-template-columns:repeat(6,1fr); gap:10px; }
.mc > div, .gl > div { background:#fff; border:1px solid rgba(31,27,22,.08); border-radius:12px; padding:10px 12px; }
.mc .n, .gl .n { font-size:11px; color:#8A8172; letter-spacing:.06em; text-transform:uppercase; }
.mc .p, .gl .p { font-size:17px; font-weight:700; color:#1F1B16; font-variant-numeric:tabular-nums; }
.gl { display:grid; grid-template-columns:repeat(7,1fr); gap:10px; }
.nw a { display:block; text-decoration:none; color:#1F1B16; padding:11px 2px; border-bottom:1px solid rgba(31,27,22,.08); font-size:14.5px; line-height:1.4; }
.nw a:hover { color:#004A80; }
.nw .tg { display:inline-block; font-size:10.5px; font-weight:700; letter-spacing:.06em; text-transform:uppercase; padding:1px 7px;
          border-radius:999px; background:#F2EDE4; color:#5A4A2A; margin-right:8px; }
.nw .tg.mj { background:#FDE8E7; color:#B42318; }
.nw .w { font-size:12px; color:#8A8172; margin-left:6px; }
@media (max-width: 900px) { .ix { grid-template-columns:repeat(2,1fr); } .hm { grid-template-columns:repeat(4,1fr); }
  .mc, .gl { grid-template-columns:repeat(3,1fr); } .hc .g { grid-template-columns:repeat(2,1fr); } .lp-h { font-size:32px; } }
</style>"""


def _house_card(key):
    c1, c2, c3 = ACCENT[key]
    s = house_stats(key, _mtime(key))
    v = lambda x, f="{:,}": "—" if x is None else f.format(x)
    span = (f"{s['first']:%b %Y} → {s['last']:%b %Y}" if s["first"] is not None and pd.notna(s["first"]) else "no data on file")
    aum = "—" if s["aum_cr"] is None else (f"₹{s['aum_cr'] / 1e5:,.2f} L cr" if s["aum_cr"] >= 1e5 else f"₹{s['aum_cr']:,.0f} cr")
    aum_note = f"equity fund AUM, {s['aum_month']:%b %Y}" if s["aum_month"] is not None and pd.notna(s["aum_month"]) else "equity fund AUM"
    html(f'<div class="hc" style="--c1:{c1};--c2:{c2};--c3:{c3}">'
         f'<div class="k">{TAG[key]}</div><div class="hn">{PC.PROVIDERS[key]["name"]}</div>'
         f'<div class="t">Equity ULIP funds · holdings month by month · {span}</div>'
         f'<div class="g"><div><b>{v(s["funds"])}</b><span>equity funds</span></div>'
         f'<div><b>{v(s["managers"])}</b><span>fund managers</span></div>'
         f'<div><b>{v(s["months"])}</b><span>months on file</span></div>'
         f'<div><b>{aum}</b><span>{aum_note}</span></div></div>'
         f'<div class="w">Same pages for both houses: Command · Call Sheet · Explorer · X-Ray · Deep-Dive · Valuation · Compare · Data</div>'
         '</div>')
    st.button(f"Open {PC.PROVIDERS[key]['name']}  →", key=f"lp_go_{key}", type="primary", width="stretch",
              on_click=_open, args=(key,))


def _heat(pct):
    if pct is None:
        return "#EEE9E0"
    a = min(abs(pct) / 2.5, 1) * .55 + .08
    return f"rgba(18,183,106,{a:.2f})" if pct >= 0 else f"rgba(217,45,32,{a:.2f})"


def _chg(q):
    if not q:
        return '<span class="mu">—</span>'
    cls = "up" if q["chg"] >= 0 else "dn"
    return f'<span class="{cls}">{"▲" if q["chg"] >= 0 else "▼"} {q["pct"]:+.2f}%</span>'


@st.fragment(run_every="60s")
def market_board():
    import time
    qs, t0 = {}, time.time()
    while True:   # cold start: the first fetch of ~30 symbols takes a few seconds; wait for it, at most 8s
        try:
            qs = W.quotes(W.TAPE_SYMS) or {}   # the same fetch the app's tape uses
        except Exception:
            qs = {}
        if any(qs.values()) or time.time() - t0 > 8:
            break
        time.sleep(1)
    ok = sum(1 for v in qs.values() if v)
    now = pd.Timestamp.now(tz="Asia/Kolkata")
    html(f'<div class="lp-sec"><span class="dot{"" if ok else " off"}"></span><h3>Markets</h3>'
         f'<span class="m">{"live from Yahoo Finance · refreshes every minute" if ok else "no quotes yet (loading, or the feed is offline) · retries every minute"}'
         f' · {now:%d %b %Y, %H:%M} IST</span></div>')
    cells = []
    for lab, sym in W.TAPE["India"]:
        q = qs.get(sym)
        cells.append(f'<div><div class="n">{lab}</div><div class="p">{_fmt(lab, q) if q else "—"}</div>'
                     f'<div class="c">{_chg(q)}</div></div>')
    html('<div class="ix">' + "".join(cells) + "</div>")

    html('<div class="lp-sec"><h3 style="font-size:17px">NSE sectors today</h3><span class="m">colour = day change</span></div>')
    hm = []
    for lab, sym in W.TAPE["Sectors"]:
        q = qs.get(sym)
        pct = q["pct"] if q else None
        hm.append(f'<div style="background:{_heat(pct)}">{lab}<b>{"—" if pct is None else f"{pct:+.2f}%"}</b></div>')
    html('<div class="hm">' + "".join(hm) + "</div>")

    html('<div class="lp-sec"><h3 style="font-size:17px">Macro</h3><span class="m">rupee, rates, crude, metals</span></div>')
    html('<div class="mc">' + "".join(
        f'<div><div class="n">{lab}</div><div class="p">{_fmt(lab, qs[sym]) if qs.get(sym) else "—"}</div>'
        f'<div class="c" style="font-size:12.5px">{_chg(qs.get(sym))}</div></div>' for lab, sym in W.TAPE["Macro"]) + "</div>")

    html('<div class="lp-sec"><h3 style="font-size:17px">Overnight</h3><span class="m">the world markets India opens into</span></div>')
    html('<div class="gl">' + "".join(
        f'<div><div class="n">{lab}</div><div class="p">{_fmt(lab, qs[sym]) if qs.get(sym) else "—"}</div>'
        f'<div class="c" style="font-size:12.5px">{_chg(qs.get(sym))}</div></div>' for lab, sym in W.TAPE["Overnight"]) + "</div>")


@st.fragment(run_every="30s")   # the feeds themselves refresh every 4 min; this only picks up the first fetch fast
def macro_news():
    try:
        feeds = tuple(W.load_feeds())
        items, offline = W.all_headlines(feeds)
        # themes are not on the raw headline: tag each one with the same fixed keyword rules the app uses
        items = [{**it, **W.link_headline(it["title"], {})} for it in (items or [])]
        alerts = W.macro_alerts(items, hours=18)[:12]
    except Exception:
        feeds, items, offline, alerts = (), [], [], []
    html('<div class="lp-sec"><h3>Macro headlines</h3><span class="m">last 18 hours · rates, crude, rupee, tariffs, '
         'inflation, war · tagged by fixed keyword rules, nothing judged good or bad</span></div>')
    if not items:
        html('<p class="mu" style="font-size:14px">Fetching headlines from '
             f'{len(feeds)} news sources…</p>' if feeds else '<p class="mu">No news sources configured.</p>')
        return
    if not alerts:
        html(f'<p class="mu" style="font-size:14px">{len(items)} headlines read; none about macro in the last 18 hours.</p>')
        return
    rows = []
    for it in alerts:
        ts = it.get("ts")
        when = f"{pd.Timestamp(ts).tz_convert('Asia/Kolkata'):%d %b, %H:%M}" if ts is not None else ""
        tags = "".join(f'<span class="tg{" mj" if it.get("major") else ""}">{_esc(t)}</span>' for t in it["macro"][:2])
        title = W.clean_title(it)
        rows.append(f'<a href="{it.get("link", "#")}" target="_blank" rel="noopener">{tags}{_esc(title)}'
                    f'<span class="w">{_esc(W.publisher(it))} · {when}</span></a>')
    html('<div class="nw">' + "".join(rows) + "</div>")


def _esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def render():
    html(CSS)
    now = pd.Timestamp.now(tz="Asia/Kolkata")
    html(f'<div class="lp-top"><div class="lp-brand">PL Capital <span>/ Institutional Sales</span></div>'
         f'<div class="lp-clock">{now:%A, %d %B %Y}</div></div>')
    html('<div class="lp-h">Which fund house today?</div>'
         '<div class="lp-s">Every manager, fund, sector and stock against PL coverage. Same dashboard for both houses; '
         'only the data changes.</div>')
    try:
        W.prewarm(W.load_feeds())     # quotes and headlines start downloading before the cards draw
    except Exception:
        pass
    a, b = st.columns(2, gap="large")
    with a:
        _house_card("icici")
    with b:
        _house_card("sbi")
    market_board()
    macro_news()
