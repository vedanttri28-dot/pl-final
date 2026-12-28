"""Collect monthly portfolio files from houses whose public download pages only work in a browser, then import them.

A visible Chrome window (not headless) opens each house's official disclosure page, clicks the same tabs and download
links a person would, waits 2-5 s between clicks, and saves the files to inbox/<house>/. robots.txt is read first: a
page it disallows is not automated but listed (and opened in your own browser with --open-manual) for a manual click.
A captcha or login is never solved by this script. --with-me opens the captcha sites for a person to solve and collects after.

Afterwards every house that received files is imported with the normal pipeline (providers.amc refresh + build), so
its dashboard card is the same full card as Nippon or UTI. Each download is logged to logs/collect.jsonl.

    py scripts/collect_blocked.py                       # all houses, latest 6 months
    py scripts/collect_blocked.py --house bandhan --months 12
    py scripts/collect_blocked.py --watch               # import whatever lands in inbox/ from now on (Ctrl+C stops)
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import random
import re
import subprocess
import sys
import time
import webbrowser
from urllib.parse import unquote, urlparse

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from providers import amc as A                       # noqa: E402
from providers.amfi_ssd import NOT_EQUITY             # noqa: E402

INBOX, LOG = os.path.join(HERE, "inbox"), os.path.join(HERE, "logs", "collect.jsonl")
MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December"]


def pause():
    time.sleep(random.uniform(2, 5))


def log(**kw):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    kw["at"] = dt.datetime.now().isoformat(timespec="seconds")
    open(LOG, "a", encoding="utf-8").write(json.dumps(kw) + "\n")
    print("  " + " · ".join(f"{k}={v}" for k, v in kw.items() if k != "at"))


def last_months(n):
    d = dt.date.today().replace(day=1)
    out = []
    for _ in range(n):
        d = (d - dt.timedelta(days=1)).replace(day=1)
        out.append((d.year, d.month))
    return out                                       # newest first, excluding the current (unpublished) month


def target(house, year, month, label, ext="xlsx"):
    slug = re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_")[:60]
    d = os.path.join(INBOX, house)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{house}_portfolio_{MONTH_NAMES[month - 1][:3]}-{year}_{slug}.{ext}")


def save_click(page, el, path, house, source):
    """Click a link/row that starts a download; save it to path. Returns True if a file arrived."""
    if os.path.exists(path):
        return False
    try:
        with page.expect_download(timeout=30000) as dl:
            press(el)
        dl.value.save_as(path)
        log(house=house, file=os.path.basename(path), source=source, status="downloaded")
        return True
    except Exception as e:
        log(house=house, file=os.path.basename(path), source=source, status=f"failed: {type(e).__name__}")
        return False
    finally:
        pause()


def plain(t):
    return re.sub(r"[^a-z0-9]", "", t.lower().replace("&", "and"))


def holds(path, house, scheme):
    """True when the workbook really is this scheme's: its own title says so, not the name we asked for."""
    with open(path, "rb") as f:
        sheets = [A.parse_sheet(rows, A.AMCS[house]["prefix"]) for _, rows in A._books(f.read(), path)]
    return any(p and plain(p["scheme"]) == plain(scheme) for p in sheets)


def press(el):
    """Click the element itself: a chat bubble or banner lying over it must not swallow the click."""
    el.evaluate("e => { e.removeAttribute('target'); e.click(); }")   # same tab, so the download is caught


def vis_text(page, text, exact=True):
    loc = page.get_by_text(text, exact=exact)
    return [loc.nth(i) for i in range(loc.count()) if loc.nth(i).is_visible()]


def choose(page, current, wanted):
    """Open a dropdown button showing `current` and pick `wanted` (the site's own custom dropdowns)."""
    if current == wanted:
        return True
    btn = page.get_by_role("button", name=current, exact=True)
    if not btn.count():
        return False
    press(btn.first)
    time.sleep(1.2)
    opts = vis_text(page, wanted)
    if not opts:
        page.keyboard.press("Escape")
        return False
    press(opts[-1])
    time.sleep(2.5)
    return True


# ── one function per house: (page, months) -> number of new files ───────────────
def boi(page, months):
    """Bank of India: Investor Corner > Monthly Portfolio: one all-schemes workbook a month, among weekly PDFs of the liquid fund."""
    url, by_month, got, prev = "https://www.boimf.in/investor-corner#t2", {}, 0, None
    page.goto(url, wait_until="domcontentloaded")
    time.sleep(6)
    vis_text(page, re.compile(r"^\s*monthly portfolio\s*$", re.I), exact=False)[0].click()
    time.sleep(4)
    # read once: asked for month by month, the page's list came back half empty after a few downloads
    for t, u in page.locator("a[href*='monthly-portfolio']").evaluate_all("e => e.map(a => [a.textContent, a.href])"):
        if re.search(r"\.(xls[xb]?|zip)(\?|$)", u, re.I) and not re.search(r"liquid|fortnight", t, re.I):
            m = A.month_from(re.sub(r"\s+", " ", t).strip())
            if m and prev and f"{pd.Period(prev) - 12}" == f"{pd.Period(m) + 1}":      # January 2021 is titled '31-JAN-2020', between February 2021 and December 2020
                m = f"{pd.Period(prev) - 1}"
            if m:
                by_month.setdefault(m, u)
                prev = m
    for y, m in months:
        u = by_month.get(f"{y}-{m:02d}")
        if u is None:
            log(house="boi", month=f"{y}-{m:02d}", source=url, status="not listed")
            continue
        got += save_url(page, u, target("boi", y, m, "all_schemes", re.search(r"\.(xls[xb]?|zip)(\?|$)", u, re.I)[1].lower()), "boi", url)
    return got


def iti(page, months):
    url = "https://www.itiamc.com/statuory-disclosure?type=Portfolio%20Disclosures"
    page.goto(url, wait_until="domcontentloaded")
    time.sleep(7)
    got = 0
    for y, m in months:
        name = MONTH_NAMES[m - 1]                                   # 'Monthly Portfolio - January 2024', 'Monthly Portfolio-May 2024', 'Monthly Portfolio - Dec 2022'
        dl = page.get_by_label(re.compile(rf"^Download Monthly Portfolio\s*-\s*({name}|{name[:3]})\s+{y}$", re.I))
        rows = [dl.nth(i) for i in range(dl.count()) if dl.nth(i).is_visible()]
        if not rows:
            log(house="iti", month=f"{y}-{m:02d}", source=url, status="not listed")
            continue
        got += save_click(page, rows[0], target("iti", y, m, "all_schemes"), "iti", url)
    return got


def waited(look, seconds, page):
    """What look() finds, asked again every 0.3 s until it finds something or the time is up."""
    end = time.time() + seconds
    while not (got := look()) and time.time() < end:
        page.wait_for_timeout(300)
    return got


