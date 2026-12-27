"""One adapter for every mutual fund house (AMC), driven by config, not code per house.

SEBI makes every AMC publish a monthly portfolio of every scheme, with ISINs, in the same layout (Name of the
Instrument | ISIN | Industry | Quantity | Market value | % to NAV). AMFI lists each AMC's disclosure page
(data/amfi/amc_disclosure_pages.json, read from amfiindia.com/online-center/portfolio-disclosure). So the same
five steps work for each house:

  1. resolve  the AMC's monthly-portfolio page from AMFI's list (or a page set in AMCS)
  2. fetch    the monthly portfolio workbook links on it (robots.txt is read first; a disallowed page is not fetched)
  3. parse    every sheet: scheme name, as-on date, equity rows (ISIN, industry, % to NAV)
  4. classify each scheme from its name and SEBI description: Equity | Hybrid | Passive | Arbitrage | Debt | Other
  5. store    data/<id>/<YYYY-MM>/raw/ + normalized.json (re-running skips files already on disk)

then providers/invesco_holdings.build(src=Source(id)) turns the months into <id>_data.csv (equity) and
<id>_hybrid.csv (equity + hybrid) in the dashboard's layout.

Onboarding another AMC is one entry in AMCS. A house whose site refuses automated requests, renders its links only
in a browser, or gates them behind an encrypted API is reported as such and skipped; nothing is worked around.

    py -m providers.amc --amc nippon --start 2025-04
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import ssl
import urllib.request
import urllib.robotparser
import zipfile
from datetime import datetime
from urllib.parse import unquote, urljoin, urlparse

import openpyxl  # noqa: F401,E402  imported once here: threads importing it at the same moment raced, and a
#                                  half-imported openpyxl made every DSP workbook "unreadable"

from providers import invesco as I

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AMFI = os.path.join(HERE, "data", "amfi", "amc_disclosure_pages.json")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"

from providers.amc_registry import AMCS  # noqa: E402  (one entry per onboarded AMC)

NOT_PORTFOLIO = re.compile(r"^ir_|daily|weekly|performance|asset[s_ -]*under|aaum|\baum\b|dashboard|proxy|voting|recommendation|"
                           r"disclosure|overlap|expense|ter\b|riskometer|factsheet|commission|brokerage|unclaimed", re.I)
MID_MONTH = re.compile(r"(?<!\d)(0?[1-9]|1\d|2[0-7])[-_. ]?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", re.I)   # '07-april'
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
SKIP_LINK = re.compile(r"overlap|fortnight|fornight|debt|risk|half[-_ ]?year|annual|weblink|factsheet|ter|riskometer|"
                       r"potential|scheme[-_ ]?summary|nav|dividend|idcw|sip|stress|liquidity", re.I)


# ── fetching, politely ───────────────────────────────────────────────────────
def http_get(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
        return r.read()


def allowed(url):
    """robots.txt says this url may be fetched (True), may not (False), or there is no readable robots.txt (None)."""
    p = urlparse(url)
    try:
        rp = urllib.robotparser.RobotFileParser()
        rp.parse(http_get(f"{p.scheme}://{p.netloc}/robots.txt", 20).decode("utf-8", "ignore").splitlines())
        return rp.can_fetch("*", url)
    except Exception:
        return None


# Houses with an importer of their own (ICICI's workbook, SBI's PDFs, Invesco's factsheet). A sheet added by hand is read with
# the shared reader in data/<house>/added/ and merged into the house's file (desk.add_sheets).
OWN = {"icici": dict(name="ICICI Pru Life", house="ICICI Prudential Life Insurance", prefix="ICICI Prudential", page="https://www.iciciprulife.com/fund-performance.html"),
       "sbi": dict(name="SBI Life", house="SBI Life Insurance", prefix="SBI Life", page="https://www.sbilife.co.in/en/services/fund-performance"),
       "invesco": dict(name="Invesco MF", house="Invesco Mutual Fund", prefix="Invesco India", page="https://www.invescomutualfund.com/literature-and-form?tab=Complete")}


# what the houses were called before: their old sheets carry the old name
WAS = {"quant": ["Escorts"], "nippon": ["Reliance"], "ppfas": ["PPFAS"], "bandhan": ["IDFC"], "360one": ["IIFL"], "hsbc": ["L&T"], "baroda": ["Baroda", "BNP Paribas"],
       "groww": ["Indiabulls"], "invesco": ["Religare Invesco", "Religare"], "whiteoak": ["YES"], "pgim": ["DHFL Pramerica", "Pramerica"], "navi": ["Essel"],
       "absl": ["Birla Sun Life", "Birla Sunlife", "Aditya Birla Sunlife"], "dsp": ["DSP BlackRock"], "union": ["Union KBC"], "licmf": ["LIC Nomura MF", "LIC Nomura"], "sundaram": ["Principal"],
       "edelweiss": ["JPMorgan India"], "boi": ["BOI AXA"], "quantum": [], "icicimf": ["ICICI Pru"]}


def prefixes(amc_id):
    """Every name the house's schemes start with, newest first, as scheme_name() and parse_sheet() take them: 'Nippon India|Reliance'."""
    now = conf(amc_id)["prefix"]
    return "|".join([now, *WAS.get(amc_id, [])]) if now else ""          # no prefix: any scheme name is taken


def conf(amc_id):
    return AMCS.get(amc_id) or OWN[amc_id]


def page_url(amc_id):
    cfg = conf(amc_id)
    if cfg.get("page"):
        return cfg["page"]
    return json.load(open(AMFI, encoding="utf-8")).get(cfg.get("amfi"), {}).get("monthly") or None


# ── which link is which month ────────────────────────────────────────────────
MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
DATE_PATTERNS = [   # (regex, groups -> (year, month)); every match is a candidate, the first plausible one wins
    (MON + r"[-_. ]?(\d{1,2})(?:st|nd|rd|th)?[-_., ]+(20\d{2})(?!\d)", lambda g: (g[2], MONTHS[g[0][:3]])),   # december-31-2023
    (r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?[-_. ]?" + MON + r"[-_., ]*(\d{4}|\d{2})(?!\d)",
     lambda g: (g[2], MONTHS[g[1][:3]])),                                                                     # 30-Nov-26
    (MON + r"[-_., ]*(\d{4}|\d{2})(?!\d)", lambda g: (g[1], MONTHS[g[0][:3]])),                              # November-2026
    (r"(?<!\d)(\d{2})[-_.]?(\d{2})[-_.]?(20\d{2})(?!\d)",
     lambda g: (g[2], int(g[1])) if 28 <= int(g[0]) <= 31 and 1 <= int(g[1]) <= 12 else None),              # 31122013
]


def month_from(text):
    """'NIMF-MONTHLY-PORTFOLIO-30-Nov-26.xls' / 'Portfolio November 2026' / 'Monthly_31122014' -> 'YYYY-MM'.
    A hash or version number that looks like a date ('5feb59') is skipped: the year must be plausible."""
    t = unquote(str(text)).lower()
    found = []
    for rank, (pat, conv) in enumerate(DATE_PATTERNS):
        for m in re.finditer(pat, t):
            ym = conv(m.groups())
            if not ym:
                continue
            y = int(ym[0]) + (2000 if len(str(ym[0])) == 2 else 0)
            if 2005 <= y <= datetime.now().year + 1:
                found.append((rank, m.start(), f"{y:04d}-{ym[1]:02d}"))
    return min(found)[2] if found else None


