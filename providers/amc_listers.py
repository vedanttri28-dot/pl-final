"""File lists for AMCs whose disclosure page builds its links in the browser. Each lister returns
[(title, absolute url)]: the title names the scheme and the as-on date, so providers.amc.discover can pick the month
and drop debt, ETF and fund-of-fund files before anything is downloaded. Only public endpoints the page itself calls,
with robots.txt checked by discover."""
import datetime
import json
import os
import re
import urllib.request
from urllib.parse import quote

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

START = os.environ.get("HISTORY_START", "2025-01")      # sites asked month by month: how far back (a backfill sets it earlier)


def _post_json(url, body, referer):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"User-Agent": UA, "Content-Type": "application/json;charset=utf-8",
                                          "Referer": referer, "X-Requested-With": "XMLHttpRequest"})
    for left in (2, 1, 0):                         # a list read forty pages long must not be lost to one slow answer
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8", "ignore"))
        except OSError:
            if not left:
                raise


def mirae():
    """Mirae: the downloads page posts to /AjaxService/GetDownloadsData (module portfolio_tab1 = monthly portfolios)."""
    base, out, page = "https://www.miraeassetmf.co.in", [], 1
    while True:
        j = _post_json(base + "/AjaxService/GetDownloadsData",
                       {"request": {"modulename": "portfolio_tab1", "pgno": page, "pgsize": 100}},
                       base + "/downloads/portfolio")
        rows = j.get("Data") or []
        out += [(r["Title"], base + r["URL"] if r["URL"].startswith("/") else r["URL"]) for r in rows]
        if not rows or len(out) >= int(j.get("DataCount") or 0) or page > 200:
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
    def one(y):
        j = _get_json(base + "/content/aem-cloud-dept-backend-motilal-oswal/api/search-documents.json"
                      f"?year={y}&category=month%20end%20portfolio&month=&type=mf", base + "/downloads/scheme-portfolio-details")
        return [(r["title"].strip(), base + quote(r["path"])) for r in j.get("results") or []
                if re.search(r"portfolio details|month end portfolio", r.get("title", ""), re.I)]     # to 2025 'month end portfolio - november 2019'
    return _each(one, [""] + sorted({y for y, _ in _months()}))


def uti(start=START):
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
    """PGIM India: the disclosures API (section 'Monthly Portfolio'); one file per scheme a month, Equity tab only, and to
    June 2021 one workbook a month for every scheme."""
    from urllib.parse import quote
    j = _post_json("https://www.pgimindia.com/api/v1/brochure/published/disclosure", {"sectionId": "SECTION_747960037"},
                   "https://www.pgimindia.com/mutual-funds/disclosures/Portfolios/Monthly-Portfolio")
    out = []
    for tab in j.get("data") or []:
        if tab.get("tabName", "").lower() not in ("equity", *(["prior to june 2021"] if START < "2021-07" else [])):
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
    return out + (baroda_archive() if START < "2022-03" else [])


def baroda_archive():
    """The same site's archive: BNP Paribas MF's monthly portfolios, September 2012 to February 2022, before the two houses
    merged (Baroda MF's own are not there). The year menu posts the page's own form; the month is in the title, spelt many ways,
    and the year is that of the upload date."""
    import http.cookiejar
    from urllib.parse import urlencode
    base = "https://www.barodabnpparibasmf.in/"
    web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    web.addheaders = [("User-Agent", UA)]
    h = web.open(base + "archivedownload/monthly-portfolio-scheme", timeout=60).read().decode("utf-8", "ignore")
    form = {n: re.search(rf'<input[^>]*"{n}"[^>]*>', h)[0] for n in ("csrf_test_name", "category", "total_cnt")}
    form = {n: re.search(r'value="([^"]*)"', t)[1] for n, t in form.items()}
    out = []
    for y in range(max(2012, int(START[:4])), 2023):
        page, count, left = 0, form["total_cnt"], 0
        while True:
            d = urlencode(dict(csrf_test_name=form["csrf_test_name"], send_category=form["category"], send_year=y,
                               cnt=count, pagination=page, remaining_cnt=left)).encode()
            j = json.loads(web.open(urllib.request.Request(base + "archive-ajax-load-more-documents", d, {"X-Requested-With": "XMLHttpRequest"}), timeout=60).read())
            found = re.findall(r'href="([^"]+)"[^>]*class="(\w+)".*?<span>\s*\d+/(\d+)/(\d{4})\s*</span>\s*<p>([^<]*)</p>', j.get("data") or "", re.S)
            for u, kind, m, up, t in found:
                mon = re.findall(r"(?i)(?<![a-z])(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", t)
                if mon and re.search(r"(?i)monthly|isin", t) and not re.search(r"(?i)fortnight", t) and kind != "pdfLink":
                    k = "jan feb mar apr may jun jul aug sep oct nov dec".split().index(mon[-1].lower()) + 1
                    when = datetime.date(int(up) - (k > int(m)), k, 1)
                    out.append((f"{t.split(' - ')[0].strip()} Monthly portfolio {when:%B %Y}", u if "." in u.rsplit("/", 1)[-1] else f"{u}#={u.rsplit('/', 1)[-1]}.xls"))   # view-document/5524 has no file name
            page, count, left = j.get("pagination"), j.get("total_row"), j.get("remaining_cnt")
            if j.get("status") == "N" or not found:
                break
    return out


