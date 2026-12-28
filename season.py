"""Result season across every fund house: which held companies report next, who holds them against the benchmark, who to call before
the numbers, house by house; and when the fund houses themselves (or the listed company that owns them) report.

A date is the exchange's own when it has one, else Yahoo's, else last year's (webdata.results_calendar), and always says which. Positions, PL ratings come from who.py."""
from __future__ import annotations

import os
import re

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import provider_ctx as PC
import webdata as W
import who as H
from signals import short
from ui import theme as T

WINDOWS = (7, 14, 30, 45)
BIGGEST = 400                # the names Yahoo is asked about, by money held; every stock PL rated is asked about too

# fund house -> (NSE symbol, True when the house itself is the listed company; False when it is owned by it)
LISTED = {
    "hdfc": ("HDFCAMC", True), "nippon": ("NAM-INDIA", True), "absl": ("ABSLAMC", True), "uti": ("UTIAMC", True), "icicimf": ("ICICIAMC", True),
    "canara": ("CRAMC", True), "sbimf": ("SBIFUNDS", True), "icici": ("ICICILIFE", True), "sbi": ("SBILIFE", True), "hdfclife": ("HDFCLIFE", True),
    "lic": ("LICI", True), "canarahsbc": ("CANHLIFE", True), "icicilombard": ("ICICIGI", True), "gicre": ("GICRE", True),
    "360one": ("360ONE", False), "axis": ("AXISBANK", False), "kotak": ("KOTAKBANK", False), "motilal": ("MOTILALOFS", False),
    "sundaram": ("SUNDARMFIN", False), "bajaj": ("BAJAJFINSV", False), "groww": ("GROWW", False), "jio": ("JIOFIN", False),
    "baroda": ("BANKBARODA", False), "boi": ("BANKINDIA", False), "union": ("UNIONBANK", False), "mahindra": ("M&MFIN", False),
    "edelweiss": ("EDELWEISS", False), "axismaxlife": ("MFSL", False), "absli": ("ABCAPITAL", False), "icicipension": ("ICICILIFE", False),
}


def norm(s):
    return re.sub(r"[^A-Z0-9]", "", str(s).upper())


@PC.shared(show_spinner=False, max_entries=2)
def _symbols(mtime):
    n = pd.read_csv(NAMES, dtype=str).dropna(subset=["symbol"])
    return dict(zip(n["Company"], n["symbol"]))


NAMES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "company_names.csv")


def symbols():
    """{company: NSE symbol}"""
    return _symbols(os.path.getmtime(NAMES)) if os.path.exists(NAMES) else {}


def ask_yahoo(d, c, sym):
    """The symbols worth asking Yahoo about: the biggest holdings, every stock PL rated and the listed fund houses."""
    big = d.groupby("Company")["held_cr"].sum().nlargest(BIGGEST).index
    names = set(big) | set(d.loc[d["BB"].isin(c.index), "Company"])
    return tuple(sorted({sym[n] for n in names if n in sym} | {s for s, _ in LISTED.values()}))


@PC.shared(show_spinner=False, max_entries=2)
def _held(stamp):
    """({company: symbol} of everything held, the symbols to ask Yahoo about, the rest)."""
    d, c, sym = H.books(), H.calls(), symbols()
    now = set(d.loc[d["w"] > 0, "Company"])
    sym = {n: s for n, s in sym.items() if n in now}
    ask = ask_yahoo(d, c, sym)
    return sym, ask, tuple(sorted(set(sym.values()) - set(ask)))


@PC.shared(show_spinner=False, max_entries=12)
def _plans(stamp, ev):
    d, c = H.books(), H.calls()
    return plan(d, c, ev), by_house(d, c, ev)


def calendar(rows, sym, today):
    """The next result date of each symbol in webdata.results_calendar()'s rows, with the company it is and whether the company itself announced it."""
    ev = pd.DataFrame([(norm(e["symbol"]), pd.Timestamp(e["date"]).normalize(), e["src"], e["src"] in W.ANNOUNCED) for e in rows], columns=["symbol", "Date", "src", "sure"])
    ev["Date"] = pd.to_datetime(ev["Date"])
    ev = ev[ev["Date"] >= today].sort_values("Date").drop_duplicates("symbol")
    return ev.assign(Company=ev["symbol"].map({norm(s): n for n, s in sym.items()}))


