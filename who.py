"""The home page's views across every fund house: who to call about a stock or a sector, how each fund and manager is doing
against its own official benchmark, and what the houses bought and sold.

Reads what scripts/mandates.py writes per house (ratings_book.csv.gz: each fund's latest weights beside its benchmark's, and its
real trades) and AMFI's official returns (assets/amfi_performance.csv). Weights are never averaged across houses without their
size: rupee figures are weight x fund AUM."""
from __future__ import annotations

import os

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import benchmarks as B
import data as D
import engine as E
import mandates as M
import provider_ctx as PC
import shares as SH
from signals import short
from ui import theme as T

GREEN, RED, INK, MUTED = T.GREEN, T.RED, T.INK, T.MUTED
BUY, SELL = ("BUY", "ACCUMULATE"), ("SELL", "REDUCE")
NEAR = .10          # within 10 bps of the index is neither over nor under


def html(s):
    st.markdown(s, unsafe_allow_html=True)


def head(title, note=""):
    html(f'<div class="lp-sec"><h3>{_esc(title)}</h3><span class="m">{_esc(note)}</span></div>')


def _esc(s):
    return str(s if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ── data ─────────────────────────────────────────────────────────────────────
def _stamp(name):
    return tuple((h, os.path.getmtime(p)) for h in PC.PROVIDERS for p in [M.path(h, name)] if os.path.exists(p))


@PC.shared(show_spinner="Reading every house's latest book…", max_entries=2)
def _books(stamp, shares_stamp=None):
    d = pd.concat([pd.read_csv(M.path(h, "ratings_book.csv.gz")).assign(house=h) for h, _ in stamp], ignore_index=True)
    d["House"] = d["house"].map(lambda h: PC.PROVIDERS[h].get("short") or PC.PROVIDERS[h]["name"])
    d = d[d["sleeve"] != "passive"]                                   # an index fund cannot act on a call
    d = d[d["Month"] == d.groupby("house")["Month"].transform("max")]   # a scheme missing from its house's latest month was merged or closed
    q = SH.latest_all([h for h, _ in stamp])
    q["Month"] = pd.to_datetime(q["Date"]).dt.strftime("%Y-%m")
    d = d.merge(q[["house", "Fund", "Month", "Company", "shares", "change"]], on=["house", "Fund", "Month", "Company"], how="left")
    d["gap"] = d["w"] - d["b"]
    d["gap_cr"], d["held_cr"], d["trade_cr"] = d["gap"] * d["aum"] / 100, d["w"] * d["aum"] / 100, d["trade"] * d["aum"] / 100
    d["FM"] = d["FM"].fillna("manager not read").str.replace(" · manager not parsed", "", regex=False)
    d["via"] = d["via"].fillna(0.0) if "via" in d else 0.0            # the part of w held through an ETF, not picked by the manager
    return d


def books():
    s = _stamp("ratings_book.csv.gz")
    return _books(s, _stamp("ratings_shares.csv.gz")) if s else pd.DataFrame()


@PC.shared(show_spinner=False, max_entries=2)
def _calls(mtime):
    c = E.load_coverage()
    c = c.assign(rating=c["rating"].astype(str).str.upper().str.strip())
    return c.drop_duplicates("ticker").set_index("ticker")[["company", "rating", "cmp", "tp", "upside", "pe_current"]]


def calls():
    """PL's coverage sheet by BB code."""
    return _calls(os.path.getmtime(E.COVERAGE_PATH) if os.path.exists(E.COVERAGE_PATH) else 0)


@PC.shared(show_spinner=False, max_entries=2)
def _perf(stamp, mtime):
    """One row per fund: AMFI's official return beside its official benchmark's; holdings-based for insurers, who do not report to AMFI."""
    r = pd.concat([pd.read_csv(M.path(h, "ratings.csv")).assign(house=h) for h, _ in stamp], ignore_index=True)
    r = r.sort_values("Month").drop_duplicates(["house", "Fund"], keep="last")
    r = r[~r["Mandate"].astype(str).str.startswith("Index") & (r["Month"] == r.groupby("house")["Month"].transform("max"))]
    r["k"] = [B.key(f) for f in r["Fund"]]
    a = B.performance().dropna(subset=["house"])
    a = a.assign(k=[B.key(f) for f in a["fund"]]).drop_duplicates(["house", "k"])
    d = r.merge(a[["house", "k", "benchmark", "aum_cr"] + [f"{x}_{y}y" for x in ("ret", "bench") for y in (1, 3, 5)]], on=["house", "k"], how="left")
    for y in (1, 3, 5):
        d[f"gap{y}"] = d[f"ret_{y}y"] - d[f"bench_{y}y"]
        wrong = d[f"gap{y}"].abs() > 60                             # AMFI's own page prints -99.7% for one multi-asset benchmark: not a return
        d.loc[wrong, [f"gap{y}", f"bench_{y}y"]] = float("nan")
    d["official"] = d["gap1"].notna()
    d["gap1"] = d["gap1"].fillna(d["Excess_12m_bps"].where(d["Months"] >= 12) / 100)
    b = books()
    if len(b):
        f = b.drop_duplicates(["house", "Fund"]).set_index(["house", "Fund"])
        at = pd.MultiIndex.from_frame(d[["house", "Fund"]])
        d["aum_cr"] = d["aum_cr"].fillna(pd.Series(f["aum"].reindex(at).values, index=d.index))
        d["benchmark"] = d["benchmark"].fillna(pd.Series(f["Benchmark"].reindex(at).values, index=d.index))
        d["kind"] = f["kind"].reindex(at).values
    d["House"] = d["house"].map(lambda h: PC.PROVIDERS[h].get("short") or PC.PROVIDERS[h]["name"])
    d["FM"] = d["FM"].astype(str).str.replace(" · manager not parsed", "", regex=False)
    return d


def perf():
    s = _stamp("ratings.csv")
    return _perf(s, os.path.getmtime(B.PERF)) if s else pd.DataFrame()


# ── small pieces ─────────────────────────────────────────────────────────────
def open_fund(house, fund):
    import search as SR
    st.session_state["provider"] = house
    st.query_params.from_dict(SR.link(house, "fund", fund))
    st.rerun()


def table(d, key, cols, fmt=None, height=None):
    """A sortable table; a click on a row opens that fund's X-Ray. d carries house and Fund."""
    ev = st.dataframe(d[list(cols)].rename(columns=cols), hide_index=True, width="stretch", key=key, on_select="rerun", selection_mode="single-row",
                      height=height or min(560, 38 + 35 * max(len(d), 1)), column_config=fmt or {})
    rows = ev["selection"]["rows"]
    if rows and rows[0] < len(d):
        open_fund(d.iloc[rows[0]]["house"], d.iloc[rows[0]]["Fund"])


num = st.column_config.NumberColumn
PCT, BPS, CR, QTY = num(format="%.2f%%"), num(format="%+d bps"), num(format="₹%,.0f cr"), num(format="localized", help="Number of shares held directly, as filed. Blank: the house prints no count")


def bars(y, x, text, colors, key, height=None, title=None, hover=None):
    fig = go.Figure(go.Bar(y=y, x=x, orientation="h", marker=dict(color=colors, line_width=0), text=text, textposition="outside", cliponaxis=False,
                           textfont=dict(size=11, color=MUTED), hovertext=hover, hoverinfo="text" if hover is not None else None))
    lo, hi = min(list(x) + [0]), max(list(x) + [0])
    span = (hi - lo) or 1
    fig.update_xaxes(showticklabels=False, range=[lo - span * .28, hi + span * .28])
    fig.update_yaxes(autorange="reversed", tickfont=dict(size=12))
    T.zero_line(T.polish(fig, height=height or max(220, 60 + 26 * len(y)), title=title, legend=False))
    st.plotly_chart(fig, width="stretch", key=key, config={"displayModeBar": False})


def cr(v):
    return f"{'+' if v >= .5 else '−' if v <= -.5 else ''}₹{abs(v):,.0f} cr"


def many(n, what):
    return f"{n} {what}{'' if n == 1 else 's'}"


def last_move(r):
    if r.action == "New":
        return "new buy"
    if r.action == "Exit":
        return "sold out"
    return f"{r.trade * 100:+.0f} bps" if r.trade == r.trade else "no change"


def stat(items):
    html('<div class="mc wh">' + "".join(f'<div><div class="n">{_esc(k)}</div><div class="p {c}">{v}</div><div class="c mu">{_esc(s)}</div></div>'
                                         for k, v, s, c in items) + "</div>")


# ── who to call ──────────────────────────────────────────────────────────────
def best_calls(d, c):
    """Per house, its best PL rating: a Buy it is short of (or a Sell it is long), biggest in rupees x upside, that the fund may own."""
    x = d[(d["fits"] == 1) & (d["kind"] != "stand-in") & d["BB"].isin(c.index) & d["aum"].notna()].copy()
    if x.empty:
        return x
    x["rating"], x["upside"] = x["BB"].map(c["rating"]), x["BB"].map(c["upside"])
    x["to"] = x["b"].clip(upper=x["cap"].fillna(100))                                # a diversified fund stops at 10% in one stock, whatever the index holds
    x["ask_cr"] = (x["to"] - x["w"]) * x["aum"] / 100
    x = x[(x["rating"].isin(BUY) & (x["to"] - x["w"] > NEAR) & (x["upside"] > 0)) | (x["rating"].isin(SELL) & (x["gap"] > NEAR))]
    x["score"] = x["ask_cr"].abs() * x["upside"].abs().clip(lower=5)
    return x.sort_values("score", ascending=False)


@PC.shared(show_spinner=False, max_entries=2)
def _names(stamp, mtime):
    d, c = books(), calls()
    if d.empty:
        return {}
    bb = d.dropna(subset=["BB"]).drop_duplicates("Company").set_index("Company")["BB"]
    cos, secs = (d.groupby(k)["held_cr"].sum().sort_values(ascending=False).index for k in ("Company", "Sector"))

    def lab(x):
        t = str(bb.get(x, ""))
        return short(x) + (f" · {t.replace(' IN', '')}" if t else "") + (f" · PL {c['rating'].get(t)}" if t in c.index else "")
    return {**{(0, x): lab(x) for x in cos}, **{(1, x): f"{x} · sector" for x in secs}}


def names():
    """{(0, company) or (1, sector): how a search box shows it}, the most held first."""
    return _names(_stamp("ratings_book.csv.gz"), os.path.getmtime(E.COVERAGE_PATH) if os.path.exists(E.COVERAGE_PATH) else 0)


def lookup(key):
    """Pick a stock or a sector: who is overweight and underweight in it, across every house. True when something is picked."""
    d, c, opts = books(), calls(), names()
    if d.empty:
        return False
    pick = st.selectbox("Who is overweight or underweight a stock or a sector, in every house", list(opts), index=None,
                        key=f"wh_{key}", format_func=lambda o: opts.get(o, str(o[1])), placeholder="Stock or sector… (try HDFC Bank, INFO, Pharma)")
    if pick and not pick[0]:
        import season
        st.session_state["last_stock"] = pick[1]
        season.today_line(pick[1])
    if pick:
        (one_sector if pick[0] else one_stock)(d, c, pick[1])
    return bool(pick)


def best_today():
    x = best_calls(books(), calls()) if len(books()) else pd.DataFrame()
    head("The call to make at each house today", "PL rating x how far the fund is from its benchmark, in rupees x upside · only stocks the fund's mandate allows")
    if x.empty:
        html('<p class="mu">No PL Buy or Sell where a fund is on the other side of it.</p>')
        return
    top = x.drop_duplicates("house")
    show_calls(top, "wh_best")
    head("More calls for one house", "its next fifteen")
    h = st.selectbox("Fund house", list(top["house"]), format_func=lambda k: PC.PROVIDERS[k]["name"], key="wh_house")
    show_calls(x[x["house"] == h].drop_duplicates("Company").head(15), "wh_more")


def show_calls(x, key):
    x = x.assign(Stock=x["Company"].map(short), ask=[("Buy " if v > 0 else "Trim ") + f"₹{abs(v):,.0f} cr" for v in x["ask_cr"]],
                 gb=(x["gap"] * 100).round(), last=[last_move(r) for r in x.itertuples()])
    table(x, key, {"House": "House", "Stock": "Stock", "ask": "To reach the index", "FM": "Who to call", "Fund": "Scheme", "rating": "PL rating", "upside": "Upside",
                   "w": "Fund", "shares": "Shares held", "b": "Index", "gb": "Gap", "last": "Last month", "change": "Shares traded"},
          {"Who to call": st.column_config.Column(width=230), "Upside": num(format="%+.0f%%"), "Fund": PCT, "Index": PCT, "Gap": BPS, "Shares held": QTY, "Shares traded": QTY})
    html('<p class="mu wh-n">Click a row to open that fund. "To reach the index" is the gap x the fund\'s AUM: the size of the order it would take, not a forecast. A diversified fund is never asked past 10% in one stock.</p>')


def one_stock(d, c, co, by="PL"):
    """by: whose rating the page calls it, "PL" or "House"."""
    whose = "The house" if by == "House" else by
    g = d[d["Company"] == co]
    held, bb = g[g["w"] > 0], next(iter(g["BB"].dropna()), None)
    k = g[g["kind"] != "stand-in"]
    r = c.loc[bb] if bb in c.index else None
    tr = g["trade_cr"].sum()
    F, sym = D.forward()
    y = F.loc[sym[co]] if sym.get(co) in F.index else None
    pe = (r["pe_current"], D.vlabel("pe_current") + ", ratings sheet") if r is not None and r["pe_current"] > 0 else (y["pe_fwd"], "consensus, next year") if y is not None and y["pe_fwd"] == y["pe_fwd"] else None
    stat([(f"{by} rating", r["rating"] if r is not None else "Not covered", f"target ₹{r['tp']:,.0f} · {r['upside']:+.0f}%" if r is not None and r["tp"] == r["tp"] else "", "up" if r is not None and r["rating"] in BUY else "dn" if r is not None and r["rating"] in SELL else ""),
          ("Forward P/E", f"{pe[0]:.1f}x" if pe else "—", pe[1] if pe else "no estimate published", ""),
          ("Held by", many(held['house'].nunique(), "house"), f"{many(len(held), 'fund')}, ₹{held['held_cr'].sum():,.0f} cr", ""),
          ("Shares held", SH.text(SH.total(held["shares"])), "by the funds that print a count", ""),
          ("Overweight", many((k['gap'] > NEAR).sum(), "fund"), "more than their benchmark", "up"),
          ("Underweight", many((k['gap'] < -NEAR).sum(), "fund"), "less than their benchmark", "dn"),
          ("Last month", cr(tr), f"{SH.text(SH.total(g['change']), True)} shares · {(g['trade'] > 0).sum()} bought, {(g['trade'] < 0).sum()} sold", "up" if tr > 0 else "dn" if tr < 0 else "")])
    side = 1 if r is not None and r["rating"] in SELL else -1
    over_under(d, g, short(co), "stock", first=side, why=(f"{whose} rates it a sell: start with the overweight funds." if side == 1 else f"{whose} rates it a buy: start with the underweight funds.")
               if r is not None and r["rating"] in BUY + SELL else f"No {by.replace('House', 'house')} buy or sell rating on it, so this is information, not an ask.")
    import callnotes
    callnotes.section(co)


def one_sector(d, c, sec):
    s = d[d["Sector"] == sec]
    keys = ["house", "House", "Fund", "FM", "Mandate", "aum", "vs", "kind"]
    g = s.groupby(keys, dropna=False, as_index=False)[["w", "b", "trade", "gap_cr", "held_cr", "trade_cr"]].sum()
    g = g.merge(s[s["w"] > 0].groupby(["house", "Fund"])["Company"].nunique().rename("n").reset_index(), on=["house", "Fund"], how="left").fillna({"n": 0})
    g["gap"], g["fits"], g["action"] = g["w"] - g["b"], 1, ""
    x = s[s["BB"].isin(c.index[c["rating"].isin(BUY)]) & (s["gap"] < 0) & (s["fits"] == 1)].sort_values("gap").drop_duplicates(["house", "Fund"])
    g = g.merge(x[["house", "Fund", "Company"]].rename(columns={"Company": "pitch"}), on=["house", "Fund"], how="left")
    g["pitch"] = g["pitch"].map(lambda v: short(v) if isinstance(v, str) else "")
    tr, k = g["trade_cr"].sum(), g[g["kind"] != "stand-in"]
    stat([("Held", f"₹{g['held_cr'].sum():,.0f} cr", f"{(g['w'] > 0).sum()} funds in {g.loc[g['w'] > 0, 'house'].nunique()} houses", ""),
          ("Stocks held", f"{s.loc[s['w'] > 0, 'Company'].nunique()}", "different companies in the sector", ""),
          ("Overweight", f"{(k['gap'] > .5).sum()} funds", "by more than 50 bps", "up"), ("Underweight", f"{(k['gap'] < -.5).sum()} funds", "by more than 50 bps", "dn"),
          ("Last month", cr(tr), "real buying, price moves removed", "up" if tr > 0 else "dn")])
    over_under(d, g, sec, "sector", first=-1, why='"Pitch" is the PL Buy in this sector each fund is furthest below its benchmark on.')


def by_house(d, g):
    """Each house's gap in bps of ALL its funds' money (d: every row on file), not only of the funds that hold or track the thing in g."""
    size = d[d["kind"] != "stand-in"].drop_duplicates(["house", "Fund"]).groupby("house")["aum"].sum()
    h = g[g["kind"] != "stand-in"].groupby(["house", "House"], as_index=False)["gap_cr"].sum()
    return h.assign(bps=h["gap_cr"] / h["house"].map(size) * 1e4)


def over_under(d, g, what, key, first, why):
    """House by house, then fund by fund on each side, the side to call first."""
    known, h = g[g["kind"] != "stand-in"], by_house(d, g)
    h = h[h["bps"].abs() >= 1].sort_values("bps", ascending=False)
    many = len(h) > 24
    if many:
        h = pd.concat([h.head(12), h.tail(12)])
    head(f"{what}: each house against its benchmarks", "all its funds together, by fund size · basis points over (green) or under (red)"
         + (" · the 12 furthest each way" if many else ""))
    if len(h):
        bars(list(h["House"]), list(h["bps"]), [f"{v:+,.0f} bps" for v in h["bps"]], [GREEN if v > 0 else RED for v in h["bps"]], f"wh_{key}_bar",
             hover=[f"<b>{_esc(r.House)}</b><br>{r.bps:+,.0f} bps · {cr(r.gap_cr)} against its benchmarks" for r in h.itertuples()])
    cut = NEAR if key == "stock" else .5
    known = known.assign(gb=(known["gap"] * 100).round(), last=[last_move(r) for r in known.itertuples()], ok=known["fits"].map({1: "yes", 0: "no"}), cr=known["gap_cr"].abs())
    cols = {"House": "House", "FM": "Manager", "Fund": "Scheme", "w": "Fund", **({"shares": "Shares held"} if key == "stock" else {"n": "Stocks"}), "b": "Index", "gb": "Gap", "cr": "Gap in ₹", "last": "Last month"}
    cols |= {"change": "Shares traded", "ok": "Mandate allows"} if key == "stock" else {"pitch": "Pitch"}
    html(f'<p class="mu wh-n">{_esc(why)} Click a row to open the fund.</p>')
    for s in (first, -first):
        t = known[known["gap"] * s > cut].sort_values("cr", ascending=False)
        head(f"{'Overweight' if s > 0 else 'Underweight'} {what}", f"{len(t)} funds, biggest in rupees first")
        table(t, f"wh_{key}_{s}", cols, {"Fund": PCT, "Index": PCT, "Gap": BPS, "Gap in ₹": CR, "Shares held": QTY, "Shares traded": QTY}, height=min(420, 38 + 35 * max(len(t), 1)))
    left = g[g["kind"] == "stand-in"]
    if len(left):
        html(f'<p class="mu wh-n">Left out: {len(left.drop_duplicates(["house", "Fund"]))} funds whose own benchmark publishes no weights, so over or under cannot be said.</p>')


def callers(d, co):
    """Every manager whose fund holds co, one row per person and house: those who picked it themselves first, the most money first. Nobody is
    left out: funds close to their index and funds whose index publishes no weights are here too. Fund is the biggest holding of it, to open on a click."""
    x = d[(d["Company"] == co) & (d["w"] > 0)].sort_values(["held_cr", "w"], ascending=False, na_position="last")
    none = "Name not on file"
    x = x.assign(p=x["FM"].astype(str).where(x["FM"] != x["Fund"], none).str.split(r"\s+&\s+"), last=[last_move(r) for r in x.itertuples()], etf=x["via"] >= x["w"] - .005).explode("p")
    x["p"] = x["p"].replace({"nan": none, "": none, "manager not read": none})
    x = x.drop_duplicates(["house", "p", "Fund"])
    x = x[x["etf"] == x.groupby(["house", "p"])["etf"].transform("min")]         # somebody who holds it both ways is listed for what they picked
    g = x.groupby(["house", "House", "p"], as_index=False, sort=False).agg(
        n=("Fund", "size"), Fund=("Fund", "first"), funds=("Fund", ", ".join), held_cr=("held_cr", lambda s: s.sum(min_count=1)), w=("w", "max"), last=("last", "first"), etf=("etf", "first"))
    g["how"] = g["etf"].map({False: "Directly", True: "Only through an ETF"})
    return g.sort_values(["etf", "held_cr"], ascending=[True, False], na_position="last").reset_index(drop=True)


def call_list(d, co, key):
    t = callers(d, co)
    head(f"Everyone to call on {short(co)}", f"{many(len(t), 'manager')} in {many(t['house'].nunique(), 'house')} · every active fund that holds it, most money first · click a row to open the fund")
    cols = {"p": "Manager", "House": "House", "funds": "Funds holding it", "held_cr": "Held", "w": "Biggest weight", "last": "Last month"} | ({"how": "Held how"} if t["etf"].any() else {})
    table(t, f"{key}_{co}_all", cols, {"Held": CR, "Biggest weight": PCT, "Manager": st.column_config.Column(width=190), "Funds holding it": st.column_config.Column(width=330),
          "Last month": st.column_config.Column(help="what the fund with the most money in it did last month")}, height=min(460, 38 + 35 * max(len(t), 1)))
    html('<p class="mu wh-n">Managers who run a fund together each have a row with the whole holding, so do not add the rows up. Index funds are left out: they cannot act on a call.</p>')


# ── managers and funds ───────────────────────────────────────────────────────
def who_holds(d):
    """The stock searched last is carried here, so this page answers the same question as the others."""
    ss, opts = st.session_state, {k[1]: v for k, v in names().items() if not k[0]}
    if "wm_co" not in ss and ss.get("last_stock") in opts:
        ss["wm_co"] = ss["last_stock"]
    co = st.selectbox("Who holds a stock", list(opts), index=None, key="wm_co", format_func=lambda o: opts.get(o, str(o)), placeholder="Stock… (try Jupiter Life)")
    if co:
        ss["last_stock"] = co
        call_list(d, co, "wm")


def managers():
    d = perf()
    if d.empty:
        st.info("No house has been rated yet.")
        return
    who_holds(books())
    head("How each fund is doing against its own benchmark", f"official returns after fees, AMFI, {B.performance()['as_of'].iloc[0]} · insurers do not report there, so theirs are worked out from holdings")
    a, b, c = st.columns([2, 3, 1], vertical_alignment="bottom")
    groups = d["Mandate"].value_counts()
    md = a.selectbox("Type of fund", ["Every type", *groups.index], key="wm_md", format_func=lambda m: m if m == "Every type" else f"{m} ({groups[m]})")
    hs = b.multiselect("Fund houses", sorted(d["house"].unique(), key=lambda h: PC.PROVIDERS[h]["name"]), key="wm_h", format_func=lambda h: PC.PROVIDERS[h]["name"], placeholder="Every house")
    y = int((c.segmented_control("Over", ["1Y", "3Y", "5Y"], default="1Y", key="wm_y") or "1Y")[0])
    d = d[(d["Mandate"] == md) | (md == "Every type")]
    d = d[d["house"].isin(hs)] if hs else d
    d = d.assign(g=d[f"gap{y}"], ret=d[f"ret_{y}y"], bench=d[f"bench_{y}y"]).dropna(subset=["g"])
    if d.empty:
        html(f'<p class="mu">No fund of this type has a {y}-year record.</p>')
        return
    ahead = d["g"] > 0
    stat([("Ahead of benchmark", f"{ahead.sum()} of {len(d)}", f"over {y} year{'s' if y > 1 else ''}", "up"),
          ("Typical gap", f"{d['g'].median():+.1f} pp", "the middle fund, a year" if y > 1 else "the middle fund", "up" if d["g"].median() > 0 else "dn"),
          ("Best", _esc(d.loc[d["g"].idxmax(), "Fund"]), f"{d.loc[d['g'].idxmax(), 'House']} · {d['g'].max():+.1f} pp", ""),
          ("Furthest behind", _esc(d.loc[d["g"].idxmin(), "Fund"]), f"{d.loc[d['g'].idxmin(), 'House']} · {d['g'].min():+.1f} pp", "")])
    x = d.dropna(subset=["Active_share"])
    if len(x) > 2:
        fig = go.Figure()
        for s, col, nm in ((True, GREEN, "Ahead of its benchmark"), (False, RED, "Behind it")):
            p = x[(x["g"] > 0) == s]
            fig.add_scatter(x=p["Active_share"], y=p["g"], mode="markers", name=nm, customdata=p[["house", "Fund"]].values,
                            marker=dict(color=col, opacity=.72, line=dict(color="#fff", width=1), size=(p["aum_cr"].fillna(100).clip(lower=100) ** .5 / 6).clip(6, 44)),
                            hovertext=[f"<b>{_esc(r.Fund)}</b> · {_esc(r.House)}<br>{_esc(r.FM)}<br>{r.g:+.1f} pp vs {_esc(r.benchmark)}<br>active share {r.Active_share:.0f}%"
                                       for r in p.itertuples()], hoverinfo="text")
        fig.update_xaxes(title="Active share: how different the book is from its benchmark", ticksuffix="%")
        fig.update_yaxes(title=f"Gap to its benchmark over {y}Y (pp{' a year' if y > 1 else ''})")
        T.zero_line(T.polish(fig, height=460), "y")
        fig.update_layout(legend=dict(orientation="h", y=1.08, x=0))
        ev = st.plotly_chart(fig, width="stretch", key=f"wm_dots_{md}_{y}", on_select="rerun", selection_mode="points", config={"displayModeBar": False})
        pts = ev["selection"]["points"]
        if pts and pts[0].get("customdata"):
            open_fund(*pts[0]["customdata"][:2])
        html('<p class="mu wh-n">One dot per fund, sized by AUM. Click a dot to open it. Bottom right (different, and behind) is where a new idea is wanted most.</p>')
    people = d.assign(p=d["FM"].str.split(r"\s+&\s+")).explode("p")
    people = people[~people["p"].isin(["nan", "", "manager not read"])]
    w = people["aum_cr"].fillna(1)
    pg = people.assign(wg=people["g"] * w, w=w).groupby(["house", "House", "p", "Mandate"], as_index=False).agg(wg=("wg", "sum"), w=("w", "sum"), n=("Fund", "nunique"), Fund=("Fund", "first"), aum_cr=("aum_cr", lambda s: s.sum(min_count=1)))
    pg["g"] = pg["wg"] / pg["w"]
    head("Managers, by type of fund", "one line per manager and mandate, by fund size; a manager's mid-cap and pharma records are never blended")
    pg["why"] = ["Behind: open to new ideas" if v < -2 else "Ahead: add to what works" if v > 2 else "Close to benchmark" for v in pg["g"]]
    order = st.segmented_control("Order", ["Furthest behind", "Furthest ahead", "Biggest"], default="Furthest behind", key="wm_o") or "Furthest behind"
    pg = pg.sort_values({"Biggest": "aum_cr"}.get(order, "g"), ascending=order == "Furthest behind")
    table(pg, "wm_people", {"p": "Manager", "House": "House", "Mandate": "Type of fund", "n": "Funds", "aum_cr": "AUM", "g": "Gap to benchmark", "why": "Why call"},
          {"AUM": CR, "Gap to benchmark": num(format="%+.1f pp")}, height=420)
    head("Every fund, with its benchmark", "the official benchmark of each scheme, from AMFI's scheme performance page (SEBI first-tier)")
    d = d.assign(src=d["official"].map({True: "AMFI", False: "from holdings"})).sort_values("g", ascending=False)
    table(d, "wm_funds", {"House": "House", "Fund": "Scheme", "FM": "Manager", "Mandate": "Type", "benchmark": "Benchmark", "aum_cr": "AUM", "ret": f"Fund {y}Y", "bench": f"Benchmark {y}Y",
                          "g": "Gap", "Active_share": "Active share", "src": "Returns"},
          {"AUM": CR, f"Fund {y}Y": num(format="%.1f%%"), f"Benchmark {y}Y": num(format="%.1f%%"), "Gap": num(format="%+.1f pp"), "Active share": num(format="%.0f%%")}, height=480)


# ── what changed ─────────────────────────────────────────────────────────────
def changes():
    d, c = books(), calls()
    t = d.dropna(subset=["trade_cr"]) if len(d) else d
    if t.empty:
        st.info("No trades on file yet.")
        return
    m = d.groupby("house")["Month"].max().value_counts()
    head("What the houses bought and sold", f"real trades in each house's latest month ({pd.Timestamp(m.index[0] + '-01'):%b %Y} for {m.iloc[0]} of {m.sum()}), price moves removed, in rupees")
    x = d.dropna(subset=["Since"]).drop_duplicates("house")
    x = x[(pd.PeriodIndex(x["Month"], freq="M") - 1).strftime("%Y-%m") != x["Since"]]
    if len(x):
        html('<p class="mu wh-n">A month was not published, so these cover a longer spell: ' + _esc(", ".join(f"{r.House} ({r.Since} to {r.Month})" for r in x.itertuples())) + ".</p>")
    g = t.groupby("Company").agg(cr=("trade_cr", "sum"), up=("trade", lambda s: (s > 0).sum()), dn=("trade", lambda s: (s < 0).sum()), n=("change", SH.total)).sort_values("cr")
    a, b = st.columns(2, gap="large")
    for col, x, name, colr in ((a, g.tail(12)[::-1], "Most bought", GREEN), (b, g.head(12), "Most sold", RED)):
        with col:
            bars([short(i) for i in x.index], list(x["cr"]), list(map(cr, x["cr"])), [colr] * len(x), f"wc_{name}", title=name,
                 hover=[f"<b>{_esc(short(i))}</b><br>{cr(r.cr)} · {SH.text(r.n, True)} shares<br>{r.up} funds bought, {r.dn} sold" for i, r in x.iterrows()])
    s = t.groupby("Sector")["trade_cr"].sum().sort_values(ascending=False)
    s = s[s.abs() > 50]
    head("Money moving between sectors", "net real buying across every house")
    bars(list(s.index), list(s), list(map(cr, s)), [GREEN if v > 0 else RED for v in s], "wc_sec")
    head("New buys and full exits", "a stock a fund did not hold the month before, or no longer holds")
    n = t[t["action"].isin(["New", "Exit"])].assign(Stock=lambda x: x["Company"].map(short), cr=lambda x: x["trade_cr"].abs(), pl=lambda x: x["BB"].map(c["rating"]).fillna("—"))
    k = st.segmented_control("Show", ["New buys", "Full exits"], default="New buys", key="wc_k") or "New buys"
    n = n[n["action"] == ("New" if k == "New buys" else "Exit")].sort_values("cr", ascending=False).head(200)
    table(n, "wc_new", {"Stock": "Stock", "pl": "PL rating", "House": "House", "Fund": "Scheme", "FM": "Manager", "cr": "Size", "change": "Shares", "w": "Weight now"}, {"Size": CR, "Shares": QTY, "Weight now": PCT}, height=420)
    head("Crowded names, and PL Buys few own", "how many funds hold each stock · few holders and a PL Buy means a story most managers have not heard")
    act = d[["house", "Fund"]].drop_duplicates().shape[0]
    o = d[d["w"] > 0].groupby("Company").agg(BB=("BB", "first"), funds=("Fund", "size"), houses=("house", "nunique"), cr=("held_cr", "sum"), n=("shares", SH.total))
    a, b = st.columns(2, gap="large")
    with a:
        x = o.sort_values("funds", ascending=False).head(15).reset_index()
        st.dataframe(pd.DataFrame({"Most owned": x["Company"].map(short), "Funds": x["funds"], "Houses": x["houses"], "Held": x["cr"], "Shares": x["n"], "PL rating": x["BB"].map(c["rating"]).fillna("—")}),
                     hide_index=True, width="stretch", column_config={"Held": CR, "Shares": QTY, "Funds": num(help=f"of {act} funds")})
    with b:
        x = c[c["rating"].isin(BUY)].join(o.dropna(subset=["BB"]).set_index("BB")[["funds", "houses", "cr"]]).fillna({"funds": 0, "houses": 0, "cr": 0}).sort_values(["funds", "upside"], ascending=[True, False]).head(15)
        st.dataframe(pd.DataFrame({"PL Buys few own": x["company"].map(short), "Funds": x["funds"].astype(int), "Houses": x["houses"].astype(int), "Upside": x["upside"], "PL rating": x["rating"]}),
                     hide_index=True, width="stretch", column_config={"Upside": num(format="%+.0f%%")})
