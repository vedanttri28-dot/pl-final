"""SBI Life ULIP funds: discover, fetch and parse SBI Life's public monthly ULIP newsletters.

Nothing here is estimated. Every number comes from a newsletter PDF on sbilife.co.in; a
value the PDF does not give is stored as None and logged as a warning.

Layout on disk (all inside this repo):
    data/sbi/sources.json                  every newsletter found, with URL and how it was found
    data/sbi/<YYYY-MM>/raw/ulip_newsletter.pdf
    data/sbi/<YYYY-MM>/normalized.json     one record per fund + the product -> fund matrix
    data/sbi/warnings/<YYYY-MM>.log
    data/sbi/timeseries.sqlite             all months, rebuilt from the normalized files
"""
import datetime as dt
import hashlib
import html
import json
import os
import re
import ssl
import urllib.parse
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "sbi")
BASE = "https://www.sbilife.co.in"
LIST_PAGE = BASE + "/customer-services/download-centre/ulip-newsletters"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131 Safari/537.36"}
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


# ---------------------------------------------------------------- network
def http_get(url, timeout=60):
    """GET with the OS trust store. Raises on failure; callers decide what to do."""
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, context=ssl.create_default_context(), timeout=timeout) as r:
        return r.read()


# ---------------------------------------------------------------- discovery
def month_from_name(name, fy=None):
    """'SBI+LIFE+ULIP+NEWS+LETTER+NOV+2026.pdf' -> '2026-11'. A name with a month but no year
    ('..._August.pdf') takes the year from its financial-year folder ('FY 2012-13': Apr-Dec 2012, Jan-Mar 2013).
    None if neither gives a year."""
    s = urllib.parse.unquote(urllib.parse.unquote(name)).lower().replace("+", " ")
    m = re.search(r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s_\-]*'?(\d{4}|\d{2})(?!\d)", s)
    if not m:
        m2 = re.search(r"(?<![a-z])(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
                       r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?![a-z])", s)
        fm = re.search(r"(\d{4})", fy or "")
        if not (m2 and fm):
            return None
        mo = MONTHS[m2.group(1)[:3]]
        return f"{int(fm.group(1)) + (mo <= 3):04d}-{mo:02d}"
    y = int(m.group(2))
    y = y + 2000 if y < 100 else y
    return f"{y:04d}-{MONTHS[m.group(1)]:02d}"


def _links(page_html):
    return sorted(set(html.unescape(x) for x in re.findall(r'href="([^"]+)"', page_html)))


def discover(log=print, years=None):
    """Crawl the newsletter download centre: every financial-year category, every page.

    Returns a list of dicts {month, url, file, kind, fy, found_on, confidence}. Nothing is
    hard-coded beyond the download-centre address: the FY categories come from the page's
    own year selector, and pagination from its own page links.
    """
    out, seen_pages = [], set()
    try:
        # entry point: the newsletter link on SBI Life's own home page (it carries the current year's category,
        # and that page holds the full year selector); the bare download-centre address is the fallback
        home = http_get(BASE + "/").decode("utf-8", "ignore")
        entry = next((urllib.parse.urljoin(BASE, h) for h in _links(home) if "ulip-newsletters?category=" in h), LIST_PAGE)
        first = http_get(entry).decode("utf-8", "ignore")
    except Exception as e:  # offline: caller falls back to what is on disk
        log(f"discover: cannot reach {BASE}: {e}")
        return out
    cats = re.findall(r'<option value="(\d+)"[^>]*>\s*(FY\s*[\d-]+)\s*</option>', first)
    if not cats:  # facet checkboxes: data-term-id + an 'FY 20xx-yy' label
        cats = re.findall(r'data-term-id="(\d+)".{0,900}?(FY\s*\d{4}-\d{2})', re.sub(r"\s+", " ", first))
    log(f"discover: {len(cats)} financial-year categories")
    cats = cats[:years] if years else cats  # newest first on the page; years=1 for a monthly refresh
    queue = [(f"{LIST_PAGE}?category={cid}&delta=200&start=1", fy.strip()) for cid, fy in cats] or [(LIST_PAGE, "")]
    while queue:
        url, fy = queue.pop(0)
        if url in seen_pages:
            continue
        seen_pages.add(url)
        try:
            page = http_get(url).decode("utf-8", "ignore")
        except Exception as e:
            log(f"discover: skip {url}: {e}")
            continue
        for href in _links(page):
            full = urllib.parse.urljoin(BASE, href)
            if "/documents/" in full and ".pdf" in full.lower():
                fname = urllib.parse.unquote(urllib.parse.unquote(full.split("?")[0].split("/")[-2]))
                low = re.sub(r"[+_\-]", " ", fname.lower())
                kind = ("ulip" if re.search(r"ulip\s*news\s*lett", low)  # also SBI's own typo 'Newslette_May11'
                        else "group" if "group" in low else "market_review" if "market review" in low else "other")
                out.append(dict(month=month_from_name(fname, fy), url=full, file=fname, kind=kind, fy=fy, found_on=url,
                                confidence="high" if kind == "ulip" and month_from_name(fname) else "medium"))
            elif ("ulip-newsletters" in full and "delta=200" in full and "start=" in full
                  and not full.endswith("start=1") and full not in seen_pages):
                queue.append((full, fy))  # a further page at our page size, if a year ever holds over 200 files
    uniq = {d["url"].split("?")[0]: d for d in out}
    out = sorted(uniq.values(), key=lambda d: (d["month"] or "", d["file"]))
    log(f"discover: {len(out)} PDFs, {sum(d['kind'] == 'ulip' for d in out)} ULIP newsletters")
    return out


def pick_per_month(found):
    """One ULIP newsletter per month. A 'revised' / 'V1' / 'final' upload beats the original."""
    best = {}
    for d in found:
        if d["kind"] != "ulip" or not d["month"]:
            continue
        rank = 1 if re.search(r"revised|_v\d|final", d["file"], re.I) else 0
        if d["month"] not in best or rank > best[d["month"]][0]:
            best[d["month"]] = (rank, d)
    return {m: v[1] for m, v in sorted(best.items())}


def month_dir(month):
    return os.path.join(ROOT, month)


def fetch(month, url, log=print, force=False):
    """Download one newsletter into data/sbi/<month>/raw/. Skips if already there."""
    path = os.path.join(month_dir(month), "raw", "ulip_newsletter.pdf")
    if os.path.exists(path) and not force:
        return path
    try:
        b = http_get(url, timeout=180)
    except Exception as e:
        log(f"fetch {month}: {e}")
        return path if os.path.exists(path) else None
    if not b.startswith(b"%PDF"):
        log(f"fetch {month}: not a PDF ({len(b)} bytes)")
        return None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b)
    return path


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- parsing
NUM = r"-?[\d,]*\.?\d+"
PCT = re.compile(r"^(-?[\d.]+)%$")
CID = {"(cid:91)": "ft", "(cid:90)": "fi", "(cid:93)": "fl"}  # ligatures the PDF fonts store as glyph ids
SECTION_HEADS = {"equity": "equity", "corporate debt": "corporate_debt", "government securities": "gsec",
                 "mutual fund": "mutual_fund", "mutual funds": "mutual_fund"}