def plan(d, c, ev):
    """One row per reporting company held in d: how the funds stand, and the one person to call first. PL's Buy goes to the fund furthest short
    of its index and PL's Sell to the one furthest over it (who.best_calls, inside the mandate); with no such call, the biggest overweight."""
    x = d[d["Company"].isin(ev["Company"].dropna())]
    held, k = x[x["w"] > 0], x[x["kind"] != "stand-in"]
    if held.empty:
        return pd.DataFrame()
    p = held.groupby("Company").agg(BB=("BB", "first"), houses=("house", "nunique"), funds=("Fund", "size"), held_cr=("held_cr", "sum"))
    g = k.groupby("Company")
    p["over"], p["under"] = g["gap"].agg(lambda s: (s > H.NEAR).sum()), g["gap"].agg(lambda s: (s < -H.NEAR).sum())
    p[["over", "under"]] = p[["over", "under"]].fillna(0).astype(int)
    p["gap_cr"] = g["gap_cr"].sum()
    who_ = ["house", "House", "Fund", "FM", "gap"]
    best = H.best_calls(x, c).drop_duplicates("Company").set_index("Company")
    best = best[who_ + ["ask_cr"]] if len(best) else pd.DataFrame(columns=who_ + ["ask_cr"])
    top = k[k["gap"] > H.NEAR].sort_values("gap_cr", na_position="first").drop_duplicates("Company", keep="last").set_index("Company")[who_]
    top = top[~top.index.isin(best.index)]
    p = p.join(pd.concat([q for q in (best, top) if len(q)]) if len(best) or len(top) else best).reindex(columns=[*p.columns, *who_, "ask_cr"])    # no ratings on file: no ask column to join
    p["call"] = [("Buy " if v > 0 else "Trim ") + f"₹{abs(v):,.0f} cr" if v == v else "biggest overweight" if isinstance(f, str) else "nobody is overweight"
                 for v, f in zip(p["ask_cr"].astype(float), p["Fund"])]
    p["rating"], p["upside"] = p["BB"].map(c["rating"]).fillna("—"), p["BB"].map(c["upside"])
    p = p.reset_index().merge(ev[["Company", "Date", "src", "sure"]], on="Company")
    return p.sort_values(["Date", "held_cr"], ascending=[True, False]).reset_index(drop=True)


def by_house(d, c, ev):
    """One row per fund house: how much of its money reports, its biggest name among them and its best call."""
    x = d[d["Company"].isin(ev["Company"].dropna()) & (d["w"] > 0)]
    if x.empty:
        return pd.DataFrame()
    x = x.assign(Date=x["Company"].map(ev.dropna(subset=["Company"]).set_index("Company")["Date"]))
    g = x.groupby(["house", "House"], as_index=False).agg(n=("Company", "nunique"), cr=("held_cr", "sum"), first=("Date", "min"))
    g["pct"] = g["cr"] / g["house"].map(d.drop_duplicates(["house", "Fund"]).groupby("house")["aum"].sum()) * 100
    big = x.assign(z=x["held_cr"].fillna(x["w"] / 1e6)).groupby(["house", "Company"])["z"].sum().reset_index().sort_values("z").drop_duplicates("house", keep="last")
    g["big"] = g["house"].map(big.set_index("house")["Company"])
    b = H.best_calls(d[d["Company"].isin(ev["Company"].dropna())], c)
    b = b.drop_duplicates("house").set_index("house") if len(b) else pd.DataFrame(columns=["Company", "ask_cr", "FM"])
    g["call"] = [f"{'Buy' if b.at[h, 'ask_cr'] > 0 else 'Trim'} {short(b.at[h, 'Company'])}, ₹{abs(b.at[h, 'ask_cr']):,.0f} cr" if h in b.index else "—" for h in g["house"]]
    g["FM"] = g["house"].map(b["FM"]).fillna("")
    return g


