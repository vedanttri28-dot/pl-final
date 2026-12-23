"""Build sbi_data.csv: SBI Life's equity funds in exactly the layout of icici_data.csv, so the same
engine and the same app run on it.

Sources, all SBI Life's own public documents:
  * holdings   data/sbi/<YYYY-MM>/portfolio/<SFIN>.pdf   (monthly per-fund portfolio, every stock)
  * managers   data/sbi/<YYYY-MM>/normalized.json        (the month's ULIP newsletter)
  * benchmark, AUM, equity/debt actual: the same newsletter
Index constituent rows (NIFTY 50 ... BSE 500) are copied from icici_data.csv: they are index data,
not ICICI's, and the engine prices every stock from them.

Rules, the same as ICICI's file:
  * equity funds only (newsletter class 'Pure Equity': equity minimum 60% or more)
  * rows = the portfolio's Equity section, plus ETFs listed anywhere (the engine looks through them)
  * one snapshot per month on the date the index rows use, and only months that have index rows
  * company names, sectors and Bloomberg codes follow icici_data.csv where the name matches;
    otherwise SBI's own name, its sector group mapped to the same taxonomy, and no code (logged)

    py -m providers.sbi_holdings
"""
from __future__ import annotations

import glob
import json
import os
import re
from collections import Counter
from datetime import datetime

import pandas as pd

import engine as E
from providers import sbi_life as S
from providers import sbi_portfolio as P

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICICI_CSV = os.path.join(HERE, "icici_data.csv")
OUT_CSV = os.path.join(HERE, "sbi_data.csv")
OUT_HYBRID = os.path.join(HERE, "sbi_hybrid.csv")   # pure equity + hybrid funds (the hybrid toggle)
FACTSHEET = os.path.join(S.ROOT, "fund_factsheet.csv")
TOP_SECTORS = os.path.join(S.ROOT, "fund_top_sectors.csv")
BENCH_MAP = os.path.join(S.ROOT, "fund_benchmark.json")
GAPS = os.path.join(S.ROOT, "data_gaps.csv")
LOG = os.path.join(S.ROOT, "warnings", "holdings_build.log")
COLS = ["Fund", "FM", "Company_icici format", "Company", "Sector", "BB code", "Date", "Weight"]

# The equity index named in each SBI benchmark -> that index's name in the holdings file.
# Blended benchmarks ('Nifty 50 (70%) CompBex (30%)') are judged on their equity index.
BENCH_INDEX = [(r"free float midcap 100|midcap 100", "Nifty Midcap 100"), (r"nifty\s*500", "NIFTY 500"),
               (r"nifty\s*100\b", "NIFTY 100"), (r"nifty\s*50\b|nifty50", "NIFTY 50")]

# SBI's spelling -> the holdings file's, where the two name the same listed company
ALIAS = {"titan industries": "Titan Company Ltd.", "indus ind bank": "IndusInd Bank Ltd.",
         "nippon etf bank bees": "Nippon India Banking ETF", "prudential private banks etf": "ICICI Prudential Private Bank ETF",
         "multi commodity exchange i": "Multi Commodity Exchange Of India Ltd.",
         "national minaral development": "NMDC Ltd.", "oberoi reality": "Oberoi Realty Ltd.",
         "escorts": "Escorts Kubota Ltd.", "eid parry": "E.I.D. - Parry (India) Ltd.",
         "housing urban develp corpn": "Housing & Urban Development Corporation Ltd.",
         "rural electrification": "REC Ltd.", "bank mahrasthra": "Bank Of Maharashtra",
         "oracle financial serv software": "Oracle Financial Services Software Ltd.",
         "raalis": "Rallis India Ltd.", "arvind mills": "Arvind Ltd.", "pcbl": "PCBL Chemical Ltd.",
         "suven pharmaceuticals": "Cohance Lifesciences Ltd."}
NOT_EQUITY_GROUPS = {"Government Securities", "Cash , Reverse Repo, TREP", "Mutual Fund"}

DROP = re.compile(r"\b(limited|ltd|the|co|company|corporation|corp|inc|india|of|and)\b")