SPLIT_X = 336  # left column (holdings) ends here on every fund page from 2019 on; right column is sectors


def _clean(s):
    for k, v in CID.items():
        s = s.replace(k, v)
    s = s.replace("\u2010", "-").replace("\u2011", "-").replace("\u2212", "-")  # print hyphens / minus signs
    return re.sub(r"\s+", " ", s).strip()


def _f(s):
    """'88,542.41' -> 88542.41, '12.76%' -> 12.76, 'NA' / '' -> None."""
    if s is None:
        return None
    s = str(s).replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _lines(words, tol=3.0):
    """Group pdfplumber words into lines by their top coordinate."""
    rows = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if rows and abs(rows[-1][0] - w["top"]) <= tol:
            rows[-1][1].append(w)
        else:
            rows.append([w["top"], [w]])
    return [(top, sorted(ws, key=lambda w: w["x0"])) for top, ws in rows]


def _text(ws):
    return _clean(" ".join(w["text"] for w in ws))


def _date(s):
    for fmt in ("%d-%b-%y", "%d-%b-%Y", "%d %B %Y", "%d-%B-%Y", "%d %b %Y"):
        try:
            return dt.datetime.strptime(s.strip(), fmt).date().isoformat()
        except ValueError:
            pass
    return None


RET_KEYS = {"1 mth": "1m", "1 month": "1m", "6 mths": "6m", "6 months": "6m", "1 yr": "1y", "1 year": "1y",
            "2 yrs": "2y", "2 years": "2y", "3 yrs": "3y", "3 years": "3y", "4 yrs": "4y", "5 yrs": "5y",
            "inception": "si", "since inception": "si", "3 mths": "3m", "3 months": "3m"}


def _ret_header(t):
    """'Returns 1 Mth 6 Mths 1 yr 2 yrs 3 yrs Inception' -> ['1m','6m','1y','2y','3y','si']."""
    t = t.lower().replace("returns", " ")
    keys = []
    for m in re.finditer(r"since inception|inceptio?n?|\d+\s*(?:mths?|months?|yrs?|years?)", t):
        k = re.sub(r"\s+", " ", m.group(0)).strip()
        k = "inception" if k.startswith("incep") or k == "since inception" else k
        k = re.sub(r"(\d)\s*(m|y)", r"\1 \2", k)
        keys.append(RET_KEYS.get(k, RET_KEYS.get(k.rstrip("s"), k)))
    return keys


def _ret_values(t, n):
    vals = re.findall(r"(-?[\d.]+%?|NA|N\.A\.?|-)(?=\s|$)", t)
    vals = vals[-n:] if len(vals) >= n else vals
    return [None if v.upper().startswith("N") or v == "-" else _f(v) for v in vals]


