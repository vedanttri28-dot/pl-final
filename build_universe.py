"""Build assets/universe.csv: every company listed on NSE, with a sector and a few words on each.

Sources (each row keeps which one it came from):
  * NSE EQUITY_L.csv              every listed equity: symbol, name, ISIN, listing date
  * niftyindices.com index lists  NSE's own industry for ~1,000 names (Total Market + Microcap 250)
  * Yahoo Finance assetProfile    sector, industry and the business description (first two sentences)

Run:  py build_universe.py          (about 5-10 minutes; safe to rerun, keeps what it already has)
Nothing is written by hand and nothing is guessed: a field a source does not give stays empty.
"""
import csv
import io
import json
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webdata as W  # noqa: E402

OUT = os.path.join(HERE, "assets", "universe.csv")
EQUITY_L = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
INDEX_LISTS = {"NIFTY Total Market": "https://www.niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv",
               "NIFTY Microcap 250": "https://www.niftyindices.com/IndexConstituent/ind_niftymicrocap250_list.csv",
               "NIFTY 500": "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv"}


def _csv(url):
    r = W.http_get(url)
    if not r or r[0] != 200 or not r[1]:
        raise SystemExit(f"could not download {url}")
    return pd.read_csv(io.BytesIO(r[1]), dtype=str).rename(columns=lambda c: c.strip())


def _first_sentences(text, n=2, cap=320):
    parts = re.split(r"(?<=[a-z0-9\)])\.\s+(?=[A-Z])", (text or "").strip())
    out = ". ".join(parts[:n]).strip()
    if out and not out.endswith("."):
        out += "."
    return out[:cap].rsplit(" ", 1)[0] + "…" if len(out) > cap else out


def main():
    eq = _csv(EQUITY_L)
    eq = eq[eq["SERIES"].str.strip().isin(["EQ", "BE", "BZ", "SM", "ST"])]
    u = pd.DataFrame({"symbol": eq["SYMBOL"].str.strip(), "company": eq["NAME OF COMPANY"].str.strip(),
                      "isin": eq["ISIN NUMBER"].str.strip(), "listed": eq["DATE OF LISTING"].str.strip(),
                      "series": eq["SERIES"].str.strip()})
    u["nse_industry"], u["indices"] = "", ""
    for name, url in INDEX_LISTS.items():
        try:
            ix = _csv(url)
        except SystemExit as e:
            print(e)
            continue
        ind = dict(zip(ix["Symbol"].str.strip(), ix["Industry"].str.strip()))
        hit = u["symbol"].isin(ind)
        u.loc[hit & (u["nse_industry"] == ""), "nse_industry"] = u.loc[hit & (u["nse_industry"] == ""), "symbol"].map(ind)
        u.loc[hit, "indices"] = (u.loc[hit, "indices"] + "; " + name).str.strip("; ")
    print(f"{len(u)} listed equities, {int((u['nse_industry'] != '').sum())} with an NSE industry")

    old = pd.read_csv(OUT, dtype=str, keep_default_na=False) if os.path.exists(OUT) else pd.DataFrame()
    have = {r["symbol"]: r for _, r in old.iterrows()} if len(old) else {}
    todo = [s for s in u["symbol"] if not (s in have and have[s].get("yahoo_industry"))]
    print(f"Yahoo profiles to fetch: {len(todo)}")
    op, crumb = W._yahoo_opener()

    def prof(sym):
        for suffix in (".NS", ".BO"):
            try:
                url = (f"https://query1.finance.yahoo.com/v10/finance/quoteSummary/{sym}{suffix}"
                       f"?modules=assetProfile&crumb={crumb}")
                with op.open(urllib.request.Request(url, headers={"User-Agent": W._NSE_UA}), timeout=15) as r:
                    a = json.loads(r.read())["quoteSummary"]["result"][0].get("assetProfile") or {}
                if a:
                    return sym, dict(yahoo_sector=a.get("sector", ""), yahoo_industry=a.get("industry", ""),
                                     about=_first_sentences(a.get("longBusinessSummary")),
                                     website=a.get("website", ""))
            except Exception:
                continue
        return sym, None
    got = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for i, (sym, p) in enumerate(ex.map(prof, todo), 1):
            if p:
                got[sym] = p
            if i % 200 == 0:
                print(f"  {i}/{len(todo)} fetched, {len(got)} with a profile", flush=True)
    for c in ("yahoo_sector", "yahoo_industry", "about", "website"):
        u[c] = [got.get(s, {}).get(c) or (have.get(s, {}).get(c) if s in have else "") or "" for s in u["symbol"]]
    u["source"] = "NSE EQUITY_L" + (u["nse_industry"] != "").map({True: " · niftyindices industry", False: ""}) \
        + (u["about"] != "").map({True: " · Yahoo Finance profile", False: ""})
    u.to_csv(OUT, index=False, quoting=csv.QUOTE_MINIMAL)
    print(f"wrote {OUT}: {len(u)} companies, {int((u['about'] != '').sum())} with a description, "
          f"{int(((u['nse_industry'] != '') | (u['yahoo_industry'] != '')).sum())} with an industry")


if __name__ == "__main__":
    main()
