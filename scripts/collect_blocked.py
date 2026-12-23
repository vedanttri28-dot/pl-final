"""Collect monthly portfolio files from houses whose public download pages only work in a browser, then import them.

A visible Chrome window (not headless) opens each house's official disclosure page, clicks the same tabs and download
links a person would, waits 2-5 s between clicks, and saves the files to inbox/<house>/. robots.txt is read first: a
page it disallows is not automated but listed (and opened in your own browser with --open-manual) for a manual click.
A captcha or login is never solved: the house is reported as manual.

Afterwards every house that received files is imported with the normal pipeline (providers.amc refresh + build), so
its dashboard card is the same full card as Nippon or UTI. Each download is logged to logs/collect.jsonl.

    py scripts/collect_blocked.py                       # all houses, latest 6 months
    py scripts/collect_blocked.py --house bandhan --months 12
    py scripts/collect_blocked.py --watch               # import whatever lands in inbox/ from now on (Ctrl+C stops)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import re
import sys
import time
import webbrowser
from urllib.parse import unquote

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


def holds(path, house, scheme):
    """True when the workbook really is this scheme's: its own title says so, not the name we asked for."""
    key = lambda t: re.sub(r"[^a-z0-9]", "", t.lower().replace("&", "and"))
    with open(path, "rb") as f:
        sheets = [A.parse_sheet(rows, A.AMCS[house]["prefix"]) for _, rows in A._books(f.read(), path)]
    return any(p and key(p["scheme"]) == key(scheme) for p in sheets)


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
    url = "https://www.boimf.in/investor-corner#t2"
    page.goto(url, wait_until="domcontentloaded")
    time.sleep(6)
    vis_text(page, re.compile(r"^\s*monthly portfolio\s*$", re.I), exact=False)[0].click()
    time.sleep(4)
    got = 0
    for y, m in months:
        mon = MONTH_NAMES[m - 1].upper()
        links = page.locator("a[href*='monthly-portfolio']")
        hit = [links.nth(i) for i in range(links.count())
               if re.search(rf"\b({mon}|{mon[:3]})\b.*{y}", links.nth(i).inner_text().upper())]
        if not hit:
            log(house="boi", month=f"{y}-{m:02d}", source=url, status="not listed")
            continue
        href = hit[0].get_attribute("href")
        path = target("boi", y, m, "all_schemes")
        if os.path.exists(path):
            continue
        r = page.request.get(href if href.startswith("http") else "https://www.boimf.in" + href)  # same browser session
        if r.ok:
            open(path, "wb").write(r.body())
            log(house="boi", file=os.path.basename(path), source=href, status="downloaded")
            got += 1
        else:
            log(house="boi", month=f"{y}-{m:02d}", source=href, status=f"HTTP {r.status}")
        pause()
    return got


def iti(page, months):
    url = "https://www.itiamc.com/statuory-disclosure?type=Portfolio%20Disclosures"
    page.goto(url, wait_until="domcontentloaded")
    time.sleep(7)
    got = 0
    for y, m in months:
        label = f"Monthly Portfolio - {MONTH_NAMES[m - 1]} {y}"
        dl = page.get_by_label(f"Download {label}", exact=True)
        rows = [dl.nth(i) for i in range(dl.count()) if dl.nth(i).is_visible()]
        if not rows:
            log(house="iti", month=f"{y}-{m:02d}", source=url, status="not listed")
            continue
        got += save_click(page, rows[0], target("iti", y, m, "all_schemes"), "iti", url)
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
    for y, m in months:
        cur = lambda: [b.strip() for b in page.locator("button").all_inner_texts()]
        ylab = next((b for b in cur() if re.fullmatch(r"20\d\d", b)), None)
        mlab = next((b for b in cur() if b in MONTH_NAMES), None)
        if not (ylab and mlab and choose(page, ylab, str(y)) and choose(page, mlab, MONTH_NAMES[m - 1])):
            log(house="bandhan", month=f"{y}-{m:02d}", source=url, status="month not selectable")
            continue
        for s in schemes:
            path = target("bandhan", y, m, s)
            if os.path.exists(path):
                continue
            cur_s = sb().inner_text().strip()
            if not choose(page, cur_s, s):
                log(house="bandhan", month=f"{y}-{m:02d}", scheme=s, status="scheme not selectable")
                continue
            rows = [r for r in vis_text(page, re.compile(rf"{MONTH_NAMES[m - 1]} {y}$"), exact=False)]
            if not rows:
                log(house="bandhan", month=f"{y}-{m:02d}", scheme=s, status="no file this month")
                continue
            for _ in range(3):                              # the row can still be the previous fund's for some seconds
                if not save_click(page, rows[0], path, "bandhan", url):
                    break
                if holds(path, "bandhan", s):
                    got += 1
                    break
                os.remove(path)
                log(house="bandhan", month=f"{y}-{m:02d}", scheme=s, status="page still showed another fund, file dropped")
                page.wait_for_timeout(5000)
                rows = [r for r in vis_text(page, re.compile(rf"{MONTH_NAMES[m - 1]} {y}$"), exact=False)]
                if not rows:
                    break
    return got


def sbimf(page, months):
    """SBI: the page lists one all-schemes workbook a month as plain links."""
    url = "https://www.sbimf.com/portfolios"
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_selector("a[href*='monthly-portfolio']", state="attached", timeout=60000)
    page.wait_for_timeout(4000)
    got, links = 0, page.locator("a[href*='all-scheme'][href*='monthly-portfolio']")
    by_month = {}
    for i in range(links.count()):
        m = A.month_from(links.nth(i).text_content() or "")          # its own title: the file name can have an id glued to the year
        if m:                                                        # (the second link of each pair just says 'Download')
            by_month.setdefault(m, links.nth(i))
    for y, m in months:
        el = by_month.get(f"{y}-{m:02d}")
        if el is None:
            log(house="sbimf", month=f"{y}-{m:02d}", source=url, status="not listed")
            continue
        got += save_click(page, el, target("sbimf", y, m, "all_schemes"), "sbimf", url)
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


