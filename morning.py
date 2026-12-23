"""Ten calls for today: PL's best calls across every house, moved up when something happened that makes today the day to make them.

The call itself is who.best_calls (PL's rating, the gap to the benchmark in rupees, inside the mandate). This only orders them. Every reason is a
fact with a date: PL changed its view, results are due, the price moved, a big deal was printed, or the fund itself just traded the other way."""
from __future__ import annotations

import os

import pandas as pd
import streamlit as st

import provider_ctx as PC
import webdata as W
import who as H
from signals import short

HERE = os.path.dirname(os.path.abspath(__file__))
N, LOOK = 10, 120              # calls shown; the best calls considered for them
MOVE, SOON, FRESH = 3.0, 7, 10       # % in a day; days to results; days a rating change stays news


def pl_news(today):
    """{BB code: (points, text)} from PL's rating logbook."""
    p = os.path.join(HERE, "assets", "pl_rating_log.csv")
    if not os.path.exists(p):
        return {}
    g = pd.read_csv(p, dtype=str, keep_default_na=False)
    g["d"] = pd.to_datetime(g["as_of"], errors="coerce")
    out = {}
    for r in g[(g["d"] >= today - pd.Timedelta(days=FRESH)) & (g["d"] <= today)].itertuples():
        t, day = str(r.change).lower(), f"{r.d.day} {r.d:%b}"
        if "dropped" in t:
            continue
        what = (3, f"PL moved it to {r.new_rating.title()} on {day}") if "grade" in t else (3, f"PL started covering it on {day}") if "new" in t else \
            (2, f"PL changed its target to ₹{float(r.new_tp):,.0f} on {day}") if r.new_tp else None
        if what and what[0] >= out.get(r.ticker, (0,))[0]:
            out[r.ticker] = what
    return out


def reasons(r, news, due, quotes, big, today):
    """[(points, text)] for one call, strongest first."""
    out, buy = [], r.ask_cr > 0
    if r.BB in news:
        out.append(news[r.BB])
    if r.Company in due:
        n = (due[r.Company] - today).days
        out.append((2.5 if n <= 3 else 2, "reports today" if n == 0 else "reports tomorrow" if n == 1 else f"reports on {due[r.Company].day} {due[r.Company]:%b}"))
    q = quotes.get(r.Company)
    if q and abs(q["pct"]) >= MOVE:
        up = q["pct"] > 0
        out.append((2 if up != buy else 1.5, f"{'up' if up else 'down'} {abs(q['pct']):.1f}% " + ("today" if q["time"].date() == today.date() else f"on {q['time'].day} {q['time']:%b}")))
    others = [b for b in big.get(r.Company, []) if b["house"] != r.house and (b["cr"] > 0) == buy]
    if others:
        b = max(others, key=lambda b: abs(b["cr"]))
        out.append((2, f"{b['who']} {'bought' if b['cr'] > 0 else 'sold'} ₹{abs(b['cr']):,.0f} cr on {b['date'].day} {b['date']:%b}"))
    if r.trade == r.trade and abs(r.trade) >= .1 and (r.trade > 0) != buy:
        out.append((1, f"they {'sold' if r.trade < 0 else 'added'} {abs(r.trade) * 100:.0f} bps last month"))
    return sorted(out, reverse=True, key=lambda t: t[0])


def pick(x, why, done=frozenset(), n=N):
    """n calls: one per house, a stock at most twice. x is who.best_calls' order; why(row) gives the reasons."""
    x = x[x["ask_cr"].abs() >= H_MIN].head(LOOK * 5).drop_duplicates(["house", "Company"]).copy()
    x = x[[(h, c) not in done for h, c in zip(x["house"], x["Company"])]]
    if x.empty:
        return x.assign(why=[])
    x["base"] = x["score"].rank(pct=True) * 2
    rs = [why(r) for r in x.itertuples()]
    x["why"] = [" · ".join(t for _, t in r[:2]) for r in rs]
    x["rank"] = x["base"] + [sum(p for p, _ in r[:2]) for r in rs]
    out, houses, stocks = [], set(), {}
    for i, r in x.sort_values("rank", ascending=False).iterrows():
        if r["house"] in houses or stocks.get(r["Company"], 0) >= 2:
            continue
        houses.add(r["house"])
        stocks[r["Company"]] = stocks.get(r["Company"], 0) + 1
        out.append(i)
        if len(out) == n:
            break
    return x.loc[out]