def parse_fund_page(page, warn):
    """One fund page -> dict, or None if the page is not a fund page."""
    page = page.dedupe_chars()
    full = _clean(page.extract_text() or "")
    m = re.search(r"\(\s*SFIN\s*[–—-]?\s*:?\s*(ULIF[\w\s/-]+?)\s*\)\s*(?:as on\s+(\d{1,2}\s*\w+\s*,?\s*\d{4}))?", full)
    if not m:
        return None
    sfin = re.sub(r"\s+", "", m.group(1))
    raw_lines = [x for x in (page.extract_text() or "").split("\n") if x.strip()]
    k = next((i for i, x in enumerate(raw_lines) if "SFIN" in x), 0)
    title = _clean(raw_lines[k].split("(")[0]) if raw_lines else ""
    if not title and k:  # SFIN printed on its own line under the name
        title = _clean(raw_lines[k - 1])
    asof = _date(re.sub(r",", "", m.group(2))) if m.group(2) else None
    words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
    lines = _lines(words)
    has_top = [w for w in words if w["text"] == "TOP" and w["top"] > 200]
    split = SPLIT_X
    if not has_top:
        rp = [w for w in words if w["text"] == "RATING" and w["x0"] > 300]
        split = (rp[0]["x0"] - 40) if rp else page.width

    rec = dict(sfin=sfin, fund_name=_title_case(title), as_of=asof, asset_mix=[], managers=[], returns={},
               holdings=[], sectors=[], money_market_pct=None, grand_total_pct=None, aum_cr=None,
               launch_date=None, benchmark=None, risk_profile=None, nav=None, nav_date=None,
               modified_duration=None, objective=None)
    om = re.search(r"INVESTMENT OBJECTIVE\s*:?\s*(.+?)(?:FUND DESCRIPTION|Assets? Mix)", full, re.S | re.I)
    rec["objective"] = _clean(om.group(1)) if om else None

    # --- top block: left = asset mix + returns, right = managers + facts
    ret_keys, section, bench_parts, in_bench = None, None, [], False
    pending_name = []

    labels = [w["x0"] for w in words if w["text"] in ("Launch", "Benchmark", "Risk") and w["top"] < 260 and w["x0"] > 250]
    right_x = min(labels) - 2 if labels else 345  # 345 from 2019 on, 334 in the 2017-18 layout

    def is_left(w):
        return w["x0"] < right_x if w["top"] < 240 else w["x1"] <= split

    # columns first, then lines inside each column: a rank digit sits a little lower than its row and would
    # otherwise join the other column's line
    pending_mgr = []
    for top, ws in _lines([w for w in words if not is_left(w)]):
        rt = _text(ws)
        # 2017-18 layout: 'Fund ManagerName Gopikrishna Shenoy', fund counts '4 0 0' on a line of their own
        fm_ = re.match(r"^Fund\s*Manager\s*Name\s+(.+)$", rt)
        if fm_ and not re.search(r"Equity\s+Debt", fm_.group(1)):
            pending_mgr = [n.strip() for n in re.split(r"\s*(?:&|/|,|\band\b)\s*", fm_.group(1)) if n.strip()]
            continue
        if pending_mgr and re.fullmatch(r"[A-Z][a-z]+", rt):
            pending_mgr[-1] += " " + rt  # 'Tarang Hora / Gopikrishna' + next line 'Shenoy'
            continue
        cnt = re.match(r"^(\d+)\s+(\d+)\s+(\d+)$", rt)
        if cnt and pending_mgr:
            rec["managers"].append(dict(name=pending_mgr.pop(0), equity_funds=int(cnt.group(1)),
                                        debt_funds=int(cnt.group(2)), balanced_funds=int(cnt.group(3))))
            continue
        mm = re.match(r"^(M[rs]s?\.?\s+[A-Za-z .'-]+?)\s+(\d+)\s+(\d+)\s+(\d+)$", rt)
        if mm:
            rec["managers"].append(dict(name=_clean(mm.group(1)), equity_funds=int(mm.group(2)),
                                        debt_funds=int(mm.group(3)), balanced_funds=int(mm.group(4))))
            in_bench = False
        elif rt.startswith("Launch Date"):
            rec["launch_date"] = _date(rt.replace("Launch Date", "").strip()); in_bench = False
        elif rt.startswith("Benchmark"):
            bench_parts = [rt.replace("Benchmark", "", 1).strip()]; in_bench = True
        elif rt.startswith("Risk Profile"):
            rec["risk_profile"] = rt.replace("Risk Profile", "").strip(); in_bench = False
        elif "NAV as on" in rt:
            nm = re.search(r"NAV as on\s*(\S+)\s+(" + NUM + r")", rt)
            if nm:
                rec["nav_date"], rec["nav"] = _date(nm.group(1)), _f(nm.group(2))
            in_bench = False
        elif "Modified Duration" in rt:
            md = re.search(r"Modified Duration\s*(" + NUM + r"|NA)", rt)
            rec["modified_duration"] = _f(md.group(1)) if md else None; in_bench = False
        elif in_bench and top < 240 and not re.search(r"FUND PERFORMANCE|Equity Debt", rt):
            bench_parts.append(rt)

    for top, ws in _lines([w for w in words if is_left(w)]):
        lt = _text(ws)
        if not lt:
            continue
        # asset mix: 'Equity 80 100 98.05 86,812.86'
        am = re.match(r"^([A-Za-z&/ .-]+?)\s+(" + NUM + r")\s+(" + NUM + r")\s+(" + NUM + r")\s+(" + NUM + r")$", lt)
        if am and top < 260 and not lt.lower().startswith("total"):
            rec["asset_mix"].append(dict(asset=_clean(am.group(1)), min=_f(am.group(2)), max=_f(am.group(3)),
                                         actual=_f(am.group(4)), aum_cr=_f(am.group(5))))
            continue
        bm = re.match(r"^(.*?\d.*?)\s+(\d+)-(\d+)\s+(\d+)-(\d+)$", lt)
        if bm and top < 240:  # P/E Managed: forward P/E band -> equity range, debt+MM range
            rec.setdefault("pe_bands", []).append(dict(band=bm.group(1), equity_min=int(bm.group(2)),
                                                       equity_max=int(bm.group(3))))
            continue
        a2 = re.match(r"^([A-Za-z&/ .-]+?)\s+(" + NUM + r")\s+(" + NUM + r")$", lt)
        if a2 and top < 260 and not lt.startswith("Total") and rec.get("pe_bands") and ret_keys is None:
            bands = rec["pe_bands"]
            eq = a2.group(1).lower().startswith("equity")
            lo = min(b_["equity_min"] for b_ in bands) if eq else 100 - max(b_["equity_max"] for b_ in bands)
            hi = max(b_["equity_max"] for b_ in bands) if eq else 100 - min(b_["equity_min"] for b_ in bands)
            rec["asset_mix"].append(dict(asset=_clean(a2.group(1)), min=lo, max=hi, actual=_f(a2.group(2)),
                                         aum_cr=_f(a2.group(3))))
            continue
        tm = re.match(r"^Total\s+100(?:\.00)?\s+(" + NUM + r")$", lt, re.I)
        if tm and rec["aum_cr"] is None:
            rec["aum_cr"] = _f(tm.group(1)); continue
        if lt.startswith("Returns") and ret_keys is None:
            ret_keys = _ret_header(lt); continue
        if ret_keys and not rec["returns"].get("_fund_done") and re.search(r"(-?[\d.]+%|NA)\s*$", lt) and not lt.startswith("Benchmark"):
            vals = _ret_values(lt, len(ret_keys))
            rec["returns"]["fund"] = dict(zip(ret_keys, vals)); rec["returns"]["_fund_done"] = True; continue
        if ret_keys and lt.startswith("Benchmark") and "benchmark" not in rec["returns"]:
            rec["returns"]["benchmark"] = dict(zip(ret_keys, _ret_values(lt, len(ret_keys)))); continue

        # holdings sections
        low = lt.lower()
        sm = re.match(r"^(?:\d{1,2}\s+)?(equity|corporate debt|government securities|mutual funds?)\s*(%\s*of(\s*aum)?)?\s*$", low)
        if sm:
            section = SECTION_HEADS[sm.group(1)]; pending_name = []; continue
        mmk = re.match(r"^money market\s+(" + NUM + r")%$", low)
        if mmk:
            rec["money_market_pct"] = _f(mmk.group(1)); section = None; continue
        gt = re.match(r"^grand total\s+(" + NUM + r")%?$", low)
        if gt:
            rec["grand_total_pct"] = _f(gt.group(1)); section = None; continue
        if section:
            hm = re.match(r"^(\d{1,2})\s+(.+?)\s+(" + NUM + r")%$", lt)
            om_ = re.match(r"^(?:\d{1,3}\s+)?(Others|Total)\s+(" + NUM + r")%$", lt)
            if om_:
                hm = None
            if hm and not re.fullmatch(r"-?\d+\.\d{2}", hm.group(3)):
                # weights are always printed with 2 decimals; anything else is overlapping text in the PDF
                warn(f"{rec['as_of']} {rec['fund_name']}: weight '{hm.group(3)}%' for '{hm.group(2)}' is unreadable "
                     "in the PDF (overlapping text), stored as null")
                rec["holdings"].append(dict(section=section, rank=int(hm.group(1)), name=_clean(hm.group(2)), weight=None))
                pending_name = []
                continue
            if hm:
                name = _clean(" ".join(pending_name + [hm.group(2)]))
                rec["holdings"].append(dict(section=section, rank=int(hm.group(1)), name=name, weight=_f(hm.group(3))))
                pending_name = []
            elif om_:
                rec["holdings"].append(dict(section=section, rank=None, name=om_.group(1), weight=_f(om_.group(2))))
                if om_.group(1) == "Total":
                    section = None
            elif not re.match(r"^\d{1,2}$", lt) and top > 240:
                pending_name.append(lt)  # a long name wrapped onto the line above its weight
    rec["returns"].pop("_fund_done", None)
    for n in pending_mgr:  # a name with no count line: keep the name, counts unknown
        rec["managers"].append(dict(name=n, equity_funds=None, debt_funds=None, balanced_funds=None))
    rec["as_of"] = rec["as_of"] or rec["nav_date"]
    rec["benchmark"] = _clean(" ".join(bench_parts)) if bench_parts else None

    # --- sectors: right column under 'TOP 10 INDUSTRY SECTOR'
    if has_top:
        y0 = has_top[0]["top"]
        stop = [w["top"] for w in words if w["text"] == "RATING" and w["top"] > y0]
        y1 = min(stop) if stop else 730
        sw = [w for w in words if w["x1"] > split and y0 + 4 < w["top"] < y1 - 2]
        buf = []
        for top, ws in _lines(sw):
            t = _text(ws)
            pm = re.match(r"^(.*?)\s*(" + NUM + r")%$", t)
            if pm:
                name = _clean(" ".join(buf + [pm.group(1)]))
                buf = []
                if name:
                    rec["sectors"].append(dict(sector=name, weight=_f(pm.group(2))))
                elif rec["sectors"]:
                    pass
            elif t:
                buf.append(t)
        if buf and rec["sectors"]:  # name wrapped below its weight: 'Mfg Of Fabric ... &' / '3.88%' / 'Equipt'
            rec["sectors"][-1]["sector"] = _clean(rec["sectors"][-1]["sector"] + " " + " ".join(buf))
    _fix_wrapped_sectors(rec)
    return rec


