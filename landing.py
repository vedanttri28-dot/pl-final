"""The home page: every fund house, and what they are doing together.

Views, on a bar that stays on screen: the fund houses (with a stock or sector lookup across all of them), who to call, managers
and funds against their benchmarks, what changed last month, the live market board with macro news, and PL's own desk.
Every live call goes through webdata, which never raises; a failed feed shows a dash, never a crash.
"""
from __future__ import annotations

import functools
import io
import os
import re

import pandas as pd
import streamlit as st

import desk as DK
import editor as ED
import provider_ctx as PC
import webdata as W

ss = st.session_state
ACCENT = {"icici": ("#B02A2F", "#004A80", "#E06336"), "sbi": ("#003DA5", "#CC0000", "#6FA8FF"),
          "invesco": ("#000AD2", "#000078", "#5B2C83")}
TAG = {"icici": "ICICI Prudential Life · insurer", "sbi": "SBI Life Insurance · insurer",
       "invesco": "Invesco Mutual Fund · AMC"}
WHAT = {"icici": "Equity ULIP funds", "sbi": "Equity ULIP funds", "invesco": "Equity schemes"}
from providers.amc_registry import AMCS as _AMCS  # noqa: E402  AMCs onboarded through the standard adapter
for _id, _c in _AMCS.items():
    ACCENT.setdefault(_id, (_c["accent"][0], _c["accent"][1], _c["accent"][1]))
    TAG.setdefault(_id, f"{_c['house']} · {_c.get('kind', 'AMC')}")
    WHAT.setdefault(_id, "Equity schemes")


def _house_css():
    """Open / fetch buttons in each house's own colour, for every house, so a new house needs no CSS of its own."""
    out = []
    for k, (c1, c2, _) in ACCENT.items():
        out.append(f'.stApp div.st-key-lp_go_{k} .stButton button[data-testid="stBaseButton-primary"] '
                   f'{{ background:linear-gradient(90deg,{c1},{c2}) !important; border-color:{c1} !important; }}')
    return "<style>" + "".join(out) + "</style>"