def bandhan(page, months):
    """Bandhan: Statutory Disclosures > Detailed Scheme Portfolios > Monthly and Half Yearly; one file per scheme."""
    url = "https://bandhanmutual.com/statutory-disclosures/scheme-portfolios/fortnightly"
    page.goto(url, wait_until="domcontentloaded")
    sw = page.locator("button", has_text=re.compile(r"^\s*Monthly and Half Yearly\s*$"))
    page.wait_for_timeout(8000)                             # the page builds its controls late
    vis = [sw.nth(i) for i in range(sw.count()) if sw.nth(i).is_visible()]
    if not vis:
        raise RuntimeError("the 'Monthly and Half Yearly' switch did not appear")
    press(vis[0])
    time.sleep(6)
    sb = lambda: page.locator("button").filter(has_text=re.compile(r"^Bandhan ")).first
    press(sb())
    time.sleep(2)
    names = [t.strip() for t in page.locator("li, [role=option], div, span, p").filter(
        has_text=re.compile(r"^Bandhan .+(Fund|FOF|Plan)")).all_inner_texts()]
    page.keyboard.press("Escape")
    schemes = sorted({n for n in names if "\n" not in n and not NOT_EQUITY.search(n)
                      and not re.search(r"Fixed (Term|Maturity)|Silver|Gold|Overnight|Liquid|Trustee", n)})
    print(f"  bandhan: {len(schemes)} equity/hybrid schemes in the picker")
    got = 0
    words = lambda t: set(re.findall(r"[a-z0-9]+", re.sub(r"\s-?\s*\d\d? \w+ 20\d\d$", "", t).lower().replace("&", "and"))) - {"bandhan", "idfc", "fund"}
    cur = lambda: [b.strip() for b in page.locator("button").all_inner_texts()]

    def pick(now, want):
        """Pick `want` and wait for the site's own reply: mostly 0.1 s, but now and then 20 s, with the last fund's row on show until then."""
        if now != want:
            press(page.get_by_role("button", name=now, exact=True).first)
            opts = waited(lambda: vis_text(page, want), 5, page)
            if not opts:
                page.keyboard.press("Escape")
                return False
            try:
                with page.expect_response(lambda r: "cms-call" in r.url, timeout=60000):
                    press(opts[-1])
            except Exception:
                return False
            page.wait_for_timeout(700)
        return True

    def row():
        """The line under the three pickers: 'IDFC Flexi Cap Fund - 30 Sept 2022', 'No files available', or for a moment the last fund's."""
        t = page.locator("body").inner_text()
        t = t[t.rfind("Monthly and Half Yearly"):]
        return next((x.strip() for x in t.split("\n") if re.search(r"\b[A-Z][a-z]{2,8}\.?,? *(\d\d?,? *)?20\d\d$", x.strip()) or x.strip() == "No files available"), "")
    for y, m in months:
        ylab = next((b for b in cur() if re.fullmatch(r"20\d\d", b)), None)
        mlab = next((b for b in cur() if b in MONTH_NAMES), None)
        if not (ylab and mlab and pick(ylab, str(y)) and pick(mlab, MONTH_NAMES[m - 1])):
            log(house="bandhan", month=f"{y}-{m:02d}", source=url, status="month not selectable")
            continue
        page.wait_for_timeout(1500)
        this = re.compile(rf"\b{MONTH_NAMES[m - 1][:3]}[a-z]*\.?,? *(\d\d?,? *)?{y}$")
        for s in schemes:
            path = target("bandhan", y, m, s)
            if os.path.exists(path):
                continue
            if not pick(sb().inner_text().strip(), s):
                log(house="bandhan", month=f"{y}-{m:02d}", scheme=s, status="the site did not answer")
                continue
            seen = waited(lambda: r if (r := row()) == "No files available" or this.search(r) else None, 10, page)
            links = vis_text(page, seen) if seen and seen != "No files available" else []
            if not links:
                log(house="bandhan", month=f"{y}-{m:02d}", scheme=s, status="no file this month" if seen else "row not understood", row=row())
                continue
            if save_click(page, links[-1], path, "bandhan", url):
                with open(path, "rb") as f:
                    sheets = [q for _, rows in A._books(f.read(), path) if (q := A.parse_sheet(rows, A.prefixes("bandhan"))) and q["scheme"]]
                # the row may say 'IDFC Tax Advantage ELSS Fund' where the sheet says 'IDFC Tax Advantage'
                if any(words(q["scheme"]) and (words(q["scheme"]) <= words(seen) or words(seen) <= words(q["scheme"])) and (q["as_of"] or "")[:7] == f"{y}-{m:02d}" for q in sheets):
                    got += 1
                else:
                    os.remove(path)
                    log(house="bandhan", month=f"{y}-{m:02d}", scheme=s, status="not this fund's sheet for the month, dropped", row=seen, sheets=[(q["scheme"], q["as_of"]) for q in sheets][:3])
    return got


def sbimf(page, months):
    """SBI: one workbook a month for every scheme, back to November 2013; the page's 'Select Year' box asks for a year's list. To June 2018 it
    was titled 'Equity and Debt Scheme Portfolios', beside another for the fixed-maturity plans."""
    url, got = "https://www.sbimf.com/portfolios", 0
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(8000)
    for year in sorted({y for y, _ in months}, reverse=True):
        h = page.evaluate("""async y => (await fetch('/ajaxcall/CMS/GetSchemePortfolioSheets', {method: 'POST', headers: {'Content-Type': 'application/json',
            'X-Requested-With': 'XMLHttpRequest'}, body: JSON.stringify({FundId: '', PSYear: y, PSMonth: '', PSFrequency: 'Monthly'})})).text()""", str(year))
        by_month = {}
        for u, t in re.findall(r'<a href="([^"]+)"[^>]*>\s*([^<]+?)\s*</a>', h):
            m = A.month_from(t.replace("_", " ")) if re.search(r"all.schemes?|equity and debt", t, re.I) else None      # not the file name: it can have an id glued to the year
            if m:
                by_month.setdefault(m, u)
        for y, m in months:
            path, u = target("sbimf", y, m, "all_schemes"), by_month.get(f"{y}-{m:02d}")
            if y != year or os.path.exists(path):
                continue
            if u is None:
                log(house="sbimf", month=f"{y}-{m:02d}", source=url, status="not listed")
                continue
            r = page.request.get(u, headers={"Referer": url}, timeout=120000)
            ok = r.ok and r.body()[:2] in (b"PK", b"\xd0\xcf")
            if ok:
                with open(path, "wb") as f:
                    f.write(r.body())
            got += ok
            log(house="sbimf", file=os.path.basename(path), source=url, status="downloaded" if ok else f"not a workbook ({r.status})")
            pause()
    return got


def tata(page, months):
    """Tata: one all-schemes workbook a month, plain links under a heading per year."""
    url = "https://www.tatamutualfund.com/schemes-related/portfolio"
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(9000)
    got = 0
    for y, m in months:
        links = page.locator("a[href*='onthly']").filter(has_text=re.compile(rf"as on .*{MONTH_NAMES[m - 1]},? {y}", re.I))
        if not links.count():
            head = page.locator("button", has_text=f"For the year {y}")
            if head.count():
                press(head.first)
                page.wait_for_timeout(2500)
        if not links.count():
            log(house="tata", month=f"{y}-{m:02d}", source=url, status="not listed")
            continue
        got += save_click(page, links.first, target("tata", y, m, "all_schemes"), "tata", url)
    return got


HDFC_SKIP = re.compile(r"\bFMP|interval|\(debt|\b(ETF|FOF|Index|Liquid|Overnight|Gilt|Debt|Silver|Gold|Duration|Ultra|Bond|Income Fund|Credit|"
                       r"Money Market|Floating|Funds? of Funds?|Banking and PSU)\b", re.I)


