"""Invesco Mutual Fund: fetch and read Invesco's own public documents, month by month.

Where everything comes from (all public, read through invescomutualfund.com's own content API, the same one its
Literature & Forms page uses; nothing is scraped from rendered HTML):

  factsheet       api/default/factsheets              one PDF a month ("Factsheet - November 2026")
                  per scheme: managers (all of them, with 'since' dates and roles), AUM, AAUM, benchmark,
                  allotment date, expense ratios, riskometer, turnover, and the block "Additional Information
                  pertaining to Portfolio of the scheme": 3 portfolio links (securities, sectors, asset class)
                  plus the IDCW history link. The 3 portfolio links all point at one workbook a month that lists
                  only holdings >= 1% of the scheme; it is kept and classified, not used for holdings.
  full holdings   api/default/completesmonthlyholdings  one record per scheme per year, a workbook per month:
                  every security with ISIN, AMFI industry, quantity, value, % of net assets, plus NAVs and the
                  benchmark name. This is the holdings source (better than the factsheet's top 10).

On disk, per month:  data/invesco/<YYYY-MM>/raw/factsheet.pdf
                     data/invesco/<YYYY-MM>/raw/portfolio_links.xlsx      (the 3 links' workbook)
                     data/invesco/<YYYY-MM>/raw/holdings/<scheme slug>.xlsx
                     data/invesco/<YYYY-MM>/normalized.json
A file already on disk is not downloaded again unless Invesco republished it under a new link (then the newer
file replaces it). Re-running is safe.

    py -m providers.invesco --start 2025-04            (backfill)
    py -m providers.invesco                            (latest month only)
"""
from __future__ import annotations

import io
import json
import os
import re
from datetime import datetime
from urllib.parse import quote

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.join(HERE, "data", "invesco")
SITE = "https://www.invescomutualfund.com"
API = SITE + "/api/default/"
MONTH_FIELDS = ["January", "February", "March", "April", "Mays", "June", "July", "August", "September", "October",
                "November", "December"]   # 'Mays' is Invesco's own field name for May
MONTHS = {m.lower(): i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July",
                                              "August", "September", "October", "November", "December"], 1)}
RISK = r"(Low to Moderate|Moderately High|Very High|Moderate|High|Low)"


def http_get(url, timeout=90):
    from providers.sbi_life import http_get as g
    return g(url, timeout=timeout)


def api(entity, params=""):
    """One page of an entity set from Invesco's content API (OData)."""
    return json.loads(http_get(API + entity + ("?" + params if params else "")))


def api_all(entity, params="", page=100):   # the API refuses $top above 100
    out, skip = [], 0
    while True:
        d = api(entity, f"{params}&$top={page}&$skip={skip}".lstrip("&"))
        out += d.get("value", [])
        if len(d.get("value", [])) < page:
            return out
        skip += page


def month_of(title):
    """'Factsheet - November 2026' / 'Factsheet - January, 2013' -> '2026-11'."""
    m = re.search(r"(january|february|march|april|may|june|july|august|september|october|november|december)\W+(\d{4})",
                  str(title).lower())
    return f"{int(m[2]):04d}-{MONTHS[m[1]]:02d}" if m else None


def _same(a, b):
    """'Invesco India Smallcap Fund' and 'Invesco India Small Cap Fund' are one scheme."""
    k = lambda x: re.sub(r"[^a-z0-9]", "", str(x).lower())
    return k(a) == k(b)


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def short_name(scheme):
    """'Invesco India Flexi Cap Fund' -> 'Flexi Cap Fund' (the Fund column of the holdings file)."""
    return re.sub(r"^invesco india\s*-?\s*", "", scheme.strip(), flags=re.I).strip() or scheme


# ── which schemes count as equity ───────────────────────────────────────────
PASSIVE = re.compile(r"\b(index fund|etf|exchange traded|fund of funds?|fof)\b", re.I)
HYBRID = re.compile(r"\b(hybrid|equity savings|balanced advantage|multi asset|dynamic asset)\b", re.I)
ARBITRAGE = re.compile(r"\barbitrage\b", re.I)
DEBT = re.compile(r"\b(liquid|overnight|money market|short|ultra|gilt|corporate bond|banking and psu|medium|credit risk|"
                  r"fixed maturity|fmp|duration|income|bond|g-sec|debt|interval|treasury|floater|cash)\b", re.I)


