"""Download SBI Life's monthly per-fund portfolio PDFs (full holdings, public documents).

The list of documents (fund, SFIN, month, link) comes from data/sbi/portfolio_index_*.json, which is
read from the Portfolio Details section of sbilife.co.in/customer-services/nav-and-fund-performance.
Each PDF lands in data/sbi/<YYYY-MM>/portfolio/<SFIN>.pdf. Files already on disk are skipped.

    py scripts/sbi_portfolios.py --start 2025-04 --end 2026-11
"""
import argparse
import glob
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from providers import sbi_life as S  # noqa: E402

MON = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                   "dec"], 1)}


def index_rows():
    """{(month, file name): item}, one document per fund and month (products share the same fund).

    SBI's listing sometimes files a fund under another fund's SFIN (Index Pension Fund under Index Fund's,
    Flexicap and Large Cap under Pure Fund's). Each differently named fund keeps its own document: the
    first under '<SFIN>.pdf', the others under '<SFIN>__<document slug>.pdf'. The builder reads the SFIN
    printed inside each PDF, so the file name never decides which fund a document is."""
    out, seen = {}, {}
    for p in sorted(glob.glob(os.path.join(S.ROOT, "portfolio_index*.json"))):
        d = json.load(open(p, encoding="utf-8"))
        for x in d.get("items", []):
            mo = MON.get(str(x.get("month", "")).strip().lower()[:3])
            if not (mo and x.get("doc") and x.get("sfin")):
                continue
            sfin = x["sfin"].replace("\u2010", "-").replace("\u2011", "-").strip()
            # only SBI Life's own documents for real fund codes: the listing has carried junk/probe entries
            # (e.g. an 'example.org' link with a template string as the fund name); those are dropped here
            doc = str(x["doc"]).strip()
            if not re.match(r"^https?://", doc):
                doc = "/" + doc.lstrip("/")                  # SBI writes some links without the leading slash
            if not re.match(r"^UL[IG]F[0-9A-Z+/-]+$", sfin.replace(" ", "")) or \
                    not (doc.startswith("/") or re.match(r"^https://([a-z0-9-]+\.)*sbilife\.co\.in/", doc)):
                continue
            x = dict(x, doc=doc)
            month = f"{int(x['year']):04d}-{mo:02d}"
            funds = seen.setdefault((month, sfin), [])
            name = re.sub(r"\s+", " ", str(x.get("fund") or "")).strip().lower()
            if name in funds:
                continue
            fn = sfin if not funds else f"{sfin}__{x['doc'].rstrip('/').rsplit('/', 1)[-1]}"
            funds.append(name)
            out[(month, fn)] = dict(x, sfin=sfin)
    return out


def target(month, sfin):
    return os.path.join(S.ROOT, month, "portfolio", sfin.replace("/", "_") + ".pdf")


def fetch(item):
    (month, sfin), x = item
    path = target(month, sfin)
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return "skip"
    for attempt in range(3):
        try:
            b = S.http_get(x["doc"] if x["doc"].startswith("https://") else S.BASE + x["doc"])
            if not b.startswith(b"%PDF"):
                return f"not a PDF: {month} {sfin}"
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path + ".tmp", "wb").write(b)
            os.replace(path + ".tmp", path)
            return "ok"
        except Exception as e:  # network hiccup: retry, then report and move on
            err = e
            time.sleep(2 * (attempt + 1))
    return f"failed {month} {sfin}: {err}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2025-04")
    ap.add_argument("--end", default="2026-11")
    a = ap.parse_args()
    todo = sorted((k, v) for k, v in index_rows().items() if a.start <= k[0] <= a.end)
    print(f"{len(todo)} fund-month portfolios between {a.start} and {a.end}", flush=True)
    n = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for i, r in enumerate(ex.map(fetch, todo), 1):
            key = r if r in ("ok", "skip") else "problem"
            n[key] = n.get(key, 0) + 1
            if key == "problem":
                print(r, flush=True)
            if i % 50 == 0:
                print(f"{i}/{len(todo)} {n}", flush=True)
    print("done", n, flush=True)


if __name__ == "__main__":
    main()