def hdfc(page, months):
    """HDFC: the page's own list for the year and month picked in its 'Nov - 2026' box: a workbook per scheme from March 2021, and before
    that one a month for every scheme, listed a year at a time, back to November 2005."""
    url, api = "https://www.hdfcfund.com/statutory-disclosure/portfolio/monthly-portfolio", "https://cms.hdfcfund.com/en/hdfc/api/v2/disclosures/"
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(6000)

    def ask(what, **form):                                # asked by the open page itself, as its month box does
        return page.evaluate("""async ([u, form]) => {
            const f = new FormData(); for (const k in form) f.append(k, form[k]);
            const r = await fetch(u, {method: "POST", body: f}); return r.ok ? ((await r.json()).data || {}) : {}; }""", [api + what, {"type": "monthly", **form}])
    got = 0
    for year in sorted({y for y, _ in months} | {min(months)[0] - 1}, reverse=True):          # a year's list can hold the next January to March
        by_month = ask("portfolioMonths", year=str(year)).get("months") or {}
        picks = [str(m) for y, m in months if y == year and str(m) in by_month] if by_month else [""]
        for pick in picks:
            for f in ask("monthfortportfolio", year=str(year), month=pick).get("files") or []:
                title, u = f["title"], f["file"]["url"]
                g = A.month_from(title)
                whole = re.search(r"portfolio", title, re.I) and not re.search(r"\bfund - \d", title, re.I)         # one workbook for every scheme
                if not g or (int(g[:4]), int(g[5:])) not in months or (re.search(r"FMP|interval|\(debt", title, re.I) if whole else
                                                                       HDFC_SKIP.search(title) or NOT_EQUITY.search(title) and not re.search(r"Equity Savings|Retirement Savings", title, re.I)):
                    continue
                name = re.sub(r"^Monthly\s+|\s*-\s*\d+ \w+ \d{4}.*$|\.xlsx?$", "", title)
                path = target("hdfc", int(g[:4]), int(g[5:]), name, "xls" if re.search(r"\.xls(\?|$)", u, re.I) else "xlsx")
                if os.path.exists(path):
                    continue
                r = page.request.get(u, headers={"Referer": url}, timeout=90000)
                ok = r.ok and r.body()[:2] in (b"PK", b"\xd0\xcf")
                if ok:
                    with open(path, "wb") as out:
                        out.write(r.body())
                got += ok
                log(house="hdfc", file=os.path.basename(path), source=url, status="downloaded" if ok else f"not a workbook ({r.status})")
                time.sleep(.4)
    return got


ICICI_TITLE = re.compile(r"Monthly Portfolio(?: Disclosure)?\s*-?\s*(?:Equity |Hybrid |MYF )?([A-Z][a-z]{2})[a-z]*\s*(?:20)?(\d\d)")


def icicimf(page, months):
    """ICICI Prudential MF: Downloads > Other Scheme Disclosures > Monthly Portfolio Disclosures. Twenty files at a time as the list is
    scrolled, back to January 2013: a zip a month, or in 2018-19 a workbook for each kind of fund."""
    from urllib.parse import quote
    url = ("https://www.icicipruamc.com/media-center/downloads?currentTabFilter=OtherSchemeDisclosures"
           "&&subCatTabFilter=MonthlyPortfolioDisclosures")
    files, more = {}, [True]

    def note(r):
        if "downloads/files" in r.url and r.request.method == "POST":
            d = (r.json().get("success") or {}).get("data") or {}
            files.update({x["url"]: x["title"]["text"].strip() for x in d.get("files") or []})
            more[0] = str(d.get("isNext")) == "True"
    page.on("response", note)
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(12000)
    page.mouse.move(800, 700)
    want, got = set(months), 0
    for _ in range(60):
        if not more[0]:
            break
        page.mouse.wheel(0, 6000)
        page.wait_for_timeout(900)
    for u, t in files.items():
        g = ICICI_TITLE.fullmatch(t)
        ym = g and (2000 + int(g[2]), [m[:3] for m in MONTH_NAMES].index(g[1]) + 1)
        if ym not in want:
            continue
        path = target("icicimf", *ym, os.path.basename(u).rsplit(".", 1)[0], u.rsplit(".", 1)[-1].lower())
        if os.path.exists(path):
            continue
        r = page.request.get("https://www.icicipruamc.com/blob" + quote(u), timeout=180000)       # where the page's own Download button goes
        ok = r.ok and r.body()[:2] in (b"PK", b"\xd0\xcf")
        if ok:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(r.body())
        got += ok
        log(house="icicimf", file=os.path.basename(path), source=url, status="downloaded" if ok else f"not a workbook ({r.status})")
        pause()
    return got


def axis(page, months):
    """Axis: Statutory Disclosures > 8. Portfolios > 1. Monthly Scheme Portfolios: year, month, 'Consolidated'."""
    url, listed = "https://www.axismf.com/statutory-disclosures", {}

    def note(r):                                    # the page's own list of the month picked
        if "get-scheme-documents" in r.url and "sdMonthSchemePortfolio" in (r.request.post_data or ""):
            q = json.loads(r.request.post_data)
            try:
                docs = (r.json().get("data") or {}).get("documentList") or []
            except Exception:                       # a late answer after the tab was closed
                return
            for d in docs:
                listed.setdefault((q.get("year"), q.get("month")), set()).add((d["documentName"], d["docuementURL"]))
    page.on("response", note)
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(8000)
    page.get_by_text("8. Portfolios", exact=True).last.click()
    page.wait_for_timeout(5000)
    got = 0
    for y, m in months:
        for i, want in enumerate((str(y), MONTH_NAMES[m - 1], "Consolidated")):
            page.locator("select, [role=combobox], .MuiSelect-select").nth(i).scroll_into_view_if_needed()
            pick_nth(page, i, want)
        docs = listed.get((str(y), MONTH_NAMES[m - 1]), [])
        # the same list carries daily, weekly and ad hoc sheets of single schemes
        for name, u in sorted([d for d in docs if re.search("monthly", d[0], re.I)] or [d for d in docs if not re.search("weekly|fortnight|ad ?hoc|daily", d[0], re.I)]):
            path = target("axis", y, m, name, u.rsplit(".", 1)[-1])      # several workbooks a month: one name each
            if os.path.exists(path):
                continue
            r = page.request.get(u)
            if r.ok:
                open(path, "wb").write(r.body())
                got += 1
            log(house="axis", file=os.path.basename(path), source=url, status="downloaded" if r.ok else f"HTTP {r.status}")
            pause()
        if (str(y), MONTH_NAMES[m - 1]) not in listed:
            log(house="axis", month=f"{y}-{m:02d}", source=url, status="not listed")
    page.remove_listener("response", note)
    return got


def pick_nth(page, i, want):
    """Set the i-th dropdown on the page, native or custom."""
    el = page.locator("select, [role=combobox], .MuiSelect-select").nth(i)
    if el.evaluate("e => e.tagName") == "SELECT":
        el.select_option(label=want)
    else:
        el.click()
        page.wait_for_timeout(900)
        vis_text(page, want)[-1].click()
    page.wait_for_timeout(3500)


def fiscal(y, m):
    return y if m > 3 else y - 1


def jio(page, months):
    url = "https://www.jioblackrockamc.com/statutory-disclosure/disclosures/monthly-portfolio-disclosure"
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(9000)
    got = 0
    for y, m in months:
        fy = fiscal(y, m)
        for old, want in ((re.compile(r"^20\d\d\s*-\s*20\d\d$"), f"{fy}-{fy + 1}"),
                          (re.compile("^(" + "|".join(MONTH_NAMES) + ")$"), MONTH_NAMES[m - 1])):
            cur = vis_text(page, old, exact=False)
            if cur and cur[0].inner_text().strip() != want:
                cur[0].click()
                page.wait_for_timeout(1500)
                opt = vis_text(page, want)
                if opt:
                    opt[-1].click()
                page.wait_for_timeout(6000)
        links = page.locator("a[href*='.xls'], a[href*='.zip']").evaluate_all("e => e.map(a => a.href)")
        if not links:
            log(house="jio", month=f"{y}-{m:02d}", source=url, status="not listed")
        for u in dict.fromkeys(links):
            name = unquote(os.path.basename(u.split("?")[0]))
            if A.TITLE_SKIP.search(re.sub("[_-]", " ", name)):
                continue
            ym = f"{y}-{m:02d}"                                  # the names carry no date, and a slow page once left January's files under November
            got += save_dated(page, u, "jio", url, {ym: (y, m)}, name.rsplit(".", 1)[0], ym)
    return got


