"""ICICI Prudential Life: fund-universe discovery for the provider layer.

The ICICI dashboard itself is unchanged (app.py / data.py / engine.py read the holdings workbook). This file
only writes data/icici/fund_universe.json: every ICICI fund the repo knows, with its SFIN, manager, AUM and
benchmark, where each came from, and how sure we are.

iciciprulife.com refuses automated requests (HTTP 403, robots.txt included), so the site is checked and the
refusal is logged, never worked around. The fund list comes from the ICICI factsheet extract already in the
repo (assets/fund_factsheet.csv) and the funds present in the holdings workbook.
"""
import datetime as dt
import json
import os

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "data", "icici", "fund_universe.json")
SITE = "https://www.iciciprulife.com/fund-performance.html"


def classify(equity_pct):
    """No mandate bands in the factsheet extract, so this uses the actual equity weight (stated in the output)."""
    if equity_pct is None or pd.isna(equity_pct):
        return "Unclassified"
    return "Pure Equity" if equity_pct >= 80 else "Hybrid" if equity_pct >= 20 else "Debt"


def discover(log=print):
    site = "not checked"
    try:
        from providers.sbi_life import http_get
        http_get(SITE, timeout=30)
        site = "reachable"
    except Exception as e:
        site = f"refused automated access ({e}); not worked around"
    log(f"icici: {SITE}: {site}")
    fs = pd.read_csv(os.path.join(HERE, "assets", "fund_factsheet.csv"))
    latest = fs["Month"].iloc[0] if len(fs) else None
    funds = []
    for r in fs.itertuples(index=False):
        sfin = None if pd.isna(r.SFIN) else " ".join(str(r.SFIN).split())
        funds.append(dict(fund_name=r.Fund, sfin=sfin, manager=r.FM, aum_cr=round(r.AUM_mn / 10, 2) if pd.notna(r.AUM_mn) else None,
                          equity_pct=r.Equity_pct, debt_pct=r.Debt_pct, benchmark=None if pd.isna(r.Benchmark_name) else r.Benchmark_name,
                          classification=classify(r.Equity_pct), classification_basis="actual equity % (no mandate band in source)",
                          status="Active (in the latest factsheet)", as_of=r.Month,
                          source="assets/fund_factsheet.csv (ICICI Pru Life monthly factsheet)",
                          confidence="high" if sfin else "medium (no SFIN printed)"))
    try:
        import data as D
        core = D.load_core()
        known = {f["fund_name"] for f in funds}
        for fund, fm in sorted(core["fund_fm"].items()):
            if fund not in known:
                funds.append(dict(fund_name=fund, sfin=None, manager=fm, aum_cr=None, equity_pct=None, debt_pct=None,
                                  benchmark=None, classification="Unclassified", classification_basis="not in factsheet",
                                  status="In holdings workbook only", as_of=None, source="ICICI holdings workbook",
                                  confidence="medium"))
    except Exception as e:  # the workbook is optional for discovery
        log(f"icici: holdings workbook not read: {e}")
    sf = [f["sfin"] for f in funds if f["sfin"]]
    assert len(sf) == len(set(sf)), "duplicate ICICI SFIN"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    doc = dict(provider="icici", generated=dt.datetime.now().isoformat(timespec="seconds"), latest_factsheet=latest,
               website=dict(url=SITE, status=site), funds=funds)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False, default=str)
    log(f"icici: {len(funds)} funds written to {OUT}")
    return doc


if __name__ == "__main__":
    discover()
