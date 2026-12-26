"""Build invesco_data.csv: Invesco Mutual Fund's equity schemes in exactly the layout of icici_data.csv, so the
same engine and the same app run on it (the SBI Life pattern, providers/sbi_holdings.py).

Sources, all Invesco's own public documents, read by providers/invesco.py into data/invesco/<YYYY-MM>/normalized.json:
  * holdings  full monthly portfolio per scheme (every stock, ISIN, % of net assets)
  * managers, AUM, AAUM, benchmark, expense ratio, riskometer, the 3 portfolio links: the month's factsheet
Index constituent rows (NIFTY 50 ... BSE 500) are copied from icici_data.csv: they are index data, not ICICI's,
and the engine prices every stock and judges every benchmark from them.

Rules:
  * Pure equity schemes in invesco_data.csv (the default view); equity + hybrid in invesco_hybrid.csv (the toggle).
    Arbitrage, debt, liquid, index funds, ETFs and fund-of-funds are never included.
  * rows = the Equity section of the full portfolio (ETFs held in it included: the engine looks through them)
  * one snapshot per month on the date the index rows use, and only months that have index rows
  * company names, sectors and BB codes follow icici_data.csv, matched by ISIN -> NSE symbol -> BB code, then by
    name; otherwise Invesco's own name, its AMFI industry mapped to the same taxonomy by majority, and no code (logged)
  * a scheme's months before its launch are not gaps: data_gaps.csv lists only holes between its first and last month

    py -m providers.invesco_holdings
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter

import pandas as pd

import engine as E
from providers import invesco as I
from providers.sbi_holdings import key, _is_index

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICICI_CSV = os.path.join(HERE, "icici_data.csv")
OUT_CSV = os.path.join(HERE, "invesco_data.csv")
OUT_HYBRID = os.path.join(HERE, "invesco_hybrid.csv")
FACTSHEET = os.path.join(I.ROOT, "fund_factsheet.csv")
TOP_SECTORS = os.path.join(I.ROOT, "fund_top_sectors.csv")
BENCH_MAP = os.path.join(I.ROOT, "fund_benchmark.json")
MANAGERS = os.path.join(I.ROOT, "fund_managers.csv")
LINKS = os.path.join(I.ROOT, "portfolio_links.csv")
GAPS = os.path.join(I.ROOT, "data_gaps.csv")
LOG = os.path.join(I.ROOT, "warnings", "holdings_build.log")
RUPEES = {"icicipension", "sbipension", "licpension", "hdfcpension", "utipension", "axispension", "tatapension", "abslpension", "dsppension"}             # their Market value column is in rupees, every other house prints lakhs
COLS = ["Fund", "FM", "Company_icici format", "Company", "Sector", "BB code", "Date", "Weight"]

# The index each Invesco benchmark names -> that index's name in the holdings file. A benchmark with no index on
# file (BSE PSU, BSE India Infrastructure, Nifty India Manufacturing) is judged against NIFTY 500 and says so.
BENCH_INDEX = [(r"largemidcap\s*250|large\s*midcap\s*250", "NIFTY LargeMidcap 250"),
               (r"150\s*midcap|midcap\s*150", "S&P BSE 150 MidCap"), (r"250\s*small\s*cap|smallcap\s*250", "S&P BSE 250 SmallCap"),
               (r"financial services", "Nifty Financial Services"), (r"india consumption", "Nifty India Consumption"),
               (r"100\s*esg", "NIFTY100 ESG"), (r"nifty\s*it\b|bse\s*teck", "NIFTY IT"),
               (r"healthcare|pharma", "NIFTY PHARMA"), (r"nifty\s*100\b", "NIFTY 100"), (r"bse\s*500|s&p\s*bse\s*500", "S&P Bse 500"),
               (r"nifty\s*500(?!\s*multicap)", "NIFTY 500"), (r"nifty\s*200|bse\s*200", "S&P Bse 200"),
               (r"bse\s*100\b", "S&P Bse 100"), (r"nifty\s*50\b", "NIFTY 50")]


def _bench(text):
    t = str(text or "").lower()
    return next((idx for pat, idx in BENCH_INDEX if re.search(pat, t)), None)


def _isin_map(names_by_bb):
    """{ISIN: (Company, Sector, BB)} through NSE's ISIN list and the dashboard's BB -> NSE symbol map."""
    try:
        u = pd.read_csv(os.path.join(HERE, "assets", "universe.csv"), usecols=["symbol", "isin"], dtype=str)
        s = pd.read_csv(os.path.join(HERE, "assets", "nse_symbols.csv"), usecols=["BB code", "symbol"], dtype=str)
    except (OSError, ValueError):
        return {}
    sym_bb = {str(r["symbol"]).replace(".NS", "").strip().upper(): r["BB code"] for _, r in s.dropna().iterrows()}
    out = {}
    for _, r in u.dropna().iterrows():
        bb = sym_bb.get(str(r["symbol"]).strip().upper())
        if bb and bb in names_by_bb:
            out[r["isin"].strip()] = names_by_bb[bb]
    return out


OLD_NAME_RIGHT = {"INE545A01024"}      # HEG: this ISIN was 'HEG Ltd.' until the October 2026 split, in the funds and in the index alike


def _symbols():
    """({ISIN: NSE symbol}, {company name: NSE symbol}), to tell when a printed name and its ISIN are two different companies."""
    try:
        u = pd.read_csv(os.path.join(HERE, "assets", "universe.csv"), usecols=["symbol", "isin"], dtype=str).dropna()
        n = pd.read_csv(os.path.join(HERE, "assets", "company_names.csv"), usecols=["Company", "symbol"], dtype=str).dropna()
    except (OSError, ValueError):
        return {}, {}
    return dict(zip(u["isin"].str.strip(), u["symbol"].str.strip())), dict(zip(n["Company"], n["symbol"]))


def match(h, by_isin, names, isin_sym, name_sym):
    """(Company, Sector, BB) for one printed holding, or None. The ISIN decides; the printed name is used only while it does not
    contradict it (Quant printed P&G Health beside P&G Hygiene's ISIN for one month: a sale and a purchase that never happened)."""
    hit = by_isin.get(h["isin"])
    if hit:
        return hit
    hit = names.get(key(h["name"]))
    a, b = isin_sym.get(h["isin"]), name_sym.get(hit[0]) if hit else None
    return None if a and b and a != b and h["isin"] not in OLD_NAME_RIGHT else hit


def _yahoo_industry():
    """{ISIN: Yahoo's industry}: the fallback sector for a stock whose own workbook prints no usable industry."""
    try:
        u = pd.read_csv(os.path.join(HERE, "assets", "universe.csv"), usecols=["isin", "yahoo_industry"], dtype=str).dropna()
    except (OSError, ValueError):
        return {}
    return dict(zip(u["isin"].str.strip(), u["yahoo_industry"]))


def _nse_names():
    """{ISIN: NSE's company name} from assets/universe.csv: one spelling for a stock no ICICI fund holds."""
    try:
        u = pd.read_csv(os.path.join(HERE, "assets", "universe.csv"), usecols=["company", "isin"], dtype=str).dropna()
    except (OSError, ValueError):
        return {}
    return {i.strip(): c.strip() for i, c in zip(u["isin"], u["company"])}


def paths(root, house_id):
    """Every file one house's build writes: <id>_data.csv / <id>_hybrid.csv at the top, the rest under data/<id>/."""
    j = lambda *p: os.path.join(root, *p)
    return dict(out_csv=os.path.join(HERE, f"{house_id}_data.csv"), out_hybrid=os.path.join(HERE, f"{house_id}_hybrid.csv"),
                factsheet=j("fund_factsheet.csv"), top_sectors=j("fund_top_sectors.csv"), bench_map=j("fund_benchmark.json"),
                managers=j("fund_managers.csv"), links=j("portfolio_links.csv"), gaps=j("data_gaps.csv"), shares=j("ratings_shares.csv.gz"), rest=j("ratings_rest.csv.gz"),
                log=j("warnings", "holdings_build.log"))


def _write_rest(src, path, label, funds):
    """Bonds, cash, futures, foreign shares and REITs of the newest month on disk. A fund with none read this time keeps the rows it had."""
    months = src.months_on_disk()
    month = months[-1] if months else ""
    unit = 1e7 if label in RUPEES else 100
    new = pd.DataFrame([dict(Date=month, Fund=v["fund"], Section=x["section"], Name=x["name"], ISIN=x["isin"], Rating=x["rating"], Quantity=x["quantity"],
                             Value_cr=None if x["value_lakh"] is None else round(x["value_lakh"] / unit, 4), Weight=x["weight"], Yield=x["yield"],
                             Maturity=x["maturity"], Coupon=x["coupon"])
                        for v in (src.load_month(month)["schemes"].values() if months else ()) if v["fund"] in funds for x in v.get("rest") or []])
    if new.empty:
        return
    if os.path.exists(path):
        old = pd.read_csv(path)
        new = pd.concat([old[~old["Fund"].isin(new["Fund"])], new], ignore_index=True)
    new.to_csv(path, index=False, compression={"method": "gzip", "mtime": 0})


def _stay(path, col, disk):
    """Rows already in an output for months with no parsed file here. The live server has only what GitHub has (the outputs, not the
    parsed months), so a rebuild there used to leave a house with just the months it had fetched itself."""
    if not os.path.exists(path) or os.path.getsize(path) < 5:
        return None, None
    old = pd.read_csv(path, encoding="utf-8-sig", dtype=str)
    if col not in old:
        return None, None
    old = old[old[col] != col]
    s = old[col].astype(str)
    if col == "Date":
        d = pd.to_datetime(s, format="mixed", dayfirst=True, errors="coerce")
    else:                                               # 'Nov 2026' or '2026-11'
        d = pd.to_datetime(s, format="%b %Y", errors="coerce").fillna(pd.to_datetime(s, format="%Y-%m", errors="coerce"))
    m = d.dt.strftime("%Y-%m")
    keep = m.notna() & ~m.isin(disk)
    return old[keep], m[keep]


def _with_old(new, path, col, disk):
    old, _ = _stay(path, col, disk)
    return new if old is None or old.empty else pd.concat([old.reindex(columns=new.columns) if len(new.columns) else old, new], ignore_index=True)


def build(log=print, src=None):
    """src: anything with months_on_disk(), load_month(m), short_name(s), ROOT and id (providers.amc.Source).
    None = Invesco, the house this was written for."""
    if src is None:
        src = I
        P = dict(out_csv=OUT_CSV, out_hybrid=OUT_HYBRID, factsheet=FACTSHEET, top_sectors=TOP_SECTORS, bench_map=BENCH_MAP,
                 managers=MANAGERS, links=LINKS, gaps=GAPS, shares=os.path.join(I.ROOT, "ratings_shares.csv.gz"), rest=os.path.join(I.ROOT, "ratings_rest.csv.gz"), log=LOG)
        label = "invesco"
    else:
        P, label = paths(src.ROOT, src.id), src.id
        if os.path.basename(src.ROOT) == "added":        # sheets added by hand to a house with its own importer: never over its file
            P.update(out_csv=os.path.join(src.ROOT, "data.csv"), out_hybrid=os.path.join(src.ROOT, "hybrid.csv"))
    icici = pd.read_csv(ICICI_CSV, encoding="utf-8-sig", dtype=str)
    icici = E.mend_source_rows(icici[icici["Date"] != "Date"].copy())
    icici["Fund"], icici["FM"] = icici["Fund"].str.strip(), icici["FM"].str.strip()
    icici["_d"] = pd.to_datetime(icici["Date"], format="mixed", dayfirst=True, errors="coerce")
    idx_rows = icici[icici["Fund"].map(_is_index)]
    snap = {d.strftime("%Y-%m"): d for d in sorted(idx_rows["_d"].dropna().unique())}
    import benchmarks
    snap = benchmarks.month_dates(snap)
    names, by_bb = {}, {}
    known = pd.concat([idx_rows, icici[~icici["Fund"].map(_is_index)]])
    if "Company_icici format" not in known:
        known["Company_icici format"] = None
    # last line wins, as before; each different line once (iterrows over all 57,000 took 15 seconds a build)
    known = known[["Company", "Sector", "BB code", "Company_icici format"]].drop_duplicates(keep="last")
    for co, sec, bb, printed in known.itertuples(index=False, name=None):
        hit = (co, sec, bb)
        for n in (co, printed):
            if isinstance(n, str) and n.strip():
                names[key(n)] = hit
        if isinstance(bb, str) and bb.strip():
            by_bb[bb.strip()] = hit
    by_isin = _isin_map(by_bb)
    isin_sym, name_sym = _symbols()
    yahoo = _yahoo_industry()
    nse_name = _nse_names()

    rows, fact, top, mgrs, links, problems, gaps = [], [], [], [], [], [], []
    teams = None
    try:
        from providers import amfi_ssd
        legal = src.cfg.get("amfi") if hasattr(src, "cfg") else "Invesco Asset Management (India) Private Limited"
        teams = amfi_ssd.Teams(legal, src.short_name, log=log, house=getattr(src, "id", None))
    except Exception as e:
        log(f"AMFI SSD managers unavailable: {e!r}")
    unmatched, votes, yvotes, bmap = Counter(), {}, {}, {}
    for month in src.months_on_disk():
        doc = src.load_month(month)
        for scheme, s in sorted(doc["schemes"].items()):
            cls = s.get("classification")
            if cls not in ("Equity", "Hybrid"):
                continue
            fund = s.get("fund") or src.short_name(scheme)
            ms, msrc = s.get("managers") or [], "factsheet" if not hasattr(src, "cfg") else "the uploaded sheet"
            if not ms and teams is not None:        # AMFI's Scheme Summary Document: the AMC's own filing
                ms = teams.team(fund, month)
                msrc = "AMFI scheme summary document" if all("amfiindia" in (m["source"] or "") for m in ms) else "AMC fund page or factsheet"
            fm = " & ".join(m["name"] for m in ms) or f"{fund} · manager not parsed"   # never one shared 'Not disclosed'
            #                                                                         manager across funds
            for m in ms:
                mgrs.append(dict(Month=month, Fund=fund, Manager=m["name"], Role=m.get("role"),
                                 Managing_since=m.get("since"), Joint=len(ms) > 1, Source=msrc,
                                 Source_url=m.get("source")))
            for l in s.get("portfolio_links") or []:
                links.append(dict(Month=month, Fund=fund, Label=l["label"], URL=l.get("url"), Kind=l.get("kind")))
            problems += [f"{month} {fund}: {p}" for p in s.get("problems") or []]
            bench_printed = s.get("benchmark") or s.get("benchmark_holdings")
            b = _bench(bench_printed)
            bmap[fund] = dict(index=b or "NIFTY 500", printed=bench_printed, classification=cls,
                              note=None if b else "no index on file for the printed benchmark; NIFTY 500 used")
            part = s.get("holdings_disclosure") == "partial"
            eq = s.get("equity_total") if part else sum(h["weight"] for h in s.get("holdings") or [])
            fact.append(dict(Month=pd.Timestamp(month + "-01").strftime("%b %Y"), Fund=fund, FM=fm, SFIN=None,
                             Scheme=scheme, Classification=cls,
                             AUM_mn=round(s["aum_cr"] * 10, 1) if s.get("aum_cr") else None,
                             AAUM_cr=s.get("aaum_cr"), Equity_pct=round(eq, 2) if s.get("holdings") and eq else None,
                             Debt_pct=round(100 - eq, 2) if s.get("holdings") and eq else None, Benchmark_name=bench_printed,
                             Expense_regular=s.get("expense_regular"), Expense_direct=s.get("expense_direct"),
                             Riskometer=s.get("riskometer"), Allotment=s.get("allotment"),
                             NAV_regular_growth=next((v for k, v in (s.get("nav") or {}).items()
                                                      if re.search(r"regular.*growth", k, re.I)), None),
                             Disclosure="largest holdings only" if part else "full portfolio", AUM_source=s.get("aum_source", "factsheet"), _month=month))
            if month not in snap:
                continue                     # no index snapshot that month: nothing to judge it against
            date = snap[month].strftime("%d-%m-%Y")
            ind = Counter()
            for h in s.get("holdings") or []:
                hit = match(h, by_isin, names, isin_sym, name_sym)
                etf = h["isin"].startswith("INF")
                if hit:
                    company, sector, bb = hit
                    if h["industry"]:
                        votes.setdefault(h["industry"], Counter())[sector] += 1
                    if h["isin"] in yahoo:
                        yvotes.setdefault(yahoo[h["isin"]], Counter())[sector] += 1
                else:
                    # not in ICICI's book, so no BB code; NSE's name for the ISIN, so every house spells it alike
                    company, sector, bb = nse_name.get(h["isin"], h["name"]), None, ""
                    unmatched[h["name"]] += 1
                ind[h["industry"] or "Other"] += h["weight"]
                rows.append(dict(Fund=fund, FM=fm, **{"Company_icici format": h["name"]}, Company=company, Sector=sector,
                                 _ind=h["industry"], **{"BB code": bb}, Date=date, Weight=h["weight"], _etf=etf,
                                 _cls=cls, _isin=h["isin"], _q=h.get("quantity") or None, _v=h.get("value_lakh")))
            for sec, w in ind.most_common(10):
                top.append(dict(Month=pd.Timestamp(month + "-01").strftime("%b %Y"), Fund=fund, Sector_NIC=sec,
                                Pct=round(w, 2), _month=month))
    if not rows:
        raise RuntimeError(f"no {label} months on disk with index snapshots: fetch its months first")

    # a label counts only when most of its known names agree: quant prints none, and 'Healthcare' won that vote with 15%
    agreed = lambda v: {g: c.most_common(1)[0][0] for g, c in v.items() if c.most_common(1)[0][1] * 2 >= sum(c.values())}
    group, ygroup = agreed(votes), agreed(yvotes)
    df = pd.DataFrame(rows)
    df["Sector"] = df["Sector"].astype(object)      # a house with no known name at all (Taurus) gives an all-empty column
    miss = df["Sector"].isna()
    df.loc[miss, "Sector"] = df.loc[miss, "_ind"].map(group).fillna(df.loc[miss, "_isin"].map(yahoo).map(ygroup))
    df.loc[df["_etf"] & df["Sector"].isna(), "Sector"] = "ETF"
    df["Sector"] = df["Sector"].fillna("Others")
    df["BB code"] = df["BB code"].fillna("")
    # one row per (fund, month, company): two lines for one company (two ISINs, a partly paid line) are one position
    keys = ["Fund", "Date", "Company"]
    df["_q"], df["_v"] = pd.to_numeric(df["_q"], errors="coerce"), pd.to_numeric(df["_v"], errors="coerce")
    whole = lambda x: x.sum(skipna=False)                   # one line with no count: the position's count is not known
    df = (df.sort_values(["BB code", "Weight"], ascending=False).groupby(keys, sort=False, dropna=False)
            .agg(**{"FM": ("FM", "first"), "_cls": ("_cls", "first"), "BB code": ("BB code", "first"),
                    "Company_icici format": ("Company_icici format", lambda x: " + ".join(dict.fromkeys(x))),
                    "Sector": ("Sector", "first"), "Weight": ("Weight", "sum"), "_q": ("_q", whole), "_v": ("_v", whole), "_isin": ("_isin", "first"), "_ind": ("_ind", "first")}).reset_index())
    assert not df.duplicated(["Fund", "Date", "Company"]).any(), f"duplicate {label} position"
    df["Weight"] = df["Weight"].map(lambda v: f"{round(v, 4):g}%")
    months_used = set(pd.to_datetime(df["Date"], dayfirst=True).dt.strftime("%Y-%m"))
    idx = idx_rows[idx_rows["_d"].dt.strftime("%Y-%m").isin(months_used)][COLS]
    disk = set(src.months_on_disk())
    for path, keep in ((P["out_csv"], {"Equity"}), (P["out_hybrid"], {"Equity", "Hybrid"})):
        out = _with_old(pd.concat([df[df["_cls"].isin(keep)][COLS], idx], ignore_index=True), path, "Date", disk)
        out.to_csv(path + ".tmp", index=False, encoding="utf-8-sig")
        os.replace(path + ".tmp", path)

    q = df[df["_q"] > 0]
    q = pd.DataFrame({"Date": q["Date"], "Fund": q["Fund"], "Company": q["Company"], "ISIN": q["_isin"], "Industry": q["_ind"], "Shares": q["_q"].round().astype("int64"),
                      "Value_cr": (q["_v"] / (1e7 if label in RUPEES else 100)).round(4)})
    _with_old(q, P["shares"], "Date", disk).to_csv(P["shares"], index=False, compression={"method": "gzip", "mtime": 0})

    _write_rest(src, P["rest"], label, set(df["Fund"]))

    fs = pd.DataFrame(fact)
    was, was_m = _stay(P["factsheet"], "Month", disk)
    if was is not None and len(was):
        was = was.reindex(columns=[c for c in fs.columns if c != "_month"]).assign(_month=was_m)
        for c in ("AUM_mn", "AAUM_cr", "Equity_pct", "Debt_pct", "Expense_regular", "Expense_direct", "NAV_regular_growth"):
            was[c] = pd.to_numeric(was[c], errors="coerce")
        fs = pd.concat([was, fs], ignore_index=True)
    fs = fs.sort_values("_month", kind="stable")
    prev = fs.groupby("Fund")[["Equity_pct", "Debt_pct", "Month"]].shift(1)
    fs["Equity_pct_prev"], fs["Debt_pct_prev"], fs["Prev_month"] = prev["Equity_pct"], prev["Debt_pct"], prev["Month"]
    fs.drop(columns="_month").to_csv(P["factsheet"], index=False)
    _with_old(pd.DataFrame(top).drop(columns="_month"), P["top_sectors"], "Month", disk).to_csv(P["top_sectors"], index=False)
    _with_old(pd.DataFrame(mgrs, columns=["Month", "Fund", "Manager", "Role", "Managing_since", "Joint", "Source", "Source_url"]),
              P["managers"], "Month", disk).to_csv(P["managers"], index=False)
    _with_old(pd.DataFrame(links), P["links"], "Month", disk).to_csv(P["links"], index=False)

    have = pd.read_csv(P["out_hybrid"], encoding="utf-8-sig", dtype=str, usecols=["Fund", "FM", "Date"])
    have = have[have["Fund"] != have["FM"]].drop_duplicates()
    have["m"] = pd.to_datetime(have["Date"], format="mixed", dayfirst=True).dt.strftime("%Y-%m")
    if os.path.exists(P["bench_map"]):                  # funds seen only in the months kept above
        with open(P["bench_map"], encoding="utf-8") as f:
            bmap = {**{k: v for k, v in json.load(f).items() if k in set(have.loc[~have["m"].isin(disk), "Fund"])}, **bmap}
    json.dump(bmap, open(P["bench_map"], "w", encoding="utf-8"), indent=1)

    for fund, g in have.groupby("Fund"):
        got = set(g["m"])
        for m in sorted(x for x in snap if min(got) <= x <= max(got) and x not in got):   # pre-launch is not a gap
            gaps.append(dict(Month=m, Fund=fund, Missing_pct=None, Issue="no portfolio for this month in the house's archive"))
    pd.DataFrame(gaps, columns=["Month", "Fund", "Missing_pct", "Issue"]).to_csv(P["gaps"], index=False)

    os.makedirs(os.path.dirname(P["log"]), exist_ok=True)
    with open(P["log"], "w", encoding="utf-8") as f:
        f.write(f"{len(df)} fund rows, {df['Fund'].nunique()} schemes, {df['Date'].nunique()} month-ends, {len(idx)} index rows\n")
        f.write(f"AMFI industries mapped: {json.dumps(group, indent=0)}\n")
        f.write(f"names with no match ({len(unmatched)}): no BB code (not in ICICI's book); named from NSE's list by ISIN where listed\n")
        for n, c in unmatched.most_common():
            f.write(f"  {n} ({c} rows)\n")
        for p in problems:
            f.write(p + "\n")
        if teams is not None and teams.missing:
            f.write(f"no AMFI scheme summary document matched (managers unknown): {sorted(teams.missing)}\n")
    fm_rows = df[df["Fund"] != df["FM"]]
    unread = fm_rows.loc[fm_rows["FM"].str.endswith(" · manager not parsed"), "Fund"].nunique()
    log(f"{os.path.basename(P['out_csv'])}: {len(df)} rows, {df['Fund'].nunique()} schemes (equity + hybrid), "
        f"{df['Date'].nunique()} month-ends; {len(unmatched)} unmatched names; {len(problems)} problems; "
        f"managers: {fm_rows['Fund'].nunique() - unread} funds named, {unread} with a month unnamed")
    return df


if __name__ == "__main__":
    build()