def bajaj(page, months):
    """Bajaj: Downloads > Portfolio > Monthly Portfolio: pick the fiscal year, then the month."""
    url = "https://www.bajajamc.com/downloads?portfolio="
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(9000)
    box = page.locator("select.bd-filter-year:visible").first
    row = box.locator("xpath=ancestor::*[.//select[contains(@class,'bd-filter-month')]][1]")
    got = 0
    for y, m in months:
        fy = fiscal(y, m)
        try:
            box.select_option(label=f"{fy}-{(fy + 1) % 100:02d}")
            page.wait_for_timeout(3000)
            mon = row.locator("select.bd-filter-month").first
            lab = next(t.strip() for t in mon.locator("option").all_inner_texts() if t.strip()[:3] == MONTH_NAMES[m - 1][:3])
            mon.select_option(label=lab)
            page.wait_for_timeout(4000)
        except (StopIteration, Exception) as e:
            log(house="bajaj", month=f"{y}-{m:02d}", source=url, status=f"month not selectable: {type(e).__name__}")
            continue
        sec = row.locator("xpath=ancestor::*[.//a[contains(@href,'.xls') or contains(@href,'.zip')]][1]")
        hrefs = [h for h in (sec.locator("a[href*='.xls'], a[href*='.zip']").evaluate_all("e => e.map(a => a.href)") if sec.count() else [])
                 if A.month_from(unquote(os.path.basename(h))) == f"{y}-{m:02d}"]
        if not hrefs:
            log(house="bajaj", month=f"{y}-{m:02d}", source=url, status="not listed")
        for u in dict.fromkeys(hrefs):
            name = unquote(os.path.basename(u))
            path = target("bajaj", y, m, name.rsplit(".", 1)[0], name.rsplit(".", 1)[-1])
            if not os.path.exists(path):
                r = page.request.get(u)
                if r.ok:
                    open(path, "wb").write(r.body())
                    got += 1
                log(house="bajaj", file=os.path.basename(path), source=url, status="downloaded" if r.ok else f"HTTP {r.status}")
                pause()
    return got


def save_url(page, u, path, house, source):
    """Fetch a file the page itself links to, in the same browser session. Returns True if a new file was saved."""
    if os.path.exists(path):
        return False
    r = page.request.get(u, headers={"Referer": source}, timeout=90000)
    body = r.body() if r.ok else b""
    good = body[:2] == b"PK" or body[:4] == b"\xd0\xcf\x11\xe0"         # a refusal page can come back as 200: keep only real workbooks
    if good:
        open(path, "wb").write(body)
    log(house=house, file=os.path.basename(path), source=source, status="downloaded" if good else f"not a workbook (HTTP {r.status})")
    pause()
    return good


def save_dated(page, u, house, source, want, name, month=None):
    """A file whose title gives no month, or a month to be confirmed: the date printed on the sheet decides where it is filed."""
    r = page.request.get(u, headers={"Referer": source}, timeout=90000)
    body = r.body() if r.ok else b""
    ext = "xlsx" if body[:2] == b"PK" else "xls" if body[:4] == b"\xd0\xcf\x11\xe0" else None
    status, new, label = f"not a workbook (HTTP {r.status})", False, name
    if ext:
        os.makedirs(os.path.join(INBOX, house), exist_ok=True)
        tmp = os.path.join(INBOX, house, "undated.part." + ext)
        with open(tmp, "wb") as f:
            f.write(body)
        ym = A._sniff_month(tmp) or month                      # no date on the sheet: the month the site lists it under
        if ym in want and (not month or ym == month):
            path = target(house, *want[ym], name, ext)
            label, new = os.path.basename(path), not os.path.exists(path)
            os.replace(tmp, path)
            status = "downloaded" if new else "already held"
        else:
            os.remove(tmp)
            status = f"left out: the sheet is dated {ym}" + (f", listed under {month}" if month else "")
    log(house=house, file=label, source=source, status=status)
    pause()
    return new


def wanted(name):
    """An equity or hybrid scheme's file, by its title."""
    return not (NOT_EQUITY.search(name) or A.TITLE_SKIP.search(name))


def trust(page, months):
    """TRUST: Disclosures > Portfolio Disclosures; the page asks its own list for every file, one all-schemes workbook a month."""
    url, by_month = "https://www.trustmf.com/disclosures?activeTab=portfolio-disclosures", {}

    def note(r):
        if "GetData" in r.url and "portfolio-monthly-disclosure" in (r.request.post_data or ""):
            for d in r.json().get("resultSetArray") or []:
                m = re.search(r"as on (\d\d)\.(\d\d)\.(\d{4})", d.get("title", ""))
                if m and "portfolio-monthly-disclosure" in (d.get("matching_slugs") or ""):
                    by_month.setdefault((int(m[3]), int(m[2])), d["fileurl"])
    page.on("response", note)
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(9000)
    page.remove_listener("response", note)
    got = 0
    for y, m in months:
        if (y, m) not in by_month:
            log(house="trust", month=f"{y}-{m:02d}", source=url, status="not listed")
            continue
        got += save_url(page, by_month[y, m].replace(" ", "%20"), target("trust", y, m, "all_schemes"), "trust", url)
    return got


def jm(page, months):
    """JM: Downloads > Portfolio Disclosure > Monthly Portfolio of Schemes: a file per scheme, five to a page, newest first."""
    url = "https://www.jmfinancialmf.com/downloads/Portfolio-Disclosure"
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(8000)
    page.locator("select").filter(has=page.locator("option", has_text="Monthly Portfolio of Schemes")).first.select_option(label="Monthly Portfolio of Schemes")
    page.wait_for_timeout(5000)
    got, want, seen = 0, {f"{y}-{m:02d}": (y, m) for y, m in months}, {}
    css = "a[href*='Monthly%20Portfolio%20of%20Schemes'], a[href*='Monthly Portfolio of Schemes']"
    for n in range(2, 600):
        hrefs = page.locator(css).evaluate_all("e => e.map(a => a.href)")
        for u in hrefs:
            seen.setdefault(u, A.month_from(unquote(os.path.basename(u))))
        dated = [seen[u] for u in hrefs if seen[u]]
        if dated and max(dated) < min(want):
            break
        nxt = page.locator(f"li.ant-pagination-item-{n}")
        if not nxt.count():
            break
        press(nxt.first)
        for _ in range(24):                                       # until the next five are really on the page: a slow page was once skipped
            page.wait_for_timeout(500)
            if page.locator(css).evaluate_all("e => e.map(a => a.href)") != hrefs:
                break
    for u, m in seen.items():
        name = unquote(os.path.basename(u)).rsplit(".", 1)
        if m in want and wanted(name[0]):
            got += save_url(page, u, target("jm", *want[m], name[0], name[1]), "jm", url)
    undated = {u: unquote(os.path.basename(u)).rsplit(".", 1)[0] for u, m in seen.items() if not m}         # 'JMVF310823.xlsx', 'JM Value Fund.xlsx'
    slips = {"31.08 2020": "2020-08", "Sep 2000199": "2019-09"}                   # titles mistyped, and no date on the sheet: share prices agree
    for u, name in undated.items():
        got += wanted(name) and save_dated(page, u, "jm", url, want, name, next((m for t, m in slips.items() if t in name), None))
    for m in sorted(set(want) - set(seen.values())):
        log(house="jm", month=m, source=url, status="not listed")
    return got


