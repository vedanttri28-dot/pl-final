"""data/<house>/ratings_history.pq from every month on this computer: the older months the houses' sites still list.

    py scripts/history.py --fetch nippon dsp        download what the site lists and this computer lacks (no build), back to HISTORY_START (2010-01)
    py scripts/history.py nippon dsp                build the file from the months on disk (all houses when none is named)

A fund's month goes in only when its shares add up to the equity total printed on the same sheet (within 1% of net assets), or, with no
total printed, to no more than 101%. The rest are listed in data/<house>/history.log. A company is matched by the first nine characters
of its ISIN, which stay the same through a split, to the name the app uses today."""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.environ.setdefault("HISTORY_START", "2010-01")
import pandas as pd  # noqa: E402

import past  # noqa: E402
from providers import amc as A  # noqa: E402


def names():
    """{first 9 characters of the ISIN: the company's name in the app}."""
    out = {}
    u = pd.read_csv(os.path.join(HERE, "assets", "universe.csv"), usecols=["company", "isin"], dtype=str).dropna()
    out.update({i.strip()[:9]: c for i, c in zip(u["isin"], u["company"])})
    seen = [pd.read_csv(p, usecols=["Company", "ISIN"], dtype=str).dropna().drop_duplicates() for p in glob.glob(os.path.join(HERE, "data", "*", "ratings_shares.csv.gz"))]
    s = pd.concat(seen).assign(k=lambda d: d["ISIN"].str[:9])
    out.update(s.groupby("k")["Company"].agg(lambda x: x.mode()[0]).to_dict())
    return out


# names companies carried before September 2012 (sheets printed no ISIN then) -> NSE symbol today. Only the same company renamed, never a merger.
OLD_NAMES = {"H T Media": "HTMEDIA", "Videsh Sanchar Nigam": "TATACOMM", "Aventis Pharma": "SANOFI", "Solar Explosives": "SOLARINDS", "Zee News": "ZEEMEDIA",
             "Elecon Engineering Comapny": "ELECON", "Procter & Gamble Hygiene & Healthca": "PGHH", "Savita Chemicals": "SOTL", "Mcdowell & Company": "UNITDSPR",
             "Coromandel Fertilisers": "COROMANDEL", "Paper Products": "HUHTAMAKI", "Adani Enterprises Limtied": "ADANIENT", "Reliance Communication": "RCOM",
             "I-Flex Solutions": "OFSS", "Oracle Financial Ser Software": "OFSS", "Hindustan Sanitaryware & Inds": "AGI", "ASC Enterprise": "DISHTV",
             "Honda Siel Power Products": "HONDAPOWER", "Tanla Solutions": "TANLA", "Hero Honda Motors": "HEROMOTOCO", "Infosys Technologies": "INFY"}


# one fund the sheets named three ways, across months too far apart for the shares-in-common test
OLD_FUNDS = {("bandhan", "Emerging Businesses Fund"): "Small Cap Fund", ("bandhan", "Tax Advantage"): "ELSS - Tax Saver Fund", ("absli", "Smallcap Fund"): "SMALL CAP Fund", ("hdfc", "Ltaf"): "Long Term Advantage Fund", ("hdfc", "Long term Advantage Fund"): "Long Term Advantage Fund", ("hdfc", "Long Term Advantage Plan"): "Long Term Advantage Fund"}


def printed_names():
    """{key of a company's printed name: first 9 characters of its ISIN}, from the first sheets that print both (September 2012 to 2014),
    for the months before them, which print names only. A name two companies have used is left out."""
    from providers.sbi_holdings import key
    got = {}
    for m in ("2012-09", "2012-10", "2012-12", "2013-03", "2013-09", "2014-03", "2014-12"):
        for p in glob.glob(os.path.join(HERE, "data", "*", m, "normalized.json")):
            with open(p, encoding="utf-8") as f:
                for s in (json.load(f).get("schemes") or {}).values():          # SBI Life has its own shape
                    for h in s["holdings"]:
                        if h["isin"][7:9] == "01":                      # HDFC's warrants and shares have one name
                            got.setdefault(key(h["name"]), set()).add(h["isin"][:9])
    got = {k: next(iter(v)) for k, v in got.items() if k and len(v) == 1}
    u = pd.read_csv(os.path.join(HERE, "assets", "universe.csv"), usecols=["symbol", "isin"], dtype=str).dropna().set_index("symbol")["isin"]
    return {**got, **{key(k): u[s][:9] for k, s in OLD_NAMES.items()}}


