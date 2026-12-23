"""PL Capital Dashboard: provider landing page and the SBI Life view.

Everything shown for SBI Life comes from data/sbi/timeseries.sqlite, which scripts/refresh.py builds from
SBI Life's public monthly ULIP newsletters. No number is estimated: what a newsletter does not disclose is
shown as n/a, and the newsletters disclose only each fund's top 10 holdings (the rest is one 'Others' line),
so nothing here is a true over/underweight against an index.

State is isolated per provider: every session key here starts with 'sbi_', every cache is keyed on the SBI
database file, and the ICICI code in app.py never imports this module except to draw the landing page.
"""
import os
import sqlite3

import pandas as pd
import plotly.graph_objects as pgo
import streamlit as st

from providers import PROVIDERS
from providers import sbi_life as SL
from ui import components as C
from ui import theme as T

ss = st.session_state
SBI_BLUE, SBI_RED, ICICI_RED, ICICI_BLUE = "#003DA5", "#CC0000", "#B02A2F", "#004A80"
BENCH_GREY = "#7B7266"
DEFAULT_CLASSES = ["Pure Equity", "Hybrid"]
ALL_CLASSES = ["Pure Equity", "Hybrid", "Debt", "Money Market", "Other", "Unclassified"]
PERIODS = [("1m", "1M"), ("6m", "6M"), ("1y", "1Y"), ("2y", "2Y"), ("3y", "3Y"), ("4y", "4Y"), ("5y", "5Y"), ("si", "Since launch")]
DEFS = {
    "excess": "Excess return = fund return minus benchmark return for the same period, in percentage points, "
              "both as printed in the newsletter (1Y and under absolute, longer periods CAGR).",
    "mom": "Month-on-month change = this month's disclosed weight minus last month's disclosed weight (pp). "
           "A name that enters or leaves the top 10 has no disclosed weight on the other side, so it is marked "
           "'new in top 10' / 'left top 10' rather than given a number.",
    "band": "Mandate position = where the actual allocation sits inside the fund's own min-max band: 0% = at the "
            "minimum, 100% = at the maximum. Outside the band is flagged.",
    "conc": "Top-10 concentration = sum of the ten disclosed equity weights, excluding SBI Group equity, as a share "
            "of the fund's equity allocation. 'Others' is everything the newsletter does not name.",
    "caveat": "Top 10 disclosed; Others aggregated. The newsletter names only each fund's ten largest holdings per "
              "asset class, so there is no full portfolio and no true over/underweight against the benchmark.",
}


def html(s):
    st.markdown(s, unsafe_allow_html=True)


# Page tint per house, light enough that charts and tables keep their own colours
TINT = {"icici": ("#FCE3D2", "#FFF6EF"),   # orange -> white
        "sbi": ("#E7DDF7", "#F7F3FD"),     # purple -> white
        "invesco": ("#ECE6F5", "#FFFFFF")}  # soft purple -> white


def accent_css(provider):
    """Light theme stays; only the accent tokens change per provider."""
    a = PROVIDERS[provider]["accent"]
    html(f"""<style>
    :root {{ --pv-1:{a[0]}; --pv-2:{a[1]}; --pv-3:{a[2] if len(a) > 2 else '#FFFFFF'}; }}
    .pv-bar {{ height:4px; border-radius:2px; margin:-6px 0 14px;
               background:linear-gradient(90deg,var(--pv-1) 0 70%,var(--pv-2) 70% 100%); }}
    .pv-why {{ margin:0 0 16px; padding:12px 16px; border-radius:10px; background:rgba(255,255,255,.75);
               border:1px solid rgba(31,27,22,.08); border-left:4px solid var(--pv-1); font-size:14px; line-height:1.5; }}
    .pv-chip {{ display:inline-block; padding:2px 10px; border-radius:999px; font-size:12px; font-weight:600;
                color:#fff; background:var(--pv-1); letter-spacing:.3px; }}
    .pv-card {{ border:1px solid rgba(31,27,22,.10); border-top:4px solid var(--c1); border-radius:14px;
                padding:22px 24px; background:#FDFBF7; min-height:190px; }}
    .pv-card h3 {{ margin:0 0 6px; font-family:'Fraunces',Georgia,serif; font-size:26px; color:#1F1B16; }}
    .pv-card p {{ margin:0; color:#5A6270; font-size:14px; line-height:1.5; }}
    .pv-card .sw span {{ display:inline-block; width:18px; height:18px; border-radius:4px; margin:12px 6px 0 0;
                         border:1px solid rgba(31,27,22,.12); }}
    .warnbox {{ border-left:3px solid var(--pv-2); background:rgba(204,0,0,.04); padding:8px 12px;
                border-radius:6px; font-size:13px; color:#5A2A2A; margin:6px 0; }}
    .flag {{ display:inline-block; font-size:11px; font-weight:700; padding:1px 7px; border-radius:999px;
             background:rgba(204,0,0,.10); color:#9B1C1C; margin-left:6px; }}
    .flag.info {{ background:rgba(0,61,165,.10); color:var(--pv-1); }}
    .mgr-card {{ border:1px solid rgba(31,27,22,.10); border-left:4px solid var(--pv-1); border-radius:10px;
                 padding:12px 14px; background:#FDFBF7; height:100%; }}
    .mgr-card .n {{ font-weight:700; color:#1F1B16; }} .mgr-card .s {{ font-size:12.5px; color:#5A6270; margin-top:4px; }}
    div.st-key-land_icici .stButton button, div.st-key-land_icici button[kind] {{ background:{ICICI_RED} !important; border-color:{ICICI_RED} !important; color:#fff !important; }}
    div.st-key-land_sbi .stButton button, div.st-key-land_sbi button[kind] {{ background:{SBI_BLUE} !important; border-color:{SBI_BLUE} !important; color:#fff !important; }}
    .defn {{ font-size:12.5px; color:#5A6270; margin:2px 0 10px; }}
    html body .stApp, html body [data-testid="stAppViewContainer"] {{
        background: linear-gradient(180deg, {TINT.get(provider, ("#F1F3F8", "#FFFFFF"))[0]} 0%, {TINT.get(provider, ("#F1F3F8", "#FFFFFF"))[1]} 38%, #FFFFFF 100%) fixed !important; }}
    html body [data-testid="stSidebar"] {{
        background: linear-gradient(180deg, {TINT.get(provider, ("#F1F3F8", "#FFFFFF"))[0]} 0%, #FFFFFF 70%) !important; }}
    </style>""")
    house_band_css(provider)