# ── results today, on every page ──────────────────────────────────────────────
def today_reports():
    """{held company: (managers, houses)} that told the exchange it reports today, the most held first. Never waits: {} until the calendar is in."""
    rows = W.results_calendar()                                       # answers at once, the exchanges are read in the background
    d = H.books()
    if not rows or d.empty:
        return {}
    today = pd.Timestamp.now(tz="Asia/Kolkata").normalize().tz_localize(None)
    ev = calendar([e for e in rows if e["src"] in W.ANNOUNCED], symbols(), today)
    names = tuple(sorted(ev.loc[ev["Date"] == today, "Company"].dropna()))
    return _today(names, H._stamp("ratings_book.csv.gz")) if names else {}


@PC.shared(show_spinner=False, max_entries=2)
def _today(names, stamp):
    d = H.books()
    money = d[d["Company"].isin(names) & (d["w"] > 0)].groupby("Company")["held_cr"].sum().sort_values(ascending=False)
    lists = {co: H.callers(d, co) for co in money.index}
    return {co: (len(t), t["house"].nunique()) for co, t in lists.items() if len(t)}


def open_calls(co=None):
    """Result season, on the people to call about co."""
    ss = st.session_state
    ss.pop("provider", None)
    ss["rs_open"] = co
    st.query_params.from_dict({"provider": "home", "view": "results"})
    st.rerun()


CARD = """<style>.st-key-rs_today { position:fixed; right:18px; bottom:18px; width:330px; max-width:calc(100vw - 36px); z-index:9990; background:#fff; border:1px solid #D9D2C5;
border-left:4px solid #0B1F3A; border-radius:10px; padding:12px 14px 14px; box-shadow:0 6px 24px rgba(11,31,58,.16); gap:.45rem; }
.st-key-rs_today button { justify-content:flex-start; text-align:left; }
.st-key-rs_today_x button { justify-content:center; padding:0; min-width:32px; }</style>"""


@st.fragment(run_every="30s")
def today_card():
    """In the corner of every page while a held company reports today. It stays until it is crossed, and comes back only if one more company is added."""
    ss, out = st.session_state, today_reports()
    if not out or set(out) <= set(ss.get("_results_seen", ())):
        return
    with st.container(key="rs_today"):
        H.html(CARD)
        a, b = st.columns([6, 1], vertical_alignment="center")
        a.markdown(f"**{'Result' if len(out) == 1 else 'Results'} today**")
        if b.button("", icon=":material/close:", key="rs_today_x", help="Close", type="tertiary"):
            ss["_results_seen"] = tuple(out)
            st.rerun(scope="fragment")
        for co, (people, houses) in list(out.items())[:3]:
            if st.button(f"{short(co)}: {H.many(people, 'manager')} to call", key=f"rs_today_{co}", width="stretch", help=f"In {H.many(houses, 'house')}. Opens the list in Result season"):
                open_calls(co)
        if len(out) > 3 and st.button(f"And {len(out) - 3} more in Result season", key="rs_today_all", type="tertiary"):
            open_calls()


def today_line(co):
    """On a stock's own page, on the day it reports."""
    hit = today_reports().get(co)
    if not hit:
        return
    a, b = st.columns([4, 1], vertical_alignment="center")
    a.info(f"{short(co)} reports its results today. {H.many(hit[0], 'manager')} in {H.many(hit[1], 'house')} hold it.")
    if b.button("See who to call", key="rs_line_go", type="primary", width="stretch"):
        open_calls(co)


# ── the page ─────────────────────────────────────────────────────────────────
DAY = st.column_config.DateColumn(format="ddd D MMM")


def _pick(d, key, cols, fmt):
    """A table whose clicked row is returned, to open its detail below."""
    ev = st.dataframe(d[list(cols)].rename(columns=cols), hide_index=True, width="stretch", key=key, on_select="rerun", selection_mode="single-row",
                      height=min(520, 38 + 35 * max(len(d), 1)), column_config=fmt)
    r = ev["selection"]["rows"]
    return d.iloc[r[0]] if r and r[0] < len(d) else None