def classify(scheme, description=""):
    """'Equity' | 'Hybrid' | 'Passive' | 'Debt' | 'Other', from the scheme's name and its SEBI description."""
    n, d = scheme, str(description or "")
    if PASSIVE.search(n):
        return "Passive"
    if ARBITRAGE.search(n):                      # hedged equity: not an equity view, kept out like debt
        return "Arbitrage"
    if HYBRID.search(n) or re.search(r"hybrid scheme|equity, arbitrage and debt|debt and equity", d, re.I):
        return "Hybrid"
    if DEBT.search(n):
        return "Debt"
    if re.search(r"equity scheme|equity linked saving|elss", d, re.I) or re.search(r"\b(cap|elss|contra|focused|"
                                                                                   r"equity|fund)\b", n, re.I):
        return "Equity"
    return "Other"


# ── discovery ───────────────────────────────────────────────────────────────
def factsheet_list():
    """{'2026-11': pdf url, ...} for every factsheet Invesco lists."""
    out = {}
    for x in api_all("factsheets", "$expand=FactSheetDoc&$orderby=FactSheetDate%20asc"):
        m = month_of(x.get("Title") or x.get("FactsheetName"))
        docs = x.get("FactSheetDoc") or []
        if m and docs and docs[0].get("Url"):
            out[m] = docs[0]["Url"]
    # Most factsheet records have no file attached; the PDFs are in the site's document library, titled
    # 'Invesco MF Factsheet <Month YYYY>' (some months uploaded twice: the factsheet folder first, then newest)
    cand = {}
    for d in api_all("documents", "$select=Title,Url,LastModified&$filter=" + quote("contains(tolower(Title),'factsheet')")):
        t = (d.get("Title") or "").strip().lower()
        if not re.match(r"^(invesco\s+)?(mf\s+)?factsheet\W+[a-z]+\W+\d{4}\s*$", t) or not d.get("Url"):
            continue
        m = month_of(t)
        rank = (bool(re.search(r"/fact-?sheet/", d["Url"])), d.get("LastModified") or "")
        if m and m not in out and (m not in cand or rank > cand[m][0]):
            cand[m] = (rank, d["Url"] if d["Url"].startswith("http") else SITE + d["Url"])
    out.update({m: u for m, (_, u) in cand.items()})
    return out


def holdings_list(years):
    """{(month, scheme): workbook url} for the full monthly holdings of every scheme in `years`."""
    out = {}
    for y in sorted(set(years)):
        sel = ",".join(MONTH_FIELDS)
        for x in api_all("completesmonthlyholdings", f"$filter={quote(f'Year eq {y}')}&$expand={sel}"):
            scheme = re.sub(r"\s*-\s*\d{4}\s*$", "", x.get("Title", "")).strip()
            for i, f in enumerate(MONTH_FIELDS, 1):
                docs = [d for d in (x.get(f) or []) if d.get("Url")]
                if not docs:
                    continue
                url = max(docs, key=lambda d: d.get("LastModified") or "")["Url"]   # republished: newest wins
                out[(f"{y:04d}-{i:02d}", scheme)] = url if url.startswith("http") else SITE + url
    return out


def download(url, path, manifest):
    """Fetch url to path unless that exact url is already on disk. Returns 'ok' | 'skip' | error text."""
    rel = os.path.relpath(path, ROOT)
    if os.path.exists(path) and manifest.get(rel) == url:
        return "skip"
    try:
        b = http_get(url, timeout=180)
    except Exception as e:  # one missing file must not stop a backfill
        return f"failed {rel}: {e}"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as fh:
        fh.write(b)
    os.replace(path + ".tmp", path)
    manifest[rel] = url
    return "ok"


# ── the monthly holdings workbook ───────────────────────────────────────────
def _num(x):
    try:
        if isinstance(x, str):
            x = x.replace(",", "").strip()
            if x in ("$", "", "-", "Nil", "NIL"):
                return 0.0
        v = float(x)
        return None if v != v else v
    except (TypeError, ValueError):
        return None