INBOX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "inbox")


def _sniff_month(path):
    """YYYY-MM from the workbook's own 'as on' line, for a dropped file whose name carries no date."""
    try:
        for _, rows in _books(open(path, "rb").read(), path):
            for r in rows[:30]:
                for v in r:
                    t = _txt(v)
                    if re.search(r"as (on|at|of)\b|(?:period|month) ended", t, re.I) and _as_of(t):
                        return _as_of(t)[:7]
    except Exception:
        return None
    return None


def inbox(amc_id):
    """{month: [file:// uri]} for the monthly portfolio files put in inbox/<house>/ by hand: the way in for a house
    whose site will not serve its files to a script (they are public in a browser)."""
    d = os.path.join(INBOX, amc_id)
    out = {}
    for fn in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        p = os.path.join(d, fn)
        if not fn.lower().endswith((".xlsx", ".xls", ".xlsm", ".zip")) or SKIP_LINK.search(fn) and not re.search(r"portfolio", fn, re.I):
            continue
        m = month_from(fn) or _sniff_month(p)
        if m:
            out.setdefault(m, []).append("file:///" + p.replace(os.sep, "/"))
    return out


def discover(amc_id, log=print):
    """{month: [workbook url, ...]} from the AMC's disclosure page plus inbox/<house>/, or raises with the reason."""
    dropped = inbox(amc_id)
    if AMCS[amc_id].get("inbox_only"):
        if not dropped:
            raise RuntimeError(f"no files in inbox/{amc_id}/ yet: download the monthly portfolio from "
                               f"{AMCS[amc_id].get('page') or page_url(amc_id)} and put it there")
        return dict(sorted(dropped.items()))
    found = _discover_web(amc_id, log)
    for m, v in dropped.items():                         # a file put in by hand also counts
        found[m] = sorted(set(found.get(m, [])) | set(v))
    return dict(sorted(found.items()))


def _discover_web(amc_id, log=print):
    url = page_url(amc_id)
    if not url:
        raise RuntimeError("AMFI lists no monthly-portfolio page for this AMC")
    if AMCS[amc_id].get("lister"):
        return _discover_listed(amc_id, url)
    ok = allowed(url)
    if ok is False:
        raise RuntimeError(f"robots.txt disallows {url}")
    html = http_get(url, AMCS[amc_id].get("timeout", 60)).decode("utf-8", "ignore")   # HSBC's page is 4.6 MB and slow
    out, loose = {}, {}
    # HSBC, from September 2026: '.../portfolios/document-30112026/hsbc-flexi-cap-fund-30-nov-2026', with no '.xlsx'
    for href in set(re.findall(r'''["']([^"'\s<>\\]+(?:\.(?:xlsx|xls|zip)(?:\?[^"'\s<>\\]*)?|/portfolios/[^"'\s<>\\.]+fund[^"'\s<>\\.]*))["'\\]''', html, re.I)):
        name = os.path.basename(urlparse(href).path)
        m = month_from(name)
        if not m or SKIP_LINK.search(re.sub(r"with[-_ ]ri\w*ter", "", name, flags=re.I)):       # Nippon 2021: 'Portfolio-Aug-2021-with-riskometer.xls' is the portfolio
            continue
        full = urljoin(url, href.replace("&amp;", "&"))
        if re.search(r"portfolio|portfolo|holding", name, re.I):
            out.setdefault(m, set()).add(full)
        elif re.search(r"fund", name, re.I) and not NOT_PORTFOLIO.search(name):
            loose.setdefault(m, set()).add(full)        # 'Helios-Flexi-Cap-Fund-28th-February-2026.xlsx'
    for m, v in loose.items():                          # only for a month with no month-end file named as a portfolio
        if all(MID_MONTH.search(os.path.basename(u)) for u in out.get(m, [])):
            out[m] = v
    if not out:
        raise RuntimeError(f"no monthly portfolio workbook links in the page's HTML ({url}); "
                           "the site may build its links in the browser")
    return {m: sorted(v) for m, v in sorted(out.items())}


# a title that names a debt, passive or fund-of-fund scheme: not downloaded (the classifier would drop it anyway)
TITLE_SKIP = re.compile(r"\b(etf|fof|fund of funds?|index fund|liquid|overnight|money market|gilt|bond|duration|credit risk|"
                        r"banking (?:&|and) psu|corporate debt|floater|floating|dynamic debt|income fund|savings fund|"
                        r"fixed maturity|fmp|interval|arbitrage|target maturity|sdl|g-sec|gold|silver|half[- ]year|"
                        r"fortnight)\b", re.I)


def _discover_listed(amc_id, page):
    from providers.amc_listers import LISTERS
    if allowed(page) is False:
        raise RuntimeError(f"robots.txt disallows {page}")
    out = {}
    for title, href in LISTERS[AMCS[amc_id]["lister"]]():
        m = month_from(title) or month_from(os.path.basename(urlparse(href).path))
        if not m or TITLE_SKIP.search(title) or not re.search(r"\.(xls[xmb]?|zip)(\?|$)", href, re.I):
            continue
        out.setdefault(m, set()).add(href.replace(" ", "%20"))
    if not out:
        raise RuntimeError(f"the {amc_id} file list returned no monthly portfolio workbooks")
    return {m: sorted(v) for m, v in sorted(out.items())}


# ── reading the SEBI monthly portfolio ───────────────────────────────────────
def _txt(v):
    return re.sub(r"\s+", " ", str(v)).strip() if v is not None and not (isinstance(v, float) and v != v) else ""


def _as_of(t):
    import pandas as pd
    m = re.search(r"(?:as (?:on|at|of)|(?:period|month) ended)\s*:?\s*(.+)$", t, re.I)
    if not m:
        return None
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", m[1]).replace(",", ", ")
    d = pd.to_datetime(s.split("(")[0].strip(), errors="coerce", dayfirst=True)
    return d.strftime("%Y-%m-%d") if pd.notna(d) else None


def scheme_name(t, prefix=""):
    """The scheme's name if this cell names one, else None. Handles 'Nippon India Growth Mid Cap Fund (An open
    ended ...)', 'MONTHLY PORTFOLIO STATEMENT OF UNION ACTIVE MOMENTUM FUND FOR THE PERIOD ENDED ...' and
    'IB02-Groww Liquid Fund'. Never the house's own line ('Union Mutual Fund - Registration No. ...')."""
    t = re.sub(r"^name of the scheme\s*[:-]\s*", "", t, flags=re.I)       # PPFAS to 2019
    if len(t) < 8 or re.search(r"registration|pension fund manager|registered office|toll free|name of the instrument|sponsor|trustee|"
                               r"investment manager|asset management|fund management|^name of the|^mutual fund|mutual fund\s*(\(.*\))?\s*$|mutual fund\s*[-–:]",
                               t, re.I):
        return None
    t = re.sub(r"^.*?portfolio statement (?:of|for)\s+(?:the\s+)?", "", t, flags=re.I)
    t = re.sub(r"^portfolio of\s+(?=.*\bas on\b)", "", t, flags=re.I)   # Kotak: 'Portfolio of Kotak Flexi Cap Fund as on 30-Nov-2026'
    t = re.sub(r"^scheme\s*:\s*(?:[A-Z0-9]+\s*-\s*(?=Sundaram))?", "", t, flags=re.I)      # UTI: 'SCHEME: UTI - Large Cap Fund'; Sundaram: 'Scheme: CAPEXD - Sundaram ...'
    if prefix:
        t = re.sub(rf"^({'|'.join(map(re.escape, prefix.split('|')))})\s*-\s*", r"\1 ", t, flags=re.I)
    t = re.sub(r"\s+(?:for the (?:period|month|half year) ended|as (?:on|at|of)\b).*$", "", t, flags=re.I)    # Franklin to 2018: '... Fund As of Date - 29Feb2016'
    t = re.sub(r"^[A-Z]{1,4}\d{1,4}\s*[-:]\s*", "", t)                     # sheet code: 'IB02-'
    if re.search(r"portfolio statement|^portfolio\b", t, re.I) or not re.search(r"\b(fund|scheme|plan|etf|fof|tax relief)\b", t, re.I):
        return None
    if prefix and not t.lower().startswith(tuple(p.lower().split()[0] for p in prefix.split("|"))):
        return None
    name = re.split(r"\s*\(|\s+-\s+An? open[ -]ended", t, maxsplit=1, flags=re.I)[0].strip(" -:.^")   # 360 ONE: '... Fund - An Open Ended ...'
    return name if len(name) > 8 else None