def _mix(hex_, w):
    """hex_ mixed with white: w=0 white, w=1 the colour."""
    h = hex_.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "#" + "".join(f"{round(255 - (255 - c) * w):02X}" for c in (r, g, b))


def house_band_css(provider):
    """Inside a house, the same colours as its card on the home page: the header band in the card's gradient
    (white tabs and brand on it), primary buttons and the page tint from the same accent."""
    try:
        from landing import ACCENT
        c1, c2, _ = ACCENT[provider]
    except Exception:
        return
    html(f"""<style>
    html body div.st-key-pl_head {{ background: linear-gradient(100deg, {c1} 0%, {c2} 100%) !important; border-bottom: 0 !important;
                       box-shadow: 0 6px 18px -10px {c1}; }}
    html body .st-key-pl_head .pl-brand, html body .st-key-pl_head .pl-brand .sub, .st-key-pl_head .pl-brand .sep,
    .st-key-pl_head .pl-brand span {{ color: #FFFFFF !important; }}
    html body div.st-key-pl_head div.st-key-pl_nav button p {{ color: rgba(255,255,255,.80) !important; }}
    html body div.st-key-pl_head div.st-key-pl_nav button:hover p, html body div.st-key-pl_head div.st-key-pl_nav button[data-testid="stBaseButton-primary"] p {{ color: #FFFFFF !important; }}
    html body div.st-key-pl_head div.st-key-pl_nav button {{ background: transparent !important; border-bottom: 3px solid transparent !important; }}
    html body div.st-key-pl_head div.st-key-pl_nav button:hover {{ border-bottom-color: rgba(255,255,255,.45) !important; }}
    html body div.st-key-pl_head div.st-key-pl_nav button[data-testid="stBaseButton-primary"] {{ border-bottom-color: #FFFFFF !important; }}
    html body div.st-key-pl_head div.st-key-pl_nav button[data-testid="stBaseButton-primary"] p {{ font-weight: 700 !important; }}
    [data-testid="stMain"] .stButton button[data-testid="stBaseButton-primary"]:not(.st-key-pl_nav button) {{
        background: linear-gradient(90deg, {c1}, {c2}) !important; border-color: {c1} !important; color: #fff !important; }}
    [data-testid="stMain"] .stButton button[data-testid="stBaseButton-primary"] p {{ color: #fff !important; }}
    .st-key-pl_nav .stButton button[data-testid="stBaseButton-primary"] {{ background: transparent !important; }}
    [data-baseweb="tab-highlight"] {{ background-color: {c1} !important; }}
    [data-baseweb="tab"][aria-selected="true"] p {{ color: {c1} !important; }}
    .pv-bar {{ background: linear-gradient(90deg, {c1}, {c2}) !important; }}
    html body .stApp, html body [data-testid="stAppViewContainer"] {{
        background: linear-gradient(180deg, {_mix(c1, .13)} 0%, {_mix(c1, .05)} 36%, #FFFFFF 100%) fixed !important; }}
    html body [data-testid="stSidebar"] {{ background: linear-gradient(180deg, {_mix(c1, .16)} 0%, #FFFFFF 72%) !important; }}
    </style>""")


# ------------------------------------------------------------------ landing
def landing():
    accent_css("sbi")
    html('<p class="pl-brand">PL Capital<span class="sep">/</span><span class="sub">Institutional Sales</span></p>')
    html(C.page_header("PL Capital", "Dashboard", "Choose a fund house. Each one has its own data, filters and history."))
    cols = st.columns(2, gap="large")
    blurbs = {
        "icici": ("ICICI Prudential Life", [ICICI_RED, ICICI_BLUE, "#EEEFE2", "#CFDAE5", "#E06336"],
                  "Full holdings by fund manager, trades net of price moves, PL coverage calls, X-Ray, valuation."),
        "sbi": ("SBI Life", [SBI_BLUE, SBI_RED, "#FFFFFF"],
                "Every ULIP fund from SBI Life's monthly newsletters: top 10 holdings, sectors, asset mix vs "
                "mandate, returns vs benchmark, managers, products. Snapshot or full history."),
    }
    for col, (key, (name, sw, text)) in zip(cols, blurbs.items()):
        with col:
            html(f'<div class="pv-card" style="--c1:{sw[0]}"><h3>{name}</h3><p>{text}</p>'
                 f'<div class="sw">{"".join(f"<span style=background:{c}></span>" for c in sw)}</div></div>')
            st.button(f"Open {name} →", key=f"land_{key}", type="primary", width="stretch",
                      on_click=_set_provider, args=(key,))


