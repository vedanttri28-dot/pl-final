"""assets/forward_valuation.csv: forward and trailing multiples of every NSE-listed company, from Yahoo Finance (analyst consensus).
PL's own estimates win wherever PL covers the stock; this file is for the rest. Run:  py scripts/forward_valuation.py

A multiple is kept only when it can be checked: forward P/E must equal price / forward EPS, and must be 0-300x (outside that it is a
bad share count or a near-zero profit, not a valuation). Companies no analyst follows have no forward figure and are left blank."""
from __future__ import annotations

import datetime as dt
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "assets", "forward_valuation.csv")
KEEP = {"price": "currentPrice", "eps_fwd": "forwardEps", "pe_fwd": "forwardPE", "eps_ttm": "trailingEps", "pe_ttm": "trailingPE",
        "pb": "priceToBook", "ev_ebitda": "enterpriseToEbitda", "roe": "returnOnEquity", "mcap_cr": "marketCap",
        "analysts": "numberOfAnalystOpinions", "target": "targetMeanPrice", "fy_next": "nextFiscalYearEnd"}


def clean(r):
    """One company's figures with everything that fails its own arithmetic taken out."""
    num = lambda k: r[k] if isinstance(r.get(k), (int, float)) and r[k] == r[k] else None
    out = {k: num(k) for k in KEEP}
    for pe, eps in (("pe_fwd", "eps_fwd"), ("pe_ttm", "eps_ttm")):
        ok = out[pe] and out[eps] and out["price"] and 0 < out[pe] <= 300 and abs(out["price"] / out[eps] / out[pe] - 1) < .05
        out[pe] = round(out[pe], 2) if ok else None
    for k, lo, hi in (("pb", 0, 200), ("ev_ebitda", 0, 300)):
        out[k] = round(out[k], 2) if out[k] and lo < out[k] <= hi else None
    out["roe"] = round(out["roe"] * 100, 1) if out["roe"] and abs(out["roe"]) < 2 else None
    out["mcap_cr"] = round(out["mcap_cr"] / 1e7) if out["mcap_cr"] else None
    out["fy_next"] = dt.datetime.fromtimestamp(out["fy_next"], dt.timezone.utc).strftime("%Y-%m") if out["fy_next"] else None
    return out


def fetch(sym):
    import yfinance as yf
    for wait in (0, 5, 30):
        time.sleep(wait)
        try:
            i = yf.Ticker(sym + ".NS").info
            if i.get("currentPrice"):
                return dict(symbol=sym, **clean({k: i.get(v) for k, v in KEEP.items()}), as_of=f"{dt.date.today()}")
            return None
        except Exception as e:
            if "Too Many" not in str(e) and "429" not in str(e):
                return None
    return None


def main():
    syms = pd.read_csv(os.path.join(HERE, "assets", "universe.csv"), usecols=["symbol"], dtype=str)["symbol"].dropna().tolist()
    old = pd.read_csv(OUT) if os.path.exists(OUT) else pd.DataFrame(columns=["symbol", "as_of"])
    fresh = old[old["as_of"] == f"{dt.date.today()}"]                  # a second run the same day finishes the first
    todo, rows = [s for s in syms if s not in set(fresh["symbol"])], fresh.to_dict("records")

    def save():
        d = pd.DataFrame(rows, columns=["symbol", *KEEP, "as_of"])
        d = pd.concat([d, old[~old["symbol"].isin(d["symbol"])]]).sort_values("symbol")     # not answered today: last known figure, with its date
        d.to_csv(OUT, index=False)
        return d
    with ThreadPoolExecutor(6) as ex:
        for n, r in enumerate(ex.map(fetch, todo), 1):
            if r:
                rows.append(r)
            if n % 200 == 0:
                save()
                print(f"  {n}/{len(todo)}, {len(rows)} answered", flush=True)
    d = save()
    print(f"{len(d)} companies, {d['pe_fwd'].notna().sum()} with a forward P/E, {d['pe_ttm'].notna().sum()} with a trailing P/E")


if __name__ == "__main__":
    r = clean(dict(price=100, eps_fwd=5, pe_fwd=20.0, eps_ttm=2, pe_ttm=80.0))
    assert r["pe_fwd"] == 20 and r["pe_ttm"] is None                    # 100 / 2 is 50, not 80: dropped
    sys.exit(main())