def rest_rows(cells, equity):
    """The sheet's rows that parse_sheet leaves out: bonds, money market, futures, foreign shares, REITs, cash. equity = parse_sheet's rows.
    [dict(section, name, isin, rating, quantity, value_lakh, weight, yield, maturity, coupon)], as printed."""
    hdr = next((i for i, r in enumerate(cells[:30]) if any(re.fullmatch(r"ISIN( NO\.?| CODE| NUMBER)?", _txt(v).upper()) for v in r)), None)
    if hdr is None:
        return []
    cols = {_txt(v).lower(): j for j, v in enumerate(cells[hdr]) if _txt(v)}
    pick = lambda *keys: next((j for x in keys for k, j in cols.items() if x in k), None)
    c = dict(name=pick("instrument", "name of", "security", "issuer", "company", "particulars"), isin=pick("isin"), rating=pick("rating", "industry", "sector"),
             quantity=pick("quantity"), value_lakh=pick("market", "mkt val", "value"),
             weight=pick("% to nav", "% to net", "net assets", "% of nav", "% to aum", "% of net", "% of portfolio", "percent", "%"),
             maturity=pick("maturity date"), coupon=pick("coupon"))
    c["yield"] = next((j for k, j in cols.items() if re.search(r"ytm|yield", k) and "call" not in k), None)
    if c["name"] is None or c["weight"] is None:
        return []
    get = lambda r, k: r[c[k]] if c[k] is not None and c[k] < len(r) else None
    known = {x["isin"]: x["weight"] for x in equity}
    out, section, seen, scale = [], "", set(), 1
    for r in cells[hdr + 1:]:
        name, isin, w, v = _txt(get(r, "name")), _txt(get(r, "isin")).rstrip("/* "), I._num(get(r, "weight")), I._num(get(r, "value_lakh"))
        head = name or next((_txt(x) for x in r if len(_txt(x)) > 2), "")
        if re.match(r"(?i)^(grand[\s_]*total|total net assets|net assets|total aum)", head):
            break
        if isin in known and isin not in seen:
            seen.add(isin)
            out.append(dict(name=name, isin=isin, value_lakh=v, equity=True))     # only to recognise the headings that carry its total
            if w and known[isin] / w > 50:                          # weights printed as fractions of 1
                scale = 100
            continue
        if re.match(r"(?i)^(sub|grand)?[\s-]*total\b|.*\btotal$", head) or not head:
            continue
        if w is None and v is None:
            if not isin and not re.match(r"(?i)^(nil|n\.?a\.?)$", head):
                section = head[:90]
            continue
        if not name and not isin:
            name = head
        if not isin and (not w and not v or re.match(r"(?i)^equity (&|and) equity", name)) or name.lower() == "nil":
            continue
        if not v and w and abs(w) > 1:                              # UTI: a written-off paper at value 0 and '2497.89%'
            w = 0.0
        cash = not isin and re.search(r"(?i)treps|tri-?party|repo\b|receivable|payable|\bcash\b|margin|current asset|clearing corp", name)
        out.append(dict(section="Cash, repo and receivables" if cash else section, name=name, isin=isin, rating=_txt(get(r, "rating")), quantity=I._num(get(r, "quantity")), value_lakh=v,
                        weight=w, maturity=_txt(get(r, "maturity")), coupon=I._num(get(r, "coupon")), **{"yield": I._num(get(r, "yield"))}))
    i = len(out) - 1
    while i >= 0:                                                  # ICICI, Jio: a heading that prints the total of the rows under or over it
        x = out[i]
        if not x["isin"] and not x.get("quantity") and not x.get("section", "").startswith("Cash,") and x["value_lakh"] and abs(x["value_lakh"]) > 1:
            for side in (out[i + 1:], out[:i][::-1]):
                run, hit = 0.0, False
                for n, y in enumerate(side):
                    run += y["value_lakh"] or 0
                    if abs(run - x["value_lakh"]) <= .02 + .005 * n:
                        hit = True
                        break
                if hit:
                    if side and side[0] is (out[i + 1] if i + 1 < len(out) else None):
                        for y in side[:n + 1]:
                            y["section"] = y.get("section") or x["name"]
                    out.pop(i)
                    break
        i -= 1
    out = [x for x in out if not x.get("equity")]
    for x in out:
        if x["weight"] is not None:
            x["weight"] = round(x["weight"] * scale, 6)
        if x["yield"] is not None and 0 < x["yield"] < .5:
            x["yield"] = round(x["yield"] * 100, 4)                # 0.0712 in a cell formatted as a percentage
    return out


NPS_NAME = re.compile(r"(?i)^(?:name of (?:the )?scheme|details of portfolio\s+for)\s*[:\-]+\s*((?:NPS|SCHEME|LIC PFL NPS)\b.+)")
EQUITY_NPS = re.compile(r"(?i)^(equities and related investments|equity|equity instruments\s*-?)$")          # SBI prints it over the header row, LIC under it


# Tata, April and May 2026: the companies Vedanta split into, printed before they had their ISINs (Malco is now Vedanta Oil and Gas, Talwandi Sabo is Vedanta Power)
SPLIT_OFF = {"talwandisabopower": "INE694L01019", "vedantaironandsteel": "INE1CLE01013", "vedantaaluminiummetal": "INE1CDF01017", "malcoenergy": "INE704J01044"}
TEMP_ISIN = r"DUMMY\d+|DU\d{4}A\d{5}"       # shares allotted but not yet listed: HDFC prints DUMMY1, Kotak DU2205A01025 (the Vedanta demerger)


def nps_name(t):
    """'Name Of Scheme : NPS TRUST- A/C SBI PENSION FUND SCHEME E - TIER I' -> 'Scheme E - Tier I', else None."""
    m = NPS_NAME.match(t)
    if not m:
        return None
    n = re.sub(r"(?i)^NPS TRUST\s*-?\s*(?:A/?C\b)?\s*-?\s*(?:(?:SBI|LIC|HDFC|UTI|KOTAK|DSP|TATA|AXIS)\s+)?(?:PENSION FUNDS?\b\s*-?\s*(?:(?:MANAGERS?|MANAGEMENT)\b\s*)?|PF\b\s*)?(?:(?:PVT|LTD|LIMITED|PRIVATE)\b\.?\s*)*", "", m[1])
    n = re.sub(r"(?i)^(?:LIC )?(?:PFL|PF LTD\.?)\s+", "", n)               # LIC: 'LIC PFL NPS GROWTH PLUS', 'PF LTD. NPS LITE SCHEME'
    n = re.sub(r"\s+", " ", re.sub(r"\s*-+\s*", " - ", n)).strip(" -")
    return re.sub(r"\b(Nps|Cg|Ups|Ii|Iii)\b", lambda x: x[0].upper(), n.title())