def _set_provider(key):
    ss["provider"] = key
    st.query_params.clear()
    st.query_params["provider"] = key


def switch_button(where=st.sidebar):
    where.button("⇄ Switch fund house", key=f"switch_{ss.get('provider', 'x')}", on_click=_to_landing,
                 width="stretch")


def _to_landing():
    ss.pop("provider", None)
    st.query_params.clear()
    st.query_params["provider"] = "home"


# ------------------------------------------------------------------ data
def _db_stamp():
    p = SL.db_path()
    if not os.path.exists(p) and SL.months_on_disk():
        try:  # a fresh clone has the normalized JSON but not the database (git-ignored); build it once
            SL.rebuild_sql()
        except Exception:
            return 0
    return os.path.getmtime(p) if os.path.exists(p) else 0


@st.cache_data(show_spinner="Loading SBI Life data…")
def load(stamp):
    """All months, all tables. Keyed on the database file's mtime: a refresh invalidates it."""
    if not stamp:
        return None
    con = sqlite3.connect(SL.db_path())
    try:
        out = {t: pd.read_sql(f"SELECT * FROM {t}", con)
               for t in ("fund_month", "asset_mix", "returns", "holdings", "sectors", "managers", "products")}
    finally:
        con.close()
    fm = out["fund_month"]
    fm["date"] = pd.to_datetime(fm["month"] + "-01")
    # a fund keeps its latest name and class across months (SFIN is the identity)
    last = fm.sort_values("month").groupby("sfin").tail(1).set_index("sfin")
    fm["name"] = fm["sfin"].map(last["fund_name"])
    fm["cls_now"] = fm["sfin"].map(last["classification"])
    out["latest_month"] = fm["month"].max()
    out["active"] = set(fm.loc[fm["month"] == out["latest_month"], "sfin"])
    return out


@st.cache_data(show_spinner=False)
def warnings_for(month, stamp):
    p = os.path.join(SL.ROOT, "warnings", f"{month}.log")
    return open(p, encoding="utf-8").read().splitlines() if os.path.exists(p) else []


@st.cache_data(show_spinner=False)
def sources(stamp):
    p = os.path.join(SL.ROOT, "sources.json")
    return pd.read_json(p) if os.path.exists(p) else pd.DataFrame()


def ret_table(d, month):
    r = d["returns"][d["returns"]["month"] == month]
    return r.pivot_table(index=["sfin", "period"], columns="side", values="value", aggfunc="first").reset_index()


def month_label(m):
    return pd.Timestamp(m + "-01").strftime("%b %Y")


# ------------------------------------------------------------------ page
def render():
    accent_css("sbi")
    d = load(_db_stamp())
    with st.sidebar:
        html('<p class="pl-brand">PL Capital<span class="sep">/</span><span class="sub">Institutional Sales</span></p>')
        html('<span class="pv-chip">SBI Life</span>')
        st.button("← SBI Life dashboard", key="sbi_back", type="primary", width="stretch",
                  on_click=lambda: st.query_params.pop("page", None))
        switch_button(st)
    import search as SR
    SR.bar()
    if d is None or d["fund_month"].empty:
        html(C.page_header("SBI Life", "newsletter archive", "No data yet."))
        st.info("Run `py scripts/refresh.py --provider sbi --backfill` to download and parse the newsletters.")
        return
    fm_all = d["fund_month"]
    months = sorted(fm_all["month"].unique())
    latest = d["latest_month"]

    html(C.page_header("SBI Life", "newsletter archive",
                       f"{len(months)} monthly newsletters on file, {month_label(months[0])} to {month_label(latest)} · "
                       "source: sbilife.co.in ULIP newsletters"))
    html('<div class="pv-bar"></div>')
    html('<div class="pv-why"><b>What this page is for.</b> The dashboard tracks SBI Life\'s equity funds stock by stock '
         'from SBI\'s monthly portfolio PDFs. This archive is the other SBI source: the monthly ULIP newsletter, which '
         'covers <i>every</i> SBI Life fund (equity, hybrid, debt) back to 2010 with its returns against benchmark, '
         'asset mix, top 10 holdings and named managers. Use it to answer "how has this fund done, who runs it, '
         'and which products can invest in it" before a call. Filters below; charts first, full tables after.</div>')
    C.SEC_N[0] = 0

    # ---- controls (all keys sbi_*)
    c1, c2, c3 = st.columns([2.2, 1.3, 2.5], gap="medium")
    with c1:
        view = st.segmented_control("View", [f"Latest Snapshot ({month_label(latest)})", "Full Historical Track"],
                                    key="sbi_view", default=f"Latest Snapshot ({month_label(latest)})")
    hist = (view or "").startswith("Full")
    with c2:
        month = st.selectbox("Month", months[::-1], index=0, key="sbi_month", format_func=month_label,
                             disabled=not hist, help="The snapshot view always shows the latest newsletter.")
    month = month if hist else latest
    prods = d["products"][d["products"]["month"] == month].drop_duplicates("uin")
    with c3:
        prod = st.selectbox("Product (UIN)", ["All products"] + [f"{r.product} · {r.uin}" for r in prods.itertuples()],
                            key="sbi_product", help="Type to search. Shows only the funds this product can invest in.")
    c4, c5, c6 = st.columns([2.2, 1.6, 2.2], gap="medium")
    with c4:
        classes = st.multiselect("Fund type", ALL_CLASSES, default=DEFAULT_CLASSES, key="sbi_classes",
                                 help=SL.CLASS_RULES)
    with c5:
        status = st.multiselect("Status", ["Open to new business", "Closed to new business (existing policies only)"],
                                key="sbi_status", placeholder="Open and closed")
    mgr_all = sorted(d["managers"][d["managers"]["month"] == month]["name"].unique())
    with c6:
        mgr = st.multiselect("Fund manager", mgr_all, key="sbi_mgr", placeholder="All managers")

    fm = fm_all[fm_all["month"] == month].copy()
    if prod != "All products":
        uin = prod.split(" · ")[-1]
        fm = fm[fm["sfin"].isin(d["products"][(d["products"]["month"] == month) & (d["products"]["uin"] == uin)]["sfin"])]
    fm = fm[fm["classification"].isin(classes)] if classes else fm
    if status:
        fm = fm[fm["status"].isin(status)]
    if mgr:
        keep = d["managers"][(d["managers"]["month"] == month) & d["managers"]["name"].isin(mgr)]["sfin"]
        fm = fm[fm["sfin"].isin(keep)]
    rt = ret_table(d, month)

    summary(d, fm, rt, month)
    picture(d, fm_all, fm, rt, month)
    universe(d, fm, rt, month)
    if fm.empty:
        return
    pick = fund_picker(fm)
    detail(d, pick, month, rt)
    if hist:
        history(d, pick, fm)
    managers_view(d, month, fm)
    product_matrix(d, month)
    data_tab(d, month)