def icicipension(start=START):
    """ICICI Pension Funds (NPS): portfolio_details calls api.icicipension.in/get_check/portfolio/<mon>/<year>, which
    names one workbook a month holding every scheme (E, C, G, Tax Saver, ...). The file URL is a 15-minute S3 link."""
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


def _get(url, timeout=90):
    from providers.amc import http_get
    return http_get(url, timeout).decode("utf-8", "ignore").replace("\\u002F", "/").replace('\\"', '"')


def _months(start=START):
    """(year, month) from start to last month."""
    import pandas as pd
    return [(p.year, p.month) for p in pd.period_range(start, pd.Timestamp.today().to_period("M") - 1, freq="M")]


def quantum():
    """Quantum: one workbook a month for all funds, named by a random id; the month is in the link's own text. A page a year."""
    out = []
    for y in [0] + list(range(int(START[:4]), datetime.date.today().year)):          # 0 = the latest twenty months
        h = _get(f"https://www.quantumamc.com/portfolio/combined/-1/1/{y}/0")
        out += [(f"Monthly portfolio {t.strip()}", u) for u, t in
                re.findall(r'<a href="([^"]+\.xlsx?)"[^>]*>.*?</span>\s*(\w+ 20\d\d - All Funds)', h, re.S)]
    return list(dict.fromkeys(out))


def three60():
    """360 ONE: the 'Monthly Portfolio' block of the downloads page's own data (the rest is fortnightly and NAV files)."""
    h = _get("https://www.360.one/asset/mutual-funds/downloads/")
    return [("Monthly portfolio", u) for u in dict.fromkeys(re.findall(r"https://[^\"\s]+/IN_MF_MONTHLY_PORTFOLIO_[^\"\s]+\.xlsx?", h))]


def wealthco():
    """The Wealth Company: each file's name ('Monthly - The Wealth Company Mid Cap Fund - Nov 30, 2026') is in the page data."""
    h, base = _get("https://www.wealthcompanyamc.in/literature-forms/portfolio-documents/monthly/"), "https://www.wealthcompanyamc.in"
    return [(t, base + u) for t, u in re.findall(r'"name":"(Monthly[^"]+)".{0,900}?"url":"(/uploads/[^"]+\.xlsx?)"', h, re.S)]


def njmf():
    """NJ: links go through viewfile.php?file=<name>; the name holds the scheme code and month."""
    base = "https://downloads.njmutualfund.com/"
    h = _get(base + "njmf_download.php?nme=127")
    return [(re.sub(r"-\d{14}", "", f), f"{base}viewfile.php?file={f}")   # the upload stamp is not the month
            for f in dict.fromkeys(re.findall(r"viewfile\.php\?file=([^\"'&]+\.xlsx?)", h)) if "ortfolio" in f]


def licmf():
    """LIC MF: the page's own category > scheme > month form, asked for every equity and hybrid scheme."""
    from urllib.parse import urlencode
    from providers.amc import UA as ua
    base = "https://www.licmf.com"

    def post(path, **d):
        req = urllib.request.Request(base + path, data=urlencode(d).encode(), headers={"User-Agent": ua})
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read().decode("utf-8", "ignore")
    schemes = [x for c in ("Equity", "Hybrid") for x in
               re.findall(r"<option value='([^']+)'>([^<]+)", post("/downloads/portfolio-filter-options", fund_category=c, filter="category"))]

    def one(a):
        (code, name), (y, m) = a
        h = post("/downloads/portfolio-files", scheme_code=code, fund_name=name, type="monthly_portfolio", month=m, year=y)
        return [(f"{name} Monthly portfolio {y}-{m:02d} {t}", base + quote(u)) for u, t in
                re.findall(r'<a href="([^"]+\.xlsx?)".*?caption">([^<]*)', h, re.S)]
    return _each(one, [(s, ym) for s in schemes for ym in _months()])