def parse_holdings(data):
    """Read one scheme's monthly portfolio workbook (bytes or path). Returns
    dict(scheme, description, as_of 'YYYY-MM-DD', benchmark, nav {plan: value}, equity_total,
         rows [dict(name, isin, industry, quantity, value_lakh, weight, code)], problems [])."""
    import pandas as pd
    src = io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else data
    xl = pd.ExcelFile(src)
    sheet = next((s for s in xl.sheet_names if not re.fullmatch(r"index", s, re.I)), xl.sheet_names[0])
    df = xl.parse(sheet, header=None, dtype=object)
    cells = [[("" if (v is None or (isinstance(v, float) and v != v)) else v) for v in r] for r in df.values.tolist()]
    txt = lambda v: re.sub(r"\s+", " ", str(v)).strip()
    out = dict(scheme=None, description=None, as_of=None, benchmark=None, nav={}, equity_total=None, rows=[], problems=[])
    hdr = None
    for i, r in enumerate(cells[:40]):
        for v in r:
            t = txt(v)
            m = re.search(r"as on\s+([A-Za-z]+ \d{1,2},? \d{4})", t, re.I)
            if m and not out["as_of"]:
                d = pd.to_datetime(m[1], errors="coerce")
                out["as_of"] = d.strftime("%Y-%m-%d") if pd.notna(d) else None
            if t.lower().startswith("invesco india") and not out["scheme"]:
                out["scheme"] = re.split(r"\s*\(", t, 1)[0].strip()
                g = re.search(r"\((.+)\)", t)
                out["description"] = g[1] if g else ""
        if hdr is None and any(txt(v).upper() == "ISIN" for v in r):
            hdr = i
            cols = {txt(v).lower(): j for j, v in enumerate(r) if txt(v)}
    if hdr is None:
        out["problems"].append("no header row with ISIN")
        return out
    c_name = next(j for k, j in cols.items() if "instrument" in k)
    c_isin = cols.get("isin")
    c_ind = next((j for k, j in cols.items() if k.startswith("industry") or "rating" in k), None)
    c_qty = next((j for k, j in cols.items() if "quantity" in k), None)
    c_val = next((j for k, j in cols.items() if "value" in k), None)
    c_pct = next(j for k, j in cols.items() if "net assets" in k)
    section, done_equity = None, False
    for r in cells[hdr + 1:]:
        name = txt(r[c_name]) if c_name < len(r) else ""
        low = name.lower()
        if low.startswith("equity & equity") or low.startswith("equity and equity"):
            section = "equity"
            continue
        if section == "equity" and low == "total":
            out["equity_total"] = _num(r[c_pct])
            section, done_equity = None, True
            continue
        if re.match(r"^(debt instruments|money market|treps|reverse repo|mutual fund units|derivatives|"
                    r"others|net receivables|net current|cash)", low):
            section = "other"
        isin = txt(r[c_isin]) if c_isin is not None else ""
        if section == "equity" and re.fullmatch(r"IN[A-Z0-9]{10}", isin):
            w = _num(r[c_pct])
            if w is None:
                out["problems"].append(f"no weight for {name}")
                continue
            out["rows"].append(dict(name=name, isin=isin, industry=txt(r[c_ind]) if c_ind is not None else "",
                                    quantity=_num(r[c_qty]) if c_qty is not None else None,
                                    value_lakh=_num(r[c_val]) if c_val is not None else None, weight=w,
                                    code=txt(r[0])))
    plan_row = None
    for i, r in enumerate(cells):
        for v in r:
            t = txt(v)
            if t.upper().startswith("BENCHMARK NAME"):
                out["benchmark"] = re.sub(r"^BENCHMARK NAME\s*[-:]\s*", "", t, flags=re.I).strip()
            if t.lower() == "plan / option":
                plan_row = i
    if plan_row is not None:
        for r in cells[plan_row + 1: plan_row + 12]:
            vals = [v for v in r if txt(v)]
            if len(vals) >= 2 and re.search(r"plan", txt(vals[0]), re.I):
                out["nav"][txt(vals[0])] = _num(vals[1])
            elif out["nav"]:
                break
    s = round(sum(x["weight"] for x in out["rows"]), 2)
    if out["equity_total"] is not None and abs(s - out["equity_total"]) > 0.15:
        out["problems"].append(f"equity rows add to {s}%, the sheet's equity total says {out['equity_total']}%")
    if not done_equity and out["rows"]:
        out["problems"].append("no equity Total line found")
    from providers.amc import rest_rows              # amc imports this module
    out["rest"] = rest_rows(cells, out["rows"])
    return out


# ── the monthly factsheet ───────────────────────────────────────────────────
def _lines(words, tol=3):
    rows = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if rows and abs(rows[-1][0] - w["top"]) <= tol:
            rows[-1][1].append(w)
        else:
            rows.append([w["top"], [w]])
    return [(top, " ".join(x["text"] for x in sorted(ws, key=lambda w: w["x0"]))) for top, ws in rows]


def _find(words, phrase):
    toks = phrase.split()
    for i, w in enumerate(words):
        if [x["text"].rstrip("#*:") for x in words[i:i + len(toks)]] == toks:
            return w
    return None