def edelweiss(page, months):
    """Edelweiss: Statutory > Portfolio of scheme(s): year, month, Submit; the month-end file is one all-schemes workbook."""
    url = "https://www.edelweissmf.com/statutory/portfolio-of-schemes"
    got = 0
    for y, m in months:
        page.goto(url, wait_until="domcontentloaded")              # afresh: a second Submit leaves the first month's files on the page
        page.wait_for_timeout(8000)
        head = page.get_by_text("Monthly Portfolio and Risk-o-Meter", exact=True)       # opened first: opening it sets the month back
        if head.count():
            press(head.last)
            page.wait_for_timeout(3000)
        for i, want in ((1, str(y)), (2, MONTH_NAMES[m - 1][:3])):
            page.locator("mat-select").nth(i).click()
            page.wait_for_timeout(900)
            page.locator("mat-option", has_text=want).first.click()
            page.wait_for_timeout(900)
        page.locator("button.submit").first.evaluate("e => e.click()")
        page.wait_for_timeout(5000)
        links = page.locator("a[href*='/Files/']").evaluate_all("e => e.map(a => [a.innerText.trim(), a.href])")
        hits = [(t, u) for t, u in links if re.search(r"month", t, re.I) and re.search(r"portfolio", t, re.I) and re.search(r"\.(xlsx?|zip)$", u, re.I)
                and A.month_from(t) == f"{y}-{m:02d}" and not re.search(r"weekly|fortnight|half", t, re.I)]
        if not hits:
            log(house="edelweiss", month=f"{y}-{m:02d}", source=url, status="not listed", shown=[t[:70] for t, u in links if "ortfolio" in t][:6])
        for i, (t, u) in enumerate(dict((u, (t, u)) for t, u in hits).values()):
            got += save_url(page, u, target("edelweiss", y, m, f"all_schemes_{i}" if i else "all_schemes", u.rsplit(".", 1)[-1]), "edelweiss", url)
    return got


def navi(page, months):
    """Navi: Downloads > Portfolio > Monthly: financial year and month; a file per scheme."""
    url = "https://navi.com/mutual-fund/downloads/portfolio/"
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(6000)
    got = 0
    for y, m in months:
        with page.expect_response(lambda r: "/nv/v1/documents" in r.url, timeout=30000) as reply:
            page.evaluate("""([fy, mon]) => { const s = document.querySelectorAll('select'); s[0].value = fy; s[1].value = mon;
                             s[1].dispatchEvent(new Event('change', {bubbles: true})); }""", [f"{fiscal(y, m)}-{fiscal(y, m) + 1}", MONTH_NAMES[m - 1]])
        links = [html.unescape(d["url"]) for d in reply.value.json().get("data") or [] if d.get("url")]        # 'Large &#038; Midcap'
        mine = list(dict.fromkeys(links))
        if not mine:
            log(house="navi", month=f"{y}-{m:02d}", source=url, status="not listed")
        for u in mine:
            name = re.sub(r"\.xlsx?$", "", unquote(u.rsplit("/", 1)[-1]), flags=re.I)              # until June 2025 the links have no .xls ending
            if wanted(name.replace("_", " ")) and not re.search(r"index|nifty|nasdaq|sensex", name, re.I):
                got += save_dated(page, u, "navi", url, {f"{y}-{m:02d}": (y, m)}, name, f"{y}-{m:02d}")
    return got


def sbipension(page, months):
    """SBI Pension: Disclosures > Portfolio Details; the page's own data names one all-schemes workbook a month."""
    url = "https://www.sbipensionfunds.co.in/disclosures/portfolio-details/"
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(4000)
    text = page.request.get("https://www.sbipensionfunds.co.in/page-data/disclosures/portfolio-details/page-data.json").text()
    by_month = {}
    for t, u in re.findall(r'"name":"(Portfolio Details[^"]*)","pdf":\{"data":\{.{0,400}?"url":"(/uploads/[^"]+\.xlsx?)"', text):
        by_month.setdefault(A.month_from(t), u)
    got = 0
    for y, m in months:
        u = by_month.get(f"{y}-{m:02d}")
        if not u:
            log(house="sbipension", month=f"{y}-{m:02d}", source=url, status="not listed")
            continue
        got += save_url(page, "https://www.sbipensionfunds.co.in" + u, target("sbipension", y, m, "all_schemes", u.rsplit(".", 1)[-1]), "sbipension", url)
    return got