def _r(rt, sfin, per, side):
    x = rt[(rt["sfin"] == sfin) & (rt["period"] == per)]
    return x[side].iloc[0] if len(x) and side in x and pd.notna(x[side].iloc[0]) else None


def summary(d, fm, rt, month):
    html(C.section("Sales-head summary", f"{month_label(month)} · the filtered funds"))
    if fm.empty:
        st.info("No fund matches these filters.")
        return
    aum = fm["aum_cr"].sum()
    eq_aum = (fm["aum_cr"] * fm["equity_pct"].fillna(0) / 100).sum()
    beat = [(r.sfin, _r(rt, r.sfin, "1y", "fund"), _r(rt, r.sfin, "1y", "benchmark")) for r in fm.itertuples()]
    beat = [(s, f - b) for s, f, b in beat if f is not None and b is not None]
    n_beat = sum(x > 0 for _, x in beat)
    nm = d["managers"][(d["managers"]["month"] == month) & d["managers"]["sfin"].isin(fm["sfin"])]["name"].nunique()
    best = max(beat, key=lambda x: x[1]) if beat else None
    name = dict(zip(fm["sfin"], fm["fund_name"]))
    out_band = d["asset_mix"][(d["asset_mix"]["month"] == month) & d["asset_mix"]["sfin"].isin(fm["sfin"])]
    out_band = out_band[(out_band["actual"] < out_band["min"] - 0.01) | (out_band["actual"] > out_band["max"] + 0.01)]
    cards = [
        C.kpi("AUM in view", C.cr(aum), f"{len(fm)} funds · equity part {C.cr(eq_aum)}", small=True),
        C.kpi("Beat benchmark, 1Y", f"{n_beat} of {len(beat)}", "funds with a benchmark and a 1Y figure",
              cls="up" if beat and n_beat * 2 >= len(beat) else "dn"),
        C.kpi("Best 1Y excess", C.pp(best[1], 2) if best else "n/a",
              C.esc(name.get(best[0], "")) if best else "", cls="up" if best and best[1] > 0 else ""),
        C.kpi("Fund managers", str(nm), "named in these funds' pages"),
        C.kpi("Outside mandate band", str(len(out_band)), ", ".join(C.esc(name.get(s, s)) for s in out_band["sfin"].unique()[:3])
              or "every allocation inside its band", cls="dn" if len(out_band) else ""),
    ]
    html(C.kpi_row(cards))
    html(f'<p class="defn">{C.esc(DEFS["excess"])} {C.esc(DEFS["band"])}</p>')


def picture(d, fm_all, fm, rt, month):
    """The filtered funds at a glance: who beat their benchmark over 1 year, and how assets moved over time."""
    if fm.empty:
        return
    html(C.section("At a glance", f"{month_label(month)} · the filtered funds · percentage points (pp) vs each fund's own benchmark"))
    c1, c2 = st.columns([1, 1], gap="large")
    with c1:
        rows = [(r.fund_name, _r(rt, r.sfin, "1y", "fund"), _r(rt, r.sfin, "1y", "benchmark")) for r in fm.itertuples()]
        rows = sorted([(n, f - b, f, b) for n, f, b in rows if f is not None and b is not None], key=lambda x: x[1])
        if rows:
            fig = pgo.Figure(pgo.Bar(y=[r[0] for r in rows], x=[r[1] for r in rows], orientation="h",
                                     marker_color=[T.GREEN if r[1] >= 0 else T.RED for r in rows], marker_line_width=0,
                                     text=[f"{r[1]:+.1f} pp" for r in rows], textposition="outside", cliponaxis=False,
                                     customdata=[[r[2], r[3]] for r in rows],
                                     hovertemplate="%{y}<br>fund %{customdata[0]:.2f}% vs benchmark %{customdata[1]:.2f}%"
                                                   "<extra></extra>"))
            lim = max(abs(r[1]) for r in rows) * 1.4 or 1
            fig.update_xaxes(range=[-lim, lim], showticklabels=False)
            fig.update_yaxes(automargin=True, tickfont=dict(size=11))
            T.zero_line(T.polish(fig, height=28 * len(rows) + 90, legend=False,
                                 title=f"1-year return minus benchmark · {sum(r[1] > 0 for r in rows)} of {len(rows)} ahead"), "x")
            st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG, key="sbi_pic_excess")
        else:
            st.caption("No 1-year figures for these funds this month.")
    with c2:
        top = fm.sort_values("aum_cr", ascending=False)["sfin"].head(8).tolist()
        h = fm_all[fm_all["sfin"].isin(top)].copy()
        h["when"] = pd.to_datetime(h["month"] + "-01")
        fig = pgo.Figure()
        for sfin in top:
            g = h[h["sfin"] == sfin].sort_values("when")
            if len(g):
                fig.add_trace(pgo.Scatter(x=g["when"], y=g["aum_cr"], mode="lines", name=g["fund_name"].iloc[-1],
                                          hovertemplate="%{x|%b %Y}: ₹%{y:,.0f} cr<extra>%{fullData.name}</extra>"))
        fig.update_yaxes(title="₹ crore")
        T.polish(fig, height=420, title=f"Assets over time · the {len(top)} largest funds in view")
        st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG, key="sbi_pic_aum")