def hdfc(page, months):
    """HDFC: one workbook per scheme for the month picked in the 'Nov - 2026' box."""
    url = "https://www.hdfcfund.com/statutory-disclosure/portfolio/monthly-portfolio"
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(9000)
    got = 0
    for y, m in months:
        want = f"{MONTH_NAMES[m - 1]} {y}"
        links = page.locator("a[href*='files.hdfcfund.com']").filter(has_text=re.compile(rf"\b{want}", re.I))
        if not links.count():                          # the 'Nov - 2026' box: pick the year, then the month
            box = page.locator("button", has_text=re.compile(r"^\s*[A-Z][a-z]{2} - 20\d\d\s*$"))
            if box.count():
                press(box.first)
                page.wait_for_timeout(1500)
                for want_li in (str(y), MONTH_NAMES[m - 1][:3], MONTH_NAMES[m - 1]):
                    li = page.locator("li", has_text=re.compile(rf"^\s*{want_li}\s*$"))
                    if li.count():
                        press(li.first)
                        page.wait_for_timeout(2000)
                page.wait_for_timeout(5000)
        if not links.count():
            log(house="hdfc", month=f"{y}-{m:02d}", source=url, status="not on the page as opened")
            continue
        for i in range(links.count()):
            name = re.sub(r"\s+", " ", links.nth(i).inner_text()).strip()
            scheme = re.sub(r"^Monthly\s+|\s*-\s*\d+ \w+ \d{4}.*$", "", name)
            if NOT_EQUITY.search(scheme) or re.search(r"\b(FMP|ETF|FOF|Index|Liquid|Overnight|Gilt|Debt)\b", scheme, re.I):
                continue
            got += save_click(page, links.nth(i), target("hdfc", y, m, scheme), "hdfc", url)
    return got


def icicimf(page, months):
    """ICICI Prudential MF: Downloads > Other Scheme Disclosures > Monthly Portfolio Disclosures, one zip a month."""
    url = ("https://www.icicipruamc.com/media-center/downloads?currentTabFilter=OtherSchemeDisclosures"
           "&&subCatTabFilter=MonthlyPortfolioDisclosures")
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(12000)
    got = 0
    for y, m in months:
        title = page.get_by_text(f"Monthly Portfolio Disclosure {MONTH_NAMES[m - 1]} {y}", exact=True)
        if not title.count():
            log(house="icicimf", month=f"{y}-{m:02d}", source=url, status="not listed")
            continue
        card = title.first.locator("xpath=ancestor::div[contains(@class,'learning-card')][.//text()[translate(.,'DOWNLA','downla')='download']][1]")
        got += save_click(page, card.get_by_text(re.compile("^download$", re.I)).first,
                          target("icicimf", y, m, "all_schemes", "zip"), "icicimf", url)
    return got


def axis(page, months):
    """Axis: Statutory Disclosures > 8. Portfolios > 1. Monthly Scheme Portfolios: year, month, 'Consolidated'."""
    url, listed = "https://www.axismf.com/statutory-disclosures", {}

    def note(r):                                    # the page's own list of the month picked
        if "get-scheme-documents" in r.url and "sdMonthSchemePortfolio" in (r.request.post_data or ""):
            q = json.loads(r.request.post_data)
            for d in ((r.json().get("data") or {}).get("documentList") or []):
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
                page.wait_for_timeout(3500)
        links = page.locator("a[href*='.xls'], a[href*='.zip']")
        if not links.count():
            log(house="jio", month=f"{y}-{m:02d}", source=url, status="not listed")
        for i in range(links.count()):
            u = links.nth(i).get_attribute("href")
            name = unquote(os.path.basename(u.split("?")[0]))
            if A.TITLE_SKIP.search(re.sub("[_-]", " ", name)):
                continue
            path = target("jio", y, m, name.rsplit(".", 1)[0], name.rsplit(".", 1)[-1])
            if not os.path.exists(path):
                r = page.request.get(u)
                if r.ok:
                    open(path, "wb").write(r.body())
                    got += 1
                log(house="jio", file=os.path.basename(path), source=url, status="downloaded" if r.ok else f"HTTP {r.status}")
                pause()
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


COLLECTORS = {"icicimf": icicimf, "axis": axis, "jio": jio, "bajaj": bajaj, "tata": tata, "hdfc": hdfc, "sbimf": sbimf, "bandhan": bandhan, "iti": iti, "boi": boi}
# robots.txt forbids scripts on these pages: never automated, listed for one click each
MANUAL = {
    "mahindra": "https://www.mahindramanulife.com/downloads#mandatory-disclosures",
    "bandhanlife": "https://www.bandhanlife.com/fund-performance",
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
    ap.add_argument("--house", action="append", choices=sorted(COLLECTORS))
    ap.add_argument("--months", type=int, default=6)
    ap.add_argument("--watch", action="store_true")
    ap.add_argument("--open-manual", action="store_true", help="open the robots-disallowed pages in your browser")
    a = ap.parse_args()
    if a.watch:
        watch()
    else:
        collect(a.house or sorted(COLLECTORS), a.months)
        print("\nManual (robots.txt forbids automation):")
        for h, u in MANUAL.items():
            print(f"  {h}: {u}  -> save into inbox/{h}/")
            if a.open_manual:
                webbrowser.open(u)
