"""assets/month_prices.csv: every held or indexed stock's closing price at each month-end, adjusted for dividends, splits and
bonuses (Yahoo Finance, NSE line first, BSE second). One row per company, one column per month-end.

A stock that OPENS more than 25% away from the last close did not trade there: it is a demerger, or a split Yahoo has not adjusted.
That day is treated as no change, so holders are not shown a loss they did not have; assets/price_breaks.csv lists each. A stock that
opens near the last close and falls 36% during the day (PB Fintech, 24 Sep 2026; futures stocks have no circuit limit) really fell,
and is left alone.

Returns in the app come from these. scripts/verify.py checks them against AMFI's official benchmark returns.
Run:  py scripts/month_prices.py            adds the months and companies the file lacks
      py scripts/month_prices.py --all      downloads everything again (after a split, old prices change too)"""
from __future__ import annotations

import datetime as dt
import glob
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import pandas as pd  # noqa: E402

OUT = os.path.join(HERE, "assets", "month_prices.csv")


def wanted():
    """{company: NSE symbol} for every company in a house file or an index, and the month-ends those files use."""
    import engine as E
    names = E.company_names()
    t = pd.read_csv(os.path.join(HERE, "assets", "company_names.csv"), dtype=str).fillna("")
    sym = {c: s for c, s in zip(t["Company"], t["symbol"]) if s}
    cos, dates = set(), set()
    for p in glob.glob(os.path.join(HERE, "*_data.csv")) + glob.glob(os.path.join(HERE, "*_hybrid.csv")):
        d = pd.read_csv(p, encoding="utf-8-sig", usecols=["Company", "Date"], dtype=str)
        cos |= {names.get(c, (c,))[0] for c in d["Company"].dropna().unique()}
        n = pd.to_datetime(d["Date"], format="mixed", dayfirst=True, errors="coerce").value_counts()
        dates |= set(n[n > 500].index)
    cos |= set(pd.read_csv(os.path.join(HERE, "assets", "index_weights.csv"), usecols=["Company"])["Company"])
    return {c: sym[c] for c in cos if c in sym}, sorted(dates)


def closes(tickers, start):
    import yfinance as yf
    out = []
    for i in range(0, len(tickers), 80):
        d = yf.download(tickers[i:i + 80], start=start, auto_adjust=True, progress=False, threads=True, group_by="column")
        if len(d):
            out.append(d[["Close", "Open"]])
        print(f"  {min(i + 80, len(tickers))}/{len(tickers)}", flush=True)
    return pd.concat(out, axis=1) if out else pd.DataFrame()


def mend(q, o):
    """(closes with each one-day break taken out, [(date, % move)]). q: closes, o: opens, same dates."""
    r, gap = q / q.shift(1), o / q.shift(1)
    out = lambda x: (x < .75) | (x > 1 / .75)
    bad = r[out(r) & (out(gap) | ~(gap > 0))]
    f = pd.Series(1.0, index=q.index)
    for d, x in bad.items():
        f[f.index < d] *= x
    return q * f, [(d.date(), round((x - 1) * 100, 1)) for d, x in bad.items()]


def build(everything=False, log=print):
    sym, dates = wanted()
    old = pd.read_csv(OUT, index_col="Company") if os.path.exists(OUT) and not everything else pd.DataFrame()
    cols = [d.strftime("%Y-%m-%d") for d in dates]
    # adjusted prices are only comparable inside one download, so a company is always fetched whole
    need = sym if not len(old) or set(cols) - set(old.columns) else {c: s for c, s in sym.items() if c not in old.index}
    start = (dates[0] - pd.Timedelta(days=12)).strftime("%Y-%m-%d")
    px = closes(sorted({s + ".NS" for s in need.values()}), start) if need else pd.DataFrame()
    col = lambda t, k, s: t[(k, s)] if (k, s) in t else None
    miss = [s for s in set(need.values()) if (c := col(px, "Close", s + ".NS")) is None or c.notna().sum() < 5]
    bo = closes(sorted(s + ".BO" for s in miss), start) if miss else pd.DataFrame()
    rows, breaks = {}, []
    for c, s in need.items():
        t, n = (px, s + ".NS") if s not in miss else (bo, s + ".BO")
        q = col(t, "Close", n)
        if q is None or q.notna().sum() < 5:
            continue
        q = q.dropna()
        o = col(t, "Open", n).reindex(q.index)
        q.index = o.index = pd.DatetimeIndex(q.index).tz_localize(None)
        q, br = mend(q, o)
        breaks += [(c, *b) for b in br]
        rows[c] = {k: round(float(v.iloc[-1]), 4) for k, d in zip(cols, dates)
                   if len(v := q[(q.index <= d) & (q.index > d - pd.Timedelta(days=7))])}     # suspended for a week = no price
    new = pd.DataFrame.from_dict(rows, orient="index")
    df = pd.concat([old[~old.index.isin(new.index)], new]).reindex(columns=cols).sort_index()
    df.index.name = "Company"
    df.to_csv(OUT)
    path = os.path.join(HERE, "assets", "price_breaks.csv")
    keep = pd.read_csv(path) if os.path.exists(path) and len(old) else pd.DataFrame(columns=["Company", "Date", "Move_pct"])
    keep = pd.concat([keep[~keep["Company"].isin(list(rows))], pd.DataFrame(breaks, columns=keep.columns)])
    keep.sort_values(["Date", "Company"]).to_csv(path, index=False)
    log(f"{len(df)} companies x {len(cols)} month-ends ({cols[0]} to {cols[-1]}); no price for {len(set(sym) - set(df.index))}: {sorted(set(sym) - set(df.index))[:15]}")
    return df


if __name__ == "__main__":
    build("--all" in sys.argv)