@st.fragment(run_every="3s")
def _loading(ask, more):
    """The announced dates show as soon as they are in, the expected ones after them: the page is drawn again at each step."""
    step = (ask, more) if W.ready(W.results_calendar) else ()
    H.html('<p class="mu wh-n">' + ("Showing announced dates. Adding expected ones for the companies that have not announced yet, up to 30 seconds…" if step else "Reading result dates from the exchange…") + "</p>")
    W.results_calendar(*step)
    if W.ready(W.results_calendar, *step):
        st.rerun(scope="app")


def brief(src):
    """The source in a word or two; "Yahoo?" is a guess more than ten days from last year's date."""
    return {"NSE event calendar": "NSE", "NSE board meeting": "NSE", "Yahoo Finance": "Yahoo", "Yahoo Finance (estimate)": "Yahoo estimate",
            "expected: last year's date": "last year's date"}.get(src, "Yahoo?" if src.startswith("Yahoo") else src)


def weeks(ev):
    """Held names reporting in each of the next weeks."""
    w = ev.assign(week=ev["Date"].dt.to_period("W-SUN").dt.start_time)
    fig = go.Figure()
    for sure, col, nm in ((True, T.NAVY, "Announced by the company"), (False, T.GOLD_FILL, "Expected")):
        n = w[w["sure"] == sure].groupby("week")["Company"].agg(["size", lambda s: ", ".join(map(short, s.head(6)))])
        n.columns = ["n", "names"]
        fig.add_bar(x=n.index, y=n["n"], name=nm, marker=dict(color=col, line=dict(color="#fff", width=1)), customdata=n["names"],
                    hovertemplate="<b>Week of %{x|%d %b}</b><br>%{y} names: %{customdata}…<extra>" + nm + "</extra>")
    T.polish(fig, height=250)
    fig.update_layout(barmode="stack", bargap=.35, legend=dict(orientation="h", y=1.14, x=0))
    fig.update_xaxes(tickformat="%d %b", tickvals=sorted(w["week"].unique()))
    st.plotly_chart(fig, width="stretch", key="rs_weeks", config={"displayModeBar": False})