def _each(fn, args, workers=4):
    """fn over args, a few at a time; one that fails is a month missing, not a house lost."""
    from concurrent.futures import ThreadPoolExecutor

    def safe(a):
        try:
            return fn(a)
        except Exception:
            return []
    with ThreadPoolExecutor(workers) as ex:
        return [x for got in ex.map(safe, args) for x in got]


def canara():
    """Canara Robeco: the page's year / month filter is a plain GET, ten files to a page."""
    from html import unescape
    base = "https://www.canararobeco.com/documents/statutory-disclosures/scheme-dashboard/scheme-monthly-portfolio/"

    def one(ym):
        out, page, last = {}, 1, 1
        while page <= last:
            h = unescape(_get(f"{base}?filteryear={ym[0]}&filtermonth={ym[1]:02d}&pagination={page}"))
            last = max([last] + [int(n) for n in re.findall(r"pagination=(\d+)", h) if int(n) < 20])
            for u in re.findall(r'href="([^"]+\.xlsx?)"', h):
                name = u.rsplit("/", 1)[-1]
                out[quote(u, safe=":/%")] = f"{re.sub('[-–]+', ' ', name)} Monthly portfolio {ym[0]}-{ym[1]:02d}"
            page += 1
        return [(f"{t} as on {datetime.date(*ym, 1):%B %Y}", u) for u, t in out.items()]
    return _each(one, _months())


def taurus():
    """Taurus: the page's year / month filter (a plain GET); the ids behind the two lists are read off the page."""
    base = "https://taurusmutualfund.com"
    opts = {t: v for v, t in re.findall(r'<option\s+value="(\d+)"[^>]*>([^<]+)</option>', _get(base + "/monthly-portfolio"))}

    def one(ym):
        mon = datetime.date(*ym, 1).strftime("%B")
        h = _get(f"{base}/monthly-portfolio?field_monthly_portfolio_target_id={opts[str(ym[0])]}&field_month_target_id={opts[mon]}")
        return [(f"{u.rsplit('/', 1)[-1].replace('_', ' ')} {mon} {ym[0]}", base + quote(u.strip()))
                for u in dict.fromkeys(re.findall(r'href="([^"]*Monthly_Portfolio[^"]*\.xlsx?)"', h))]
    return _each(one, _months())


def quantmf():
    """quant: the disclosures page asks for one year at a time; each month is one workbook of every scheme."""
    base, out = "https://quantmutual.com", []
    for y in sorted({y for y, _ in _months()}):
        d = _post_json(base + "/statutorydisclosures.aspx/displaydisclouser", {"id": str(y), "cat": "Monthly Portfolio"},
                       base + "/statutory-disclosures")["d"]
        out += [(f"{t} {u.rsplit('/', 1)[-1]}", base + quote(u)) for u, t in
                re.findall(r"href='([^']+\.xlsx?)'[^>]*>([^<]*)", d)]
    return out


def franklin():
    """Franklin Templeton: the reports page's public document list; the month-end 'ISIN as on ...' file holds every scheme.
    To 2021 it was titled 'ISIN Report - November 2012 (Uploaded on 10-Dec-12)'."""
    from providers.amc import month_from
    base, out = "https://www.franklintempletonindia.com", []

    def walk(o):
        if isinstance(o, dict):
            if o.get("id") == "MONTHLY-PORTFOLIO-DSCLR" and re.search(r"\.xlsx?$", o.get("literatureHref") or "") \
                    and re.match(r"ISIN (as on|report)", str(o.get("dctermsTitle")), re.I):
                own = month_from(os.path.basename(o["literatureHref"]))             # three titles name the wrong month; their files do not
                out.append((f"Monthly portfolio {own or re.sub(r'[(].*', '', o['dctermsTitle'])}", base + "/download" + quote(o["literatureHref"])))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(_get_json(base + "/api/literature/v1/responseLitJson?type=report", base + "/investor/reports"))
    return list(dict.fromkeys(out))


def whiteoak():
    """WhiteOak: the page reads its file list from cms.whiteoakamc.com, 100 rows at a time; only the monthly ones."""
    out, page, last = [], 1, 1
    while page <= last:
        j = _get_json("https://cms.whiteoakamc.com/api/scheme-portfolios?pagination%5BpageSize%5D=100"
                      f"&pagination%5Bpage%5D={page}&sort%5B0%5D=published_date:desc&populate=*", "https://mf.whiteoakamc.com/")
        last, page = j["meta"]["pagination"]["pageCount"], page + 1
        for a in (d["attributes"] for d in j["data"]):
            f = (a.get("doc_file") or {}).get("data")
            if a.get("period") == "Monthly" and f:
                out.append((re.sub(r"([a-z])(20\d\d)", r"\1 \2", a["doc_name"]), f["attributes"]["url"]))
    return out