LIC_SCHEMES = {"atal pension yojana": "Scheme - Atal Pension Yojana (Apy)", "cg": "Scheme - Central Govt", "corp cg": "Scheme - Corporate CG", "sg": "Scheme - State Govt",
               "nps lite": "NPS Lite Scheme - Govt. Pattern", "tax saver ii": "Scheme Tax Saver Tier - 2", "composite ii": "Scheme - NPS Tier - II Composite"}


def _lic_pension(cells):
    """LIC Pension to October 2024: 'Details of Portfolio for Scheme: CG', then '(A)Equity Instruments:' with Units and NAV%. The share section in
    the usual layout, under the scheme's name of today, or None when the sheet is not of that kind."""
    top = [_txt(v) for r in cells[:8] for v in r if _txt(v)]
    t = next((x for x in top if x.lower().startswith("details of portfolio for scheme:")), None)
    if not t:
        return None
    t = t.split(":", 1)[1].strip()
    out = [["Name of the scheme", LIC_SCHEMES.get(t.lower()) or re.sub(r"^([ACEG]) Tier\s+(I+)$", r"Scheme \1 - Tier \2", t)], [next((x for x in top if x.lower().startswith("statement as on")), "")]]
    head, shares = None, False
    for r in cells:
        row = [_txt(v) for v in r]
        first = next((x for x in row if x), "")
        if first.startswith("("):
            shares = first.startswith("(A)")
        if not shares:
            continue
        if "ISIN Code" in row:
            head = [row.index(k) for k in ("Security Name", "ISIN Code", "Units", "Market Value", "NAV%")]
            out += [["Name of the Instrument", "ISIN", "Quantity", "Market Value", "% to NAV"], ["Equity & Equity related"]]
        elif head and max(head) < len(r):
            got = [r[j] for j in head]
            if re.match(r"IN[EF9]", _txt(got[1])):
                out.append(got)
            elif _txt(got[4]) and not _txt(got[1]):                       # the total, with or without its label
                out.append(["Total", "", "", got[3], got[4]])
                shares = False
    return out


def _before_isin(cells):
    """HDFC to August 2012 printed no ISINs: 'HDFC | Equity Fund', then name, industry, quantity, value, % (its heading over two rows).
    From October 2011 it wrote 'Units' for the quantity and gave values in crores. The same rows with an empty ISIN column and the name in one cell, or None when the sheet is not of that kind."""
    top = [[_txt(v).lower() for v in r] for r in cells[:30]]
    if any(re.fullmatch(r"isin( no\.?| code| number)?", t) for r in top for t in r):
        return None
    h = next((i for i, r in enumerate(top) if any(re.match(r"name of (the )?instrument", t) for t in r) and {"quantity", "units"} & set(r) and any("%" in t for t in r)), None)
    if h is None:
        return None
    crore = next((j for j, t in enumerate(top[h]) if "value" in t and "crs" in t), None)
    cells = [["Quantity" if i == h and _txt(v).lower() == "units" else v * 100 if j == crore and isinstance(v, (int, float)) else v for j, v in enumerate(r)] for i, r in enumerate(cells)]
    n = max(len(r) for r in cells)
    out = [list(r) + [None] * (n - len(r)) + ["ISIN" if i == h else None] for i, r in enumerate(cells)]
    first = next((i for i, r in enumerate(cells[:h]) if any(_txt(v) for v in r)), None)
    if first is not None:
        savings = any([_txt(v) for v in r if _txt(v)] == ["Savings Plan"] for r in cells[:h])          # Children's Gift Fund: two plans, one title
        out[first] = [" ".join(_txt(v) for v in cells[first] if _txt(v)) + (" - Savings Plan" if savings else "")]
    return out