H_MIN = 5                      # ₹ cr: a smaller order is not worth a morning call


def already_bought(big, x):
    """Calls the house has answered since its last portfolio: a block deal of at least half the ask, the same way."""
    out = set()
    for r in x.itertuples():
        got = sum(b["cr"] for b in big.get(r.Company, []) if b["house"] == r.house)
        if got * r.ask_cr > 0 and abs(got) >= .5 * abs(r.ask_cr):
            out.add((r.house, r.Company))
    return out


def facts(d, x, today):
    """(result dates, prices, big deals): whatever has arrived. A source still loading only means one reason fewer."""
    import deals
    import season
    sym = season.symbols()
    due = {}
    rows = W.results_calendar() if W.ready(W.results_calendar) else (W.results_calendar() or [])
    ev = season.calendar(rows, sym, today)
    ev = ev[ev["Company"].notna() & (ev["Date"] <= today + pd.Timedelta(days=SOON))]
    due = dict(zip(ev["Company"], ev["Date"]))
    want = {n: sym[n] + ".NS" for n in x["Company"].drop_duplicates().head(LOOK // 2) if n in sym}
    qs = W.quotes(tuple(want.values())) or {}
    big = {}
    try:
        g, _ = deals.read(d)
        for r in g[g["inst"] & (g["cr"].abs() >= deals.SMALL) & g["Company"].notna()].itertuples():
            who = (PC.PROVIDERS[r.house].get("short") or PC.PROVIDERS[r.house]["name"]) if r.house in PC.PROVIDERS else deals.label(r.client)
            big.setdefault(r.Company, []).append(dict(house=r.house, cr=r.cr, date=r.date, who=who))
    except Exception:                                    # the list is an extra here; its own page says when NSE is down
        pass
    return due, {n: qs[s] for n, s in want.items() if qs.get(s)}, big


def logged(today):
    """Calls made in the last two weeks, when the log may be read here."""
    import calllog
    if calllog.LIVE and not st.session_state.get("desk_open"):
        return set()
    g = calllog.load()
    return set(zip(g.loc[pd.to_datetime(g["date"], errors="coerce") >= today - pd.Timedelta(days=14), "house"], g.loc[pd.to_datetime(g["date"], errors="coerce") >= today - pd.Timedelta(days=14), "company"]))


def text(t, today):
    """The list as plain text, for a phone or an email."""
    return "\n".join([f"PL calls for {today.day} {today:%B %Y}", ""] + [
        f"{i}. {r.House}: {r.FM}\n   {r.Call} ({r.rating.title()}, {r.upside:+.0f}%). {r.why or 'Biggest gap at this house'}." for i, r in enumerate(t.itertuples(), 1)])


def panel():
    d, c = H.books(), H.calls()
    x = H.best_calls(d, c) if len(d) else pd.DataFrame()
    if x.empty:
        return
    today = pd.Timestamp.now(tz="Asia/Kolkata").normalize().tz_localize(None)
    due, qs, big = facts(d, x, today)
    news = pl_news(today)
    t = pick(x, lambda r: reasons(r, news, due, qs, big, today), logged(today) | already_bought(big, x.head(LOOK * 5)))
    if t.empty:
        return
    t = t.assign(Call=[f"{'Buy' if v > 0 else 'Trim'} {short(n)}, ₹{abs(v):,.0f} cr" for v, n in zip(t["ask_cr"], t["Company"])])
    H.head("Ten calls for today", "PL's best calls, one per house, moved up by what happened: PL's own changes, results due, price moves, block deals")
    H.table(t.assign(why=t["why"].where(t["why"] != "", "biggest gap at this house")), "mo_ten",
            {"House": "House", "FM": "Who to call", "Call": "The call", "why": "Why today", "rating": "PL says", "upside": "Upside", "Fund": "Scheme"},
            {"Who to call": st.column_config.Column(width=200), "The call": st.column_config.Column(width=210), "Why today": st.column_config.Column(width=330), "Upside": H.num(format="%+.0f%%")})
    st.download_button("Download as text", text(t, today).encode("utf-8"), f"calls_{today:%Y%m%d}.txt", key="mo_dl")
