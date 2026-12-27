"""Block and bulk deals since the last published portfolios: what a fund house bought or sold this month, weeks before its holdings say so.

NSE prints the client's own name on every bulk deal (over 0.5% of a company's shares in a day) and every trade in the block window. A house's
ordinary buying in the market is not in here, so an empty line means "no big single deal", never "they did not trade"."""
from __future__ import annotations

import os
import re

import pandas as pd
import streamlit as st

import provider_ctx as PC
import webdata as W
import who as H
from signals import short

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "assets", "big_deals.csv")            # the last fetch kept with the app, for a server NSE does not answer
COLS = ["date", "symbol", "name", "client", "side", "qty", "price", "kind"]
SMALL = 5                                                      # ₹ cr: anything under this is not a story

# how NSE writes a house -> its key. An insurer and the fund house of the same group are two different clients.
BRANDS = [("icici prudential mutual", "icicimf"), ("icici prudential life", "icici"), ("icici life insurance", "icici"), ("icici prudential pension", "icicipension"), ("sbi mutual", "sbimf"), ("sbi life", "sbi"),
          ("nippon india mutual", "nippon"), ("dsp mutual", "dsp"), ("dsp blackrock mutual", "dsp"), ("ppfas mutual", "ppfas"), ("parag parikh", "ppfas"), ("union mutual", "union"),
          ("groww mutual", "groww"), ("helios mutual", "helios"), ("old bridge mutual", "oldbridge"), ("shriram mutual", "shriram"), ("mirae asset mutual", "mirae"),
          ("hsbc mutual", "hsbc"), ("bajaj finserv mutual", "bajaj"), ("aditya birla sun life mutual", "absl"), ("motilal oswal mutual", "motilal"), ("uti mutual", "uti"),
          ("pgim india mutual", "pgim"), ("baroda bnp paribas mutual", "baroda"), ("iti mutual", "iti"), ("abakkus mutual", "abakkus"), ("capitalmind mutual", "capitalmind"),
          ("samco mutual", "samco"), ("unifi mutual", "unifi"), ("bank of india mutual", "boi"), ("hdfc mutual", "hdfc"), ("axis mutual", "axis"), ("tata mutual", "tata"),
          ("bandhan mutual", "bandhan"), ("franklin templeton mutual", "franklin"), ("franklin india mutual", "franklin"), ("canara robeco mutual", "canara"), ("sundaram mutual", "sundaram"),
          ("quant mutual", "quant"), ("whiteoak capital mutual", "whiteoak"), ("360 one mutual", "360one"), ("lic mutual", "licmf"), ("quantum mutual", "quantum"), ("nj mutual", "nj"),
          ("the wealth company mutual", "wealthco"), ("taurus mutual", "taurus"), ("carnelian mutual", "carnelian"), ("jio blackrock mutual", "jio"), ("jioblackrock mutual", "jio"),
          ("invesco mutual", "invesco"), ("invesco india mutual", "invesco"), ("kotak mahindra mutual", "kotak"), ("edelweiss mutual", "edelweiss"),
          ("mahindra manulife mutual", "mahindra"), ("mahindra mutual", "mahindra")]
INSTITUTION = re.compile(r"\bmutual fund\b|\blife insurance\b|general insurance|national pension system|\bnps trust\b|pension fund (manage|ltd|limited)", re.I)
FOREIGN = re.compile(r"factory mutual|american funds", re.I)


def house_of(client):
    """(house key or None, True when it is an Indian fund house, insurer or pension manager)"""
    t = re.sub(r"[^a-z0-9 ]", " ", str(client).lower())
    t = re.sub(r"\s+", " ", t).strip()
    k = next((k for b, k in BRANDS if t.startswith(b)), None)
    return k, bool(k or INSTITUTION.search(t) and not FOREIGN.search(t))


def since(d):
    """The first day the portfolios on file cannot know about."""
    return pd.Timestamp(d["Month"].max() + "-01") + pd.offsets.MonthBegin(1)


