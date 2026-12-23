"""assets/amfi_performance.csv: AMFI's official scheme performance page, every equity, hybrid and solution fund of every AMC.

SEBI makes each AMC report its schemes against their first-tier benchmark; AMFI publishes it at
https://www.amfiindia.com/polling/amfi/fund-performance. This is the source for each fund's benchmark, and for returns after
fees. A second file, assets/amfi_month_end.csv, is the same page at the last month-end, to check our own sums against.
Run:  py scripts/amfi_performance.py"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import pandas as pd  # noqa: E402

URL = "https://www.amfiindia.com/gateway/pollingsebi/api/amfi/fundperformance"
CATS = {1: {1: "Large Cap", 2: "Large & Mid Cap", 3: "Flexi Cap", 4: "Multi Cap", 5: "Mid Cap", 6: "Small Cap", 7: "Value",
            8: "ELSS", 9: "Contra", 10: "Dividend Yield", 11: "Focused", 12: "Sectoral / Thematic", 44: "Banking & Financial Services", 45: "Services"},
        3: {30: "Aggressive Hybrid", 31: "Conservative Hybrid", 32: "Equity Savings", 33: "Arbitrage", 34: "Multi Asset", 35: "Balanced Advantage", 40: "Balanced Hybrid"},
        4: {36: "Children's Fund", 37: "Retirement Fund"}}
EXTRA = {"franklin": ("Franklin", "Templeton"), "trust": ("TRUSTMF", "Trust"), "jm": ("JM",), "jio": ("JioBlackRock", "Jio BlackRock"),
         "navi": ("Navi",), "sbimf": ("SBI",), "invesco": ("Invesco India",)}          # houses whose registry row keeps the full name


def fetch(cat, sub, day):
    body = json.dumps({"maturityType": 1, "category": cat, "subCategory": sub, "mfid": 0, "reportDate": day.strftime("%d-%b-%Y")}).encode()
    q = urllib.request.Request(URL, body, {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(q, timeout=60) as r:
        d = json.load(r)
    return d if isinstance(d, list) else d.get("data") or []


def house_of(scheme):
    """(house id, the fund's short name as the holdings files spell it), by the longest prefix that fits."""
    from providers import amc as A, invesco
    from providers.amc_registry import AMCS
    pre = [(p, h) for h, c in AMCS.items() for p in ((c["prefix"],) if c["prefix"] and "alts" not in h and c.get("kind", "AMC") == "AMC" else ()) + EXTRA.get(h, ())]
    pre += [(p, "invesco") for p in EXTRA["invesco"]]
    best = max((x for x in pre if scheme.lower().startswith(x[0].lower())), key=lambda x: len(x[0]), default=None)
    if best is None:
        return None, scheme
    return best[1], (invesco.short_name(scheme) if best[1] == "invesco" else A.Source(best[1]).short_name(scheme))


def build(day=None, name="amfi_performance.csv", log=print):
    rows = []
    for back in range(7):                                            # the page is empty on a day with no NAVs
        d = (day or dt.date.today() - dt.timedelta(days=1)) - dt.timedelta(days=back)
        if fetch(1, 1, d):
            break
    for cat, subs in CATS.items():
        for sub, label in subs.items():
            for r in fetch(cat, sub, d):
                h, f = house_of(r["schemeName"].strip())
                rows.append(dict(as_of=r["navDate"], house=h, fund=f, scheme=r["schemeName"].strip(), category=label, benchmark=r["benchmark"],
                                 aum_cr=r.get("dailyAUM"), **{f"{k}_{n}y": r.get(f"return{n}Year{w}") for n in (1, 3, 5, 10)
                                                              for k, w in (("ret", "Regular"), ("direct", "Direct"), ("bench", "Benchmark"))}))
            time.sleep(.5)
    df = pd.DataFrame(rows)
    if len(df) < 400:
        raise RuntimeError(f"AMFI returned only {len(df)} schemes: kept the old file")
    out = os.path.join(HERE, "assets", name)
    df.sort_values(["house", "fund"], na_position="last").to_csv(out + ".tmp", index=False)
    os.replace(out + ".tmp", out)
    log(f"{len(df)} schemes as of {d:%d %b %Y}; {df.house.nunique()} houses; no house for {sorted(df[df.house.isna()].scheme)[:12]}")
    return df


if __name__ == "__main__":
    build()
    build(dt.date.today().replace(day=1) - dt.timedelta(days=1), "amfi_month_end.csv")     # same window as the month-end holdings: scripts/verify.py