def parse_sheet(cells, prefix=""):
    """One scheme's sheet (list of rows). Returns dict(scheme, description, as_of, benchmark, equity_total,
    rows [dict(name, isin, industry, quantity, value_lakh, weight)], problems []) or None if it is not a portfolio."""
    out = dict(scheme=None, description="", as_of=None, benchmark=None, equity_total=None, rows=[], problems=[])
    hdr = section = None
    if len(cells) > 1 and [_txt(v) for v in cells[0] if _txt(v)] == ["AXIS100", "Axis Short Term Fund"] and scheme_name(next((_txt(v) for v in cells[1] if _txt(v)), ""), prefix):
        cells = cells[1:]                                   # Axis, March and September 2019: the first sheet's title left on top of every sheet
    cells = _lic_pension(cells) or cells
    by_name = _before_isin(cells)
    cells = by_name or cells
    by_isin = False                                         # a sheet with no 'Equity' heading: an INE....01... ISIN is a share
    for i, r in enumerate(cells[:30]):
        lab = [_txt(v) for v in r if _txt(v)]
        if len(lab) >= 2 and re.fullmatch(r"(?i)name of the scheme", lab[0]) and not out["scheme"]:
            out["scheme"] = nps_name("Name of the scheme : " + lab[1]) if re.match(r"(?i)NPS TRUST\b.*\bDSP\b", lab[1]) else lab[1]      # NPS: 'Name of the scheme | Scheme E- Tier I'
        if len(lab) >= 2 and hdr is None and re.fullmatch(r"(?i)fund managers?", lab[0]):   # providers/upload.py's own sheets
            out["managers"] = [x.strip() for x in re.split(r"[&;]", lab[1]) if x.strip()]
        if len(lab) >= 2 and re.search(r"(?i)as (on|at|of)\s*:?$", lab[0]) and not out["as_of"]:
            out["as_of"] = _as_of("as on " + (lab[1] if re.match(r"[A-Za-z]{3}", lab[1]) else lab[1].split(" ")[0]))   # NPS: 'Portfolio Statement as on | 2026-11-30'; Axis writes 'Nov 30,2026'
        if len(lab) >= 3 and lab[1].upper() == "SCHEME NAME":   # ABSL Pension: 'E-TIER I | SCHEME NAME | Scheme E TIER I'; its Sanchay sheet carries Vatsalya's name
            out["scheme"] = "NPS Sanchay Scheme" if lab[0].upper().startswith("SANCH") else re.sub(r"(?i)\s+tier (i+)$", lambda m: " - Tier " + m[1].upper(), lab[2]).replace("Retriement", "Retirement")
            by_isin = True
        if by_isin and len(lab) >= 2 and lab[0].upper() == "MONTH":
            out["as_of"] = _as_of(f"as on {lab[1].split(' ')[0]}")
        if lab and hdr is None and EQUITY_NPS.match(lab[0]):
            section = "equity"
        if lab and not out["scheme"]:
            out["scheme"] = nps_name(lab[0])
        for v in r:
            t = _txt(v)
            if not t:
                continue
            if not out["as_of"] and re.search(r"as (on|at|of)\b|(?:period|month) ended", t, re.I):
                out["as_of"] = _as_of(t)
            if out["scheme"] and not out["description"] and t.startswith("(") and re.search(r"scheme", t, re.I):
                out["description"] = t.strip("() ")        # the SEBI description, on the row under the name
            name = scheme_name(t, prefix) or next((n for x in str(v).split("\n") if (n := scheme_name(_txt(x), prefix))), None)   # HSBC: one cell, many lines
            if not out["scheme"] and name:
                out["scheme"] = name
                g = re.search(r"\((.+)\)", t) or re.search(r"\s-\s+(An? open[ -]ended.+)", t, re.I)
                out["description"] = g[1] if g else ""
        if hdr is None and any(re.fullmatch(r"ISIN( NO\.?| CODE| NUMBER)?", _txt(v).upper()) for v in r):
            hdr = i
            cols = {}
            for j, v in enumerate(r):
                if _txt(v):
                    twice = _txt(v).lower() in cols and "value" in _txt(v).lower() and not any("%" in _txt(x) for x in r)       # Axis, August 2017: the % column headed as the value again
                    cols["% to nav" if twice else _txt(v).lower()] = j
    units = next((r[-1] for r in reversed(cells) if _txt(r[0] if r else "") == "Fund units in the equity total"), None)          # providers/insurer_pdf.workbook
    if units:
        out["problems"].append(f"fund units in the equity total: {units}%")
    if hdr is not None and not out["scheme"] and prefix:         # Canara 2012: 'CANARA ROBECO LARGE CAP PLUS', without the word fund
        top = next((_txt(v) for r in cells[:3] for v in r if _txt(v)), "")
        if top.lower().startswith(tuple(p.lower() + " " for p in prefix.split("|"))) and "mutual fund" not in top.lower():
            out["scheme"] = top
    if hdr is None or not out["scheme"]:
        return None
    pick = lambda *keys: next((j for k, j in cols.items() if any(x in k for x in keys)), None)
    c_name, c_isin = pick("instrument", "name of", "security", "issuer", "company", "particulars"), pick("isin")
    c_ind, c_qty = pick("industry name") or pick("industry", "sector", "rating"), pick("quantity")
    c_val = pick("market", "mkt val", "value")
    c_pct = next((c for k in ("% to nav", "% to net", "net assets", "% of nav", "% to aum", "% of portfolio", "%")
                  if (c := pick(k)) is not None), None)      # best label first: 'Coupon (%)' can stand left of '% to NAV'
    if c_name is None or c_pct is None:
        out["problems"].append("header row without an instrument or % column")
        return out
    num = I._num
    subs, abroad, printed = [], 0, []
    for r in cells[hdr + 1:]:
        g = lambda j: r[j] if j is not None and j < len(r) else None
        name = _txt(g(c_name))
        if not name and c_isin is not None and _txt(g(c_isin)):      # Kotak indents the company into the next column
            name = next((_txt(v) for v in r[c_name + 1:c_isin] if len(_txt(v)) > 2), "")
        head = name or next((_txt(v) for v in r if len(_txt(v)) > 2), "")   # HDFC: headings sit left of the name column
        low = head.lower()
        if "industry code" in cols and "mkt value" in cols and re.match(r"^(gold and silver etf|real estate investment trusts?|grand total)$", low):   # Tata Pension: not shares; a summary follows the grand total
            section = "done"
            continue
        if section == "equity" and re.match(r"^(equity (&|and) equity.*\btotal|sub total for equity (&|and) equity.*)$", low):     # Tata: 'EQUITY & EQUITY RELATED TOTAL'; Sundaram 2013: 'Sub Total for Equity & ...'
            low = "total"
        if section in (None, "other") and EQUITY_NPS.match(head):     # LIC: 'Government Securities ...' stands right above 'Equity'
            section = "equity"
            continue
        if re.match(r"^(\(?[a-z]\)\s*)?equity (&|and) equity|^equity shares|^equity instruments$|^(a\.)?equit(ies|ites)$", low):   # Sundaram: 'A) Equity & ...'
            # foreign equity (PPFAS, DSP) carries non-Indian ISINs: not part of the Indian equity book
            section = "other" if re.search(r"foreign|overseas|international", low) else "equity"
            continue
        if section == "equity" and re.match(r"^sub-?\s?total\b", low):
            subs.append(num(g(c_pct)) or 0)            # a part of the equity block; the next part may be equity too
            continue
        if section == "equity" and subs and re.match(r"^(\([a-z]\)\s*)?(units issued by (reit|invit)|real estate investment|"
                                                     r"infrastructure investment|debt instruments|money market)", low):
            printed.append(sum(subs))
            out["equity_total"] = (out["equity_total"] or 0) + sum(subs)      # no 'Total' of its own (HDFC, NPS)
            section, subs = "done", []
            continue
        if section == "equity" and low.startswith("total:(") and num(g(c_pct)) is None:       # UTI: 'TOTAL:(a) Listed', the unlisted follow
            continue
        if section == "equity" and re.match(r"^total\b", low):
            t = num(g(c_pct))
            if t is None and low.startswith("total:"):                # UTI prints this total in rupees only
                v, w = sum(x["value_lakh"] or 0 for x in out["rows"]), sum(x["weight"] for x in out["rows"])
                t = round(num(g(c_val)) * w / v, 4) if v and num(g(c_val)) else None
            printed.append(t or 0)
            out["equity_total"] = t if out["equity_total"] is None or t is None else out["equity_total"] + t
            section = "done"
            continue
        if re.match(r"^([b-z]\.)?(debt instruments|money market|treps|tri-party|reverse repo|mutual fund units|derivatives|"
                    r"futures|options|others|net receivables|net current|cash|government securities|"
                    r"certificate of deposit|commercial paper|units of|reits|invits)", low):
            section = "other" if section != "done" else "done"
        isin = _txt(g(c_isin)).rstrip("/* ").replace("INE ", "INE") if c_isin is not None else ""            # ABSL: 'INE296A01032/'
        if not isin and c_isin is not None and num(g(c_pct)):
            isin = SPLIT_OFF.get(re.sub(r"[^a-z]+|limited$|ltd\.?$", "", low), "")
        if by_isin:
            section = "equity" if re.fullmatch(r"INE\w{4}01\d{3}", isin) else "other"
        if re.fullmatch(TEMP_ISIN, isin):                # HDFC: shares allotted in an IPO, not yet listed: 'OnEMI Technology Solutions Limited**'
            name = name.rstrip("*@#^$ ")
        elif section == "equity" and name and not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin) and not re.match(r"^(sub|grand)?[\s-]*total|^nil$|^(\([a-z]\)\s*)?(un)?listed", low):
            w = num(g(c_pct))
            if by_name:
                if w and num(g(c_qty)):
                    out["rows"].append(dict(name=name, isin="", industry=_txt(g(c_ind)), quantity=num(g(c_qty)), value_lakh=num(g(c_val)), weight=w))
                continue
            if w and abs(w) > .001 and not re.search(r"fut|option|\bindex\b|nifty|sensex|[- ](20)?2\d$", " ".join(_txt(v) for v in r), re.I):
                out["problems"].append(f"a row with no ISIN was left out: {name} {w}%")
        if section == "equity" and re.fullmatch(rf"IN[A-Z0-9]{{10}}|{TEMP_ISIN}", isin):
            w = num(g(c_pct))
            if w is None:
                if re.search(r"0\.00|^[\W_]+$", _txt(g(c_pct))):   # '$0.00%', '^', '#', '*', '@': printed as under 0.01% of NAV
                    out.setdefault("tiny", []).append(name)
                else:
                    out["problems"].append(f"no weight for {name}")
                continue
            out["rows"].append(dict(name=re.sub(r"^\d+\. +", "", name), isin=isin, industry=_txt(g(c_ind)), quantity=num(g(c_qty)),
                                    value_lakh=num(g(c_val)), weight=w))
        elif section == "equity" and re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin):
            abroad += num(g(c_pct)) or 0                 # PPFAS to 2019: Alphabet and the like inside the equity block
        for v in r:
            t = _txt(v)
            if re.match(r"^(primary )?benchmark\b(?!.*risk-?o?-?\s?meter)", t, re.I) and not out["benchmark"]:   # 'Benchmark Riskometer' is a dial's caption
                out["benchmark"] = re.sub(r"^(?:primary )?benchmark( name| index)?( of the scheme)?\s*[-:]*\s*", "", t, flags=re.I).strip() or None
    s = sum(x["weight"] for x in out["rows"])
    tot = out["equity_total"]
    if tot and len(printed) > 1 and abs(tot - 2 * s) < .3 * s / 100 and abs(printed[0] - printed[1]) < .3 * s / 100:        # Sundaram 2013: the same total printed twice and added
        tot = out["equity_total"] = tot / 2
    if abroad and tot is not None and abs(s + abroad - tot) < abs(s - tot):       # the printed total counts foreign shares: keep the Indian part
        tot = out["equity_total"] = tot - abroad
    if out["rows"] and (s <= 1.5 if tot is None else tot <= 1.5):       # weights printed as fractions of 1
        for x in out["rows"]:
            x["weight"] = round(x["weight"] * 100, 6)
        out["equity_total"] = None if tot is None else round(tot * 100, 4)
        s, subs = s * 100, [x * 100 for x in subs]
    if out["equity_total"] is not None and abs(s - out["equity_total"]) > 0.15:
        import itertools                                    # Sundaram to 2020 counts index options in the total; its subtotals tell the shares apart
        out["equity_total"] = next((round(x, 4) for x in itertools.accumulate(subs) if s and abs(s - x) <= 0.15), out["equity_total"])
    if out["equity_total"] is not None and abs(s - out["equity_total"]) > 0.15:
        out["problems"].append(f"equity rows add to {s:.2f}%, the sheet's equity total says {out['equity_total']}%")
    return out