def universe(d, fm, rt, month):
    html(C.section("Fund universe", "every fund in the filters · click a column to sort"))
    rows = []
    for r in fm.sort_values("aum_cr", ascending=False).itertuples():
        f1, b1 = _r(rt, r.sfin, "1y", "fund"), _r(rt, r.sfin, "1y", "benchmark")
        f3, b3 = _r(rt, r.sfin, "3y", "fund"), _r(rt, r.sfin, "3y", "benchmark")
        rows.append({"Fund": r.fund_name, "Type": r.classification, "Status": r.status.split(" (")[0],
                     "AUM ₹ cr": r.aum_cr, "NAV": r.nav, "Equity %": r.equity_pct,
                     "1Y %": f1, "1Y BM %": b1, "1Y excess pp": (f1 - b1) if None not in (f1, b1) else None,
                     "3Y % CAGR": f3, "3Y excess pp": (f3 - b3) if None not in (f3, b3) else None,
                     "Top-10 equity %": r.top10_equity_pct, "Managers": r.managers, "Benchmark": r.benchmark,
                     "Launched": r.launch_date, "SFIN": r.sfin})
    df = pd.DataFrame(rows)
    st.dataframe(df, hide_index=True, width="stretch", height=min(38 * (len(df) + 1), 520),
                 column_config={
                     "AUM ₹ cr": st.column_config.NumberColumn(format="%,.0f"),
                     "NAV": st.column_config.NumberColumn(format="%.4f"),
                     **{c: st.column_config.NumberColumn(format="%.2f") for c in
                        ["Equity %", "1Y %", "1Y BM %", "1Y excess pp", "3Y % CAGR", "3Y excess pp", "Top-10 equity %"]},
                 })


def fund_picker(fm):
    opts = fm.sort_values("aum_cr", ascending=False)["sfin"].tolist()
    names = dict(zip(fm["sfin"], fm["fund_name"]))
    if ss.get("sbi_fund") not in opts:
        ss["sbi_fund"] = opts[0]
    return st.selectbox("Fund", opts, key="sbi_fund", format_func=lambda s: f"{names[s]} · {s}",
                        help="Type to search by name or SFIN.")


def _prev_month(d, sfin, month):
    ms = sorted(d["fund_month"][(d["fund_month"]["sfin"] == sfin) & (d["fund_month"]["month"] < month)]["month"])
    return ms[-1] if ms else None