def licpension(page, months):
    """LIC Pension: Public Disclosures > Portfolio Disclosures, filtered by year and month: a file per scheme, ten to a page."""
    url, got = "https://www.licpensionfund.in/public-disclosures/portfolio-disclosures", 0
    for y, m in months:
        seen = set()
        for n in (1, 2, 3):
            page.goto(f"{url}?year={y}&month={m}&page={n}", wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            rows = page.locator("a[href*='PageContentPdf']").evaluate_all("e => e.map(a => [a.closest('tr') ? a.closest('tr').cells[1].innerText.trim() : '', a.href])")
            new = [(t, u) for t, u in dict((u, (t, u)) for t, u in rows).values() if u not in seen]
            if not new:
                break
            for t, u in new:
                seen.add(u)
                path = target("licpension", y, m, t, u.rsplit(".", 1)[-1])
                if re.search(r"\.xlsx?$", u, re.I) and not re.search(r"^[CG] TIER", t, re.I) and not os.path.exists(path):      # the bond and gilt schemes hold no shares
                    # clicked, not fetched: Chrome completes the site's certificate chain
                    got += save_click(page, page.locator(f"a[href$='{u.rsplit('/', 1)[-1]}']").first, path, "licpension", url)
        if not seen:
            log(house="licpension", month=f"{y}-{m:02d}", source=url, status="not listed")
    return got


def _factsheet(page, house, u, source):
    """One insurer factsheet PDF -> inbox/<house>/ as a workbook, under the month printed inside it (PNB MetLife's file name is a month ahead)."""
    from providers import insurer_pdf as P
    r = page.request.get(u, headers={"Referer": source}, timeout=90000)
    body = r.body() if r.ok else b""
    if body[:4] != b"%PDF":
        log(house=house, source=u, status=f"not a PDF (HTTP {r.status})")
        return 0
    funds, left = P.read(house, body)
    if not funds:
        log(house=house, source=u, status="no fund could be read", left=left[:5])
        return 0
    when = max((f["as_of"] for f in funds if f["as_of"] is not None), default=None)
    if when is None:
        log(house=house, source=u, status="no date could be read")
        return 0
    path = target(house, when.year, when.month, "largest_holdings" if A.AMCS[house].get("partial") else "every_share")
    log(house=house, source=u, status=f"{len(funds)} funds read, {len(left)} notes", left=[x for x in left if "no ISIN" not in x][:20])
    if os.path.exists(path):
        return 0
    open(path, "wb").write(P.workbook([f for f in funds if f["as_of"] == when]))
    return 1


def _newest(page, url, css, pick=lambda t, u: True):
    """The newest PDF a page links to, by the month in its name."""
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(8000)
    links = page.locator(css).evaluate_all("e => e.map(a => [a.innerText.trim(), a.href])")
    dated = [(m, u) for t, u in links if pick(t, u) and (m := A.month_from(unquote(os.path.basename(u))) or A.month_from(t))]
    return max(dated)[1] if dated else None


def bajajlife(page, months):
    """Bajaj Life: its fund page asks balic/ri-new/pdfs for the month's factsheets; 'Investment Insights' is the individual funds'."""
    src = "https://www.bajajlifeinsurance.com/fund-performance.html"
    for y, m in months[:3]:
        r = page.request.get(f"https://www.bajajlifeinsurance.com/bin/balic/ri-new/pdfs?section=fund-factsheet&year=FY-{fiscal(y, m)}&month={MONTH_NAMES[m - 1].lower()}")
        hit = next((d["path"] for d in (r.json().get("pdfs") or [] if r.ok else []) if re.match(r"Investment Insights (?!Group)", d["name"])), None)
        if hit:
            return _factsheet(page, "bajajlife", "https://www.bajajlifeinsurance.com" + hit, src)
    return 0


def hdfclife(page, months):
    """HDFC Life: one address, always the latest month."""
    return _factsheet(page, "hdfclife", "https://www.hdfclife.com/content/dam/hdfclifeinsurancecompany/fund-performance/pdf/fund-factsheets-individual.pdf",
                      "https://www.hdfclife.com/fund-performance")


def _insurer(house, url, css="a[href*='.pdf']", pick=lambda t, u: True):
    def go(page, months):
        u = _newest(page, url, css, pick)
        if not u:
            log(house=house, source=url, status="not listed")
        return _factsheet(page, house, u, url) if u else 0
    return go


axismaxlife = _insurer("axismaxlife", "https://www.axismaxlife.com/fund-performance/monthly-factsheets", pick=lambda t, u: "actsheet" in u)
pnbmetlife = _insurer("pnbmetlife", "https://www.pnbmetlife.com/investments/fund-update/2026.html", "a[href*='Met_Invest_ULIP']")
kotaklife = _insurer("kotaklife", "https://www.kotaklife.com/how-do-i/fund-update", "a[href*='fund-performance/pdfs']", lambda t, u: "Individual" in u)

avivalife = _insurer("avivalife", "https://www.avivaindia.com/fundsinvestments.html", "a[href*='Factsheet']", lambda t, u: "Investor" in u)
bhartiaxa = _insurer("bhartiaxa", "https://www.bhartiaxa.com/manage-funds/newsletter-and-fund-factsheet", "a[href*='newsletter_factsheet/monthly']")
canarahsbc = _insurer("canarahsbc", "https://www.canarahsbclife.com/funds-navs/investment-newsletter", "a[href*='investment-newsletter/']")
generali = _insurer("generali", "https://www.generalicentrallife.com/fund-performance/fund-fact-sheet", "a[href*='Newsletter_']", lambda t, u: "Individual" in u)


def absli(page, months):
    """Aditya Birla Sun Life Insurance: the page's own list has every month's factsheet; its annexure prints every share."""
    url, got = "https://lifeinsurance.adityabirlacapital.com/forms-and-downloads/investment-factsheets/", 0
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(4000)
    listed = {(int(y), m): u for m, y, u in reversed(re.findall(r'"Title":"Individual[^"]*","Month":"(\w{3})\w*","Year":(\d{4}),"Language":"English","Download_URL":"([^"]+\.pdf)"', page.content()))}
    for y, m in months:
        if os.path.exists(target("absli", y, m, "every_share")):
            continue
        if (u := listed.get((y, MONTH_NAMES[m - 1][:3]))):
            got += _factsheet(page, "absli", "https://lifeinsurance.adityabirlacapital.com" + u, url)
            pause()
        else:
            log(house="absli", month=f"{y}-{m:02d}", source=url, status="not listed")
    return got


def indiafirst(page, months):
    """IndiaFirst Life: Composite Fund Factsheets asks its own list for every PDF; 'Annexure 1' prints the shares outside the top 10."""
    url, got, site = "https://www.indiafirstlife.com/funds-and-nav/composite-factsheets", 0, "https://www.indiafirstlife.com"
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(4000)
    r = page.request.get(site + "/content/ifliwebsite/in/fetchassets.json?path=/content/dam/ifliwebsite/in/en/composite-fund-factsheet", headers={"Referer": url})
    listed = {}                                                    # '05-april-2026' holds March: every file of a name's month is read, and filed by the date inside
    for d in (r.json() if r.ok else []):
        if d.get("cat") == "individual":
            listed.setdefault(A.month_from(d["file_name"]), []).append(d["url"])
    for y, m in months:
        if os.path.exists(target("indiafirst", y, m, "every_share")):
            continue
        for u in listed.get(f"{y}-{m:02d}", []):
            got += _factsheet(page, "indiafirst", site + u, url)
            pause()
        if f"{y}-{m:02d}" not in listed:
            log(house="indiafirst", month=f"{y}-{m:02d}", source=url, status="not listed")
    return got


def alchemy(page, months):
    """Alchemy PMS: every strategy page links its factsheet, with the manager and a weighted top 10. The file is named for the month after its data."""
    import pandas as pd
    import pypdfium2
    from providers import insurer_pdf as P
    site, funds, stamp = "https://www.alchemycapital.com", {}, None
    for n in ("select-stock", "high-growth", "win-strategy", "ascent", "alpha-100", "alpha-smallcap", "smart-alpha-250", "smart-alpha-micro-&-small-cap"):
        src = f"{site}/portfolio-management-services/alchemy-{n}"
        page.goto(src, wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        for u in dict.fromkeys(re.findall(r"/media/[^\"'\s]+\.pdf", page.content())):
            m = re.search(r"-([a-z]{3})(\d\d)\.pdf$", u)
            if not m or n in funds:
                continue
            when = pd.to_datetime(f"01 {m[1]} 20{m[2]}") - pd.Timedelta(days=1)
            r = page.request.get(site + u, headers={"Referer": src})
            doc = pypdfium2.PdfDocument(r.body()) if r.ok and r.body()[:4] == b"%PDF" else []
            f, left = P.alchemy("\n".join(doc[i].get_textpage().get_text_range() for i in range(len(doc))), when)
            log(house="alchemy", source=site + u, status="read" if f else "no top 10 in it", left=left)
            if f and when == (stamp := stamp or when):
                funds[n] = dict(f, fund="Alchemy " + n.replace("-", " ").title().replace("&", "and"))
    if not funds or os.path.exists(path := target("alchemy", stamp.year, stamp.month, "largest_holdings")):
        return 0
    open(path, "wb").write(P.workbook(list(funds.values())))
    return 1


def _pdf_pages(page, u, source):
    import pypdfium2
    r = page.request.get(u, headers={"Referer": source}, timeout=60000)
    if not r.ok or r.body()[:4] != b"%PDF":
        return []
    doc = pypdfium2.PdfDocument(r.body())
    return [doc[i].get_textpage().get_text_range() for i in range(len(doc))]


def abakkus(page, months):
    """Abakkus PMS: the site links one factsheet a strategy, always the newest, with the manager and a weighted top 10."""
    from providers import insurer_pdf as P
    src, funds = "https://www.abakkusinvest.com/en/clients", []
    page.goto(src, wait_until="domcontentloaded")
    page.wait_for_timeout(4000)
    for u in dict.fromkeys(re.findall(r"https://[^\"'\s\\\\]+?/factsheets/[^\"'\s\\\\]+?\.pdf", page.content())):
        f, left = P.abakkus("\n".join(_pdf_pages(page, u, src)))
        log(house="abakkusalts", source=u, status="read" if f else "not read", left=left)
        funds += [f] if f else []
    return _by_month("abakkusalts", funds, "largest_holdings", newest=True)


def itus(page, months):
    """Itus Capital PMS: its fund page links a factsheet a month; the newest one is read."""
    from providers import insurer_pdf as P
    src = "https://ituscapital.com/the-fund/"
    page.goto(src, wait_until="domcontentloaded")
    page.wait_for_timeout(3000)
    u = next(iter(re.findall(r"https://[^\"'\s]+?Factsheet-[A-Za-z]+-\d\d\.pdf", page.content())), None)
    f, left = P.itus("\n".join(_pdf_pages(page, u, src))) if u else (None, ["no factsheet linked"])
    log(house="ituspms", source=u or src, status="read" if f else "not read", left=left)
    return _by_month("ituspms", [f] if f else [], "largest_holdings", newest=True)


def svan(page, months):
    """SVAN Velocity PMS: the newest factsheet on its downloads page."""
    from providers import insurer_pdf as P
    src = "https://svaninvestments.com/offerings-related-downloads/"
    u = _newest(page, src, "a[href*='.pdf']", lambda t, u: "factsheet" in u.lower())
    f, left = P.svan("\n".join(_pdf_pages(page, u, src))) if u else (None, ["no factsheet linked"])
    log(house="svanpms", source=u or src, status="read" if f else "not read", left=left)
    return _by_month("svanpms", [f] if f else [], "largest_holdings", newest=True)


def quest(page, months):
    """Quest AIFs: each quarterly newsletter lists the whole portfolio with weights, and the manager."""
    from providers import insurer_pdf as P
    src, funds = "https://questinvest.com/newsletter/", []
    page.goto(src, wait_until="domcontentloaded")
    page.wait_for_timeout(3000)
    for u in dict.fromkeys(re.findall(r"https://[^\"'\s]+\.pdf", page.content())):
        if re.search(r"(?i)PMS|Multi|Flagship|YEAR-END", os.path.basename(u)):
            continue                                              # its two PMS letters print no holdings
        if (up := re.search(r"/uploads/(\d{4})/(\d{2})/", u)) and (int(up[1]), int(up[2])) < min(months):
            continue
        f, left = P.quest(_pdf_pages(page, u, src), os.path.basename(u))
        log(house="questalts", source=u, status="read" if f else "not read", left=left)
        funds += [f] if f else []
        pause()
    return _by_month("questalts", funds, "every_share")


def _by_month(house, funds, label, newest=False):
    """Funds read from single-fund files -> one workbook a month."""
    from providers import insurer_pdf as P
    got, days = 0, sorted({f["as_of"] for f in funds}, reverse=True)
    for d in days[:1] if newest else days:
        if not os.path.exists(path := target(house, d.year, d.month, label)):
            open(path, "wb").write(P.workbook([f for f in funds if f["as_of"] == d]))
            got += 1
    return got


class Captcha(Exception):
    """The site is asking for a captcha: a person solves it, never this script."""


def cleared(page):
    if re.search(r"captcha", page.title(), re.I) or "perfdrive.com" in page.url:
        raise Captcha("captcha showing: solve it in the window and run again")


def kotak(page, months):
    """Kotak: Forms and Downloads > Portfolios > Consolidated & Fortnightly: one all-schemes workbook a month. Assisted: see ASSISTED."""
    url, want, got = "https://www.kotakmf.com/Information/forms-and-downloads", {f"{y}-{m:02d}": (y, m) for y, m in months}, 0
    cleared(page)
    sel = page.locator("select").filter(has=page.locator("option", has_text="Consolidated & Fortnightly Portfolio")).first
    sel.select_option(label="Please select")
    sel.select_option(label="Consolidated & Fortnightly Portfolio")
    page.wait_for_timeout(5000)
    for n in range(2, 14):
        cleared(page)
        rows = page.locator("div.subheaderdesc").filter(has_text=re.compile(r"Consolidated.*Portfolio.*as on", re.I))
        titles = [t.replace("Download", "").strip() for t in rows.all_inner_texts()]
        for i, t in enumerate(titles):
            m = A.month_from(t)
            if m in want:
                got += save_click(page, rows.nth(i).locator("span[role=button]"), target("kotak", *want.pop(m), "all_schemes"), "kotak", url)
                cleared(page)
        nxt = page.locator("pagination-template a, .ngx-pagination a").filter(has_text=re.compile(rf"^\s*(page)?\s*{n}\s*$"))
        if not want or not nxt.count():
            break
        press(nxt.first)
        page.wait_for_timeout(4000)
    for m in want:
        log(house="kotak", month=m, source=url, status="not listed")
    return got


def utipension(page, months):
    """UTI Pension: Public Disclosures > Portfolio: under each month's heading one workbook, or (to April 2026) one per scheme. Assisted."""
    url, got = "https://www.utipension.com/retirement-solutions?ID=3", 0
    cleared(page)
    links = page.evaluate("""() => { let h = ''; const o = []; for (const e of document.querySelectorAll('body *')) {
        const t = (e.innerText || '').trim().replace(/\\s+/g, ' ');
        if (e.tagName != 'A' && /^Portfolio Holding for \\w+ 20\\d\\d$/i.test(t)) h = t;
        if (e.tagName == 'A' && /\\.xlsx?$/i.test(e.href)) o.push([h, t, e.href]); } return o; }""")
    for y, m in months:
        mine = [(t, u) for h, t, u in links if A.month_from(h) == f"{y}-{m:02d}"]
        if not mine:
            log(house="utipension", month=f"{y}-{m:02d}", source=url, status="not listed")
        for t, u in mine:
            if not re.search(r"SCHEME [CGA]\b(?! *-? *CG)", t):          # the bond and gilt schemes hold no shares
                cleared(page)
                label = "all_schemes" if len(mine) == 1 else re.sub(r"(?i)NPS TRUST|A/?C\b|UTI PENSION FUND", "", t)
                got += save_url(page, u, target("utipension", y, m, label, u.rsplit(".", 1)[-1]), "utipension", url)
    return got


def hdfcpension(page, months):
    """HDFC Pension: Public Disclosures > Our Portfolio: one 'Monthly Update' workbook a month."""
    url = "https://www.hdfcpension.com/public-disclosures/"
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(8000)
    by_month = {}
    for u in page.locator("a[href*='onthly-']").evaluate_all("e => e.map(a => a.href)") + page.locator("a[href*='onthly-Website']").evaluate_all("e => e.map(a => a.href)"):
        if re.search(r"website-forms.*\.xlsx?$", u, re.I):
            by_month.setdefault(A.month_from(os.path.basename(u)), u)
    got = 0
    for y, m in months:
        u = by_month.get(f"{y}-{m:02d}")
        if not u:
            log(house="hdfcpension", month=f"{y}-{m:02d}", source=url, status="not listed")
            continue
        got += save_url(page, u, target("hdfcpension", y, m, "all_schemes", u.rsplit(".", 1)[-1]), "hdfcpension", url)
    return got


def _monthly(house, url, css, book=r"portfolio", wait=6000):
    """A page that links one all-schemes workbook a month, the month in the link's text or its file name."""
    def go(page, months):
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(wait)
        by_month = {}
        for t, u in page.locator(css).evaluate_all("e => e.map(a => [a.textContent.trim(), a.href])"):
            if re.search(book, t + u, re.I) and re.search(r"\.xlsx?$", u, re.I):
                by_month.setdefault(A.month_from(t) or A.month_from(os.path.basename(u)), u)
        got = 0
        for y, m in months:
            u = by_month.get(f"{y}-{m:02d}")
            if not u:
                log(house=house, month=f"{y}-{m:02d}", source=url, status="not listed")
                continue
            got += save_url(page, u, target(house, y, m, "all_schemes", u.rsplit(".", 1)[-1]), house, url)
        return got
    return go


dsppension = _monthly("dsppension", "https://www.dsppension.com/public-disclosures", "a[href*='upload_disclosure']")
abslpension = _monthly("abslpension", "https://pensionfund.adityabirlacapital.com/public-disclosure", "a[href*='/uploads/']", r"monthly portfolio report")


def axispension(page, months):
    """Axis Pension: Public Disclosures > Portfolio Details asks its own list for the year and month picked; one workbook a month."""
    url, got = "https://www.axispensionfund.com/public-disclosures/portfolio-details", 0
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(4000)
    for y, m in months:
        for wait in (3, 20, 60):                                  # the site drops a connection now and then: slower, then once more
            try:
                r = page.request.get(f"https://www.axispensionfund.com/wordpress/wp-json/wp/v2/portfolio_reports/?month={m}&year={y}")
                break
            except Exception as e:
                r = None
                log(house="axispension", month=f"{y}-{m:02d}", source=url, status=f"no answer, trying again in {wait} s: {str(e)[:60]}")
                page.wait_for_timeout(wait * 1000)
        if r is None:
            continue
        page.wait_for_timeout(2500)
        hits = [d["acf"]["pdf_report"] for d in (r.json() if r.ok else []) if str(d["acf"].get("year")) == str(y) and int(d["acf"].get("month") or 0) == m
                and re.search(r"\.xlsx?$", str(d["acf"].get("pdf_report")), re.I)]
        if not hits:
            log(house="axispension", month=f"{y}-{m:02d}", source=url, status="not listed")
            continue
        got += save_url(page, hits[0], target("axispension", y, m, "all_schemes", hits[0].rsplit(".", 1)[-1]), "axispension", url)
    return got


def tatapension(page, months):
    """Tata Pension: Public disclosure & NAV > Portfolio: a Download button beside each month's report."""
    url, got = "https://www.tatapensionfund.com/public-disclosure-and-nav", 0
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(5000)
    page.get_by_text("Portfolio", exact=True).first.click()                             # a real click: the tab ignores a scripted one
    buttons = page.get_by_text("Download", exact=True)
    buttons.first.wait_for(timeout=30000)
    page.wait_for_timeout(1500)
    lines = [l.strip() for l in page.locator("body").inner_text().split("\n")]
    names = [lines[i - 1] for i, l in enumerate(lines) if l == "Download" and i]       # the line over each button names its file
    if len(names) != buttons.count():
        raise RuntimeError(f"{len(names)} names for {buttons.count()} buttons")
    for y, m in months:
        hit = next((i for i, n in enumerate(names) if A.month_from(n) == f"{y}-{m:02d}" and re.match(r"(?i)website report|monthly update", n)), None)
        if hit is None:
            log(house="tatapension", month=f"{y}-{m:02d}", source=url, status="not listed")
            continue
        got += save_click(page, buttons.nth(hit), target("tatapension", y, m, "all_schemes"), "tatapension", url)
    return got


COLLECTORS = {"absli": absli, "indiafirst": indiafirst, "avivalife": avivalife, "bhartiaxa": bhartiaxa, "canarahsbc": canarahsbc, "generali": generali,
              "axispension": axispension, "tatapension": tatapension, "abslpension": abslpension, "dsppension": dsppension, "alchemy": alchemy, "abakkusalts": abakkus, "questalts": quest, "ituspms": itus, "svanpms": svan, "bajajlife": bajajlife, "hdfclife": hdfclife, "axismaxlife": axismaxlife, "pnbmetlife": pnbmetlife, "kotaklife": kotaklife,
              "trust": trust, "jm": jm, "edelweiss": edelweiss, "navi": navi, "sbipension": sbipension, "licpension": licpension, "hdfcpension": hdfcpension,
              "icicimf": icicimf, "axis": axis, "jio": jio, "bajaj": bajaj, "tata": tata, "hdfc": hdfc, "sbimf": sbimf, "bandhan": bandhan, "iti": iti, "boi": boi}
# a captcha stands before these pages: --with-me opens them, a person solves it, and the collector goes on in the same window
PORT = 9333
ASSISTED = {"kotak": (kotak, "https://www.kotakmf.com/Information/forms-and-downloads"),
            "utipension": (utipension, "https://www.utipension.com/retirement-solutions.aspx?ID=3")}

# robots.txt forbids scripts on these pages, or the site answers with a captcha: never automated, listed for one click each
MANUAL = {
    "kotakpension": "https://www.kotakpensionfund.com",
    "tataaia": "https://www.tataaia.com",
    "mahindra": "https://www.mahindramanulife.com/downloads#mandatory-disclosures",
    "bandhanlife": "https://www.bandhanlife.com/public-disclosure",
}


def import_house(h):
    try:
        A.refresh(h, log=print)
        A.build(h, log=print)
        log(house=h, status="imported")
    except Exception as e:
        log(house=h, status=f"import failed: {e!r}"[:300])


def collect(houses, n, headless=False):
    from playwright.sync_api import sync_playwright
    months, changed = last_months(n), []
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome", headless=headless)
        except Exception:
            b = p.chromium.launch(channel="msedge", headless=headless)
        ctx = b.new_context(accept_downloads=True, viewport={"width": 1400, "height": 900})
        page = ctx.new_page()
        for h in houses:
            print(f"{h}:")
            try:
                if A.allowed(A.page_url(h)) is False:
                    log(house=h, status="robots.txt disallows the page: manual")
                    continue
                if COLLECTORS[h](page, months):
                    changed.append(h)
            except Exception as e:
                log(house=h, status=f"collector failed: {type(e).__name__}: {str(e)[:160]}")
        b.close()
    for h in houses:                                   # import even with no new files: a file may have been dropped by hand
        import_house(h)
    return changed


def with_me(houses, n, wait=30):
    """Open each captcha page in its own window of an ordinary Chrome (own profile, logs/chrome), wait up to `wait` minutes for
    a person to solve it, then collect in that window. Windows left open by an earlier run are used as they are."""
    from playwright.sync_api import sync_playwright
    at, changed = f"http://127.0.0.1:{PORT}", []
    host = lambda u: urlparse(u).netloc.replace("www.", "")
    with sync_playwright() as p:
        try:
            b = p.chromium.connect_over_cdp(at, timeout=120000)
        except Exception:
            exe = next(f for f in (os.path.join(os.environ.get(v, ""), r"Google\Chrome\Application\chrome.exe") for v in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")) if os.path.exists(f))
            for h in houses:
                subprocess.Popen([exe, f"--remote-debugging-port={PORT}", "--user-data-dir=" + os.path.join(HERE, "logs", "chrome"),
                                  "--no-first-run", "--no-default-browser-check", "--new-window", ASSISTED[h][1]])
                time.sleep(4)
            b = p.chromium.connect_over_cdp(at, timeout=120000)
        ctx = b.contexts[0]
        for h in houses:
            fn, url = ASSISTED[h]
            print(f"{h}: solve the captcha in its window if there is one")
            try:
                for _ in range(wait * 12):
                    page = next((q for q in ctx.pages if host(url) == host(q.url)), None)
                    if page and not re.search("captcha", page.title(), re.I):
                        break
                    time.sleep(5)
                else:
                    raise Captcha("not solved in time")
                if fn(page, last_months(n)):
                    changed.append(h)
            except Exception as e:
                log(house=h, status=f"collector failed: {type(e).__name__}: {str(e)[:160]}")
    return changed


def watch(every=60):
    """Import a house whenever its inbox/<house>/ folder changes."""
    seen = {}
    while True:
        for h in sorted(os.listdir(INBOX)) if os.path.isdir(INBOX) else []:
            d = os.path.join(INBOX, h)
            if h not in A.AMCS or not os.path.isdir(d):
                continue
            sig = sorted((f, os.path.getmtime(os.path.join(d, f))) for f in os.listdir(d))
            if seen.get(h) is not None and seen[h] != sig and sig:
                print(f"{h}: inbox changed, importing")
                import_house(h)
            seen[h] = sig
        time.sleep(every)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--house", action="append", choices=sorted([*COLLECTORS, *ASSISTED]))
    ap.add_argument("--months", type=int, default=6)
    ap.add_argument("--watch", action="store_true")
    ap.add_argument("--with-me", action="store_true", help="the captcha sites: you solve, this collects")
    ap.add_argument("--no-import", action="store_true", help="with --with-me: only save the files to inbox/")
    ap.add_argument("--open-manual", action="store_true", help="open the robots-disallowed pages in your browser")
    a = ap.parse_args()
    if a.watch:
        watch()
    elif a.with_me:
        mine = [h for h in a.house or ASSISTED if h in ASSISTED]
        with_me(mine, a.months)
        for h in mine if not a.no_import else []:
            import_house(h)
    else:
        collect([h for h in a.house or sorted(COLLECTORS) if h in COLLECTORS], a.months)
        print("\nManual (robots.txt forbids automation, or a captcha):")
        for h, u in MANUAL.items():
            print(f"  {h}: {u}  -> save into inbox/{h}/")
            if a.open_manual:
                webbrowser.open(u)