def _managers(page, words):
    a, b = _find(words, "Fund Manager Details"), _find(words, "Minimum Investment")
    if not a:
        return []
    bottom = b["top"] if b else a["top"] + 200
    col = [w for w in words if a["top"] < w["top"] < bottom and w["x0"] < a["x0"] + 170
           and not re.fullmatch(r"-?\d+\.\d{2}%?", w["text"])]          # chart axis labels sit on the right edge
    out = []
    for _, t in _lines(col):
        same = re.search(r"\s+Since\b(?:\s+([A-Za-z]+\s+\d{1,2},?\s+\d{4}))?.*$", t)   # 'Mr. X Since May 1, 2025'
        head = t[:same.start()] if same else t
        m = re.match(r"^(Mr|Ms|Mrs|Dr)\.?\s+(.+?)\s*(?:\(([^)]*)\)?)?\s*#?$", head)
        if m and not re.search(r"is added|with effect|pursuant", t, re.I):
            out.append(dict(name=m[2].strip(), role=(m[3] or "Fund Manager").strip(), since=None))
            if same and same[1]:
                t = "Since " + same[1]
            else:
                continue
        s = re.match(r"^Since\s+([A-Za-z]+\s+\d{1,2},?\s+\d{4})", t)
        if s and out and not out[-1]["since"]:
            from pandas import to_datetime
            d = to_datetime(s[1].strip(), errors="coerce")
            out[-1]["since"] = d.strftime("%Y-%m-%d") if d == d else s[1].strip()
    for m in out:
        m["joint"] = len(out) > 1
    return out


def _old_name(t):
    """'Mr. Amey Sathe (Asset Allocation & Equities)' -> ('Amey Sathe', 'Asset Allocation & Equities')."""
    m = re.match(r"^(?:(?:Mr|Ms|Mrs|Dr)\.?\s+)?([^()]+?)\s*(?:\((.*?)\)?)?$", t.strip())
    return (m[1].strip(), (m[2] or "Fund Manager").strip()) if m else (t.strip(), "Fund Manager")


def _managers_old(page, words):
    """Factsheets up to Sep 2026 print managers in a 'Fund Manager & Experience' block in the left column:
    name / Total Experience / Experience in managing this fund: / Since <date>, once per manager. The right
    column overlaps it in the text layer, so the block is cropped out of the page and read on its own; a line is
    a name only when 'Total Experience' follows it."""
    a = _find(words, "Fund Manager & Experience")
    if not a:
        return []
    ends = [w["top"] for w in words if w["text"] == "Asset" and w["top"] > a["top"] and w["x0"] < a["x0"] + 20]
    bottom = min(ends) if ends else a["top"] + 160
    top, bottom = a["bottom"] + 0.5, min(bottom, page.height)
    if bottom <= top:
        return []
    text = page.crop((max(0, a["x0"] - 2), top, min(page.width, a["x0"] + 125), bottom)).extract_text() or ""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    out = []
    for i, t in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if nxt.lower().startswith("total experience"):
            if ")" in t and "(" not in t and i and "(" in lines[i - 1]:     # a role wrapped onto a second line
                t = lines[i - 1] + " " + t
                if out and out[-1]["name"] == _old_name(lines[i - 1])[0]:
                    out.pop()
            name, role = _old_name(t)
            out.append(dict(name=name, role=role, since=None))
            continue
        s = re.match(r"^Since\s+([A-Za-z]+\s+\d{1,2},?\s+\d{4})", t)
        if s and out and not out[-1]["since"]:
            from pandas import to_datetime
            d = to_datetime(s[1].strip(), errors="coerce")
            out[-1]["since"] = d.strftime("%Y-%m-%d") if d == d else s[1].strip()
    for m in out:
        m["joint"] = len(out) > 1
    return out