def detail(d, sfin, month, rt):
    f = d["fund_month"][(d["fund_month"]["sfin"] == sfin) & (d["fund_month"]["month"] == month)].iloc[0]
    html(C.section(f["fund_name"], f"{f['classification']} · {f['status']} · as on {f['as_of'] or month}"))
    w = [x for x in warnings_for(month, _db_stamp()) if f" {f['fund_name']}:" in x]
    for x in w:
        if "NA in the PDF" not in x:
            html(f'<div class="warnbox">⚠ {C.esc(x)}</div>')
    na = [x for x in w if "NA in the PDF" in x]
    if na:
        html(f'<div class="warnbox">{len(na)} return figures are NA in the newsletter (usually the fund is younger '
             f'than the period) and are shown as n/a.</div>')
    html(C.kpi_row([
        C.kpi("AUM", C.cr(f["aum_cr"]), f"NAV {f['nav']:.4f}" if pd.notna(f["nav"]) else "NAV n/a"),
        C.kpi("Benchmark", C.esc(f["benchmark"] or "n/a"), f"risk: {C.esc(f['risk_profile'] or 'n/a')}", small=True),
        C.kpi("Launched", C.esc(f["launch_date"] or "n/a"), f"SFIN {C.esc(sfin)}", small=True),
        C.kpi("Modified duration", f"{f['modified_duration']:.2f}" if pd.notna(f["modified_duration"]) else "n/a",
              "years, debt part"),
        C.kpi("Top-10 concentration",
              C.pct(f["top10_equity_pct"] / f["equity_pct"] * 100, 1) if f["equity_pct"] and pd.notna(f["top10_equity_pct"]) else "n/a",
              "of equity in the 10 named stocks"),
    ]))

    # managers side by side
    mg = d["managers"][(d["managers"]["sfin"] == sfin) & (d["managers"]["month"] == month)]
    ten = d["managers"][d["managers"]["sfin"] == sfin].groupby("name")["month"].agg(["min", "max", "count"])
    if len(mg):
        cols = st.columns(max(1, len(mg)))
        for col, m in zip(cols, mg.itertuples()):
            t = ten.loc[m.name] if m.name in ten.index else None
            col.markdown(f'<div class="mgr-card"><div class="n">{C.esc(m.name)}</div>'
                         f'<div class="s">{C.esc(m.attribution)}</div>'
                         f'<div class="s">Manages {m.equity_funds} equity · {m.debt_funds} debt · {m.balanced_funds} balanced funds</div>'
                         + (f'<div class="s">On this fund in the newsletters: {month_label(t["min"])} → {month_label(t["max"])} '
                            f'({t["count"]} issue{"s" if t["count"] != 1 else ""})</div>' if t is not None else "")
                         + '</div>', unsafe_allow_html=True)
        html('<div style="height:18px"></div>')

    a, b = st.columns(2, gap="large")
    with a:
        mix = d["asset_mix"][(d["asset_mix"]["sfin"] == sfin) & (d["asset_mix"]["month"] == month)]
        if len(mix):
            fig = pgo.Figure()
            fig.add_bar(y=mix["asset"], x=mix["max"] - mix["min"], base=mix["min"], orientation="h", name="Mandate band",
                        marker=dict(color="rgba(0,61,165,.14)", line_width=0), hoverinfo="skip")
            fig.add_scatter(y=mix["asset"], x=mix["actual"], mode="markers+text", name="Actual",
                            marker=dict(size=14, color=[SBI_BLUE if lo - .01 <= x <= hi + .01 else SBI_RED
                                                        for x, lo, hi in zip(mix["actual"], mix["min"], mix["max"])],
                                        symbol="diamond"),
                            text=["" if pd.isna(x) else f"{x:.2f}%" for x in mix["actual"]], textposition="middle right", cliponaxis=False,
                            textfont=dict(size=12, color="#1F1B16"),
                            hovertemplate="%{y}: %{x:.2f}%<extra></extra>")
            fig.update_xaxes(range=[-3, 112], ticksuffix="%")
            T.polish(fig, height=110 + 48 * len(mix), title="Asset mix vs mandate")
            st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG, key="sbi_mix")
            html(f'<p class="defn">{C.esc(DEFS["band"])}</p>')
    with b:
        rr = rt[rt["sfin"] == sfin].set_index("period")
        per = [(k, lab) for k, lab in PERIODS if k in rr.index]
        if per:
            fig = pgo.Figure()
            fig.add_bar(x=[lab for _, lab in per], y=[rr.loc[k].get("fund") for k, _ in per], name="Fund",
                        marker_color=SBI_BLUE, texttemplate="%{y:.2f}", textposition="outside")
            if "benchmark" in rr:
                fig.add_bar(x=[lab for _, lab in per], y=[rr.loc[k].get("benchmark") for k, _ in per], name="Benchmark",
                            marker_color="rgba(123,114,102,.55)", texttemplate="%{y:.2f}", textposition="outside")
            fig.update_yaxes(ticksuffix="%")
            T.polish(fig, height=330, title="Returns vs benchmark")
            T.zero_line(fig, "y")
            st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG, key="sbi_ret")
            html('<p class="defn">1M to 1Y absolute, 2Y and longer CAGR, as printed. Blank = NA in the newsletter.</p>')

    # holdings with MoM change
    html(f'<div class="warnbox" style="border-color:{SBI_BLUE};background:rgba(0,61,165,.04);color:#1F2A44">'
         f'{C.esc(DEFS["caveat"])}</div>')
    pm = _prev_month(d, sfin, month)
    h = d["holdings"][(d["holdings"]["sfin"] == sfin) & (d["holdings"]["month"] == month)]
    hp = d["holdings"][(d["holdings"]["sfin"] == sfin) & (d["holdings"]["month"] == pm)] if pm else h.iloc[0:0]
    a, b = st.columns([3, 2], gap="large")
    with a:
        for sec, label in [("equity", "Equity, top 10"), ("corporate_debt", "Corporate debt, top 10"),
                           ("gsec", "Government securities, top 10"), ("mutual_fund", "Mutual funds")]:
            x = h[h["section"] == sec].copy()
            if x.empty:
                continue
            prev = hp[(hp["section"] == sec)].set_index("name")["weight"]
            def chg(r):
                if r["name"] in ("Others", "Total") or pm is None:
                    return ""
                if r["name"] in prev.index and pd.notna(prev[r["name"]]) and pd.notna(r["weight"]):
                    return C.pp(r["weight"] - prev[r["name"]], 2)
                return "new in top 10"
            x["chg"] = x.apply(chg, axis=1)
            x["flagtxt"] = x["flag"].map({"sbi_related_party_equity": '<span class="flag">SBI Group · related party · excluded</span>',
                                          "sbi_group_mf_or_debt": '<span class="flag info">SBI Group</span>'}).fillna("")
            html(f'<p class="rail-k">{label}</p>')
            html(C.lux_table(x, [("Holding", "name"), ("#", "rank"), ("% of AUM", "weight"),
                                 (f"vs {month_label(pm)}" if pm else "MoM", "chg")],
                             fmt={"rank": lambda v, r: "" if pd.isna(v) else str(int(v)),
                                  "name": lambda v, r: (f"<b>{C.esc(v)}</b>" if v in ("Others", "Total") else C.esc(v)) + r["flagtxt"],
                                  "weight": lambda v, r: C.pct(v, 2) if pd.notna(v) else "unreadable in PDF",
                                  "chg": lambda v, r: C.esc(v)}))
            left = [n for n in prev.index if n not in set(x["name"]) and n not in ("Others", "Total")]
            if left:
                html(f'<p class="defn">Left the top 10 since {month_label(pm)}: {C.esc(", ".join(left))}</p>')
        mm = d["fund_month"][(d["fund_month"]["sfin"] == sfin) & (d["fund_month"]["month"] == month)]["mm_pct"].iloc[0]
        if pd.notna(mm):
            html(f'<p class="defn">Money market: {mm:.2f}% of AUM.</p>')
        html(f'<p class="defn">{C.esc(DEFS["mom"])}</p>')
    with b:
        s = d["sectors"][(d["sectors"]["sfin"] == sfin) & (d["sectors"]["month"] == month)]
        if len(s):
            sp = d["sectors"][(d["sectors"]["sfin"] == sfin) & (d["sectors"]["month"] == pm)].set_index("sector")["weight"] if pm else pd.Series(dtype=float)
            # horizontal bars draw bottom-up: 'Others' first so it sits at the bottom, largest sector on top
            s = s.assign(o=s["sector"].eq("Others")).sort_values(["o", "weight"], ascending=[False, True])
            fig = pgo.Figure(pgo.Bar(y=s["sector"], x=s["weight"], orientation="h",
                                     marker_color=["rgba(123,114,102,.45)" if o else SBI_BLUE for o in s["o"]],
                                     text=[f"{w:.2f}%" + (f"  ({C.pp(w - sp[n], 2)})" if n in sp.index else "")
                                           for n, w in zip(s["sector"], s["weight"])],
                                     textposition="outside", cliponaxis=False,
                                     hovertemplate="%{y}: %{x:.2f}%<extra></extra>"))
            fig.update_xaxes(showticklabels=False, range=[0, s["weight"].max() * 1.7])
            fig.update_yaxes(tickfont=dict(size=11))
            T.polish(fig, height=90 + 30 * len(s), legend=False, title="Top 10 industry sectors")
            st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG, key="sbi_sec")
            if pm:
                html(f'<p class="defn">Brackets: change vs {month_label(pm)} in pp. Sector names are SBI Life\'s own '
                     '(NIC industry codes), as printed.</p>')