def no_isin(s):
    """The rows the reader left out because no ISIN was printed (an IPO's first month, a preferential issue), when with them the shares come
    closer to the sheet's own equity total. 'EQ SHEELA FOAM LTD.' is Tata's way of writing the name."""
    w, t = sum(max(h["weight"], 0) for h in s["holdings"]), s.get("equity_total")
    out = [dict(name=re.sub(r"^EQ (?=[A-Z])", "", a).strip(" #*"), isin="", industry=None, weight=float(b)) for p in s.get("problems") or []
           for a, b in re.findall(r"^a row with no ISIN was left out: (.+?) (\d[\d.]*)%$", p)]
    return out if s["holdings"] and t is not None and out and abs(w + sum(r["weight"] for r in out) - t) < min(.3, abs(w - t)) else []


def good(s):
    """(True, '') when the sheet's shares add up, else (False, why)."""
    w, t = sum(max(h["weight"], 0) for h in s["holdings"]), s.get("equity_total")       # Tata lists short futures under the share's ISIN: not shares held
    if not s["holdings"] or all((h.get("isin") or "").startswith("INF") for h in s["holdings"]):          # Edelweiss's maturity plan parked in its liquid fund
        return False, "no shares read"
    units = sum(float(x) for p in s.get("problems") or [] for x in re.findall(r"^fund units in the equity total: ([\d.]+)%$", p))
    trusts = sum(max(h["weight"], 0) for h in s["holdings"] if re.fullmatch(r"INE\w{4}2[35]\d{3}", h.get("isin") or ""))        # Tata lists REITs with the shares, not in their total
    if t is not None and min(abs(w + units - t), abs(w - trusts - t)) > 1:
        return False, f"shares add to {w:.1f}%, the sheet says {t:.1f}%"
    return (w <= 101, "" if w <= 101 else f"shares add to {w:.1f}%")


def old_sbi(log):
    """SBI Life: a PDF per fund since January 2025, no ISINs. Its newsletters back to 2010 give a fund's size and sectors, not its shares."""
    import index_weights
    from providers import sbi_holdings as H
    from providers import sbi_life as S
    from providers import sbi_portfolio as P
    name, rows, seen = index_weights.namer(), [], set()
    alias = {**H.ALIAS, H.key("Hdfc Standard Life Insurance Company Limited"): "HDFC Life Insurance Co Ltd."}
    newest = {f["sfin"]: f for m in S.months_on_disk() if m >= "2024-12" for f in S.load_month(m)["funds"] if f.get("sfin")}
    for p in sorted(glob.glob(os.path.join(S.ROOT, "2025-0[123]", "portfolio", "ULIF*.pdf"))):
        d = P.parse(p)
        m, f = f"{pd.Timestamp(d['as_of']):%Y-%m}" if d["as_of"] else "", newest.get(d["sfin"]) or {}
        if not m or m >= A.FIRST or f.get("classification") not in ("Pure Equity", "Hybrid"):
            continue
        if (m, d["sfin"]) in seen:                                # the same fund's PDF listed twice
            continue
        seen.add((m, d["sfin"]))
        if any("section Equity" in x for x in d["problems"]):
            log.append(f"{m} {f['fund_name']}: {next(x for x in d['problems'] if 'section Equity' in x)}")
            continue
        for r in d["rows"]:
            if (r["section"] or "").lower().startswith("equity") and r["sector"] != "Mutual Fund" and " etf" not in r["name"].lower():
                k = H.key(r["name"])
                rows.append((m, f["fund_name"], name("", alias.get(k, r["name"]))[0], None, r["sector"], r["weight"], None, None))
    return pd.DataFrame(rows, columns=past.COLS)