def html(s):
    st.markdown(s, unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
@functools.lru_cache(maxsize=128)   # keyed on the file mtime: a rebuilt house is re-read, a rerun is not
def house_stats(key, mtime):
    """Equity funds, managers, months and AUM for one house, read from its own files. Nothing estimated."""
    info = PC.PROVIDERS[key]
    out = dict(funds=None, managers=None, months=None, first=None, last=None, aum_cr=None, aum_month=None)
    try:
        df = DK.fund_lines(info["data"])
        df = df[df["Date"] != "Date"]
        df["Fund"], df["FM"] = df["Fund"].str.strip(), df["FM"].str.strip()
        df = df[(df["Fund"] != df["FM"]) & df["Fund"].notna()]   # index rows carry FM == Fund
        import aliases
        df["FM"] = aliases.canon_fm(df["FM"])
        from engine import FUND_SPELLINGS
        df["Fund"] = df["Fund"].replace(FUND_SPELLINGS)
        d = pd.to_datetime(df["Date"], format="mixed", dayfirst=True, errors="coerce")
        # as the app counts them: each fund's latest manager line, a co-managed pair being one desk
        mgr = set(df.assign(d=d).sort_values("d").drop_duplicates("Fund", keep="last")["FM"].dropna())
        mgr = {m for m in mgr if not m.endswith(" · manager not parsed")}   # a fund whose managers are not read yet
        out.update(funds=df["Fund"].nunique(), managers=len(mgr) or None, months=d.dt.to_period("M").nunique(),
                   first=d.min(), last=d.max())
    except Exception:
        pass
    try:
        fs = pd.read_csv(info["factsheet"])
        held = set(df["Fund"].unique()) if out["funds"] else set(fs["Fund"])
        m = pd.to_datetime(fs["Month"], format="%b %Y", errors="coerce")
        last = fs[(m == m.max()) & fs["Fund"].isin(held)]
        size = pd.to_numeric(last["AUM_mn"], errors="coerce").sum(min_count=1)                  # a house that prints weights only has no size, not a size of 0
        out.update(aum_cr=float(size) / 10 if size == size and size > 0 else None, aum_month=m.max())
    except Exception:
        pass
    return out


# Houses that open the home page, in this order; the rest follow by size
HOME_ORDER = ("bandhan", "baroda", "icici", "invesco", "mahindra", "nippon", "pgim", "ppfas", "uti", "boi", "iti", "icicipension")


def by_size():
    """HOME_ORDER first, then every other house biggest equity book first (the AUM on each card,
    latest month); a house with no AUM read goes last. A house with no data yet has no card."""
    aum = {k: house_stats(k, _mtime(k))["aum_cr"] or 0 for k in PC.PROVIDERS}
    first = [k for k in HOME_ORDER if k in PC.PROVIDERS]
    return first + sorted((k for k in PC.PROVIDERS if k not in first), key=lambda k: -aum[k])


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
.lp-top { margin: 0 0 6px; }
.stApp:has(.lp-top) .st-key-pl_head .pl-fold-all { color: var(--muted) !important; }
.wh-n { font-size:13px; margin:6px 0 0; }
.wh { grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); margin-top:14px; }
.lp-clock { font-size:12.5px; color:#8A8172; font-variant-numeric:tabular-nums; }
.lp-h { font-weight:600; font-family:'Fraunces',Georgia,serif; font-size:44px; line-height:1.05; color:#1F1B16; margin:22px 0 10px; letter-spacing:-.01em; }
.hc { position:relative; overflow:hidden; border-radius:20px; padding:26px 28px 22px; color:#fff; min-height:250px;
      background: radial-gradient(120% 140% at 100% 0%, var(--c3) 0%, transparent 46%),
                  linear-gradient(135deg, var(--c1) 0%, var(--c2) 100%);
      box-shadow: 0 18px 40px -18px var(--c1); }
.hc::after { content:""; position:absolute; right:-60px; bottom:-90px; width:260px; height:260px; border-radius:50%;
             border:38px solid rgba(255,255,255,.07); }
.hc .k { font-size:11.5px; letter-spacing:.16em; text-transform:uppercase; opacity:.8;
         white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
/* every card the same height whatever its text: fixed line counts, footer pinned to the bottom */
.hc { display:flex; flex-direction:column; box-sizing:border-box; min-height:410px; margin-bottom:14px; }
.hc > div { flex-shrink:0; }   /* a narrow card grows; it never squeezes the house's name */   /* a clear gap above the Open button */
.hc .hn { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.hc .t, .hc .w { display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:2; overflow:hidden; }
.hc .t { min-height:2.9em; line-height:1.45; }
.hc .w { min-height:2.8em; line-height:1.4; margin-top:auto !important; }
.hc .hn { font-family:'Fraunces',Georgia,serif; font-size:40px; margin:4px 0 0; padding-bottom:4px; color:#fff !important; line-height:1.15; font-weight:600; }
.hc .t { font-size:13.5px; opacity:.85; }
.hc .g { display:grid; grid-template-columns:repeat(2,1fr); gap:10px; margin-top:22px; position:relative; z-index:1; }
.hc .g > div { background:rgba(255,255,255,.11); border:1px solid rgba(255,255,255,.16); border-radius:12px; padding:10px 12px; }
.hc .g b { display:block; font-size:22px; font-variant-numeric:tabular-nums; font-weight:700; }
.hc .g span { font-size:11.5px; opacity:.8; }
.hc .w { margin-top:14px; font-size:12px; opacity:.75; position:relative; z-index:1; }
div[class*="st-key-lp_go_"] button { height:48px; margin:0 !important; border-radius:12px !important;
      font-weight:700 !important; font-size:15px !important; color:#fff !important; }   /* one size and gap for every house */
div[class*="st-key-lp_go_"] button:hover { filter:brightness(1.08); }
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
  .mc, .gl { grid-template-columns:repeat(3,1fr); } .mc.wh { grid-template-columns:repeat(2,minmax(0,1fr)); } .hc .g { grid-template-columns:repeat(2,1fr); } .lp-h { font-size:32px; } }
@media (max-width: 768px) {                     /* phone: a card and its three buttons fit in half a screen, every house the same */
  .hc { min-height:232px; padding:16px 18px 12px; margin-bottom:8px; border-radius:16px; }
  .hc .hn { font-size:26px; margin:2px 0 0; } .hc .t { min-height:0; -webkit-line-clamp:1; font-size:12.5px; }
  .hc .g { margin-top:10px; gap:8px; } .hc .g > div { padding:6px 10px; min-width:0; } .hc .g b { font-size:17px; line-height:1.2; }
  .hc .g span { display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-size:11px; }
  .hc .w { min-height:0; -webkit-line-clamp:1; }
  .stApp:has(.lp-top) [data-testid="stHorizontalBlock"] [data-testid="stHorizontalBlock"] { flex-wrap:nowrap !important; }
  .stApp:has(.lp-top) [data-testid="stHorizontalBlock"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] { min-width:0 !important; flex:1 1 0 !important; }
  .stApp:has(.lp-top) [data-testid="stHorizontalBlock"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:has([class*="st-key-dk_"][class*="_log"]) { flex:0 0 56px !important; }
  .stApp div[class*="st-key-dk_"] button { padding-left:4px !important; padding-right:4px !important; }
}
</style>"""


def _card(key, name, line, cells, foot):
    """The one house card, with or without data behind it."""
    c1, c2, c3 = ACCENT[key]
    html(f'<div class="hc" style="--c1:{c1};--c2:{c2};--c3:{c3}"><div class="k">{_esc(TAG[key])}</div><div class="hn">{_esc(name)}</div>'
         f'<div class="t">{_esc(line)}</div><div class="g">'
         + "".join(f"<div><b>{b}</b><span>{_esc(t)}</span></div>" for b, t in cells) + f'</div><div class="w">{foot}</div></div>')


def _house_card(key):
    s = house_stats(key, _mtime(key))
    v = lambda x, f="{:,}": "—" if x is None else f.format(x)
    span = (f"{s['first']:%b %Y} → {s['last']:%b %Y}" if s["first"] is not None and pd.notna(s["first"]) else "no data on file")
    aum = "—" if s["aum_cr"] is None else (f"₹{s['aum_cr'] / 1e5:,.2f} L cr" if s["aum_cr"] >= 1e5 else f"₹{s['aum_cr']:,.0f} cr")
    aum_note = f"equity fund AUM, {s['aum_month']:%b %Y}" if s["aum_cr"] is not None and s["aum_month"] is not None and pd.notna(s["aum_month"]) else "fund size not in its files" if s["aum_cr"] is None else "equity fund AUM"
    _card(key, PC.PROVIDERS[key]["name"], f"{WHAT[key]} · {'largest holdings only, as published' if _AMCS.get(key, {}).get('partial') else 'holdings month by month'} · {span}",
          [(v(s["funds"]), f"equity {PC.PROVIDERS[key]['unit']}s"),
           (v(s["managers"]), "fund managers" if s["managers"] else "fund managers · not read yet"),
           (v(s["months"]), "months on file"), (aum, aum_note)],
          _due(s["last"]))
    st.button(f"Open {PC.PROVIDERS[key]['name']}  →", key=f"lp_go_{key}", type="primary", width="stretch",
              on_click=_open, args=(key,))
    month_buttons(key)


def _due(last):
    """Is the newest month in? A month's portfolios are out by about the 10th of the next one."""
    if last is None or pd.isna(last):
        return "No month on file yet"
    due = (DK.now_ist().tz_localize(None) - pd.Timedelta(days=12)).to_period("M") - 1
    have = pd.Timestamp(last).to_period("M")
    return f"Up to date: {have.strftime('%b %Y')} is the latest month" if have >= due else f"{(have + 1).strftime('%b %Y')} is out and not on file yet: fetch it or add the Excel"


def month_buttons(key):
    """Fetch, add the files yourself, export, or open the month log: the same four under every house. Everybody sees them; each window asks
    a visitor to sign in before anything happens (editor.door)."""
    a, b = st.columns(2, gap="small")
    c, d = st.columns(2, gap="small")
    if a.button("Fetch months", key=f"dk_{key}_fetch", width="stretch", disabled=DK.job(key)["running"],
                help="Downloads the newest months from the house's own site and rebuilds its pages"):
        if ED.name():
            ss.pop(f"up_seen_{key}", None)
            DK.fetch(key)
        else:
            fetch_window(key)
    if b.button("Upload files", key=f"dk_{key}_add", width="stretch", help="The monthly portfolio workbook as downloaded, or the sample table filled in"):
        add_sheet(key)
    if c.button("Export Excel", key=f"dk_{key}_export", width="stretch", disabled=key not in PC.PROVIDERS, help="Any month's holdings as an Excel file"):
        export_sheet(key)
    if d.button("Log", key=f"dk_{key}_log", width="stretch", help="Every month on file, and when it was added"):
        month_log(key)
    if DK.job(key)["running"] or DK.job(key)["done"]:
        job_status(key)


@st.dialog("Fetch months")
def fetch_window(key):
    if ED.door("fetch new months"):
        ss.pop(f"up_seen_{key}", None)
        DK.fetch(key)
        st.rerun()


def month_book(key, month=None):
    """(months on file, newest first; the workbook of one of them). Equity and hybrid funds together, as filed."""
    base = PC.PROVIDERS[key]["data"]
    got = [pd.read_csv(p, encoding="utf-8-sig", dtype=str) for p in dict.fromkeys((base, os.path.join(DK.HERE, f"{key}_hybrid.csv"))) if os.path.exists(p)]
    d = pd.concat(got, ignore_index=True).drop_duplicates()
    m = pd.to_datetime(d["Date"], format="mixed", dayfirst=True, errors="coerce").dt.to_period("M")
    months = sorted(m.dropna().unique(), reverse=True)
    if not months:
        return [], b""
    d = d[m == (month or months[0])]
    d = d.assign(Weight=pd.to_numeric(d["Weight"].str.rstrip("%"), errors="coerce"))
    d = d[["Fund", "FM", "Company", "Sector", "BB code", "Date", "Weight"]].rename(columns={"FM": "Manager", "Weight": "Weight %"})
    out = io.BytesIO()
    d.sort_values(["Fund", "Weight %"], ascending=[True, False]).to_excel(out, index=False, sheet_name="Holdings")
    return months, out.getvalue()


@st.dialog("Export Excel")
def export_sheet(key):
    st.markdown(f"**{PC.PROVIDERS[key]['name']}**")
    if not ED.door("export"):
        return
    months, book = month_book(key, ss.get(f"ex_m_{key}"))
    if not months:
        st.info("No month on file yet.")
        return
    m = st.selectbox("Month", months, key=f"ex_m_{key}", format_func=lambda p: p.strftime("%b %Y"))
    ED.download("Download Excel", book, f"{key}_{m}.xlsx", key=f"ex_dl_{key}", type="primary", width="stretch")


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


@st.fragment(run_every="60s", parallel=True)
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
         f' · prices as of {now:%H:%M} IST</span></div>')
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


@st.fragment(run_every="30s", parallel=True)   # the feeds themselves refresh every 4 min; this only picks up the first fetch fast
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


# ─────────────────────────────────────────────────────────────────────────────
#  The desk: weekly PL ratings, equity reports, and what was updated when. Shared by both houses
#  (calls and reports are PL's); holdings months are listed per house and never mixed.
# ─────────────────────────────────────────────────────────────────────────────
POOLED = {"Bank": "Financials", "Finance": "Financials", "Insurance": "Financials"}
PT = {"go": ("#067647", "✓ Pitch today"), "caution": ("#8A6100", "◆ With care"), "wait": ("#B42318", "✕ Hold off today"),
      "none": ("#8A8172", "—")}
DESK_CSS = """<style>
.dk-card { background:#fff; border:1px solid rgba(31,27,22,.09); border-radius:14px; padding:14px 16px; margin-bottom:10px; }
.dk-row { display:grid; grid-template-columns: 92px 1.4fr 110px 90px 1.6fr; gap:10px; align-items:start; padding:9px 2px;
          border-bottom:1px solid rgba(31,27,22,.07); font-size:13.5px; }
.dk-row.h { font-size:11px; letter-spacing:.08em; text-transform:uppercase; color:#8A8172; }
.dk-r { font-weight:700; } .dk-why { font-size:12.5px; color:#5A6270; }
.dk-pt { font-weight:700; font-size:12.5px; }
.dk-log { font-size:13px; padding:7px 0; border-bottom:1px solid rgba(31,27,22,.07); }
.dk-log b { font-weight:600; } .dk-log .w { color:#8A8172; font-size:12px; margin-right:8px; font-variant-numeric:tabular-nums; }
.dk-tag { display:inline-block; font-size:10.5px; font-weight:700; padding:1px 7px; border-radius:999px; margin-right:6px; }
.dk-tag.icici { background:#FBE9EA; color:#B02A2F; } .dk-tag.sbi { background:#E6EEFB; color:#003DA5; }
.dk-st { min-height:42px; font-size:12.5px; line-height:1.35; padding:5px 9px; border-radius:8px; margin-bottom:8px;
         display:flex; align-items:center; box-sizing:border-box; }
@media (max-width: 768px) { .dk-row { grid-template-columns: 44px 1fr 92px; } .dk-row > :nth-child(n+4) { grid-column: 2 / -1; } .dk-row.h > :nth-child(n+4) { display:none; } .dk-st { display:block !important; } }
.dk-st.ok { background:#EEF4EE; color:#2E5E3A; }
.dk-st.warn { background:#FBF1E3; color:#7A4B10; }
.stApp div[class*="st-key-dk_icici_add"] button, .stApp div.st-key-dk_sbi_fetch button, .stApp div.st-key-dk_invesco_fetch button {
  height:42px; border-radius:10px !important; font-weight:700 !important; color:#fff !important; }
.stApp div[class*="st-key-dk_icici_add"] button { background:#B02A2F !important; border-color:#B02A2F !important; }
.stApp div.st-key-dk_sbi_fetch button { background:#003DA5 !important; border-color:#003DA5 !important; }
.stApp div.st-key-dk_invesco_fetch button { background:#000AD2 !important; border-color:#000AD2 !important; }
.dk-tag.invesco { background:#ECE6F5; color:#5B2C83; }
.dk-tag.pl { background:#F2EDE4; color:#5A4A2A; }
.dk-warn { background:#FFF6E0; border:1px solid #F0D58A; color:#6B4E00; border-radius:12px; padding:10px 14px; font-size:13.5px; margin:6px 0; }
</style>"""


@st.cache_data(show_spinner=False)
def company_book(mt_i, mt_s):
    """{company: (bb, sector)} from both houses' holdings, plus PL ratings names no fund holds."""
    out = {}
    for key in PC.PROVIDERS:
        try:
            df = pd.read_csv(PC.PROVIDERS[key]["data"], encoding="utf-8-sig", usecols=["Company", "Sector", "BB code"],
                             dtype=str).dropna(subset=["Company"])
            for r in df.drop_duplicates("Company", keep="last").to_dict("records"):
                out.setdefault(r["Company"].strip(), (str(r["BB code"] if pd.notna(r["BB code"]) else "").strip(),
                                                      POOLED.get(r["Sector"], r["Sector"])))
        except Exception:
            pass
    try:
        import engine as E
        cov = E.load_coverage()
        have = {bb for bb, _ in out.values()}
        for r in cov.itertuples(index=False):
            if r.ticker not in have:
                out.setdefault(str(r.company).strip(), (r.ticker, None))
    except Exception:
        pass
    return out


def _book():
    m = lambda k: os.path.getmtime(PC.PROVIDERS[k]["data"]) if os.path.exists(PC.PROVIDERS[k]["data"]) else 0
    return company_book(tuple(m(k) for k in PC.PROVIDERS), 0)


def _headlines(names):
    try:
        items, _ = W.all_headlines(tuple(W.load_feeds()))
    except Exception:
        items = []
    al = {c: [c, c.replace(" Ltd.", "").replace(" Limited", "")] for c in names}
    return [{**it, **W.link_headline(it["title"], al)} for it in (items or [])]


def calls_panel():
    html('<div class="lp-sec"><h3>PL ratings</h3><span class="m">upload the PL ratings workbook every few '
         'weeks · every rating and target price updates at once, on every page of every house · what changed goes to '
         'the logbook</span></div>')
    log = DK.load_rating_log()
    cov = pd.read_csv(DK.COVERAGE, dtype=str) if os.path.exists(DK.COVERAGE) else pd.DataFrame()
    last = log.iloc[-1] if len(log) else None
    mix = " · ".join(f"{k} {v}" for k, v in cov["rating"].value_counts().items()) if len(cov) else ""
    src = (f"from <b>{_esc(last['file'].rsplit(' [', 1)[0])}</b>, uploaded {_esc(last['uploaded'])}" if last is not None
           else "from the valuation sheet loaded before the logbook started")
    html(f'<div class="dk-st ok">{len(cov)} stocks rated {src}. {_esc(mix)}</div>')
    up = go = None
    if ED.name():
        up_c, go_c = st.columns([4, 1], vertical_alignment="bottom")
        up = up_c.file_uploader("PL ratings workbook (.xlsx)", type=["xlsx", "xlsm"], key="dk_val")
        go = go_c.button("Update all ratings", key="dk_val_go", type="primary", width="stretch", disabled=up is None)
    if up and go:
        ok, msg, ch = DK.import_valuation(up.getvalue(), up.name)
        (st.success if ok else st.warning)(msg)
        if ok:
            st.cache_data.clear()
            if len(ch):
                st.dataframe(ch, hide_index=True, width="stretch", height=min(420, 38 + 35 * len(ch)))
    calls_table()
    with st.expander(f"Rating logbook ({len(log)} entries)"):
        if log.empty:
            html('<p class="mu">Empty until the first upload. Each upload adds one line per change: upgrade, '
                 'downgrade, TP raised or cut, newly covered, dropped.</p>')
        else:
            show = log.iloc[::-1]
            st.dataframe(show, hide_index=True, width="stretch", height=360)
            ED.download("Download the logbook (CSV)", show.to_csv(index=False).encode(), "pl_rating_log.csv",
                               key="dk_log_dl")
    with st.expander(f"All PL ratings now ({len(cov)})"):
        if len(cov):
            t = cov[["company", "ticker", "pl_sector", "rating", "cmp", "tp", "upside"]].copy()
            for c in ("cmp", "tp", "upside"):
                t[c] = pd.to_numeric(t[c], errors="coerce").round(1)
            st.dataframe(t.rename(columns={"company": "Company", "ticker": "BB code", "pl_sector": "Sector",
                                           "rating": "Rating", "cmp": "CMP ₹", "tp": "TP ₹", "upside": "Upside %"}),
                         hide_index=True, width="stretch", height=420)


@st.fragment(run_every="60s")
def calls_table():
    calls = DK.load_calls()
    if calls.empty:
        html('<p class="mu" style="font-size:14px">No calls yet: the next valuation workbook uploaded above lists '
             'its rating and TP changes here as calls.</p>')
        return
    calls = calls.assign(_d=pd.to_datetime(calls["date"], errors="coerce")).sort_values(["_d", "added"], ascending=False)
    weeks = st.segmented_control("Show", ["This week", "Last 4 weeks", "All"], default="This week", key="dk_weeks")
    days = {"This week": 7, "Last 4 weeks": 28}.get(weeks)
    if days:
        calls = calls[calls["_d"] >= pd.Timestamp.now().normalize() - pd.Timedelta(days=days)]
    if calls.empty:
        html('<p class="mu" style="font-size:14px">No calls in this window.</p>')
        return
    book = _book()
    items = _headlines(tuple(calls["company"]))
    rows = ['<div class="dk-row h"><div>Date</div><div>Company</div><div>PL rating · TP</div><div>Pitch?</div>'
            '<div>Why (live, re-checked every minute)</div></div>']
    for r in calls.itertuples(index=False):
        bb, sec = book.get(r.company, ("", None))
        bb = bb or r.bb                       # a company no house holds still has PL's BB code from the workbook
        lvl, why = DK.live_pitch(r.rating, W.symbol_for(bb), sec, DK._num(r.tp), r.company, items)
        col, word = PT[lvl]
        rows.append(f'<div class="dk-row"><div>{pd.Timestamp(r.date):%d %b}</div><div><b>{_esc(r.company)}</b>'
                    f'<div class="dk-why">{_esc(r.note)}</div></div><div class="dk-r">{_esc(r.rating)}'
                    f'<div class="dk-why">TP {("₹" + r.tp) if r.tp else "—"}</div></div>'
                    f'<div class="dk-pt" style="color:{col}">{word}</div>'
                    f'<div class="dk-why">{"<br>".join(_esc(w) for w in why[:3])}</div></div>')
    now = pd.Timestamp.now(tz="Asia/Kolkata")
    html('<div class="dk-card">' + "".join(rows) + f'<div class="dk-why" style="margin-top:8px">Pitch? is checked at '
         f'{now:%H:%M} IST and again every minute: fixed rules on today\'s tape (stock, its sector index, NIFTY, VIX) '
         'and macro headlines from the last 24h.</div></div>')
    note = "\n".join(f"{r.date}  {r.company}: {r.rating}" + (f", TP ₹{r.tp}" if r.tp else "") + (f". {r.note}" if r.note else "")
                     for r in calls.itertuples(index=False))
    ED.download("Download these calls (text)", note, file_name=f"pl_calls_{now:%Y%m%d}.txt", key="dk_calls_dl")
    delete_calls_box()


def delete_calls_box():
    """Delete any calls on file, not only the ones in the window shown."""
    allc = DK.load_calls()
    if allc.empty or not ED.name():
        return
    with st.expander(f"Delete calls ({len(allc)} on file)"):
        opts = {f"{r.date} · {r.company} · {r.rating}" + (f" · TP ₹{r.tp}" if r.tp else ""): (r.company, r.date)
                for r in allc.sort_values("date", ascending=False).itertuples(index=False)}
        pick = st.multiselect("Calls to delete", list(opts), key="dk_call_del", placeholder="Pick one or more")
        sure = st.checkbox("Yes, delete these for everyone", key="dk_call_del_ok", disabled=not pick)
        if st.button("Delete", key="dk_call_del_go", disabled=not (pick and sure)):
            n = DK.delete_calls([opts[p] for p in pick])
            for k in ("dk_call_del", "dk_call_del_ok"):
                st.session_state.pop(k, None)
            st.toast(f"Deleted {n} call" + ("s" if n != 1 else ""))
            st.rerun()


def add_report_box(book):
    with st.expander("＋ Add an equity report", expanded=False):
        ups = st.file_uploader("Report PDFs", type=["pdf"], accept_multiple_files=True, key="dk_rep",
                               label_visibility="collapsed")
        co = st.selectbox("Company (optional: read from the report if left blank)", sorted(book, key=str.lower),
                          index=None, key="dk_rep_co", placeholder="Type to search")
        if ups and st.button("Read and pick 5 points", type="primary", key="dk_rep_go"):
            import research as RS
            names = {c: [c, c.replace(" Ltd.", "").replace(" Limited", ""), bb.replace(" IN", "")]
                     for c, (bb, _) in book.items()}
            for f in ups:
                data = f.getvalue()
                with st.spinner(f"Reading {f.name}…"):
                    try:
                        fields, _ = RS.extract(data, names)
                    except Exception:
                        fields = {}
                    rep, new = DK.add_report(data, f.name, co or fields.get("company") or "",
                                             {k: fields.get(k) for k in ("rating", "tp", "cmp", "date", "headline")})
                (st.toast if new else st.info)(f"{f.name}: " + ("5 points ready" if new else "already uploaded, kept once"))


def reports_panel():
    if not (ED.name() or DK.load_reports()):                         # nothing to read, and a visitor cannot add one
        return
    book = _book()
    html('<div class="lp-sec"><h3>Equity reports</h3><span class="m">upload a report: 5 points to pitch, each with '
         'reading links · the same file uploaded twice is kept once</span></div>')
    if ED.name():
        add_report_box(book)
    reps = DK.load_reports()
    if not reps:
        html('<p class="mu" style="font-size:14px">No reports yet.</p>')
        return
    for rep in reps[:12]:
        title = rep.get("headline") or rep["file"]
        meta = " · ".join(x for x in [rep.get("company"), rep.get("rating"), (f"TP ₹{rep['tp']:,.0f}" if rep.get("tp") else ""),
                                      f"added {rep['added']}"] if x)
        with st.expander(f"{title}  ·  {meta}"):
            html(f'<p class="mu" style="font-size:12.5px">5 points · {_esc(rep.get("how", ""))} · {_esc(rep["file"])}</p>')
            for i, p in enumerate(rep["points"], 1):
                with st.expander(f"{i}. {p['point']}"):
                    st.markdown(p["detail"])
                    q = p.get("search") or f"{rep.get('company', '')} {p['point']}"
                    from urllib.parse import quote_plus
                    st.markdown(f"[Search the web](https://www.google.com/search?q={quote_plus(q)}) · "
                                f"[Google News](https://news.google.com/search?q={quote_plus(q)}&hl=en-IN&gl=IN&ceid=IN:en)")
                    hl = W.topic_news(q)
                    if hl:
                        html('<div class="nw">' + "".join(
                            f'<a href="{_esc(h["link"])}" target="_blank" rel="noopener">{_esc(W.clean_title(h))}'
                            f'<span class="w">{_esc(W.publisher(h))} · {h["ts"]:%d %b %Y}</span></a>' for h in hl) + "</div>")
                    else:
                        html('<p class="mu" style="font-size:13px">Related headlines are loading or none were found.</p>')
            txt = f"{title}\n{meta}\n\n" + "\n".join(f"{i}. {p['point']}\n   {p['detail']}" for i, p in enumerate(rep["points"], 1))
            c = st.columns(2)
            ED.download("Download the 5 points", txt, on=c[0], file_name=f"{rep['sha'][:8]}_points.txt", key=f"dl_{rep['sha'][:10]}")
            if ED.name() and c[1].button("Delete this report", key=f"del_{rep['sha'][:10]}"):
                DK.delete_report(rep["sha"])
                st.rerun()
    if len(reps) > 12:
        html(f'<p class="mu" style="font-size:13px">Showing the newest 12 of {len(reps)}. Older ones can be deleted below.</p>')
    if not ED.name():
        return
    with st.expander(f"Delete reports ({len(reps)} on file)"):
        opts = {f"{r['added']} · {r.get('company') or '—'} · {r['file']}": r["sha"] for r in reps}
        pick = st.multiselect("Reports to delete", list(opts), key="dk_rep_del", placeholder="Pick one or more")
        sure = st.checkbox("Yes, delete these and their PDFs for everyone", key="dk_rep_del_ok", disabled=not pick)
        if st.button("Delete", key="dk_rep_del_go", disabled=not (pick and sure)):
            n = DK.delete_reports([opts[p] for p in pick])
            for k in ("dk_rep_del", "dk_rep_del_ok"):
                st.session_state.pop(k, None)
            st.toast(f"Deleted {n} report" + ("s" if n != 1 else ""))
            st.rerun()


PER_ROW = 3


def _rows(items, n=PER_ROW):
    return [items[i:i + n] for i in range(0, len(items), n)]


def updates_panel():
    html('<div class="lp-sec"><h3>What was updated</h3><span class="m">every call, report and month added, newest first</span></div>')
    lg = DK.load_log()
    if lg.empty:
        html('<p class="mu" style="font-size:13px">Nothing logged yet. Every month, call and report added from now on shows here with its time.</p>')
    for r in lg.iloc[::-1].head(14).itertuples(index=False):
        html(f'<div class="dk-log"><span class="w">{_esc(r.when)}</span><span class="dk-tag {r.house}">'
             f'{"PL ratings" if r.house == "pl" else PC.PROVIDERS.get(r.house, {}).get("short", r.house)}</span>'
             f'<b>{_esc(r.kind)}</b> {_esc(r.what)} <span class="mu">{_esc(r.detail)}</span></div>')
    with st.expander("Months on file, every house"):
        t = [(PC.PROVIDERS[k]["name"], s["last"], s["months"], s["funds"], _due(s["last"])) for k in by_size() for s in [house_stats(k, _mtime(k))]]
        st.dataframe(pd.DataFrame(t, columns=["House", "Latest month", "Months", "Funds", "Status"]), hide_index=True, width="stretch",
                     column_config={"Latest month": st.column_config.DateColumn(format="MMM YYYY")})


def desk():
    html(DESK_CSS)
    calls_panel()
    reports_panel()
    updates_panel()


KIND_GROUP = {"AMC": "Mutual funds", "Life insurer": "Insurers", "General insurer": "Insurers", "Pension fund (NPS)": "Pension funds",
              "PMS": "PMS and AIF", "AIF": "PMS and AIF"}


@functools.lru_cache(maxsize=128)
def _roster(key, _mtime):
    """(equity schemes, managers) AMFI lists for a house whose holdings are not in."""
    try:
        r = pd.read_csv(os.path.join(DK.HERE, "data", key, "amfi_roster.csv"), encoding="utf-8-sig", dtype=str).fillna("")
    except (OSError, ValueError):
        return None, None
    return len(r) or None, len({p.strip() for t in r["Managers"] for p in t.split("&") if p.strip()}) or None


@st.dialog("Month log", width="large")
def month_log(key):
    """Every month on file for one house. Drawn only when it is opened, so 45 closed logs cost the page nothing."""
    ms, s = DK.months_status(key, PC.PROVIDERS[key]["data"]), house_stats(key, _mtime(key))
    st.markdown(f"**{PC.PROVIDERS[key]['name']}** · {_due(s['last'])}")
    if ms.empty:
        return
    have = pd.PeriodIndex(pd.to_datetime("01 " + ms["Month"]), freq="M")
    gaps = [m.strftime("%b %Y") for m in pd.period_range(have.min(), have.max(), freq="M") if m not in have]
    if gaps:
        st.caption("Not on file in between: " + ", ".join(gaps))
    old = ms["Last updated"] == "before the log"
    t = ms.assign(Month=pd.to_datetime("01 " + ms["Month"]), **{"Last updated": ms["Last updated"].mask(old, "before 22 Dec 2026"), "How": ms["How"].mask(old, "loaded before the log began")})
    st.dataframe(t, hide_index=True, width="stretch", height=min(560, 38 + 35 * len(t)), key=f"ml_{key}",
                 column_config={"Month": st.column_config.DateColumn(format="MMM YYYY"), "Rows": st.column_config.NumberColumn(format="localized", help="holdings lines read that month"),
                                "How": st.column_config.Column("Where it came from", width=260)})
    ED.download("Download", ms.to_csv(index=False).encode("utf-8-sig"), f"{key}_months.csv", key=f"ml_dl_{key}")
    job = DK.job(key)
    if job["log"]:
        st.caption("Last fetch")
        st.code("\n".join(job["log"][-12:]), language=None)


@st.dialog("Upload files")
def add_sheet(key):
    """Pick files, import them, see why not. One dialog for every house; a new house opens as soon as one month is in."""
    from providers import upload as U
    from providers.amc import conf, page_url
    c, job = conf(key), DK.job(key)
    st.markdown(f"**{c['name']}**")
    if not ED.door("add a month"):
        return
    ups = st.file_uploader("Monthly holdings", type=["xlsx", "xls", "zip"], accept_multiple_files=True, key=f"up_f_{key}",
                           help="The monthly portfolio workbook as downloaded, or the sample table filled in.")
    if st.button("Import", key=f"up_go_{key}", type="primary", width="stretch", disabled=not ups or job["running"]):
        ss.pop(f"up_seen_{key}", None)
        DK.add_sheets(key, [(f.name, f.getvalue()) for f in ups])
        st.rerun()
    ED.download("Sample table", U.sample(), "holdings_sample.xlsx", key=f"up_s_{key}", width="stretch")
    page = page_url(key)
    st.caption("One row per holding: fund, month, company, weight. The file is checked first; if anything is unclear it is refused with the "
               "reason, and nothing changes." + (f" [Open its page]({page})" if page else ""))


@st.fragment(run_every="2s")
def job_status(key):
    job = DK.job(key)
    last = re.sub(r"^\d\d:\d\d:\d\d ", "", job["log"][-1]) if job["log"] else "starting"
    if job["running"]:
        html(f'<div class="dk-st warn">{_esc(last)}…</div>')
    elif job["done"] == "failed":
        html(f'<div class="dk-st warn">{_esc(re.sub(r"^FAILED [A-Za-z]*Error.|.$", "", last) if last.startswith("FAILED") else last)}</div>')
    elif job["done"]:
        html(f'<div class="dk-st ok">Done. {_esc(last)}</div>')
        if ss.get(f"up_seen_{key}") != last:                # draw the card again with the new month, once
            ss[f"up_seen_{key}"] = last
            PC.register_amcs()
            st.cache_data.clear()
            st.rerun()


@st.fragment
def waiting_houses(every=False):
    """Houses with no holdings yet: the same card, and a way to add the sheet yourself."""
    from providers.amc_registry import AMCS
    wait = [k for k in AMCS if k not in PC.PROVIDERS]
    if not wait:
        return
    html('<div class="lp-sec"><h3>No data yet</h3><span class="m">houses whose holdings a script cannot read, and why · '
         'add an Excel sheet and the house opens with every page</span></div>')
    groups = {}
    for k in wait:
        groups.setdefault(KIND_GROUP[AMCS[k].get("kind", "AMC")], []).append(k)
    names = [g for g in dict.fromkeys(KIND_GROUP.values()) if g in groups]
    if every:                                              # asked for from the top of the page: all of them, one kind after the other
        for g in names:
            html(f'<div class="lp-sec"><h3 style="font-size:17px">{_esc(g)}</h3><span class="m">{len(groups[g])}</span></div>')
            _waiting_cards(groups[g])
        return
    pick = st.segmented_control("Kind of house", names, default=names[0], key="lp_wait_kind", label_visibility="collapsed",
                                format_func=lambda g: f"{g} ({len(groups[g])})") or names[0]
    _waiting_cards(groups[pick])


def _waiting_cards(keys):
    from providers.amc_registry import AMCS
    for row in _rows(keys):
        for col, k in zip(st.columns(PER_ROW, gap="medium"), row):
            c = AMCS[k]
            p = os.path.join(DK.HERE, "data", k, "amfi_roster.csv")
            funds, mgrs = _roster(k, os.path.getmtime(p) if os.path.exists(p) else 0)
            with col:
                _card(k, c["name"], f"No holdings on file: {c.get('why', 'its site blocks automatic download')}",
                      [(funds or "—", "equity and hybrid schemes"), (mgrs or "—", "fund managers"), (0, "months on file"), ("—", "equity fund AUM")],
                      "Opens with every page once a month of holdings is added")
                st.button(f"Open {c['name']}  →", key=f"lp_go_{k}", type="primary", width="stretch", disabled=True, help="Opens once one month is in")
                month_buttons(k)


VIEWS = {"houses": "Fund houses", "call": "Who to call", "ask": "Ask", "managers": "Managers & funds", "navs": "NAVs", "results": "Result season", "changes": "What changed", "history": "History", "markets": "Markets & news", "impact": "News impact", "desk": "Ratings desk", "log": "My calls"}


def _view(v):
    st.query_params.from_dict({"provider": "home", "view": v})


def render():
    import who
    from ui import theme as T
    v = st.query_params.get("view")
    v = v if v in VIEWS else "houses"
    html(CSS)
    html(_house_css())
    now = pd.Timestamp.now(tz="Asia/Kolkata")
    html(f'<div class="lp-top"><div class="lp-clock"><span class="pl-date">{now:%A, %d %B %Y}</span> · <span class="pl-clock">{now:%H:%M}</span> IST</div></div>')
    with st.container(key="pl_head", horizontal=True):              # the same bar as inside a house: it stays on screen while the page scrolls
        with st.container(key="pl_nav", horizontal=True, gap=None):
            for k, t in VIEWS.items():
                if k == "log" and not (ED.person() or ED.people()):    # nobody can sign in here, so nobody could open it
                    continue
                st.button(t, key=f"lpv_{k}", type="primary" if k == v else "secondary", on_click=_view, args=(k,))
        html('<span class="pl-fold-all">Minimise all</span>')
        html(T.BRAND)
        with st.container(key="pl_find"):
            import search as SR
            SR.bar()
    try:
        W.prewarm(W.load_feeds())     # quotes and headlines start downloading before they are asked for
    except Exception:
        pass
    if v == "houses":
        html('<div class="lp-h">Who do you want to reach today?</div>')
        SR.box("lp_search")
        if who.lookup("home"):
            return
        wait = len([k for k in _AMCS if k not in PC.PROVIDERS])
        show = st.segmented_control("Houses", ["All", f"With data ({len(PC.PROVIDERS)})", f"No data yet ({wait})"], default="All", key="lp_which", label_visibility="collapsed") or "All"
        if show.startswith("No data"):
            waiting_houses(every=True)
        else:
            for row in _rows(by_size()):                    # three cards a row, never squeezed into one line
                for col, key in zip(st.columns(PER_ROW, gap="medium"), row):
                    with col:
                        _house_card(key)
            if show == "All":
                waiting_houses()
    elif v == "call":
        if not who.lookup("call"):
            import morning
            morning.panel()
            who.best_today()
    elif v == "ask":
        import ask
        ask.page()
    elif v == "managers":
        import brief
        brief.panel()
        who.managers()
    elif v == "navs":
        import navview
        navview.page()
    elif v == "results":
        import season
        season.season(by_size)
    elif v == "log":
        import calllog
        calllog.page()
    elif v == "changes":
        import deals
        deals.show()
        who.changes()
    elif v == "history":
        import pastview
        pastview.page()
    elif v == "markets":
        market_board()
        macro_news()
    elif v == "impact":
        import impact
        impact.page()
    else:
        desk()