def history(d, sfin, fm_now):
    html(C.section("Historical track", "month by month from every newsletter on file · gaps are months not published or not readable"))
    fh = d["fund_month"][d["fund_month"]["sfin"] == sfin].sort_values("month")
    if len(fh) < 2:
        st.info("Only one month on file for this fund.")
        return
    rets = d["returns"][(d["returns"]["sfin"] == sfin)].pivot_table(index=["month", "period"], columns="side",
                                                                     values="value", aggfunc="first").reset_index()
    a, b = st.columns(2, gap="large")
    with a:
        fig = pgo.Figure()
        fig.add_scatter(x=fh["date"], y=fh["aum_cr"], name="AUM ₹ cr", mode="lines", line=dict(color=SBI_BLUE, width=2.5))
        fig.add_scatter(x=fh["date"], y=fh["nav"], name="NAV", mode="lines", yaxis="y2", line=dict(color=SBI_RED, width=1.8))
        fig.update_layout(yaxis2=dict(overlaying="y", side="right", showgrid=False))
        T.polish(fig, height=340, title="AUM and NAV")
        st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG, key="sbi_h_aum")
    with b:
        r1 = rets[rets["period"] == "1y"].merge(fh[["month", "date"]], on="month")
        if len(r1):
            fig = pgo.Figure()
            fig.add_scatter(x=r1["date"], y=r1.get("fund"), name="Fund 1Y", mode="lines+markers", line=dict(color=SBI_BLUE, width=2.5))
            if "benchmark" in r1:
                fig.add_scatter(x=r1["date"], y=r1["benchmark"], name="Benchmark 1Y", mode="lines",
                                line=dict(color=BENCH_GREY, width=2, dash="dot"))
                ex = r1["fund"] - r1["benchmark"]
                fig.add_bar(x=r1["date"], y=ex, name="Excess pp", marker_color=[SBI_BLUE if v >= 0 else SBI_RED for v in ex.fillna(0)],
                            opacity=.35)
            fig.update_yaxes(ticksuffix="%")
            T.polish(fig, height=340, title="Rolling 1-year return vs benchmark")
            st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG, key="sbi_h_ret")
    mix = d["asset_mix"][(d["asset_mix"]["sfin"] == sfin)].merge(fh[["month", "date"]], on="month")
    eq = mix[mix["asset"].str.lower().str.startswith("equity")]
    if len(eq):
        fig = pgo.Figure()
        fig.add_scatter(x=eq["date"], y=eq["max"], mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip")
        fig.add_scatter(x=eq["date"], y=eq["min"], mode="lines", line=dict(width=0), fill="tonexty",
                        fillcolor="rgba(0,61,165,.10)", name="Mandate band", hoverinfo="skip")
        fig.add_scatter(x=eq["date"], y=eq["actual"], mode="lines+markers", name="Equity actual", line=dict(color=SBI_BLUE, width=2.5))
        fig.update_yaxes(ticksuffix="%")
        T.polish(fig, height=300, title="Equity allocation inside its mandate")
        st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG, key="sbi_h_mix")
    # top-10 names over time, as a heatmap; blank = not in the disclosed top 10 that month
    h = d["holdings"][(d["holdings"]["sfin"] == sfin) & (d["holdings"]["section"] == "equity") & d["holdings"]["rank"].notna()]
    if len(h):
        pv = h.pivot_table(index="name", columns="month", values="weight", aggfunc="first")
        pv = pv.loc[pv.notna().sum(axis=1).sort_values(ascending=False).index[:30]]
        pv = pv.reindex(columns=sorted(pv.columns))
        fig = pgo.Figure(pgo.Heatmap(z=pv.values, x=[month_label(m) for m in pv.columns], y=pv.index,
                                     colorscale=[[0, "#EAF0FA"], [1, SBI_BLUE]], hoverongaps=False,
                                     hovertemplate="%{y}<br>%{x}: %{z:.2f}%<extra></extra>", colorbar=dict(title="%")))
        T.polish(fig, height=140 + 22 * len(pv), legend=False, title="Top-10 equity names over time (blank = not in the top 10)")
        st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG, key="sbi_h_hold")
    s = d["sectors"][(d["sectors"]["sfin"] == sfin) & (d["sectors"]["sector"] != "Others")]
    if len(s):
        pv = s.pivot_table(index="sector", columns="month", values="weight", aggfunc="first")
        pv = pv.loc[pv.notna().sum(axis=1).sort_values(ascending=False).index[:20]].reindex(columns=sorted(pv.columns))
        fig = pgo.Figure(pgo.Heatmap(z=pv.values, x=[month_label(m) for m in pv.columns], y=pv.index,
                                     colorscale=[[0, "#FBEAEA"], [1, SBI_RED]], hoverongaps=False,
                                     hovertemplate="%{y}<br>%{x}: %{z:.2f}%<extra></extra>", colorbar=dict(title="%")))
        T.polish(fig, height=140 + 22 * len(pv), legend=False, title="Top-10 sectors over time")
        st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG, key="sbi_h_sec")
    # manager tenure
    mg = d["managers"][d["managers"]["sfin"] == sfin].merge(fh[["month", "date"]], on="month")
    if len(mg):
        fig = pgo.Figure()
        for i, (n, g) in enumerate(mg.groupby("name")):
            fig.add_scatter(x=g["date"], y=[n] * len(g), mode="markers", name=n, showlegend=False,
                            marker=dict(symbol="square", size=9, color=T.SERIES[i % len(T.SERIES)]),
                            hovertemplate=n + " · %{x|%b %Y}<extra></extra>")
        T.polish(fig, height=120 + 34 * mg["name"].nunique(), legend=False, title="Who managed it, month by month")
        st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG, key="sbi_h_mgr")
        html('<p class="defn">Each square is one newsletter naming that manager on this fund. The newsletter does '
             'not say how work is split between co-managers.</p>')