def old_months(house, name, log):
    if house == "sbi":
        return old_sbi(log)
    if house == "invesco":
        from providers import invesco as src
    else:
        src = A.Source(house, old=True)
    rows, by_name, same, moved = [], None, [], set()                              # same: what makes two rows one company (ISIN, or the name's ISIN)
    months = {m: src.load_month(m)["schemes"] for m in src.months_on_disk()}
    held = {(m, s["fund"]) for m, ss in months.items() for s in ss.values() if A.month_of(house, m, s) == m}
    rupees = house in __import__("providers.invesco_holdings", fromlist=["RUPEES"]).RUPEES
    for listed, ss in months.items():
        for s in ss.values():
            m = A.month_of(house, listed, s)
            if m != listed:
                moved.add(listed)
            if m != listed and ((m, s["fund"]) in held or not "2005" < m < A.FIRST):
                log.append(f"{listed} {s['fund']}: the sheet is dated {m}")
                continue
            held.add((m, s["fund"]))
            s = {**s, "holdings": s["holdings"] + no_isin(s)}
            ok, why = good(s)
            if not ok:
                log.append(f"{m} {s['fund']}: {why}")
                continue
            if by_name is None and not all(h["isin"] for h in s["holdings"]):
                from providers.sbi_holdings import key
                by_name = printed_names()
            same += [h["isin"][:9] or by_name.get(key(h["name"])) or key(h["name"]) for h in s["holdings"] if h["weight"] >= 0]
            rows += [(m, s["fund"], h["name"].strip(" *#@^$£~!").strip(), h["isin"] or None, h["industry"] or None, h["weight"], h.get("quantity"),
                      h["value_lakh"] / (1e7 if rupees else 100) if h.get("value_lakh") else None) for h in s["holdings"] if h["weight"] >= 0]
    d = pd.DataFrame(rows, columns=past.COLS)
    d["Fund"] = [OLD_FUNDS.get((house, f), f) for f in d["Fund"]]
    same = pd.Series(same, index=d.index, dtype=object)
    last = d.sort_values("Month").groupby(same)["Company"].last()                                 # a delisted company: its latest printed name for every month
    d["Company"] = same.map(name).fillna(same.map(last)).fillna(d["Company"])
    d.attrs["moved"] = moved                                    # months whose sheets were dated for another one: nothing kept from an earlier build
    return d


def fetch(house, log=print):
    found, src = A.discover(house), A.Source(house, old=True)
    have = {m for m in src.months_on_disk() if src.load_month(m)["schemes"]}                      # a month whose file failed is asked for again
    have |= set(past.current(house)["Month"])                                                     # the house's own files carry these
    todo = [m for m in sorted(found, reverse=True) if m not in have and m < f"{pd.Timestamp.today():%Y-%m}"]
    log(f"{house}: {len(found)} months listed, {len(todo)} to fetch")
    for m in todo:
        try:
            A.process_month(house, m, found[m], log)
        except Exception as e:
            log(f"{house} {m}: {e!r}"[:200])
        time.sleep(1)
    return len(todo)


def inbox(house, log=print):
    """Old months collected in a browser into inbox/<house>/ ('sbimf_portfolio_Apr-2023_...xlsx'), except those already read."""
    got, src = {}, A.Source(house, old=True)
    for p in glob.glob(os.path.join(HERE, "inbox", house, "*")):
        g = re.search(r"_([A-Z][a-z]{2}-20\d\d)_", os.path.basename(p))
        if g and p.lower().endswith((".xls", ".xlsx", ".xlsm", ".xlsb", ".zip")):
            got.setdefault(f"{pd.Timestamp('1-' + g[1]):%Y-%m}", []).append("file:///" + p.replace("\\", "/"))
    have = {m for m in src.months_on_disk() if src.load_month(m)["schemes"]}
    for m in sorted(got, reverse=True):
        man = os.path.join(HERE, "data", house, m, "raw", "manifest.json")
        read = set(json.load(open(man, encoding="utf-8")).values()) if m in have and os.path.exists(man) else set()
        if m < A.FIRST and not set(got[m]) <= read:                                              # or a fund's file has come since
            A.process_month(house, m, sorted(got[m]), log)


def reread(house, log=print):
    """The saved files of every old month, read again with today's parser. Nothing is downloaded: a file is on disk under the link in its manifest."""
    for m in A.Source(house, old=True).months_on_disk():
        p = os.path.join(HERE, "data", house, m, "raw", "manifest.json")
        if m < A.FIRST and os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                urls = list(json.load(f).values())
            if urls and all(u.startswith("http") for u in urls):
                A.process_month(house, m, urls, log)


def build(house, name):
    log = []
    old = old_months(house, name, log) if house in A.AMCS or house in ("sbi", "invesco") else None
    d = past.write(house, old, gone=old.attrs.get("moved", ()) if old is not None else ())
    with open(os.path.join(HERE, "data", house, "history.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(log))
    print(f"{house}: {d['Month'].nunique()} months from {d['Month'].min()}, {d['Fund'].nunique()} funds, {len(d)} rows, {os.path.getsize(past.path(house)) / 1e6:.1f} MB, {len(log)} fund-months left out", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("houses", nargs="*")
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--reread", action="store_true", help="read the saved files of the old months again, then build")
    a = ap.parse_args()
    if a.fetch:
        for h in a.houses:
            fetch(h)
        raise SystemExit
    for h in a.houses:
        inbox(h)
    if a.reread:
        for h in a.houses:
            reread(h)
    n = names()
    for h in a.houses or sorted(os.path.basename(p)[:-9] for p in glob.glob(os.path.join(HERE, "*_data.csv"))):
        build(h, n)