def sundaram():
    """Sundaram: the portfolio page's own 'View' call returns every year's monthly files as links with their titles."""
    from providers.amc import UA as ua
    base = "https://www.sundarammutual.com"
    page = _get(base + "/Monthly-Fortnightly-Adhoc-Portfolios")
    call = re.search(r"/ajax/Modules_Disclosure_Monthly_Fortnightly_Adhoc_Portfolios,App_Web_\w+\.ashx", page)[0]     # the id changes with each release of the site
    req = urllib.request.Request(base + call + "?_method=GetCategory&_session=no", data=b"Catid=Monthly",
                                 headers={"User-Agent": ua, "Content-Type": "text/plain;charset=UTF-8",
                                          "Referer": base + "/Monthly-Fortnightly-Adhoc-Portfolios"})
    with urllib.request.urlopen(req, timeout=60) as r:
        h = r.read().decode("utf-8", "ignore").replace("\\'", "'").replace('\\"', '"')
    # the equity file's title ends '& Fund of Funds': dropped, or the title rule would read it as a fund of funds
    return [(re.sub(r"<[^>]+>|\s+|& Fund of Funds?", " ", t).strip(), base + quote(u)) for u, t in
            re.findall(r"""href=["']?([^"'\s>]+\.(?:xlsx?|zip))["']?[^>]*>(.*?)</a>""", h, re.S) if "Fixed Income" not in t]


def navi():
    """Navi: the portfolio page's financial-year / month form."""
    from urllib.parse import urlencode
    from providers.amc import UA as ua

    def one(ym):
        fy = ym[0] if ym[1] > 3 else ym[0] - 1
        mon = datetime.date(*ym, 1).strftime("%B")
        body = dict(financial_year=f"{fy}-{fy + 1}", value=mon, category=884, type="Monthly", order="DESC")
        req = urllib.request.Request("https://navi.com/wp-json/nv/v1/documents", data=urlencode(body).encode(),
                                     headers={"User-Agent": ua, "Referer": "https://navi.com/mutual-fund/downloads/portfolio/"})
        with urllib.request.urlopen(req, timeout=60) as r:
            h = r.read().decode("utf-8", "ignore").replace("\\/", "/")
        return [(f"{u.rsplit('/', 1)[-1].replace('_', ' ')[:-20]} Monthly portfolio {mon} {ym[0]}", u) for u in
                dict.fromkeys(re.findall(r"https://[^\"'\s<>\\]+\.xlsx?", h))
                if not re.search(r"index|nifty|bse|nasdaq|passive|momentum|qlty", u.rsplit("/", 1)[-1], re.I)]
    return _each(one, _months())


def abakkus():
    """Abakkus: file names drop the year or misspell the word ('Final Monthly_Portolio_Sep30 2026'), so the page's own titles
    are read. A month's portfolio is titled 'October 31, 2026'; the same title on 'Oct_30_2026.xls' is that day's AUM, and
    fortnightly debt portfolios are titled '31st October 2026'."""
    base = "https://www.abakkusmf.com"
    req = urllib.request.Request(base + "/statutory-disclosures.html", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        h = r.read().decode("utf-8", "ignore").replace('\\"', '"')
    found = re.findall(r'"title":"([^"]*)","downloadUrl":[^,]*,"downloadMedia":\{"id":\d+,"name":"([^"]+)"(?:(?!"title":).)*?"url":"([^"]+)"', h, re.S)
    return sorted({(t, base + u) for t, n, u in found
                   if re.fullmatch(r"[A-Z][a-z]+ (28|29|30|31), ?20\d\d", t.strip()) and not re.fullmatch(r"[A-Z][a-z]{2}_\d+_\d{4}\.xlsx?", n)})


LISTERS = {"abakkus": abakkus, "icicipension": icicipension, "baroda": baroda, "mirae": mirae, "absl": absl, "motilal": motilal, "uti": uti, "pgim": pgim,
           "quantum": quantum, "360one": three60, "wealthco": wealthco, "njmf": njmf, "licmf": licmf,
           "canara": canara, "taurus": taurus, "quantmf": quantmf, "franklin": franklin, "whiteoak": whiteoak, "sundaram": sundaram, "navi": navi}