def tidy(rows):
    """One line per client, stock and day: a block deal also printed as a bulk deal counts once, and a trader's same-day buy and sell cancel."""
    d = pd.DataFrame(rows, columns=COLS)
    if d.empty:
        return d.assign(cr=[])
    d["client"] = d["client"].str.replace(r"\s+", " ", regex=True).str.strip()
    d["date"] = pd.to_datetime(d["date"])
    k = ["date", "symbol", "client", "side"]
    both = d.groupby(k + ["kind"], as_index=False).agg(name=("name", "first"), qty=("qty", "sum"), val=("qty", lambda q: (q * d.loc[q.index, "price"]).sum()))
    both = both.sort_values("qty", ascending=False).drop_duplicates(k)          # the bulk list repeats the block: the bigger total has it all
    s = both["side"].map({"BUY": 1, "SELL": -1}).fillna(0)
    both["net"], both["cash"] = both["qty"] * s, both["val"] * s / 1e7
    g = both.groupby(["date", "symbol", "client"], as_index=False).agg(name=("name", "first"), qty=("net", "sum"), cr=("cash", "sum"), traded=("qty", "sum"), val=("val", "sum"),
                                                                     kind=("kind", lambda x: " + ".join(sorted(set(x)))))
    g = g[g["qty"].abs() >= .2 * g["traded"]]                                   # bought and sold much the same amount: trading, not a view
    return g.assign(side=g["qty"].map(lambda q: "BUY" if q > 0 else "SELL"), price=g["val"] / g["traded"]).reset_index(drop=True)


def on_file():
    return pd.read_csv(FILE).to_dict("records") if os.path.exists(FILE) else []


def save(start):
    """Fetch now and keep the result with the app (scripts/monthly.py)."""
    rows = W.big_deals.__wrapped__(f"{start:%d-%m-%Y}", f"{pd.Timestamp.now(tz='Asia/Kolkata'):%d-%m-%Y}")
    import season
    pl = set(H.calls().index)
    code = {co: bb for co, bb in H.E.company_names().values()}
    want = {season.norm(s) for n, s in season.symbols().items() if code.get(n) in pl}
    keep = [r for r in rows if house_of(r["client"])[1] or season.norm(r["symbol"]) in want]      # what the page shows; not every trader in the country
    pd.DataFrame(keep, columns=COLS).to_csv(FILE, index=False)
    return len(keep)


def read(d):
    """(deals, live?) since the last portfolios, with the stock, the house and the PL rating found."""
    import season
    a, now = since(d), pd.Timestamp.now(tz="Asia/Kolkata")
    args = (f"{a:%d-%m-%Y}", f"{now:%d-%m-%Y}")
    rows = W.big_deals(*args)
    live = W.ready(W.big_deals, *args)
    g = tidy(rows if live else [r for r in on_file() if pd.Timestamp(r["date"]) >= a])
    co = {season.norm(s): n for n, s in season.symbols().items()}
    hs = [house_of(c) for c in g["client"]]
    g = g.assign(Company=[co.get(season.norm(s)) for s in g["symbol"]], house=[h for h, _ in hs], inst=[i for _, i in hs])
    return g, live


def meaning(r, held):
    """What the deal means against what that house was last seen holding."""
    if r.house not in PC.PROVIDERS:
        return "holdings not on file"
    had = held.get((r.house, r.Company), 0.0)
    if had < .5:
        return "was not in their last portfolio"
    if r.cr > 0:
        return f"adds to ₹{had:,.0f} cr"
    return f"sold {min(100, 100 * -r.cr / had):.0f}% of ₹{had:,.0f} cr" if -r.cr < .95 * had else "sold out, or nearly"


def label(client):
    t = " ".join(w if w in ("SBI", "ICICI", "HDFC", "UTI", "DSP", "HSBC", "LIC", "NPS", "PGIM", "ITI", "NJ", "AIA", "BNP") else w.capitalize() for w in str(client).split())
    return t.replace("Company Limited", "").replace("Co Ltd", "").strip()