def season(order=tuple):
    d, c = H.books(), H.calls()
    if d.empty:
        st.info("No house has holdings on file yet.")
        return
    today = pd.Timestamp.now(tz="Asia/Kolkata").normalize().tz_localize(None)
    stamp = (H._stamp("ratings_book.csv.gz"), len(c), float(c["upside"].sum()))
    sym, ask, more = _held(stamp)
    H.head("Result season, every fund house", "who holds what is about to report, and who to call before it does · announced dates come from NSE; expected ones from Yahoo or from last year, and can move")
    ss = st.session_state
    if ss.get("rs_open"):                                            # came here from the card of today's results, or from a stock
        a, b = st.columns([5, 1], vertical_alignment="center")
        a.markdown(f"**{H._esc(short(ss['rs_open']))}**" + (" reports its results today" if ss["rs_open"] in today_reports() else ""))
        b.button("Close", key="rs_open_x", width="stretch", on_click=lambda: ss.pop("rs_open", None))
        H.call_list(d, ss["rs_open"], "rs_open")
    slot = st.container()
    ss.setdefault("rs_window", 30)
    full = W.ready(W.results_calendar, ask, more)
    if not full and not W.ready(W.results_calendar):                # nothing is said about dates before the exchange has answered
        with slot:
            _loading(ask, more)
        return
    every = calendar(W.results_calendar(ask, more) if full else W.results_calendar(), sym, today)
    days = st.segmented_control("Window", WINDOWS, key="rs_window", format_func=lambda n: f"Next {n} days", label_visibility="collapsed") or 30
    ours = every[every["Company"].notna()]
    ev = ours[ours["Date"] <= today + pd.Timedelta(days=days)]
    p, g = _plans(stamp, ev)
    if len(p):
        total = d.drop_duplicates(["house", "Fund"])["aum"].sum()
        wk = ours["Date"].dt.to_period("W-SUN").dt.start_time.value_counts()
        pl = p[p["rating"].isin(H.BUY + H.SELL)]
        most = g.sort_values("pct").dropna(subset=["pct"])
        H.stat([(f"Reporting in {days} days", f"{len(p)} companies", f"{int(p['sure'].sum())} announced, {int((~p['sure']).sum())} expected", ""),
                ("Money riding on them", f"₹{p['held_cr'].sum() / 1e5:,.1f} lakh cr", f"{p['held_cr'].sum() / total * 100:.0f}% of these funds" if total else "", ""),
                ("Busiest week", f"{wk.index[0]:%d %b}", f"{wk.iloc[0]} held names report", ""),
                ("PL rating on", f"{len(pl)} of them", f"{pl['rating'].isin(H.BUY).sum()} buys, {pl['rating'].isin(H.SELL).sum()} sells", ""),
                ("Next PL rating to report", H._esc(short(pl["Company"].iloc[0])) if len(pl) else "—", f"{pl['Date'].iloc[0]:%a %d %b}, PL {pl['rating'].iloc[0]}" if len(pl) else "", ""),
                ("Most exposed house", H._esc(most["House"].iloc[-1]) if len(most) else "—", f"{most['pct'].iloc[-1]:.0f}% of its money reports" if len(most) else "", "")])
        weeks(ours)
        tab = st.segmented_control("Show", ["By company", "By fund house", "Results and calls", "Fund houses' own results"], key="rs_tab", default="By company", label_visibility="collapsed") or "By company"
    else:
        nxt = ours["Date"].min()
        H.html(f'<p class="mu">No held company has a result date in the next {days} days.' + (f" The next one on file is {nxt:%d %b %Y}." if pd.notna(nxt) else "") + "</p>")
        tab = "Fund houses' own results"
    key = f"{days}_{hash(tuple(p['Company'])) % 10 ** 8 if len(p) else 0}"          # a longer list must not keep the old row selected
    if tab == "By company":
        companies(d, c, p, sym, key)
    elif tab == "By fund house":
        houses(d, c, ev, g, order, key)
    elif tab == "Results and calls":
        diary(d, c, ev, sym, today, days)
    else:
        own(d, c, every, sym)
    H.html(f'<p class="mu wh-n">Yahoo is asked about the {len(ask)} names that matter most: the {BIGGEST} biggest holdings, every stock with a PL rating and the listed fund houses. Where it has no date, '
           "the company is expected on the same weekday as last year. BSE does not let programs read its calendar; a company listed on both exchanges tells NSE too.</p>")
    if not full:
        with slot:
            _loading(ask, more)


def companies(d, c, p, sym, key):
    H.head("Who reports, and who to call first", "soonest first, then biggest · click a company for every manager who holds it; until then the list below is for the next to report")
    ly = {}
    for e in sorted(W.past_results(*W.last_year()), key=lambda e: e["date"]) if W.ready(W.past_results, *W.last_year()) else ():
        ly.setdefault(norm(e["symbol"]), []).append(pd.Timestamp(e["date"]).normalize())

    def before(r):                                                   # the date a year ago nearest to this one
        return min(ly.get(norm(sym.get(r.Company, "")), []), key=lambda t: abs(t + pd.Timedelta(days=364) - r.Date), default=pd.NaT)
    p = p.assign(Stock=p["Company"].map(short), gb=(p["gap"] * 100).astype(float).round(), ly=pd.to_datetime([before(r) for r in p.itertuples()]), src=p["src"].map(brief))
    p[["FM", "House"]] = p[["FM", "House"]].fillna("—")
    r = _pick(p, f"rs_co_{key}", {"Date": "Reports", "Stock": "Company", "rating": "PL rating", "upside": "Upside", "FM": "Who to call first", "House": "House", "call": "The call", "gb": "Their gap",
                                    "houses": "Houses", "over": "Over", "under": "Under", "held_cr": "Held", "ly": "Last year", "src": "Date from"},
              {"Reports": DAY, "Upside": H.num(format="%+.0f%%"), "Their gap": H.BPS, "Held": H.CR, "Last year": DAY, "Who to call first": st.column_config.Column(width=200),
               "Over": H.num(help="funds holding more of it than their benchmark does"), "Under": H.num(help="funds holding less of it than their benchmark does")})
    H.html('<p class="mu wh-n">"The call" follows the PL rating: a Buy goes to the fund furthest short of its index, a Sell to the one furthest over, in rupees and only where the mandate allows. '
           'Where there is no such rating it names the biggest overweight, who has the most riding on the result. "Last year" is the day the company reported the same quarter a year ago; "Yahoo?" marks a Yahoo estimate more than ten days away from it.</p>')
    if len(p):
        H.call_list(d, (p.iloc[0] if r is None else r)["Company"], f"rs_{key}")
    if r is not None:
        H.head(f"{short(r['Company'])} {'reports on' if r['sure'] else 'is expected to report on'} {r['Date']:%A} {r['Date'].day} {r['Date']:%B}")
        H.one_stock(d, c, r["Company"])