def _fix_wrapped_sectors(rec):
    """A sector name split around its weight line comes out as 'A &' + weight, then 'Equipt' glued to the next
    name. Re-attach a short trailing fragment that starts the next name in lower or title case."""
    s = rec["sectors"]
    for i in range(len(s) - 1):
        if s[i]["sector"].endswith("&"):
            nxt = s[i + 1]["sector"].split(" ", 1)
            if len(nxt) == 2:
                s[i]["sector"] += " " + nxt[0]
                s[i + 1]["sector"] = nxt[1]


def _title_case(t):
    t = _clean(t)
    if t.isupper():
        t = " ".join(w if re.fullmatch(r"[A-Z]*\d+[A-Z\d]*|P/E|II|III", w) else w.capitalize() for w in t.split())
    return t.replace("Ii", "II")


TICKS = {"\uf0fc", "\u2713", "\u2714", "\uf0fe", "\uf0d6"}


def parse_product_matrix(page):
    """'Products Invested in Various Funds' page -> [{uin, product, funds: [fund label, ...]}].

    Columns are found from the '(UIN: 111L...)' labels; a tick belongs to the nearest column and to the fund
    row whose label is nearest in height. Fund labels that wrap onto two lines are joined first.
    """
    words = page.extract_words()
    uins = [w for w in words if re.fullmatch(r"111[A-Z]\d{3}V\d{1,2}\)?", w["text"]) and w["top"] < page.height * .8]
    if not uins:
        return []
    y_uin = max(w["top"] for w in uins)
    ticks_all = [w for w in words if w["text"] in TICKS]
    cols = []
    for w in uins:
        uin = w["text"].rstrip(")")
        if len(uin) == 9:  # 2019 layout: '111L090V0' with its last digit '1)' on the line below
            tail = next((t for t in words if re.fullmatch(r"\d\)", t["text"]) and w["x0"] - 2 <= t["x0"] <= w["x1"]
                         and 0 < t["top"] - w["top"] < 16), None)
            if not tail:
                continue
            uin += tail["text"][0]
            y_uin = max(y_uin, tail["top"])
        cx = (w["x0"] + w["x1"]) / 2
        near = [(t["x0"] + t["x1"]) / 2 for t in ticks_all if abs((t["x0"] + t["x1"]) / 2 - cx) < 26]
        cols.append(dict(uin=uin, x=sorted(near)[len(near) // 2] if near else cx - 8))  # tick column, else label centre
    # product names: header words above the UIN row, each assigned to the nearest column
    head = [w for w in words if y_uin - 62 < w["top"] < y_uin - 2 and w["x0"] > 70
            and w["text"] not in ("Fund", "Names", "Products", "Invested", "in", "Various", "Funds", "ULIP", "FUNDS*")
            and not re.match(r"^\(?U\s*I|^N:|^\(|^111[A-Z]|^\d\)", w["text"])]
    for c in cols:
        ws = sorted([w for w in head if min(cols, key=lambda k: abs(k["x"] - (w["x0"] + w["x1"]) / 2)) is c],
                    key=lambda w: (round(w["top"]), w["x0"]))
        name = _clean(" ".join(w["text"] for w in ws))
        singles = sum(len(w["text"]) <= 2 for w in ws)
        c["readable"] = bool(ws) and singles <= len(ws) / 3  # rotated header text comes out letter by letter
        c["product"] = name if c["readable"] else f"UIN {c['uin']}"
    body = [w for w in words if w["top"] > y_uin + 6]
    ticks = [w for w in body if w["text"] in TICKS]
    labels = _lines([w for w in body if w["x1"] < cols[0]["x"] - 15 and w["text"] not in TICKS])
    labels = [(t, _text(ws)) for t, ws in labels if _text(ws)[:1].isupper()]  # drops '* footnote' and its wrap
    rows = []
    for t, txt in labels:
        if txt and txt[0].isdigit():
            break  # page footer
        if rows and t - rows[-1]["bottom"] < 11 and not any(abs(k["top"] - rows[-1]["top"]) < 4 for k in ticks):
            rows[-1]["name"] += " " + txt  # wrapped label, and its first line carries no tick of its own
            rows[-1]["bottom"] = t
        else:
            rows.append(dict(name=txt, top=t, bottom=t))
    for r in rows:
        r["mid"] = (r["top"] + r["bottom"]) / 2
    out = {c["uin"]: dict(uin=c["uin"], product=c["product"], name_readable=c["readable"], funds=[]) for c in cols}
    for k in ticks:
        row = min(rows, key=lambda r: abs(r["mid"] - k["top"]), default=None)
        if row is None or abs(row["mid"] - k["top"]) > 9:
            continue
        col = min(cols, key=lambda c: abs(c["x"] - (k["x0"] + k["x1"]) / 2))
        if row["name"] not in out[col["uin"]]["funds"]:
            out[col["uin"]]["funds"].append(_clean(row["name"]))
    matrix_funds = [r["name"] for r in rows]
    return list(out.values()), matrix_funds


def parse_snapshot(page):
    """'Individual Fund Performance - Snapshot' page -> {aum_string: {inception, aum, fund:{1y..si}, bm:{..}}}.

    Rows are keyed by their AUM figure, which also appears on the fund's own page, so 4-year and 5-year
    returns (only given here) join the right fund without fuzzy name matching.
    """
    txt = page.extract_text() or ""
    if "Snapshot" not in txt:
        return {}
    keys = ["1y", "2y", "3y", "4y", "5y", "si"]
    out = {}
    for line in txt.split("\n"):
        m = re.search(r"(\d{2}-[A-Za-z]{3}-\d{2})\s+([\d,]+\.\d{2})\s+(.*)$", line)
        if not m:
            continue
        vals = re.findall(r"(?<![\w(])(-?\d+\.\d+|NA)(?![\w%)])", m.group(3))
        if len(vals) < 12:
            continue
        vals = [None if v == "NA" else float(v) for v in vals[-12:]]
        out[m.group(2)] = dict(inception=_date(m.group(1)), aum_cr=_f(m.group(2)),
                               fund=dict(zip(keys, vals[0::2])), benchmark=dict(zip(keys, vals[1::2])))
    return out


# ---------------------------------------------------------------- one newsletter -> normalized records
SBI_GROUP = re.compile(r"\b(SBI|State Bank of India)\b", re.I)


def fund_key(name):
    """'Equity Pension Fund II' and matrix label 'Equity Pension II' -> 'equity pension ii'."""
    n = re.sub(r"\bfunds?\b", " ", (name or "").lower())
    n = re.sub(r"\bbalance\b", "balanced", n)
    return re.sub(r"[^a-z0-9/]+", " ", n).strip()


CLASS_RULES = (
    "Pure Equity: mandate equity minimum >= 60%.  Hybrid: equity allowed up to >= 20% but minimum < 60%.  "
    "Money Market: money-market-only mandate or 'Money Market' in the fund name.  Debt: any other fund with a "
    "debt mandate.  Other: discontinued-policy funds (a statutory holding fund).  Unclassified: no asset-mix table.")


def classify(rec):
    mix = {a["asset"].lower(): a for a in rec.get("asset_mix") or []}
    name = (rec.get("fund_name") or "").lower()
    if "discontinu" in name:
        return "Other"
    if not mix:
        return "Unclassified"
    eq = next((v for k, v in mix.items() if k.startswith("equity")), None)
    if eq and eq["min"] is not None and eq["min"] >= 60:
        return "Pure Equity"
    if eq and eq["max"] is not None and eq["max"] >= 20:
        return "Hybrid"
    if "money market" in name or set(mix) <= {"money market"}:
        return "Money Market"
    if any("debt" in k or "gsec" in k or "government" in k or "bond" in k for k in mix):
        return "Debt"
    return "Other"


def _checks(rec, warn):
    m, f = rec["month"], rec["fund_name"]
    legacy = rec.get("layout") == "legacy"
    for k in (("launch_date",) if legacy else ("nav", "aum_cr", "launch_date", "benchmark", "risk_profile")):
        if rec.get(k) in (None, ""):
            warn(f"{m} {f}: {k} not found in the PDF, stored as null")
    for side in ("fund", "benchmark"):
        for per, v in (rec["returns"].get(side) or {}).items():
            if v is None and not (side == "benchmark" and (rec.get("benchmark") or "").upper() in ("NA", "")):
                warn(f"{m} {f}: {side} return {per} is NA in the PDF, stored as null")
    acts = [a["actual"] for a in rec["asset_mix"] if a["actual"] is not None]
    if acts and abs(sum(acts) - 100) > 0.15:
        warn(f"{m} {f}: asset-mix actuals add to {sum(acts):.2f}, not 100")
    for a in rec["asset_mix"]:
        if None not in (a["min"], a["max"], a["actual"]) and not (a["min"] - 0.01 <= a["actual"] <= a["max"] + 0.01):
            warn(f"{m} {f}: {a['asset']} at {a['actual']}% is outside its mandate {a['min']}-{a['max']}%")
    for sec in sorted({h["section"] for h in rec["holdings"]}):
        hs = [h for h in rec["holdings"] if h["section"] == sec]
        tot = next((h["weight"] for h in hs if h["name"] == "Total"), None)
        parts = sum(h["weight"] for h in hs if h["name"] != "Total" and h["weight"] is not None)
        if tot is not None and abs(parts - tot) > 0.06:
            warn(f"{m} {f}: {sec} lines add to {parts:.2f}% but the PDF total says {tot:.2f}%")
    if rec["sectors"]:
        st = sum(s["weight"] for s in rec["sectors"])
        if abs(st - 100) > 0.15 and abs(st - sum(acts or [0])) > 0.15:
            warn(f"{m} {f}: sector weights add to {st:.2f}%")
    if rec.get("grand_total_pct") not in (None, 100.0):
        warn(f"{m} {f}: grand total {rec['grand_total_pct']}% is not 100")


def _flags(rec, warn):
    """SBI Group names. Equity in SBI Group companies is a related-party holding: shown with a flag and kept out
    of every derived calculation. SBI Group mutual funds / debt are flagged for information only."""
    out = []
    for h in rec["holdings"]:
        if h["name"] in ("Others", "Total") or not SBI_GROUP.search(h["name"]):
            continue
        if h["section"] == "equity":
            h["flag"] = "sbi_related_party_equity"
            h["exclude_from_calcs"] = True
            out.append(dict(kind="sbi_related_party_equity", name=h["name"], weight=h["weight"],
                            note="SBI Group equity held by an SBI Group insurer: shown, excluded from calculations"))
            warn(f"{rec['month']} {rec['fund_name']}: related-party equity '{h['name']}' {h['weight']}% flagged and excluded")
        else:
            h["flag"] = "sbi_group_mf_or_debt"
            out.append(dict(kind="sbi_group_mf_or_debt", name=h["name"], weight=h["weight"],
                            note="SBI Group mutual fund or debt: informational"))
    return out


def parse_newsletter(path, month=None, url=None, warn=print):
    """A whole ULIP newsletter -> dict(month, as_of, products, funds, source)."""
    import pdfplumber
    funds, products, matrix_funds, snap = [], [], [], {}
    with pdfplumber.open(path) as pdf:
        for i, page in enumerate(pdf.pages):
            try:
                txt = page.extract_text() or ""
                if not products and "UIN" in txt and ("Various Funds" in txt or "ULIP FUNDS" in txt.upper()):
                    pm = parse_product_matrix(page)
                    if pm:
                        products, matrix_funds = pm
                    continue
                if not snap and "Snapshot" in txt:
                    snap = parse_snapshot(page)
                    continue
                r = parse_fund_page(page, warn) if "SFIN" in txt else None
                if r is None and "INVESTMENT STYLE" in txt.upper().replace("  ", " "):
                    r = parse_legacy_page(page, month, warn)
                if r is None and "INVESTMENT" in re.sub(r"(.)\1", r"\1", txt.upper()):
                    r = parse_legacy_page(page, month, warn)  # pages whose text comes out with doubled letters
                for x in (r if isinstance(r, list) else [r] if r else []):
                    x["page"] = i + 1
                    funds.append(x)
            except Exception as e:  # one odd page must not lose the month
                warn(f"{month}: page {i + 1} could not be parsed: {e}")
    as_of = max((f["as_of"] for f in funds if f["as_of"]), default=None)
    month = month or (as_of[:7] if as_of else None)
    in_product = {fund_key(n) for p in products for n in p["funds"]}
    on_matrix = {fund_key(n) for n in matrix_funds}
    seen = set()
    for r in funds:
        r["provider"], r["month"] = "sbi", month
        if r["sfin"] and r["sfin"] in seen:
            warn(f"{month}: SFIN {r['sfin']} appears twice; second copy kept as is")
        seen.add(r["sfin"])
        s = snap.get(f"{r['aum_cr']:,.2f}") if r["aum_cr"] is not None else None
        if s:
            for side in ("fund", "benchmark"):
                for k in ("4y", "5y"):
                    r["returns"].setdefault(side, {})[k] = s[side].get(k)
        r["classification"] = classify(r)
        k = fund_key(r["fund_name"])
        r["products"] = [p["uin"] for p in products if k in {fund_key(n) for n in p["funds"]}]
        r["status"] = ("Open to new business" if k in in_product
                       else "Closed to new business (existing policies only)" if (on_matrix and k in on_matrix) or products
                       else "Unknown (no product table in this issue)")
        n = len(r["managers"])
        for mgr in r["managers"]:
            mgr["attribution"] = "sole manager" if n == 1 else "co-managed; split not disclosed"
        if not r["managers"] and r.get("layout") != "legacy":
            warn(f"{month} {r['fund_name']}: no fund manager listed")
        r["flags"] = _flags(r, warn)
        r["source"] = dict(url=url, page=r.pop("page", None))
        _checks(r, warn)
    if any(r.get("layout") == "legacy" for r in funds):
        warn(f"{month}: older newsletter layout. Per fund it publishes the mandate, actual asset mix, returns and "
             "benchmark only: no holdings, sectors, managers, NAV or per-fund AUM, so those are null for this month")
    for p in products:
        p["sfins"] = [r["sfin"] for r in funds if p["uin"] in r["products"]]
        missing = [n for n in p["funds"] if fund_key(n) not in {fund_key(r["fund_name"]) for r in funds}]
        if missing:
            warn(f"{month}: product {p['uin']} lists funds with no fund page: {missing}")
    return dict(provider="sbi", month=month, as_of=as_of, products=products, funds=funds,
                classification_rules=CLASS_RULES,
                source=dict(url=url, sha256=sha256(path), file=os.path.relpath(path, ROOT)))


# ---------------------------------------------------------------- storage
def save_month(doc, warnings):
    m = doc["month"]
    os.makedirs(month_dir(m), exist_ok=True)
    tmp = os.path.join(month_dir(m), "normalized.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)
    os.replace(tmp, os.path.join(month_dir(m), "normalized.json"))  # never leave a half-written file
    os.makedirs(os.path.join(ROOT, "warnings"), exist_ok=True)
    with open(os.path.join(ROOT, "warnings", f"{m}.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(warnings) + ("\n" if warnings else ""))


def months_on_disk():
    if not os.path.isdir(ROOT):
        return []
    return sorted(d for d in os.listdir(ROOT)
                  if re.fullmatch(r"\d{4}-\d{2}", d) and os.path.exists(os.path.join(ROOT, d, "normalized.json")))


def load_month(month):
    with open(os.path.join(month_dir(month), "normalized.json"), encoding="utf-8") as f:
        return json.load(f)


SCHEMA = """
CREATE TABLE IF NOT EXISTS fund_month (month TEXT, sfin TEXT, fund_name TEXT, as_of TEXT, classification TEXT,
  status TEXT, launch_date TEXT, benchmark TEXT, risk_profile TEXT, nav REAL, nav_date TEXT, aum_cr REAL,
  modified_duration REAL, equity_pct REAL, debt_pct REAL, mm_pct REAL, top10_equity_pct REAL, others_equity_pct REAL,
  n_managers INTEGER, managers TEXT, products TEXT, ret_json TEXT, source_url TEXT, source_page INTEGER,
  sfin_source TEXT, layout TEXT, PRIMARY KEY (month, sfin));
CREATE TABLE IF NOT EXISTS asset_mix (month TEXT, sfin TEXT, asset TEXT, min REAL, max REAL, actual REAL, aum_cr REAL);
CREATE TABLE IF NOT EXISTS returns (month TEXT, sfin TEXT, side TEXT, period TEXT, value REAL);
CREATE TABLE IF NOT EXISTS holdings (month TEXT, sfin TEXT, section TEXT, rank INTEGER, name TEXT, weight REAL,
  flag TEXT, exclude_from_calcs INTEGER);
CREATE TABLE IF NOT EXISTS sectors (month TEXT, sfin TEXT, sector TEXT, weight REAL);
CREATE TABLE IF NOT EXISTS managers (month TEXT, sfin TEXT, name TEXT, equity_funds INTEGER, debt_funds INTEGER,
  balanced_funds INTEGER, attribution TEXT);
CREATE TABLE IF NOT EXISTS products (month TEXT, uin TEXT, product TEXT, sfin TEXT, fund_label TEXT);
CREATE INDEX IF NOT EXISTS ix_h ON holdings(sfin, month);
CREATE INDEX IF NOT EXISTS ix_r ON returns(sfin, month);
"""


def _asset(rec, prefix):
    a = next((x for x in rec["asset_mix"] if x["asset"].lower().startswith(prefix)), None)
    return a["actual"] if a else None


def sfin_by_name(months):
    """fund_key(name) -> SFIN, from every issue that prints SFINs (latest issue wins)."""
    out = {}
    for m in months:
        for r in load_month(m)["funds"]:
            if r.get("sfin"):
                out[fund_key(re.sub(r"\(.*?\)|[#*^]", "", r["fund_name"]))] = r["sfin"]
                out[fund_key(r["fund_name"])] = r["sfin"]
    return out


def person(name):
    """'Mr. Raghavan Mj' and 'Raghavan MJ' -> 'Raghavan MJ': one key per person across layouts."""
    n = re.sub(r"^(Mr|Mrs|Ms|Dr)\.?\s+", "", (name or "").strip(), flags=re.I)
    return " ".join(w.upper() if len(w) <= 2 else w.capitalize() for w in n.split())


def write_month_sql(con, doc, name_map=None, product_names=None):
    """Replace one month in the database. Running it twice gives the same rows (idempotent).

    Issues before 2013 print no SFIN. Such a fund gets the SFIN its exact name carries in later issues
    (sfin_source='matched by name'); with no match it is stored under 'NAME:<name>' and never merged."""
    m = doc["month"]
    for r in doc["funds"]:
        if not r.get("sfin"):
            k = fund_key(re.sub(r"\(.*?\)|[#*^]", "", r["fund_name"]))
            hit = (name_map or {}).get(fund_key(r["fund_name"])) or (name_map or {}).get(k)
            r["sfin"], r["sfin_source"] = (hit, "matched by name") if hit else (f"NAME:{r['fund_name']}", "none")
        else:
            r.setdefault("sfin_source", "printed")
    for t in ("fund_month", "asset_mix", "returns", "holdings", "sectors", "managers", "products"):
        con.execute(f"DELETE FROM {t} WHERE month=?", (m,))
    for r in doc["funds"]:
        eq = [h for h in r["holdings"] if h["section"] == "equity"]
        top10 = sum(h["weight"] or 0 for h in eq if h["rank"] and not h.get("exclude_from_calcs"))
        oth = next((h["weight"] for h in eq if h["name"] == "Others"), None)
        con.execute("INSERT OR REPLACE INTO fund_month VALUES (" + ",".join("?" * 26) + ")", (
            m, r["sfin"], r["fund_name"], r["as_of"], r["classification"], r["status"], r["launch_date"],
            r["benchmark"], r["risk_profile"], r["nav"], r["nav_date"], r["aum_cr"], r["modified_duration"],
            _asset(r, "equity"), _asset(r, "debt"), _asset(r, "money"), top10 if eq else None, oth,
            len(r["managers"]), " | ".join(person(x["name"]) for x in r["managers"]), ",".join(r["products"]),
            json.dumps(r["returns"]), (r.get("source") or {}).get("url"), (r.get("source") or {}).get("page"),
            r.get("sfin_source"), r.get("layout", "fund page")))
        con.executemany("INSERT INTO asset_mix VALUES (?,?,?,?,?,?,?)",
                        [(m, r["sfin"], a["asset"], a["min"], a["max"], a["actual"], a["aum_cr"]) for a in r["asset_mix"]])
        con.executemany("INSERT INTO returns VALUES (?,?,?,?,?)",
                        [(m, r["sfin"], side, k, v) for side, d in r["returns"].items() for k, v in d.items()])
        con.executemany("INSERT INTO holdings VALUES (?,?,?,?,?,?,?,?)",
                        [(m, r["sfin"], h["section"], h["rank"], h["name"], h["weight"], h.get("flag"),
                          int(bool(h.get("exclude_from_calcs")))) for h in r["holdings"]])
        con.executemany("INSERT INTO sectors VALUES (?,?,?,?)",
                        [(m, r["sfin"], s["sector"], s["weight"]) for s in r["sectors"]])
        con.executemany("INSERT INTO managers VALUES (?,?,?,?,?,?,?)",
                        [(m, r["sfin"], person(x["name"]), x["equity_funds"], x["debt_funds"], x["balanced_funds"],
                          x.get("attribution")) for x in r["managers"]])
    for p in doc["products"]:
        if not p.get("name_readable", True) and (product_names or {}).get(p["uin"]):
            p = dict(p, product=product_names[p["uin"]])
        con.executemany("INSERT INTO products VALUES (?,?,?,?,?)",
                        [(m, p["uin"], p["product"], s, None) for s in p.get("sfins") or []] or
                        [(m, p["uin"], p["product"], None, None)])


def db_path():
    return os.path.join(ROOT, "timeseries.sqlite")


def rebuild_sql(months=None):
    import sqlite3
    con = sqlite3.connect(db_path())
    try:
        con.executescript(SCHEMA)
        names = sfin_by_name(months_on_disk())
        pnames = {}
        for m in months_on_disk():  # latest readable name per UIN, for issues where the header is rotated
            for p in load_month(m)["products"]:
                if p.get("name_readable", True) and not p["product"].startswith("UIN "):
                    pnames[p["uin"]] = p["product"]
        for m in months or months_on_disk():
            write_month_sql(con, load_month(m), names, pnames)
        con.commit()
    finally:
        con.close()


def process_month(month, url, log=print, force=False):
    """Fetch (if needed) and parse one month. Skips the parse when the PDF hash has not changed."""
    path = fetch(month, url, log=log)
    if not path:
        return None
    out = os.path.join(month_dir(month), "normalized.json")
    h = sha256(path)
    if os.path.exists(out) and not force:
        try:
            if load_month(month)["source"]["sha256"] == h:
                return "unchanged"
        except Exception:
            pass
    warns = []
    doc = parse_newsletter(path, month=month, url=url, warn=warns.append)
    if doc["month"] != month:
        warns.append(f"{month}: the file name says {month} but the PDF is as on {doc['as_of']}; filed under {month}")
        doc["month"] = month
        for r in doc["funds"]:
            r["month"] = month
    if not doc["funds"]:
        warns.append(f"{month}: no fund pages could be read (older layout?)")
    save_month(doc, warns)
    log(f"{month}: {len(doc['funds'])} funds, {len(doc['products'])} products, {len(warns)} warnings")
    return "parsed"


# ---------------------------------------------------------------- legacy layout (2010 to about 2015)
RISK_WORDS = r"(?:Low|Medium|High|Moderate|Very|to|-)"


def _legacy_text(page):
    t = page.dedupe_chars().extract_text() or ""
    return _clean_keep_lines(t.replace("\u2010", "-").replace("\u2013", "-").replace("\u2212", "-"))


def _clean_keep_lines(t):
    for k, v in CID.items():
        t = t.replace(k, v)
    return "\n".join(re.sub(r"[ \t]+", " ", x).strip() for x in t.split("\n"))


def parse_legacy_page(page, month, warn):
    """'INVESTMENT STYLE & FUND PERFORMANCE' pages: mandate, actual mix, returns. No holdings or managers were
    published in this layout, so those stay empty (not missing data: the issue never had them)."""
    t = _legacy_text(page)
    if "INVESTMENT STYLE" not in t.upper() or "FUND PERFORMANCE" not in t.upper():
        return None
    ls = t.split("\n")
    starts = []  # a fund starts at its title line, the name its 'Assets of <name>' row repeats
    for k, x in enumerate(ls):
        m = re.match(r"^Assets of (.+?)\s*(?:\(In %\)|Minimum|$)", x)
        j = next((j for j in range(k - 1, starts[-1] if starts else -1, -1) if m and ls[j].replace(" ", "") == m.group(1).replace(" ", "")), None)
        if j is not None:
            starts.append(j)
    if len(starts) < 2:
        r = _parse_legacy_text(t, month, warn)
        return [r] if r else None
    head = ls[:starts[0]]  # month + page banner, shared by every fund on the page
    out = [_parse_legacy_text("\n".join(head + ls[a:b]), month, warn)
           for a, b in zip(starts, starts[1:] + [len(ls)])]
    return [r for r in out if r] or None


def _parse_legacy_text(t, month, warn):
    lines = [x for x in t.split("\n") if x]
    title = None
    for x in lines[1:6]:
        if re.search(r"INVESTMENT STYLE|^SFIN|^\w+,\s*\d{4}$|^[A-Z][a-z]+,\d{4}", x):
            continue
        title = re.sub(r"[#*^]+$", "", x).strip()
        break
    if not title or title.upper().startswith("FUND PERFORMANCE"):
        if title and "RGF" in title:
            title = title.split("-", 1)[-1].strip()
        else:
            return None
    sm = re.search(r"SFIN\s*-?\s*(ULIF[\w/-]+)", t.replace(" ", "") if False else t)
    sfin = re.sub(r"\s+", "", sm.group(1)) if sm else None
    rec = dict(sfin=sfin, fund_name=_title_case(title), as_of=None, asset_mix=[], managers=[], returns={},
               holdings=[], sectors=[], money_market_pct=None, grand_total_pct=None, aum_cr=None, launch_date=None,
               benchmark=None, risk_profile=None, nav=None, nav_date=None, modified_duration=None, objective=None,
               layout="legacy")
    om = re.search(r"INVESTMENT STYLE\s*(.+?)(?:Actual Asset Mix|Assets of|$)", t, re.S)
    rec["objective"] = _clean(om.group(1)) if om else None
    risks = []
    for k, x in enumerate(lines):
        # mandate limits are whole numbers ('80% 100%'); a returns row has decimals and never matches
        m = re.match(r"^([A-Za-z&/ ,().-]+?)\s+(\d+)%?\s+(\d+)%?\s+((?:" + RISK_WORDS + r"\s*)*)"
                     r"(-?\d+\.\d+)%?$", x)
        if m and not re.match(r"^(Returns|Benchmark|Total)", x) and \
                _clean(m.group(1)) not in {a["asset"] for a in rec["asset_mix"]}:
            rec["asset_mix"].append(dict(asset=_clean(m.group(1)), min=_f(m.group(2)), max=_f(m.group(3)),
                                         actual=_f(m.group(5)), aum_cr=None))
            r = m.group(4).strip()
            if r.endswith("to") and k + 1 < len(lines) and re.match(r"^(Low|Medium|High)\b", lines[k + 1]):
                r += " " + lines[k + 1].split()[0]  # 'Low to' / 'Medium' wraps onto the next line
            if r:
                risks.append(r)
            continue
        m = re.match(r"^([A-Za-z&/ ,().-]+?)\s+(\d+)%\s+(\d+)%\s*((?:" + RISK_WORDS + r"\s*)*)$", x)
        if m and _clean(m.group(1)) not in {a["asset"] for a in rec["asset_mix"]}:
            # 2010-11 issues print only the band; no actual allocation was published, so it stays null
            rec["asset_mix"].append(dict(asset=_clean(m.group(1)), min=_f(m.group(2)), max=_f(m.group(3)),
                                         actual=None, aum_cr=None))
            r = m.group(4).strip()
            if not r and k + 1 < len(lines) and re.fullmatch(r"(Low|Medium|High)( to)?", lines[k + 1]):
                r = lines[k + 1]
            if r.endswith("to") and k + 1 < len(lines):
                w = re.search(r"\b(Low|Medium|High)$", lines[k + 1])  # 'Low to' ... next row ends 'Medium'
                r += " " + w.group(1) if w else ""
            if r:
                risks.append(r)
    if risks:
        rec["risk_profile"] = risks[0]
    # returns block
    i = next((k for k, x in enumerate(lines) if x.startswith("Returns")), None)
    if i is not None:
        block = " ".join(lines[max(0, i - 2):i + 3])
        has_from, has_si = bool(re.search(r"\bFrom\b", block)), "Inception" in block
        vals_lines = []
        for x in lines[i + 1:i + 9]:
            if x.startswith("*") or x.lower().startswith("past"):
                break
            vals_lines.append(x)
        rows, buf = [], ""
        for x in vals_lines:
            nums = re.findall(r"(-?\d+\.\d+%|NA|N\.A\.)", x)
            label = re.sub(r"(-?\d+\.\d+%|NA|N\.A\.)", "", x).strip()
            if nums:
                rows.append(((buf + " " + label).strip(), nums))
                buf = ""
            else:
                buf = (buf + " " + x).strip()
        for label, nums in rows[:2]:
            vals = [None if v.startswith("N") else _f(v) for v in nums]
            # columns are FY-to-date, then 1..k years, then since inception; a young fund prints fewer years,
            # so the count of figures on its own row decides k
            k = len(vals) - has_from - has_si
            keys = (["fytd"] if has_from else []) + [f"{n}y" for n in range(1, k + 1)] + (["si"] if has_si else [])
            if k < 0 or k > 10 or len(vals) != len(keys):
                warn(f"{month} {rec['fund_name']}: {len(vals)} return figures for {len(keys)} periods; not stored")
                continue
            side = "benchmark" if label.lower().startswith("benchmark") else "fund"
            rec["returns"][side] = dict(zip(keys, vals))
            if side == "benchmark":
                b = re.sub(r"^Benchmark\s*-?\s*", "", label).strip(" -")
                rec["benchmark"] = b or None
        if "benchmark" not in rec["returns"] and any(r[0].lower().startswith("benchmark") for r in rows) is False:
            rec["benchmark"] = rec["benchmark"] or ("NA" if "Benchmark" in t and "NA" in t else None)
    im = re.search(r"Since Inception\s*\(?\s*(\d{1,2}\s*[A-Za-z]{3}\s*'?\d{2,4})\s*\)?", " ".join(lines))
    im = im or re.search(r"\((\d{1,2}\s+[A-Za-z]{3}\s+\d{2,4})\)", t)
    us = re.search(r"\(([A-Z][a-z]{2})\s+(\d{1,2}),\s*(\d{4})\)", t)  # '(Jan 10, 2005)'
    if us and not im:
        rec["launch_date"] = _date(f"{us.group(2)} {us.group(1)} {us.group(3)}")
    if im:
        rec["launch_date"] = _date(re.sub(r"'", "", im.group(1)).replace("  ", " ").replace(" ", "-", 2).replace("-", " ")) \
            or _date(re.sub(r"\s+", "-", im.group(1).strip()))
    return rec