def managers_view(d, month, fm):
    html(C.section("Managers", "every manager named in the filtered funds, side by side"))
    m = d["managers"][(d["managers"]["month"] == month) & d["managers"]["sfin"].isin(fm["sfin"])]
    if m.empty:
        return
    names = dict(zip(fm["sfin"], fm["fund_name"]))
    aum = dict(zip(fm["sfin"], fm["aum_cr"]))
    g = (m.assign(fund=m["sfin"].map(names), aum=m["sfin"].map(aum))
          .groupby("name").agg(funds=("fund", lambda x: ", ".join(sorted(x))), n=("fund", "count"),
                               aum=("aum", "sum"), eq=("equity_funds", "max"), debt=("debt_funds", "max"),
                               bal=("balanced_funds", "max"),
                               co=("attribution", lambda x: sum(a != "sole manager" for a in x)))
          .sort_values("aum", ascending=False).reset_index())
    html(C.lux_table(g, [("Manager", "name"), ("Funds in view", "funds"), ("AUM of those funds", "aum"),
                         ("Co-managed", "co"), ("Equity / Debt / Balanced (newsletter count)", "eq")],
                     fmt={"aum": lambda v, r: C.cr(v), "co": lambda v, r: f"{v} of {r['n']}",
                          "eq": lambda v, r: f"{v} / {r['debt']} / {r['bal']}", "funds": lambda v, r: C.esc(v)}))
    html('<p class="defn">AUM is the whole fund\'s AUM, counted in full for each co-manager: the split is not disclosed.</p>')


def product_matrix(d, month):
    html(C.section("Products and funds", "which ULIP product can invest in which fund · from the newsletter's product table"))
    p = d["products"][d["products"]["month"] == month]
    if p.empty:
        st.info("This issue has no product table.")
        return
    names = d["fund_month"][d["fund_month"]["month"] == month].set_index("sfin")["fund_name"]
    p = p.dropna(subset=["sfin"]).assign(fund=lambda x: x["sfin"].map(names), col=lambda x: x["product"].str.replace(r"^SBI Life\s*[-–]\s*", "", regex=True) + " · " + x["uin"])
    grid = pd.crosstab(p["fund"], p["col"]).astype(bool).replace({True: "✓", False: ""})
    st.dataframe(grid, width="stretch", height=min(36 * (len(grid) + 1), 640))
    closed = sorted(set(names) - set(p["fund"]))
    if closed:
        html(f'<p class="defn">In no open product this month (existing policies only): {C.esc(", ".join(closed))}</p>')


def data_tab(d, month):
    html(C.section("Sources and warnings", "where every number came from"))
    with st.expander(f"Warnings for {month_label(month)}"):
        w = warnings_for(month, _db_stamp())
        st.code("\n".join(w) or "none", language=None)
    with st.expander("Newsletters found on sbilife.co.in"):
        s = sources(_db_stamp())
        if len(s):
            st.dataframe(s[["month", "kind", "file", "fy", "confidence", "url"]], hide_index=True, width="stretch",
                         column_config={"url": st.column_config.LinkColumn("url")})
    with st.expander("Fund classification rules"):
        st.write(SL.CLASS_RULES)