def holders(d, companies, n=3):
    """{company: its biggest holders in words}, by the money in it."""
    x = d[d["Company"].isin(set(companies)) & (d["w"] > 0)].sort_values("held_cr", ascending=False)
    return {co: ", ".join(f"{r.House} {r.Fund}" for r in g.head(n).itertuples()) + (f" and {len(g) - n} more" if len(g) > n else "") for co, g in x.groupby("Company", sort=False)}


def diary_rows(d, c, ev, calls, sym, today, days):
    """Result dates and call notices in one list, soonest first; a notice whose text gives no date comes last, with the day it was filed."""
    name = {norm(s): n for n, s in sym.items()}
    rows = [dict(Date=r.Date, Company=r.Company, what="Results", src=brief(r.src) + ("" if r.sure else " (expected)"), link="") for r in ev.dropna(subset=["Company"]).itertuples()]
    for e in calls or ():
        co, day = name.get(norm(e["symbol"])), pd.Timestamp(e["date"]) if e["date"] else pd.NaT
        old = pd.isna(day) and pd.Timestamp(e["filed"]) < today - pd.Timedelta(days=7)          # a week on, a meeting without a date is probably over
        if co and not old and (pd.isna(day) or today <= day <= today + pd.Timedelta(days=days)):
            rows.append(dict(Date=day, Company=co, what="Analyst or investor call" if pd.notna(day) else "Call, date in the notice", src=f"NSE notice, {e['filed']:%d %b}", link=e["link"]))
    t = pd.DataFrame(rows, columns=["Date", "Company", "what", "src", "link"]).drop_duplicates(["Date", "Company", "what"])      # the newest notice of each
    held = d[d["w"] > 0].groupby("Company").agg(BB=("BB", "first"), funds=("Fund", "size"), cr=("held_cr", "sum"))
    t = t[t["Company"].isin(held.index)].join(held, on="Company")
    t["rating"], t["upside"], t["who"] = t["BB"].map(c["rating"]).fillna("—"), t["BB"].map(c["upside"]), t["Company"].map(holders(d, t["Company"]))
    return t.sort_values(["Date", "cr"], ascending=[True, False], na_position="last").reset_index(drop=True)


@st.fragment(run_every="10s")
def _calls_loading():
    H.html('<p class="mu wh-n">Reading call notices from NSE. Until it answers, only result dates are listed; the calls are added here by themselves.</p>')
    if W.coming_calls() is not None:
        st.rerun(scope="app")


def diary(d, c, ev, sym, today, days):
    calls = W.coming_calls()
    t = diary_rows(d, c, ev, calls, sym, today, days)
    H.head("Results and calls, day by day", "result dates and the calls companies have told NSE about · who holds each stock")
    if calls is None:
        _calls_loading()
    rated = st.toggle("Only stocks with a house rating", key="rs_rated") if t["rating"].ne("—").any() else False
    t = t[t["rating"] != "—"] if rated else t
    st.dataframe(t.assign(Stock=t["Company"].map(short)).rename(columns={
        "Date": "Day", "what": "What", "rating": "House rating", "upside": "Upside", "funds": "Funds holding", "cr": "Held", "who": "Biggest holders", "src": "From", "link": "Notice"})
        [["Day", "Stock", "What", "House rating", "Upside", "Funds holding", "Held", "Biggest holders", "From", "Notice"]], hide_index=True, width="stretch", key="rs_diary",
        height=min(620, 38 + 35 * max(len(t), 1)), column_config={"Day": DAY, "Upside": H.num(format="%+.0f%%"), "Held": H.CR, "Biggest holders": st.column_config.Column(width=330),
                                                                  "Notice": st.column_config.LinkColumn(display_text="Open")})
    H.html('<p class="mu wh-n">A call has a day here only when the company\'s notice says it in words. Many notices keep the date inside the attached letter: those are at the end, with a link to it. '
           "Meetings with single investors are filed the same way, so a notice is not always a results call.</p>")


