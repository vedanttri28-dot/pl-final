"""assets/company_names.csv: one spelling per company, for every house. Run:  py scripts/company_names.py

The same stock reaches us as 'HDFC Life Insurance Co Ltd.', 'HDFC Life Insurance Company Ltd.' and 'EQ - HDFC LIFE INSURANCE
COMPANY LIMITED'. Two spellings of one stock in a fund and its index read as an overweight and an underweight that do not exist.
Every workbook prints an ISIN, NSE's list turns an ISIN into a symbol, and the symbol is the identity: all spellings that lead to
one symbol get one name. A spelling whose evidence points at two symbols is left alone and printed."""
from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import pandas as pd  # noqa: E402

from providers.sbi_holdings import key  # noqa: E402

OUT = os.path.join(HERE, "assets", "company_names.csv")


def build(log=print):
    a = lambda f: pd.read_csv(os.path.join(HERE, "assets", f), dtype=str)
    uni = a("universe.csv").dropna(subset=["symbol"])
    isin_sym = dict(zip(uni["isin"].str.strip(), uni["symbol"].str.strip().str.upper()))
    nse_name = dict(zip(uni["symbol"].str.strip().str.upper(), uni["company"].str.strip()))
    by_key = defaultdict(set)
    for s, n in nse_name.items():
        by_key[key(n)].add(s)
    ns = a("nse_symbols.csv").dropna(subset=["symbol"])
    bb_sym = {b.strip(): s.replace(".NS", "").strip().upper() for b, s in zip(ns["BB code"], ns["symbol"])}
    label = {s: c for s, c in zip(ns["symbol"].str.replace(".NS", "", regex=False).str.strip().str.upper(), ns["company"])}

    printed = defaultdict(Counter)                      # key of a printed name -> ISINs it was printed beside
    for p in glob.glob(os.path.join(HERE, "data", "*", "20*", "normalized.json")):
        for s in (json.load(open(p, encoding="utf-8")).get("schemes") or {}).values():
            for h in s.get("holdings") or []:
                printed[key(h["name"])][h["isin"]] += 1
    for p in glob.glob(os.path.join(HERE, "data", "index_funds", "*.json")):
        for s in json.load(open(p, encoding="utf-8")):
            for i, n, _ in s["rows"]:
                printed[key(n)][i] += 1

    seen = defaultdict(lambda: [Counter(), Counter()])  # spelling -> [source names, BB codes]
    for p in glob.glob(os.path.join(HERE, "*_data.csv")) + glob.glob(os.path.join(HERE, "*_hybrid.csv")):
        d = pd.read_csv(p, encoding="utf-8-sig", dtype=str, usecols=["Company", "Company_icici format", "BB code"])
        d = d[["Company", "Company_icici format", "BB code"]]
        for (co, src, bb), n in d.fillna("").value_counts().items():
            if co and co != "Company":
                seen[co][0][src] += n
                seen[co][1][bb.strip() if bb.strip() not in ("-", "nan", "NAN", "<NA>") else ""] += n
    for i, n in ((i, n) for c in (json.load(open(p, encoding="utf-8")) for p in glob.glob(os.path.join(HERE, "data", "index_funds", "*.json")))
                 for s in c for i, n, _ in s["rows"]):
        seen[n]
    for n in nse_name.values():
        seen[n]

    def symbol(co):
        """The NSE symbol this spelling stands for: its own name in NSE's list, else the ISINs printed beside it, else its code."""
        k = key(co)
        if len(by_key[k]) == 1:
            return next(iter(by_key[k]))
        votes = Counter()
        for i, n in printed[k].items():
            if i in isin_sym:
                votes[isin_sym[i]] += n
        for src in seen[co][0]:
            for i, n in printed[key(src)].items() if src else ():
                if i in isin_sym:
                    votes[isin_sym[i]] += n
        if votes:
            top, n = votes.most_common(1)[0]
            return top if n >= .8 * sum(votes.values()) else None
        codes = [bb_sym[b] for b in seen[co][1] if b in bb_sym]
        from engine import _same_company
        return next((s for s in codes if _same_company(co, nse_name.get(s, ""))), None)

    def isin(co):
        """For a company NSE does not list (NSE itself, the REITs and InvITs): the one ISIN printed beside this spelling."""
        votes = printed[key(co)]
        top = votes.most_common(1)
        return top[0][0] if top and str(top[0][0]).startswith("INE") and top[0][0] not in isin_sym and top[0][1] >= .8 * sum(votes.values()) else None

    pl = set(pd.read_csv(os.path.join(HERE, "pl_coverage.csv"), usecols=["ticker"], dtype=str)["ticker"].str.strip())
    group, unsure = defaultdict(list), []
    for co in seen:
        s = symbol(co)
        group[s or "?" + (isin(co) or key(co))].append(co)
        if s is None and len({isin_sym[i] for i in printed[key(co)] if i in isin_sym}) > 1:
            unsure.append(co)
    rows = []
    for g, names in group.items():
        codes = Counter()
        for n in names:
            codes.update({b: c for b, c in seen[n][1].items() if b and bb_sym.get(b, g) == g})
        use = Counter({n: sum(seen[n][0].values()) for n in names})
        coded = Counter({n: sum(c for b, c in seen[n][1].items() if b) for n in names})
        name = label.get(g) or (coded.most_common(1)[0][0] if max(coded.values()) else nse_name.get(g) or (use.most_common(1)[0][0] if max(use.values()) else names[0]))
        # PL's own code for it first: the PL rating is joined on the code, and 'JSP IN' in one house and 'JINDALST IN' in the next lost it in one
        bb = next((b for b in [*codes, *(b for b, s in bb_sym.items() if s == g)] if b in pl), None) or next((b for b, s in bb_sym.items() if s == g), None) or (codes.most_common(1)[0][0] if codes and (g.startswith("?INE") or not g.startswith("?")) else "")
        rows += [dict(spelling=n, Company=name, **{"BB code": bb if bb != "-" else ""}, symbol="" if g.startswith("?") else g) for n in sorted(names)]
    df = pd.DataFrame(rows).sort_values(["Company", "spelling"])
    df = df[(df["spelling"] != df["Company"]) | (df["BB code"] != "") | (df["symbol"] != "")]
    df.to_csv(OUT, index=False)
    m = df[df["spelling"] != df["Company"]]
    log(f"{len(df)} spellings, {len(m)} changed to one of {m['Company'].nunique()} names; left alone, evidence split: {unsure[:20]}")
    return df


if __name__ == "__main__":
    build()