def key(name):
    s = str(name).lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", DROP.sub(" ", s)).strip()


def _is_index(fund):
    return bool(re.search(r"nifty|bse|sensex", str(fund), re.I))


def _bench(text):
    t = str(text or "").lower()
    return next((idx for pat, idx in BENCH_INDEX if re.search(pat, t)), None)


def build(log=print):
    icici = pd.read_csv(ICICI_CSV, encoding="utf-8-sig", dtype=str)
    icici = icici[icici["Date"] != "Date"]
    icici["Fund"], icici["FM"] = icici["Fund"].str.strip(), icici["FM"].str.strip()
    icici["_d"] = pd.to_datetime(icici["Date"], format="mixed", dayfirst=True, errors="coerce")
    idx_rows = icici[icici["Fund"].map(_is_index)]
    snap = {d.strftime("%Y-%m"): d for d in sorted(idx_rows["_d"].dropna().unique())}
    import benchmarks
    snap = benchmarks.month_dates(snap)

    # name -> (Company, Sector, BB code): fund rows (ICICI's labels) win over index rows
    names = {}
    for _, r in pd.concat([idx_rows, icici[~icici["Fund"].map(_is_index)]]).iterrows():
        comp, bb = r["Company"], r["BB code"]
        src = str(r.get("Company_icici format") or "").strip().lower()
        if src in E.DEMERGED:            # ICICI files ITC Hotels / Siemens Energy under the parent: undo it here too
            comp, bb = E.DEMERGED[src]
        for n in (comp, r.get("Company_icici format")):
            if isinstance(n, str) and n.strip():
                names[key(n)] = (comp, r["Sector"], bb)

    problems, rows, unmatched = [], [], Counter()
    sector_votes = {}
    months = sorted(m for m in os.listdir(S.ROOT) if re.fullmatch(r"\d{4}-\d{2}", m)
                    and os.path.isdir(os.path.join(S.ROOT, m, "portfolio")))
    news = {m: {f["sfin"]: f for f in S.load_month(m)["funds"] if f.get("sfin")}
            for m in S.months_on_disk() if m >= "2024-12"}
    latest_news = {}
    for m in sorted(news):
        latest_news.update(news[m])
    factsheet, top, gaps, done = [], [], [], set()
    for folder in months:
        for pdf in sorted(glob.glob(os.path.join(S.ROOT, folder, "portfolio", "ULIF*.pdf"))):
            try:
                d = P.parse(pdf)
            except Exception as e:  # one unreadable file must not stop the build
                problems.append(f"{folder} {os.path.basename(pdf)}: unreadable ({e})")
                continue
            if not d["as_of"]:
                problems.append(f"{folder} {os.path.basename(pdf)}: no as-on date")
                continue
            month = datetime.strptime(d["as_of"], "%B %d, %Y").strftime("%Y-%m")  # the PDF's date wins
            sfin = d["sfin"]
            if (month, sfin) in done:  # the same fund filed twice in SBI's listing (Top 300 Fund under two SFINs)
                continue
            done.add((month, sfin))
            nl = news.get(month, {}).get(sfin) or latest_news.get(sfin)
            if not nl or nl.get("classification") not in ("Pure Equity", "Hybrid"):
                continue                 # hybrids go only to sbi_hybrid.csv (the hybrid toggle)
            cls = nl["classification"]
            if month not in snap:
                continue  # no index snapshot that month: ICICI's file has none either
            date = snap[month].strftime("%d-%m-%Y")
            fund = latest_news[sfin]["fund_name"] if sfin in latest_news else nl["fund_name"]
            fm = " & ".join(re.sub(r"^(Mr|Ms|Mrs|Dr)\.?\s+", "", x["name"]) for x in nl.get("managers") or [])
            for p in d["problems"]:
                problems.append(f"{month} {fund}: {p}")
                g = re.search(r"section Equity: holdings add to ([\d.]+)%, header printed ([\d.]+)%", p)
                if g and float(g[2]) - float(g[1]) >= 0.5:
                    gaps.append(dict(Month=month, Fund=fund, Missing_pct=round(float(g[2]) - float(g[1]), 2),
                                     Issue=f"SBI's portfolio PDF lists {float(g[1]):.2f}% of AUM in stocks but its "
                                           f"header says equity is {float(g[2]):.2f}%: the document is cut off, "
                                           f"so {float(g[2]) - float(g[1]):.2f}% of the stock list is not published"))
            for r in d["rows"]:
                etf = bool(re.search(r"\betf\b|bees", r["name"], re.I))
                if not (etf or (r["section"] or "").lower().startswith("equity")):
                    continue
                k = key(r["name"])
                k = key(ALIAS[k]) if k in ALIAS else k
                hit = names.get(k)
                if r["sector"] == "Mutual Fund" or re.search(r"mutual fund", r["name"], re.I):
                    etf = True
                if hit:
                    company, sector, bb = hit
                    if r["sector"] and r["sector"] not in NOT_EQUITY_GROUPS and cls == "Pure Equity":
                        sector_votes.setdefault(r["sector"], Counter())[sector] += 1
                else:
                    company, sector, bb = r["name"], None, ""
                    unmatched[r["name"]] += 1
                rows.append(dict(Fund=fund, FM=fm, **{"Company_icici format": r["name"]}, Company=company,
                                 Sector=sector, _sbi_sector=r["sector"], **{"BB code": bb}, Date=date,
                                 Weight=r["weight"], _etf=etf, _cls=cls))
            if nl:
                mix = {a["asset"].lower(): a.get("actual") for a in nl.get("asset_mix") or []}
                eq = next((v for k, v in mix.items() if k.startswith("equity")), None)
                debt = sum(v or 0 for k, v in mix.items() if not k.startswith("equity"))
                factsheet.append(dict(Month=pd.Timestamp(month + "-01").strftime("%b %Y"), Fund=fund, FM=fm,
                                      SFIN=sfin, AUM_mn=round(d["aum_cr"] * 10, 1) if d["aum_cr"] else None,
                                      Equity_pct=eq, Debt_pct=round(debt, 2) if eq is not None else None,
                                      Benchmark_name=nl.get("benchmark"), Classification=cls, _month=month))
                for s in nl.get("sectors") or []:
                    top.append(dict(Month=pd.Timestamp(month + "-01").strftime("%b %Y"), Fund=fund,
                                    Sector_NIC=s["sector"], Pct=s["weight"], _month=month))
    # SBI's sector group -> the taxonomy of the holdings file, by majority over the names that matched
    group_map = {g: c.most_common(1)[0][0] for g, c in sector_votes.items()}
    df = pd.DataFrame(rows)
    miss = df["Sector"].isna()
    df.loc[miss, "Sector"] = df.loc[miss, "_sbi_sector"].map(group_map)
    df.loc[df["_etf"] & df["Sector"].isna(), "Sector"] = "ETF"
    df["Sector"] = df["Sector"].fillna("Others")
    # Two SBI lines for one company in one fund-month (an ETF listed under Equity and again under Money Market,
    # a stock on two lines) are one position: add them up, because the engine keeps one row per company.
    # SBI sometimes files the same ETF under two sector groups: the line with the larger weight names the sector.
    keys = ["Fund", "FM", "Company", "BB code", "Date"]
    df["BB code"] = df["BB code"].fillna("")
    df = (df.sort_values("Weight", ascending=False).groupby(keys, sort=False, dropna=False)
            .agg(**{"Company_icici format": ("Company_icici format", lambda x: " + ".join(dict.fromkeys(x))),
                    "Sector": ("Sector", "first"), "Weight": ("Weight", "sum"), "_cls": ("_cls", "first")}).reset_index())
    df["Weight"] = df["Weight"].map(lambda v: f"{round(v, 4):g}%")
    fund_rows = df[df["_cls"] == "Pure Equity"][COLS]
    all_rows = df[COLS]

    idx = idx_rows[idx_rows["_d"].dt.strftime("%Y-%m").isin(set(pd.to_datetime(
        fund_rows["Date"], dayfirst=True).dt.strftime("%Y-%m")))][COLS]
    out = pd.concat([fund_rows, idx], ignore_index=True)
    out.to_csv(OUT_CSV + ".tmp", index=False, encoding="utf-8-sig")
    os.replace(OUT_CSV + ".tmp", OUT_CSV)
    idx_h = idx_rows[idx_rows["_d"].dt.strftime("%Y-%m").isin(set(pd.to_datetime(
        all_rows["Date"], dayfirst=True).dt.strftime("%Y-%m")))][COLS]
    pd.concat([all_rows, idx_h], ignore_index=True).to_csv(OUT_HYBRID + ".tmp", index=False, encoding="utf-8-sig")
    os.replace(OUT_HYBRID + ".tmp", OUT_HYBRID)

    fs = pd.DataFrame(factsheet).sort_values("_month")
    if len(fs):
        prev = fs.groupby("Fund")[["Equity_pct", "Debt_pct", "Month"]].shift(1)
        fs["Equity_pct_prev"], fs["Debt_pct_prev"], fs["Prev_month"] = prev["Equity_pct"], prev["Debt_pct"], prev["Month"]
        fs.drop(columns="_month").to_csv(FACTSHEET, index=False)
    ts = pd.DataFrame(top)
    if len(ts):
        ts.drop(columns="_month").to_csv(TOP_SECTORS, index=False)
    bmap = {}
    for sfin, f in latest_news.items():
        if f.get("classification") in ("Pure Equity", "Hybrid"):
            b = _bench(f.get("benchmark"))
            bmap[f["fund_name"]] = dict(index=b or "NIFTY 50", printed=f.get("benchmark"),
                                        note=None if b else "no equity index in the printed benchmark; NIFTY 50 used")
    json.dump(bmap, open(BENCH_MAP, "w", encoding="utf-8"), indent=1)

    # months SBI did not publish a portfolio for, between the first and last month of each fund
    have = fund_rows.assign(m=pd.to_datetime(fund_rows["Date"], dayfirst=True).dt.strftime("%Y-%m"))
    for fund, g in have.groupby("Fund"):
        ms = set(g["m"])
        for m in sorted(x for x in snap if min(ms) <= x <= max(ms) and x not in ms):
            gaps.append(dict(Month=m, Fund=fund, Missing_pct=None,
                             Issue="no portfolio for this month in SBI Life's public archive"))
    last = max(have["m"])
    for sfin, f in latest_news.items():
        if f.get("classification") == "Pure Equity" and f["fund_name"] not in set(have.loc[have["m"] == last, "Fund"]):
            got = have.loc[have["Fund"] == f["fund_name"], "m"]
            gaps.append(dict(Month=last, Fund=f["fund_name"], Missing_pct=None,
                             Issue="SBI Life's public portfolio listing has no document for this fund since "
                                   + (pd.Timestamp(max(got) + "-01").strftime("%b %Y") if len(got) else "Jan 2025")
                                   + "; it appears in the newsletter, so it is still open"))
    pd.DataFrame(gaps, columns=["Month", "Fund", "Missing_pct", "Issue"]).sort_values(["Month", "Fund"]).to_csv(GAPS, index=False)

    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "w", encoding="utf-8") as f:
        f.write(f"{len(fund_rows)} fund rows, {fund_rows['Fund'].nunique()} funds, "
                f"{fund_rows['Date'].nunique()} month-ends, {len(idx)} index rows\n")
        f.write(f"sector groups mapped: {json.dumps(group_map, indent=0)}\n")
        f.write(f"names with no match in the holdings file ({len(unmatched)}): kept with SBI's name, no BB code\n")
        for n, c in unmatched.most_common():
            f.write(f"  {n} ({c} rows)\n")
        for p in problems:
            f.write(p + "\n")
    log(f"sbi_data.csv: {len(fund_rows)} fund rows, {fund_rows['Fund'].nunique()} funds, "
        f"{fund_rows['Date'].nunique()} month-ends; {len(unmatched)} unmatched names; {len(problems)} problems")
    return out


if __name__ == "__main__":
    build()