def _books(data, name):
    """(sheet-name, rows) for every sheet of an xls/xlsx, or of every workbook inside a zip."""
    import pandas as pd
    if name.lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            got, bad = 0, None
            for n in z.namelist():
                if not n.lower().endswith((".xls", ".xlsx", ".xlsm", ".xlsb", ".zip")) or os.path.basename(n).startswith("._"):    # ._ : a Mac's own notes
                    continue
                try:
                    for x in _books(z.read(n), n):               # UTI 2015-18: a zip in the zip
                        got += 1
                        yield x
                except Exception as e:       # UTI May 2019: a dividend list in a 1990s format beside the portfolio
                    bad = e
            if bad and not got:
                raise bad
        return
    xl = pd.ExcelFile(io.BytesIO(data), **({"engine": "calamine"} if name.lower().endswith(".xlsb") else {}))     # ABSL 2017-18
    for s in xl.sheet_names:
        df = pd.read_excel(xl, sheet_name=s, header=None, dtype=object)
        rows = df.values.tolist()
        # UTI stacks every scheme in one sheet, each block opening with a 'SCHEME CODE<code>STARTS' row
        cuts = [i for i, r in enumerate(rows) if r and re.match(r"SCHEME CODE\s*\w+\s*STARTS", _txt(r[0]), re.I)]
        old = [i for i, r in enumerate(rows) if r and re.match(r"SCHEME:\s*UTI", _txt(r[0]))]
        if len(old) > 1 and not cuts:                                 # UTI to 2017: each block opens with 'SCHEME: UTI - Equity Fund'
            for a, b in zip(old, old[1:] + [len(rows)]):
                yield f"{s}#{_txt(rows[a][0])[8:]}", rows[a:b]
        elif len(cuts) > 1:
            for a, b in zip(cuts, cuts[1:] + [len(rows)]):
                yield f"{s}#{_txt(rows[a][0])[11:-6]}", rows[a:b]
        else:
            yield s, rows


DEBT_BENCH = re.compile(r"debt|bond|duration|gilt|g-sec|liquid|money market|treasury|t-bill|overnight|credit|"
                        r"composite|floating|sdl|psu|banking & psu", re.I)


def classify(scheme, description="", benchmark=None, equity_total=None, n_rows=None):
    """From the name and SEBI description first, then checked against the benchmark and the equity actually held:
    a scheme named like equity whose benchmark is a debt index, or that holds no equity, is not equity."""
    c = _classify_name(scheme, description)
    b = str(benchmark or "")
    if c == "Equity" and (n_rows == 0 or (DEBT_BENCH.search(b) and not re.search(r"\b(tri|equity|nifty \d|bse \d)", b, re.I))):
        return "Debt"
    if c == "Equity" and re.search(r"hybrid", b, re.I):
        return "Hybrid"
    if c == "Hybrid" and equity_total is not None and equity_total < 35:
        return "Debt"                              # conservative hybrid: mostly debt, not an equity view
    return c


def _classify_name(scheme, description=""):
    n = scheme
    if re.search(r"\bequity income\b", n, re.I):
        return "Equity"                            # Templeton India Equity Income: a dividend yield fund, not an income (debt) fund
    if re.search(r"\b(gold(?!en)|silver|commodit)", n, re.I):
        return "Passive"
    if re.search(r"\b(japan|us equity|taiwan|global|international|nasdaq|world|overseas|china|europe|asian)", n, re.I):
        return "International"
    if re.search(r"fixed horizon|capital protection|\bterm fund|retirement fund\s*-?\s*(income|the 50s)", n, re.I):
        return "Debt"
    c = I.classify(n, description)
    if c == "Other" and re.search(r"replicating|tracking", description, re.I):
        return "Passive"
    return "Unclassified" if c == "Other" else c


# ── one month ────────────────────────────────────────────────────────────────
FIRST = "2025-04"          # the house pages load every month they have at once: older ones go to ratings_history.pq (past.py)


# sheets whose printed date is a typing slip: their share prices are those of the month they are listed under
DATE_SLIPS = {"dsppension", ("quant", "2020-01"), ("shriram", "2015-12")}


def month_of(house, m, s):
    """The month a sheet belongs to: the one printed on it, which is not always the one the house listed it under."""
    d = (s.get("as_of") or "")[:7]
    return m if not d or d == m or house in DATE_SLIPS or (house, m) in DATE_SLIPS else d


