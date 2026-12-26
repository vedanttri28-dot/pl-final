"""assets/index_weights.csv: month-end weights of the indices funds are measured against, read from index funds and ETFs.

An index fund or ETF must publish its whole portfolio every month, and it holds its index: that disclosure is the index's
weights to within a few basis points. The workbooks are the ones the houses' monthly files already contain (data/<house>/
<month>/raw), so nothing new is downloaded.

    py scripts/index_weights.py --scan     read the passive schemes out of every raw workbook first (slow, cached per file)
    py scripts/index_weights.py            build assets/index_weights.csv and assets/index_sources.csv from the scan

Where several funds track one index, each stock's weight is the median across them, so one odd workbook is outvoted. A month is
kept only when the weights add up to 97-103% before rescaling to 100. Indices no fund tracks are put together from ones that are,
by the index's own published recipe (Multicap 50:25:25 = half Nifty 100, a quarter each Midcap 150 and Smallcap 250).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from statistics import median

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
CACHE = os.path.join(HERE, "data", "index_funds")
NAMES = {}                                       # ISIN -> the name a workbook prints
PASSIVE = re.compile(r"\b(index fund|etf|exchange traded|bees|nifty|sensex|bse)\b", re.I)


def scan_file(path):
    """Every passive equity scheme in one workbook, cached beside the others by house, month and file name."""
    from providers import amc
    from providers.amc_registry import AMCS
    house, month = path.replace("\\", "/").split("/")[-4:-2]
    out = os.path.join(CACHE, f"{house}__{month}__{os.path.basename(path)}.json")
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(path):
        return None
    found, prefix = [], amc.prefixes(house) if house in AMCS else ""
    try:
        for sheet, cells in amc._books(open(path, "rb").read(), os.path.basename(path)):
            p = amc.parse_sheet(cells, prefix)
            if not p or not p["scheme"] or not p["rows"] or not PASSIVE.search(p["scheme"] + " " + p["description"]):
                continue
            found.append(dict(house=house, month=month, scheme=p["scheme"], description=p["description"][:300],
                              benchmark=p["benchmark"], as_of=p["as_of"], equity_total=p["equity_total"],
                              problems=p["problems"], rows=[(r["isin"], r["name"], r["weight"]) for r in p["rows"]]))
    except Exception as e:
        return f"{path}: {e!r}"
    json.dump(found, open(out, "w", encoding="utf-8"))
    return f"{house} {month}: {len(found)} passive schemes" if found else None


FUND_WORDS = re.compile(r"\b(index fund|exchange traded fund|index|fund|etf|bees|nifty 50 bees)\b|\(.*?\)", re.I)


def tracked(house, scheme):
    """The index an index fund or ETF follows, from its own name; None for an active fund or an index we do not use."""
    import benchmarks as B
    from providers.amc_registry import AMCS
    if not re.search(r"\b(index fund|etf|exchange traded|bees)\b", scheme, re.I) or re.search(r"\bfund of funds?\b|\bfof\b", scheme, re.I):
        return None
    nm = re.sub(rf"^{re.escape(AMCS.get(house, {}).get('prefix') or 'x x')}\s+", "", scheme, flags=re.I)
    ix = B._word(FUND_WORDS.sub(" ", nm))
    return None if B._norm(FUND_WORDS.sub(" ", nm)) in B.NEAR else ix


def namer():
    """isin, printed name -> (Company, Sector, BB code) in the one spelling every house uses (engine.company_names)."""
    import engine as E
    from providers.sbi_holdings import key
    names = E.company_names()
    uni = pd.read_csv(os.path.join(HERE, "assets", "universe.csv"), dtype=str).drop_duplicates("isin").set_index("isin")
    table = pd.read_csv(os.path.join(HERE, "assets", "company_names.csv"), dtype=str).fillna("")
    by_sym = {s: (c, b) for s, c, b in zip(table["symbol"], table["Company"], table["BB code"]) if s}
    by_key = {key(s): (c, b) for s, c, b in zip(table["spelling"], table["Company"], table["BB code"])}
    label, vote = defaultdict(Counter), defaultdict(Counter)       # the houses' sector for each company, and per NSE / Yahoo industry
    for h in glob.glob(os.path.join(HERE, "*_data.csv")):
        d = pd.read_csv(h, encoding="utf-8-sig", usecols=["Company", "Sector"], dtype=str).dropna()
        for (co, sec), n in d.value_counts().items():
            if sec not in ("Others", "ETF", "Sector"):
                label[names.get(co, (co,))[0]][sec] += n
    ind = {}
    for r in uni[["symbol", "nse_industry", "yahoo_industry"]].itertuples(index=False):
        co = by_sym.get(str(r.symbol).upper(), (None,))[0]
        ind[co] = [("n", r.nse_industry), ("y", r.yahoo_industry)]
        for k in ind[co]:
            if co in label:
                vote[k][label[co].most_common(1)[0][0]] += 1

    def name(isin, printed):
        sym = str(uni["symbol"].get(isin, "")).upper()
        co, bb = by_sym.get(sym) or names.get(printed) or by_key.get(key(printed)) or (printed, "")
        if co in label:
            return co, label[co].most_common(1)[0][0], bb
        guess = next((vote[k].most_common(1)[0][0] for k in reversed(ind.get(co, [])) if vote[k]), "Others")
        return co, guess, bb
    return name


def month_weights():
    """{index: {month: ({isin: weight}, [fund names])}} from the scan."""
    got = defaultdict(lambda: defaultdict(list))
    for p in glob.glob(os.path.join(CACHE, "*.json")):
        for r in json.load(open(p, encoding="utf-8")):
            ix, total = tracked(r["house"], r["scheme"]), sum(w or 0 for _, _, w in r["rows"])
            if ix and 97 <= total <= 103:
                got[ix][r["month"]].append((r["scheme"], {i: w * 100 / total for i, _, w in r["rows"] if w}))
                NAMES.update({i: n for i, n, _ in r["rows"]})
    out = {}
    for ix, months in got.items():
        out[ix] = {}
        for m, funds in months.items():
            size = median(len(w) for _, w in funds)
            funds = [(s, w) for s, w in funds if abs(len(w) - size) <= max(3, size * .05)]
            med = {i: median(w.get(i, 0) for _, w in funds) for i in set().union(*(w for _, w in funds))}
            t = sum(med.values())
            out[ix][m] = ({i: w * 100 / t for i, w in med.items() if w > 0}, sorted({s for s, _ in funds}))
    return out


def blend(parts):
    out = Counter()
    for w, share in parts:
        for i, x in w.items():
            out[i] += x * share
    return dict(out)


def rescale(w):
    t = sum(w.values())
    return {i: x * 100 / t for i, x in w.items()}


def derived(T, name):
    """Indices with no fund of their own, from tracked ones: {index: {month: (weights, how)}}."""
    import engine as E
    import mandates as M
    raw = E.load_holdings(os.path.join(HERE, "icici_data.csv"))
    members = {}
    for ix in ("S&P BSE 150 MidCap", "S&P BSE 250 SmallCap"):
        g = raw[raw["is_index"] & (raw["Fund"] == ix)]
        members[ix] = set(g[g["Date"] == g["Date"].max()]["Company"])
    uni = pd.read_csv(os.path.join(HERE, "assets", "universe.csv"), usecols=["symbol", "isin", "nse_industry"], dtype=str).dropna(subset=["isin"])
    ind = dict(zip(uni["isin"].str.strip(), uni["nse_industry"]))
    sym = dict(zip(uni["isin"].str.strip(), uni["symbol"].str.strip().str.upper()))
    out = defaultdict(dict)
    for m in sorted(set().union(*(set(v) for v in T.values()))):
        g = lambda ix: T.get(ix, {}).get(m, (None,))[0]
        n100, mid, small, b500 = g("NIFTY 100"), g("Nifty Midcap 150"), g("Nifty Smallcap 250"), g("S&P Bse 500")
        if n100 and mid and small:
            out["Nifty 500 Multicap 50:25:25"][m] = (blend([(n100, .5), (mid, .25), (small, .25)]), "50% Nifty 100 + 25% Nifty Midcap 150 + 25% Nifty Smallcap 250, NSE's own recipe")
            if "NIFTY LargeMidcap 250" not in T or m not in T["NIFTY LargeMidcap 250"]:
                out["NIFTY LargeMidcap 250"][m] = (blend([(n100, .5), (mid, .5)]), "50% Nifty 100 + 50% Nifty Midcap 150, NSE's own recipe")
        if g("NIFTY 500") and n100:
            out["Nifty MidSmallcap 400"][m] = (rescale({i: w for i, w in g("NIFTY 500").items() if i not in n100}), "Nifty 500 less the Nifty 100")
        if b500 and members:
            how = "BSE 500 weights over the index's own members (the PL workbook's list, latest month)"
            pick = lambda ix: rescale({i: w for i, w in b500.items() if name(i, NAMES[i])[0] in members[ix]})
            for ix in members:
                out[ix][m] = (pick(ix), how)
            top = set(sorted(b500, key=lambda i: -b500[i])[:250])
            out["BSE 250 LargeMidCap"][m] = (rescale({i: b500[i] for i in top}), "the 250 largest of the BSE 500, at their BSE 500 weights")
        if b500:
            tmt = {i: w for i, w in b500.items() if ind.get(i) in ("Information Technology", "Telecommunication", "Media Entertainment & Publication")}
            out["BSE Teck"][m] = (rescale(tmt), "IT, telecom and media companies in the BSE 500, at their BSE 500 weights")
            out["BSE PSU"][m] = (rescale({i: w for i, w in b500.items() if sym.get(i) in M.PSU}), "government-owned companies in the BSE 500, at their BSE 500 weights")
    return out


def build(log=print):
    T = month_weights()
    name = namer()
    D, rows, src = derived(T, name), [], []
    for ix in sorted(set(T) | set(D)):
        months = {**D.get(ix, {}), **T.get(ix, {})}
        for m, (w, how) in sorted(months.items()):
            agg = {}
            for i, x in w.items():
                co, sec, bb = name(i, NAMES[i])
                o = agg.setdefault(co, [sec, bb if isinstance(bb, str) else "", 0.0])
                o[2] += x
            rows += [(ix, m, co, sec, bb, round(x, 4)) for co, (sec, bb, x) in agg.items()]
        last, how = months[max(months)]
        src.append(dict(Index=ix, First=min(months), Last=max(months), Months=len(months), Stocks=len(last),
                        Method="tracked" if ix in T else "built", Source=how if isinstance(how, str) else "holdings of " + ", ".join(how[:4])))
    out = pd.DataFrame(rows, columns=["Index", "Month", "Company", "Sector", "BB code", "Weight"])
    bad = out.groupby(["Index", "Month"])["Weight"].sum().sub(100).abs()
    assert bad.max() < .1, bad.sort_values().tail()
    path = os.path.join(HERE, "assets", "index_weights.csv")
    if os.path.exists(path) and len(out) < .9 * len(pd.read_csv(path, usecols=["Month"])):
        raise SystemExit("fewer weights than already on file: run this where the raw workbooks are")
    out.to_csv(path, index=False)
    pd.DataFrame(src).to_csv(os.path.join(HERE, "assets", "index_sources.csv"), index=False)
    log(f"{len(src)} indices, {out['Month'].nunique()} months, {len(out)} rows")
    return out


def scan():
    from providers.amc import FIRST              # older months are kept for the History tab only, with no index beside them
    os.makedirs(CACHE, exist_ok=True)
    files = [p for p in glob.glob(os.path.join(HERE, "data", "*", "20*", "raw", "*"))
             if os.path.basename(os.path.dirname(os.path.dirname(p))) >= FIRST and re.search(r"\.(xlsx?|zip)$", p, re.I) and not re.search(r"[\\/]sbi[\\/]", p)]
    with ProcessPoolExecutor(max(2, (os.cpu_count() or 4) - 2)) as ex:
        for msg in ex.map(scan_file, files, chunksize=4):
            if msg:
                print(msg, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    if ap.parse_args().scan:
        scan()
    build()