def houses(d, c, ev, g, order, key):
    rank = {h: i for i, h in enumerate(order())}
    g = g.assign(o=g["house"].map(rank).fillna(len(rank)), big=g["big"].map(short)).sort_values("o").reset_index(drop=True)
    H.head("Every fund house, and what reports in its books", "share of its equity funds' money in companies reporting in this window · click a house for its list")
    r = _pick(g, f"rs_ho_{key}", {"House": "Fund house", "n": "Names reporting", "pct": "Share of its money", "cr": "Held", "first": "First on", "big": "Biggest of them", "call": "Best call before results", "FM": "Who to call"},
              {"Share of its money": H.num(format="%.0f%%"), "Held": H.CR, "First on": DAY, "Who to call": st.column_config.Column(width=230)})
    if r is None:
        return
    p = plan(d[d["house"] == r["house"]], c, ev)
    H.head(f"{r['House']}: what reports, soonest first", "its own funds only · click a row to open the fund named")
    p = p.assign(Stock=p["Company"].map(short), gb=(p["gap"] * 100).astype(float).round(), src=p["src"].map(brief))
    can = p[p["Fund"].notna()]
    H.table(can, f"rs_hd_{r['house']}_{key}", {"Date": "Reports", "Stock": "Company", "rating": "PL rating", "upside": "Upside", "FM": "Who to call", "Fund": "Scheme", "call": "The call", "gb": "Its gap",
                                               "funds": "Funds holding", "held_cr": "Held", "src": "Date from"},
            {"Reports": DAY, "Upside": H.num(format="%+.0f%%"), "Its gap": H.BPS, "Held": H.CR, "Who to call": st.column_config.Column(width=200)})
    rest = p[p["Fund"].isna()]
    if len(rest):
        H.html(f'<p class="mu wh-n">Also reporting, but no fund here is overweight and there is no PL rating: {H._esc(", ".join(map(short, rest["Company"])))}.</p>')


def own(d, c, every, sym):
    """When the fund houses themselves report: worth knowing before a meeting there."""
    from providers.amc_registry import AMCS
    H.head("When the fund houses report their own results", "the listed ones, and the listed company behind the others")
    dates, sym = every.set_index("symbol"), {norm(s): n for n, s in sym.items()}
    held = d[d["w"] > 0].groupby("Company").agg(houses=("house", "nunique"), BB=("BB", "first"))
    rows = []
    for h, (s, itself) in LISTED.items():
        n = sym.get(norm(s), s)
        e = dates.loc[norm(s)] if norm(s) in dates.index else None
        bb = held["BB"].get(n)
        rows.append(dict(house=(PC.PROVIDERS.get(h) or AMCS.get(h) or {}).get("name", h), co=short(n), how="the house itself" if itself else "owns it, or part of it", Date=e["Date"] if e is not None else pd.NaT, day=f"{e['Date']:%a %d %b %Y}" if e is not None else "not known yet",
                         src=e["src"] if e is not None else "", houses=held["houses"].get(n, 0), rating=c["rating"].get(bb, "—") if isinstance(bb, str) else "—"))
    t = pd.DataFrame(rows).sort_values(["Date", "house"], na_position="last")
    st.dataframe(t.rename(columns={"house": "Fund house", "co": "Reporting company", "how": "Relation", "day": "Reports", "src": "Date from", "houses": "Houses holding it", "rating": "PL rating"})
                 [["Reports", "Fund house", "Reporting company", "Relation", "PL rating", "Houses holding it", "Date from"]],
                 hide_index=True, width="stretch", key="rs_own", height=min(620, 38 + 35 * len(t)))