def _links(page, words):
    a = _find(words, "Additional Information pertaining")
    if not a:
        return [], None
    region = [w for w in words if a["top"] + 5 < w["top"] < a["top"] + 130 and w["x0"] >= a["x0"] - 40]
    labels = [(top, re.sub(r"^[•\-\s]+", "", t.replace("Click Here", "")).strip()) for top, t in _lines(region)
              if "Click Here" in t]
    links = [h for h in page.hyperlinks if h.get("uri") and a["top"] < h["top"] < a["top"] + 130]
    out, pairs = [], sorted(((abs(h["top"] - top), i, j) for i, (top, _) in enumerate(labels)
                             for j, h in enumerate(links) if abs(h["top"] - top) < 12))
    got, used = {}, set()
    for _, i, j in pairs:                       # nearest first; a link and a label are each used once
        if i not in got and j not in used:
            got[i] = links[j]["uri"]
            used.add(j)
    for i, (_, lab) in enumerate(labels):
        out.append(dict(label=lab, url=got.get(i)))
    port = [x for x in out if not re.search(r"idcw|dividend", x["label"], re.I)]
    idcw = next((x for x in out if re.search(r"idcw|dividend", x["label"], re.I)), None)
    for x in port:
        u = (x["url"] or "").lower().split("?")[0]
        x["kind"] = ("monthly portfolio workbook (holdings >= 1%, sectors, asset class)" if u.endswith((".xlsx", ".xls"))
                     else "no link printed" if not u else "page")
    return port, idcw


def parse_factsheet(path):
    """{scheme: dict(category, benchmark, allotment, aum_cr, aaum_cr, managers[], expense_regular, expense_direct,
                     riskometer, equity_turnover, portfolio_links[3], idcw_link, page)} for every scheme."""
    import pdfplumber
    out = {}
    with pdfplumber.open(path) as pdf:
        for pn, page in enumerate(pdf.pages):
            text = page.extract_text() or ""
            first = text.split("\n", 1)[0].strip()
            if not first.lower().startswith("invesco india"):
                continue
            scheme = first
            if "Fund Manager Details" not in text and "Fund Manager & Experience" in text and scheme not in out:
                out[scheme] = dict(layout="old", category=None, benchmark=None, allotment=None, aum_cr=None, aaum_cr=None,
                                   managers=_managers_old(page, page.extract_words()), expense_regular=None, expense_direct=None,
                                   riskometer=None, equity_turnover=None, portfolio_links=[], idcw_link=None, page=pn + 1)
                continue
            if "Fund Manager Details" not in text:            # the scheme's second page: change in riskometer
                r = re.search(r"Change in Risk-o-meter.*?Scheme\s+" + RISK + r"\s+" + RISK, text, re.S)
                if scheme in out and r:
                    out[scheme]["riskometer"] = r[2]
                continue
            if scheme in out:
                continue
            words = page.extract_words()
            g = lambda pat, flags=0: (re.search(pat, text, flags) or [None, None])[1]
            cat = re.search(r"^\((.+?)\)", text.split("\n", 1)[1] if "\n" in text else "", re.S)
            port, idcw = _links(page, words)
            # the figure sits before, after or beside its label depending on the page: first decimal in the block
            first = lambda pat: (re.search(r"(?<![\d,])(\d[\d,]*\.\d{2})(?!\d)", (re.search(pat, text, re.S) or [None, ""])[1]
                                           ) or [None, None])[1]
            aum = first(r"Monthly AUM as on(.*?)Monthly AAUM")
            aaum = first(r"Monthly AAUM as on(.*?)(?:Fund Manager Details|$)")
            out[scheme] = dict(
                category=re.sub(r"\s+", " ", cat[1]) if cat else None,
                benchmark=(g(r"Benchmark Name:\s*(.+?)(?:\s+Annualised|\s+Compounded|\s+Returns|$)", re.M) or "").strip() or None,
                allotment=(g(r"Date of allotment:\s*(.+?)(?:\s{2,}|\s+Compounded|$)", re.M) or "").strip() or None,
                aum_cr=_num(aum), aaum_cr=_num(aaum), managers=_managers(page, words),
                expense_regular=_num(g(r"Regular Plan:\s*([\d.]+)%")), expense_direct=_num(g(r"Direct Plan:\s*([\d.]+)%")),
                riskometer=None, equity_turnover=_num(g(r"Equity Turnover\s*([\d.]+)")),
                portfolio_links=port, idcw_link=idcw, page=pn + 1)
    return out