class Source:
    """What providers/invesco_holdings.build needs from a house: where its months are and how to read them."""

    def __init__(self, amc_id, old=False):
        self.id, self.cfg, self.old = amc_id, conf(amc_id), old      # old: every month on disk, for scripts/history.py
        self.ROOT = os.path.join(HERE, "data", amc_id, *(["added"] if amc_id in OWN else []))

    def months_on_disk(self):
        got = sorted(m for m in os.listdir(self.ROOT) if re.fullmatch(r"\d{4}-\d{2}", m)
                     and os.path.exists(os.path.join(self.ROOT, m, "normalized.json"))) if os.path.isdir(self.ROOT) else []
        if self.old:
            return got
        got = [m for m in got if m >= FIRST and self.dated(m)]
        return got[-1:] if self.cfg.get("partial") else got      # a share that slips out of a printed top 10 was not sold: no month-on-month

    def dated(self, month):
        """False when every sheet kept under a month is dated for another one (Jio's January 2026 files under November 2025): the house's own
        file then keeps the rows it has for that month."""
        try:
            with open(os.path.join(self.ROOT, month, "normalized.json"), encoding="utf-8") as f:
                s = [v for v in (json.load(f).get("schemes") or {}).values() if v["holdings"]]
        except (OSError, ValueError):                      # load_month is the one to say so
            return True
        return not s or any(month_of(self.id, month, v) == month for v in s)

    def load_month(self, month):
        doc = json.load(open(os.path.join(self.ROOT, month, "normalized.json"), encoding="utf-8"))
        if not self.old:
            doc["schemes"] = {k: v for k, v in doc["schemes"].items() if month_of(self.id, month, v) == month}
        self.renames()
        for v in doc["schemes"].values():
            f = v["fund"] = self.short_name(v["scheme"])
            for when, was, now in self._steps:             # only renames from this month on: PGIM's Balanced Advantage Fund became Hybrid
                if when >= month and v["fund"] == was:     # Equity in 2018, and a new fund took the name in 2021
                    v["fund"] = now
            if v["fund"] != f:
                v.setdefault("problems", []).append(f"renamed: '{f}' is now '{v['fund']}' (same holdings)")
        doc["schemes"] = one_book(doc["schemes"])
        return doc

    def renames(self):
        """{old fund name: newest name}. A scheme that stops one month while a new name starts the next month,
        holding mostly the same stocks (>= 60% of weight in common), is the same scheme renamed (SEBI
        recategorisation, a merger of names). Found from the holdings, never from a hand-kept list."""
        if getattr(self, "_ren", None) is not None:
            return self._ren
        months = self.months_on_disk()
        book = {}
        for m in months:
            d = json.load(open(os.path.join(self.ROOT, m, "normalized.json"), encoding="utf-8"))
            book[m] = {self.short_name(v["scheme"]): {h["isin"] or h["name"]: h["weight"] for h in v["holdings"]}
                       for v in d["schemes"].values()}

        def side_by_side(a, g, n):
            """Two schemes with books of their own in one of the three months up to a: LIC Pension's State Govt is not Corporate CG renamed, each was only
            missing from one month's files. Longer ago says nothing: HDFC's Top 100 took the name of a Large Cap Fund that had ended in 2018.
            One fund under two spellings in a month shares its whole book."""
            return any(book[m].get(g) and book[m].get(n) and _overlap(book[m][g], book[m][n]) < 95 for m in [m for m in months if m <= a][-3:])
        ren, self._steps = {}, []                          # _steps: (last month of the old name, old name, new name), in order
        for a, b in zip(months, months[1:]):
            gone, new = set(book[a]) - set(book[b]), set(book[b]) - set(book[a])
            # most weight in common first: when two funds stop and one name starts, the one that shares most of it is the
            # rename (ABSL's 20%-equity savings fund also overlaps the new aggressive hybrid), whatever order a set gives
            shared = lambda g, n: sum(min(w, book[b][n][i]) for i, w in book[a][g].items() if i in book[b][n])
            for g, best in sorted(((g, n) for g in gone for n in new), key=lambda p: (-shared(*p), p)):
                x, y = sum(book[a][g].values()), sum(book[b][best].values())
                plan = lambda n: set(re.findall(r"moderate|progressive|conservative|debt", n.lower()))
                if self.old and plan(g) and plan(best) and plan(g) != plan(best):      # Tata Retirement: two plans, not one renamed
                    continue
                if self.old and min(x, y) < .5 * max(x, y):       # DSP's MIP Fund, a fifth in shares, is not its Large Cap Fund
                    continue
                if g in gone and best in new and _overlap(book[a][g], book[b][best]) >= 60 and not side_by_side(a, g, best):
                    gone.discard(g)
                    ren.pop(best, None)         # a name that comes back (A -> B -> A) is the current one again
                    ren.update({k: best for k, v in ren.items() if v == g})      # chains: A -> B -> C all become C
                    ren[g] = best
                    self._steps.append((a, g, best))
                    new.discard(best)
        self._ren = ren
        return ren

    def short_name(self, scheme):
        """'NIPPON INDIA LARGE CAP FUND' and 'Nippon India Large Cap Fund' are one fund: 'Large Cap Fund'."""
        old = "|".join(re.escape(p) for p in sorted([self.cfg["prefix"], *WAS.get(self.id, [])], key=len, reverse=True) if p)
        s = re.sub(rf"^(?:(?:{old})\s+)+" if old else "^", "", scheme.strip(), flags=re.I).strip().replace(" – ", " - ")
        if s.isupper():
            keep = {"ELSS", "MNC", "PSU", "ESG", "US", "ETF", "FOF", "IT", "II", "III", "IV", "TRI", "&"}
            s = " ".join(w if w in keep else w.capitalize() for w in s.split())
            s = re.sub(r"(?i)\s*-?\s*\bseries[\s-]*([ivx]+)$", lambda x: f" - Series {x[1].upper()}", s)          # SBI: 'DUAL ADVANTAGE FUND-SERIES IX'
        return s


def one_book(schemes):
    """One portfolio per fund and month. The half-yearly file prints the same book again under another spelling ('SAMCO LARGE CAP FUND',
    'Samco Large Cap Fund'), and added together the fund held 136% of itself. The fuller line stays and takes what only the other has."""
    out = {}
    for k, v in schemes.items():
        old = next((o for o, w in out.items() if w["fund"] == v["fund"]), None)
        if old is None:
            out[k] = v
            continue
        a, b = out.pop(old), v
        if len(b.get("holdings") or []) > len(a.get("holdings") or []):
            a, b, old = b, a, k
        if a.get("holdings") and b.get("holdings") and _overlap(*({h["isin"]: h["weight"] for h in x["holdings"]} for x in (a, b))) < 95:
            a.setdefault("problems", []).append(f"two different portfolios are filed as '{a['fund']}' this month: the one with more names is kept")
        out[old] = {**b, **{f: x for f, x in a.items() if x not in (None, "", [], {})}}
    return out


def _overlap(a, b):
    """% of weight two portfolios hold in common (sum of the smaller weight per ISIN, over the smaller total)."""
    if not a or not b:
        return 0.0
    common = sum(min(w, b[i]) for i, w in a.items() if i in b)
    return 100 * common / min(sum(a.values()), sum(b.values()))


def public_link(u, cfg):
    """The link to store and show. A signed S3 link dies in minutes and carries a key id; a file dropped in inbox/ has a
    path on this computer: both give way to the house's own disclosure page."""
    return cfg.get("page") or u.split("?")[0] if "X-Amz-" in u or u.startswith("file:") else u


# files listed beside the right one, with no date the reader can use; their share prices are another day's
WRONG_FILES = {("quantum", "2013-05"): "6015dad9-529e-41ec-af8a-577d797c577f",      # May 2015's sheet
               ("jm", "2020-03"): "as_on_March_13_2020"}                             # a mid-month sheet


def closer(new, old, month):
    """Two of a month's files carry the same fund: True when the new sheet is dated in the month and the old one is not, or later in it."""
    def rank(d):
        return ((d or "")[:7] == month, d or "")
    return rank(new)[0] and rank(new) > rank(old)


