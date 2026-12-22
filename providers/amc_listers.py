"""File lists for AMCs whose disclosure page builds its links in the browser. Each lister returns
[(title, absolute url)]: the title names the scheme and the as-on date, so providers.amc.discover can pick the month
and drop debt, ETF and fund-of-fund files before anything is downloaded. Only public endpoints the page itself calls,
with robots.txt checked by discover."""
import json
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def _post_json(url, body, referer):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"User-Agent": UA, "Content-Type": "application/json;charset=utf-8",
                                          "Referer": referer, "X-Requested-With": "XMLHttpRequest"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def mirae():
    """Mirae: the downloads page posts to /AjaxService/GetDownloadsData (module portfolio_tab1 = monthly portfolios)."""
    base, out, page = "https://www.miraeassetmf.co.in", [], 1
    while True:
        j = _post_json(base + "/AjaxService/GetDownloadsData",
                       {"request": {"modulename": "portfolio_tab1", "pgno": page, "pgsize": 500}},
                       base + "/downloads/portfolio")
        rows = j.get("Data") or []
        out += [(r["Title"], base + r["URL"] if r["URL"].startswith("/") else r["URL"]) for r in rows]
        if not rows or len(out) >= int(j.get("DataCount") or 0) or page > 40:
            return out
        page += 1


def _get_json(url, referer):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": referer, "X-Requested-With": "XMLHttpRequest"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def absl():
    """Aditya Birla Sun Life: the portfolio page's accordion endpoint, one zip of every scheme per month."""
    page = "https://mutualfund.adityabirlacapital.com/forms-and-downloads/portfolio"
    j = _get_json("https://mutualfund.adityabirlacapital.com/postlogin/CustomApi/Resources/FactsheetAccordionById"
                  "?id=3ccab227-9de5-4494-b78d-2b4f7c0c054a&ctype=%2Fsitecore%2Fcontent%2FRoot%2FBSL%2FLibrary%2FLists"
                  "%2FFAQ%2FCustomer%20Types%2FIndividual&month=%20&year=0", page)
    # the JSON names a retired CDN host; the page links the same path on its own domain
    fix = lambda u: u.replace("https://abcscprod.azureedge.net", "https://mutualfund.adityabirlacapital.com")
    return [(r.get("ResourceLink") or "", fix(r.get("pdfUrl") or "")) for r in j.get("AccordionList") or []]


def motilal():
    """Motilal Oswal: the downloads page's document search (category 'month end portfolio'). The monthly file is
    'Scheme Portfolio Details <Month YYYY>' (filed under the next month's folder); fortnightly reports are skipped."""
    from urllib.parse import quote
    base = "https://www.motilaloswalmf.com"
    j = _get_json(base + "/content/aem-cloud-dept-backend-motilal-oswal/api/search-documents.json"
                  "?year=&category=month%20end%20portfolio&month=&type=mf", base + "/downloads/scheme-portfolio-details")
    return [(r["title"], base + quote(r["path"])) for r in j.get("results") or []
            if "portfolio details" in r.get("title", "").lower()]


def uti(start="2025-01"):
    """UTI: the consolidated (all scheme) portfolio, one zip a month, asked month by month as the page's filter does."""
    import pandas as pd
    out = []
    for p in pd.period_range(start, pd.Timestamp.today().to_period("M"), freq="M"):
        try:
            j = _get_json(f"https://www.utimf.com/api/get-consolidate-portfolio-disclosure?year={p.year}&month={p.strftime('%B')}",
                          "https://www.utimf.com/downloads/consolidate-all-portfolio-disclosure")
        except Exception:
            continue
        out += [(r.get("name") or "", r.get("url") or r.get("doc") or "") for r in j.get("rows") or []]
    return out


def pgim():
    """PGIM India: the disclosures API (section 'Monthly Portfolio'); one file per scheme a month, Equity tab only."""
    from urllib.parse import quote
    j = _post_json("https://www.pgimindia.com/api/v1/brochure/published/disclosure", {"sectionId": "SECTION_747960037"},
                   "https://www.pgimindia.com/mutual-funds/disclosures/Portfolios/Monthly-Portfolio")
    out = []
    for tab in j.get("data") or []:
        if tab.get("tabName", "").lower() != "equity":
            continue
        out += [(r.get("title") or "", quote(r["pdfPath"], safe=":/")) for r in tab.get("content") or [] if r.get("pdfPath")]
    return out


def baroda():
    """Baroda BNP Paribas: the page lists the latest month only; the 'as on <date>' sits in the text before each link."""
    import re
    from providers.amc import http_get
    h = http_get("https://www.barodabnpparibasmf.in/downloads/monthly-portfolio-scheme", 60).decode("utf-8", "ignore")
    out, seen = [], set()
    for m in re.finditer(r'href="([^"]+\.xlsx?)"', h):
        u = m.group(1)
        if u in seen:
            continue
        seen.add(u)
        txt = " ".join(re.sub(r"<[^>]+>", " ", h[max(0, m.start() - 600):m.start()]).split())
        t = re.findall(r"Monthly Portfolio[^<>]{0,160}?as on \w+ \w+ \d{4}", txt)
        if t and "all funds" in t[-1].lower():      # one workbook holds every scheme; the per-scheme files repeat it
            out.append((t[-1], u))
    return out


def icicipension(start="2025-01"):
    """ICICI Pension Funds (NPS): portfolio_details calls api.icicipension.in/get_check/portfolio/<mon>/<year>, which
    names one workbook a month holding every scheme (E, C, G, Tax Saver, ...). The file URL is a 15-minute S3 link."""
    import datetime
    from providers.amc import http_get
    out, (y, m) = [], map(int, start.split("-"))
    today = datetime.date.today()
    while (y, m) <= (today.year, today.month):
        mon = datetime.date(y, m, 1).strftime("%b").lower()
        try:
            for d in json.loads(http_get(f"https://api.icicipension.in/get_check/portfolio/{mon}/{y}", 30)).get("data") or []:
                f = ((d["attributes"].get("Scheme_Details") or {}).get("data") or {}).get("attributes") or {}
                if f.get("url"):
                    out.append((f"Monthly portfolio {datetime.date(y, m, 1):%B %Y}", f["url"]))
        except Exception:
            pass                                          # a month not published yet
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


LISTERS = {"icicipension": icicipension, "baroda": baroda, "mirae": mirae, "absl": absl, "motilal": motilal, "uti": uti, "pgim": pgim}