def panel(d, c):
    g, live = read(d)
    a = since(d)
    H.head("Since the last portfolios: block and bulk deals", f"NSE's own list from {a.day} {a:%b}, name by name · a first look at this month, before holdings come out")
    if g.empty:
        H.html('<p class="mu wh-n">NSE has not answered yet; this fills in by itself in a moment.</p>' if not live else '<p class="mu wh-n">No block or bulk deals yet this month.</p>')
        return
    if not live:
        H.html(f'<p class="mu wh-n">NSE is not answering this server right now, so this is the list saved up to {g["date"].max():%d %b}.</p>')
    code = d.dropna(subset=["BB"]).drop_duplicates("Company").set_index("Company")["BB"]
    held = d.groupby(["house", "Company"])["held_cr"].sum().to_dict()
    g = g[g["cr"].abs() >= SMALL]
    g = g.assign(Stock=[short(x) if isinstance(x, str) else str(n).title() for x, n in zip(g["Company"], g["name"])], pl=g["Company"].map(code).map(c["rating"]).fillna("—"),
                 did=g["side"].map({"BUY": "Bought", "SELL": "Sold"}), size=g["cr"].abs())
    x = g[g["inst"]].sort_values(["date", "size"], ascending=False)
    x = x.assign(who=[(PC.PROVIDERS[h].get("short") or PC.PROVIDERS[h]["name"]) if h in PC.PROVIDERS else label(k) for h, k in zip(x["house"], x["client"])],
                 means=[meaning(r, held) for r in x.itertuples()])
    b, s = x.loc[x["cr"] > 0, "cr"].sum(), -x.loc[x["cr"] < 0, "cr"].sum()
    H.html(f'<p class="mu wh-n">{H.many(len(x), "deal")} by {H.many(x["who"].nunique(), "Indian institution")}: ₹{b:,.0f} cr bought, ₹{s:,.0f} cr sold.</p>')
    cfg = {"Date": st.column_config.DateColumn(format="D MMM"), "Size": H.CR, "Price": H.num(format="₹%,.1f")}
    cols = {"date": "Date", "who": "Who", "did": "Did", "Stock": "Stock", "size": "Size", "price": "Price", "pl": "PL rating", "means": "Against their last portfolio"}
    st.dataframe(x[list(cols)].rename(columns=cols), hide_index=True, width="stretch", key="bd_inst", height=min(460, 38 + 35 * max(len(x), 1)),
                 column_config={**cfg, "Against their last portfolio": st.column_config.Column(width=230)})
    o = g[~g["inst"] & g["pl"].ne("—")].sort_values(["date", "size"], ascending=False)
    with st.expander(f"Everyone else, in stocks with a PL rating ({len(o)})"):
        cols = {"date": "Date", "client": "Who", "did": "Did", "Stock": "Stock", "size": "Size", "price": "Price", "pl": "PL rating"}
        st.dataframe(o.assign(client=o["client"].map(label))[list(cols)].rename(columns=cols), hide_index=True, width="stretch", key="bd_rest", height=min(460, 38 + 35 * max(len(o), 1)), column_config=cfg)
    H.html('<p class="mu wh-n">Only deals above 0.5% of a company, or done in the block window, on NSE. A house buying quietly in the market does not show here, so no line is not proof of no trade. '
           f'Deals under ₹{SMALL} cr and same-day in-and-out trading are left out.</p>')


@st.fragment(run_every="20s")
def _loading(args):
    if W.ready(W.big_deals, *args):
        st.rerun()


def show():
    d, c = H.books(), H.calls()
    if d.empty:
        return
    panel(d, c)
    args = (f"{since(d):%d-%m-%Y}", f"{pd.Timestamp.now(tz='Asia/Kolkata'):%d-%m-%Y}")
    if not W.ready(W.big_deals, *args) and not st.session_state.get("_bd_tries", 0) > 5:
        st.session_state["_bd_tries"] = st.session_state.get("_bd_tries", 0) + 1
        _loading(args)