def process_month(amc_id, month, urls, log=print):
    src = Source(amc_id)
    raw = os.path.join(src.ROOT, month, "raw")
    man_p = os.path.join(raw, "manifest.json")
    manifest = json.load(open(man_p, encoding="utf-8")) if os.path.exists(man_p) else {}
    schemes, warnings, files = {}, [], {"new": 0, "on disk": 0}
    for u in urls:
        base = os.path.basename(urlparse(u).path)
        if not re.search(r"\.(xls[xmb]?|zip)$", base, re.I):   # NJ: viewfile.php?file=<the real name>
            base = u.rsplit("=", 1)[-1]
        if WRONG_FILES.get((amc_id, month), "\0") in base:
            continue
        fn = re.sub(r"[^A-Za-z0-9._-]", "_", base)
        path = os.path.join(raw, fn)
        res = _download(u, path, manifest)
        if res in ("ok", "skip"):
            files["new" if res == "ok" else "on disk"] += 1
        else:
            warnings.append(res)
            continue
        try:
            sheets = list(_books(open(path, "rb").read(), fn))
        except Exception as e:
            warnings.append(f"{fn}: unreadable ({e!r})")
            continue
        for sname, cells in sheets:
            p = parse_sheet(cells, prefixes(amc_id))
            if not p or not p["scheme"]:
                continue
            if p["as_of"] and p["as_of"][:7] != month:
                warnings.append(f"{p['scheme']}: sheet is as on {p['as_of']}, filed under {month}; kept under {month}")
            cls = classify(p["scheme"], p["description"], p["benchmark"], p["equity_total"], len(p["rows"]))
            if cls == "Equity" and re.search(r"conservative|savings plan", p["scheme"], re.I) and (p["equity_total"] or 100) < 50:
                cls = "Hybrid"                             # SBI Children's Savings Plan, Retirement Conservative: ~20% equity
            if cls in ("Unclassified", "Debt") and month < FIRST:      # before SEBI's 2018 categories a name often says nothing ('Tax Plan') or
                et = p["equity_total"] or sum(r["weight"] for r in p["rows"])      # misleads ('Shriram Equity and Debt Opportunities'): what it held decides
                cls = "Equity" if et >= 65 and cls == "Unclassified" else "Hybrid" if et >= 35 else cls
            if src.cfg.get("classify_by_equity") and cls in ("Unclassified", "Debt", "Hybrid", "Equity"):   # NPS 'Scheme E': the name says no asset class
                et = p["equity_total"] or sum(r["weight"] for r in p["rows"])
                cls = "Equity" if et >= 65 or src.cfg.get("partial") and not p["equity_total"] else "Hybrid" if et >= 10 else "Debt"
            if p["scheme"] in schemes and not closer(p["as_of"], schemes[p["scheme"]]["as_of"], month):
                continue                                   # the same scheme twice in one month's files: first kept
            if p["rows"] and all(r["value_lakh"] and r["value_lakh"] == r["quantity"] for r in p["rows"]):
                for r in p["rows"]:                        # JM's hybrid fund, February 2025: the share count printed again in the value column
                    r["value_lakh"] = None
            vals = [r["value_lakh"] / r["weight"] * 100 for r in p["rows"] if r["value_lakh"] and r["weight"]]
            aum_cr = round(sorted(vals)[len(vals) // 2] / 100 / src.cfg.get("value_per_lakh", 1), 2) if vals else None   # net assets, from value / weight
            isins = [r["isin"] for r in p["rows"] if r["isin"]]
            if len(isins) != len(set(isins)):
                p["problems"].append("an ISIN appears twice in the equity section")
            schemes[p["scheme"]] = dict(
                scheme=p["scheme"], fund=src.short_name(p["scheme"]), classification=cls,
                description=p["description"], as_of=p["as_of"], benchmark=p["benchmark"],
                equity_total=p["equity_total"], holdings=p["rows"], rest=rest_rows(cells, p["rows"]), aum_cr=aum_cr, aum_source="derived: value / % to NAV",
                managers=[dict(name=n, role=None, since=None, source=None) for n in p.get("managers", [])], portfolio_links=[dict(label="Monthly portfolio", url=public_link(u, src.cfg), kind="workbook")],
                holdings_disclosure="partial" if src.cfg.get("partial") else "full", problems=p["problems"], sheet=f"{fn}:{sname}")
            if cls == "Unclassified":
                warnings.append(f"{p['scheme']}: Unclassified, review (description: {p['description'][:120]!r})")
    os.makedirs(raw, exist_ok=True)
    json.dump(manifest, open(man_p, "w", encoding="utf-8"), indent=1)
    kept = {k: v for k, v in schemes.items() if v["classification"] in ("Equity", "Hybrid")}
    old_p = os.path.join(src.ROOT, month, "normalized.json")
    if not schemes and os.path.exists(old_p):
        old = json.load(open(old_p, encoding="utf-8"))
        if old.get("schemes"):                      # every file failed this run: keep the month that was read
            log(f"{amc_id} {month}: nothing readable this run ({'; '.join(warnings)[:200]}); kept the month on disk")
            return old
    doc = dict(provider=amc_id, house=src.cfg["house"], month=month, retrieved=datetime.now().isoformat(timespec="seconds"),
               source_page=page_url(amc_id), files=[public_link(u, src.cfg) for u in urls], schemes=kept,
               excluded={k: v["classification"] for k, v in schemes.items() if k not in kept},
               warnings=warnings + ["fund managers are not in the portfolio workbook; factsheet not parsed for this house yet"])
    json.dump(doc, open(os.path.join(src.ROOT, month, "normalized.json"), "w", encoding="utf-8"), indent=1)
    wdir = os.path.join(src.ROOT, "warnings")
    os.makedirs(wdir, exist_ok=True)
    open(os.path.join(wdir, f"{month}.log"), "w", encoding="utf-8").write("\n".join(doc["warnings"]) + "\n")
    log(f"{amc_id} {month}: {len(kept)} equity/hybrid schemes kept of {len(schemes)} · files {files['new']} new, "
        f"{files['on disk']} on disk · {len(warnings)} warnings")
    return doc


def _download(url, path, manifest):
    rel = os.path.basename(path)
    if os.path.exists(path) and manifest.get(rel) == url and not url.startswith("file:"):
        return "skip"
    try:
        if url.startswith("file:"):                     # dropped in inbox/<house>/ by hand
            b = open(urlparse(url).path.lstrip("/") if os.name == "nt" else urlparse(url).path, "rb").read()
        else:
            b = http_get(url.replace(" ", "%20"), 180)          # UTI 2021: spaces in the link
    except Exception as e:
        return f"failed {rel}: {e}"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as fh:
        fh.write(b)
    os.replace(path + ".tmp", path)
    manifest[rel] = url.split("?")[0] if "X-Amz-" in url else url
    return "ok"


def refresh(amc_id, start=None, end=None, log=print):
    found = discover(amc_id, log)
    done = []
    for m, urls in found.items():
        if (start and m < start) or (end and m > end):
            continue
        process_month(amc_id, m, urls, log)
        done.append(m)
    if not done:
        log(f"{amc_id}: no monthly portfolio between {start} and {end} on the page (it lists {min(found)}..{max(found)})")
    return done


def build(amc_id, log=print):
    from providers import invesco_holdings as H
    return H.build(log=log, src=Source(amc_id))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--amc", required=True, choices=sorted(AMCS))
    ap.add_argument("--start")
    ap.add_argument("--end")
    a = ap.parse_args()
    refresh(a.amc, a.start, a.end)
    build(a.amc)