# ── one month, end to end ───────────────────────────────────────────────────
def process_month(month, fs_url, holdings, log=print, scopes=("Equity", "Hybrid")):
    """Download and read one month. holdings: {scheme: url} for that month. Writes normalized.json."""
    d = os.path.join(ROOT, month)
    raw = os.path.join(d, "raw")
    mf = os.path.join(raw, "manifest.json")
    manifest = json.load(open(mf, encoding="utf-8")) if os.path.exists(mf) else {}
    warnings, schemes, n = [], {}, {"ok": 0, "skip": 0, "problem": 0}

    def got(r):
        n[r if r in n else "problem"] += 1
        if r not in ("ok", "skip"):
            warnings.append(r)

    fs = {}
    if fs_url:
        got(download(fs_url, os.path.join(raw, "factsheet.pdf"), manifest))
        try:
            fs = parse_factsheet(os.path.join(raw, "factsheet.pdf"))
        except Exception as e:
            warnings.append(f"factsheet unreadable: {e!r}")
    else:
        warnings.append("no factsheet listed for this month")
    links_url = next((l["url"] for s in fs.values() for l in s["portfolio_links"] if (l["url"] or "").lower().split("?")[0]
                      .endswith((".xlsx", ".xls"))), None)
    if links_url:                                    # the 3 links' workbook: kept and classified
        got(download(links_url, os.path.join(raw, "portfolio_links.xlsx"), manifest))
    for scheme, url in sorted(holdings.items()):
        cls = classify(scheme)
        if cls not in scopes:
            continue
        path = os.path.join(raw, "holdings", slug(scheme) + ".xlsx")
        got(download(url, path, manifest))
        rec = dict(scheme=scheme, fund=short_name(scheme), holdings_url=url, holdings_file=os.path.relpath(path, ROOT),
                   classification=cls)
        try:
            h = parse_holdings(path)
            rec["classification"] = classify(scheme, h["description"])
            rec.update(as_of=h["as_of"], description=h["description"], benchmark_holdings=h["benchmark"], nav=h["nav"],
                       equity_total=h["equity_total"], holdings=h["rows"], rest=h.get("rest") or [], problems=h["problems"])
            warnings += [f"{scheme}: {p}" for p in h["problems"]]
        except Exception as e:
            rec.update(holdings=[], problems=[f"unreadable: {e!r}"])
            warnings.append(f"{scheme}: holdings workbook unreadable ({e!r})")
        f = fs.get(scheme) or fs.get(next((k for k in fs if _same(k, scheme)), None))
        if f:
            rec.update(f)
            want = {3} if rec["classification"] == "Equity" else {3, 4}   # hybrids add 'by Credit Rating'
            if f.get("layout") != "old" and len(f["portfolio_links"]) not in want:
                warnings.append(f"{scheme}: {len(f['portfolio_links'])} portfolio links in the factsheet, expected 3")
            if not f["managers"]:
                warnings.append(f"{scheme}: no fund manager read from the factsheet")
        elif fs:
            warnings.append(f"{scheme}: not in this month's factsheet (managers, AUM, links unknown)")
        schemes[scheme] = rec
    os.makedirs(d, exist_ok=True)
    json.dump(manifest, open(mf, "w", encoding="utf-8"), indent=1)
    doc = dict(provider="invesco", month=month, factsheet_url=fs_url, portfolio_links_workbook=links_url,
               generated=datetime.now().isoformat(timespec="seconds"), schemes=schemes, warnings=warnings,
               factsheet_schemes=sorted(fs))
    with open(os.path.join(d, "normalized.json.tmp"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, ensure_ascii=False)
    os.replace(os.path.join(d, "normalized.json.tmp"), os.path.join(d, "normalized.json"))
    log(f"{month}: {len(schemes)} schemes · files {n['ok']} new, {n['skip']} on disk, {n['problem']} problems · "
        f"{len(warnings)} warnings")
    return doc


def months_on_disk():
    if not os.path.isdir(ROOT):
        return []
    return sorted(m for m in os.listdir(ROOT) if re.fullmatch(r"\d{4}-\d{2}", m)
                  and os.path.exists(os.path.join(ROOT, m, "normalized.json")))


def load_month(month):
    return json.load(open(os.path.join(ROOT, month, "normalized.json"), encoding="utf-8"))


def refresh(start=None, end=None, log=print):
    """Every month from start to end that Invesco has published (default: the latest month only)."""
    fsl = factsheet_list()
    latest = max(fsl) if fsl else datetime.now().strftime("%Y-%m")
    start, end = start or latest, end or latest
    years = range(int(start[:4]), int(end[:4]) + 1)
    hl = holdings_list(years)
    months = sorted({m for m, _ in hl} | set(fsl))
    done = []
    for m in [x for x in months if start <= x <= end]:
        hold = {s: u for (mm, s), u in hl.items() if mm == m}
        if not hold:
            log(f"{m}: no monthly holdings published yet")
            continue
        process_month(m, fsl.get(m), hold, log=log)
        done.append(m)
    return done


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--start")
    ap.add_argument("--end")
    a = ap.parse_args()
    refresh(a.start, a.end)
