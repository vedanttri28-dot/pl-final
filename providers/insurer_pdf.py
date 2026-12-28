"""Life insurers' monthly fund factsheets (PDF) -> the SEBI-style workbook every other house is read from.

Insurers print only their largest shares by name, then one 'Others' line, so these are PART of each book. Nothing is filled in:
the named shares are kept, the printed equity total is kept, and the gap between them stays visible as 'not itemised'.
A fund is dropped (and named) when its named shares and 'Others' do not add up to the equity it prints.

    books = read("bajajlife", pdf_bytes)     # ([fund dict], [what was left out and why])
    workbook("bajajlife", funds, "2026-11")  # bytes for inbox/<house>/
"""
from __future__ import annotations

import io
import os
import re
from collections import Counter
from functools import lru_cache

SFIN = re.compile(r"\bUL[A-Z]{2}-?\d{3,6}[-\w/.]{8,16}\w{4,}-?(?:II)?\d{3}\b")
RENAMED = {"future retail": "INE752P01024", "reliance nippon life assets management": "NAM-INDIA", "gujarat gas company": "INE844O01030", "mazgaon dock": "MAZDOCK", "irfc": "IRFC", "ease trip planners": "EASEMYTRIP",
           "welspun india": "WELSPUNLIV", "welspun corp": "WELCORP", "hci technologies": "HCLTECH", "jupiter hospitals": "JLHL", "bse": "BSE", "sona blw precision forging": "SONACOMS",
           "galaxy surfactant": "GALAXYSURF", "spandana sphoorty": "SPANDANA", "dr reddy laboratories": "DRREDDY", "fedral bank": "FEDERALBNK", "jsw steels": "JSWSTEEL", "development credit bank": "DCBBANK", "apollo hospitals ent": "APOLLOHOSP", "larsen & toubro infotech": "LTM", "hdfc standard life insurance company": "HDFCLIFE",
           "motherson sumi systems": "MOTHERSON", "manganese ore india": "MOIL", "amara raja batteries": "ARE&M", "nippon life india asset mana": "NAM-INDIA", "tvs motors": "TVSMOTOR",
           "mahindra & mahindra fin. serv": "M&MFIN", "glaxosmithkline pharma": "GLAXO", "minda industries": "UNOMINDA", "rural electrification corp": "RECLTD", "epll": "EPL",
           "bajaj holdings & invst": "BAJAJHLDNG", "coromandel fertilizers": "COROMANDEL", "interglobe eviation": "INDIGO", "mahindra and mahindra": "M&M", "mahindra and mahindra ltds": "M&M",
           "garden reach shipb uilders engineers": "GRSE", "tml commercial vehicles": "TMCV", "skf india industrial": "SKFINDUS",
           "ltimindtree": "LTM", "macrotech developers": "LODHA", "ami organics": "ACUTAAS", "schloss bangalore": "THELEELA", "gmr airports infrastructure": "GMRAIRPORT", "affle (india)": "AFFLE",
           "astral poly technik": "ASTRAL", "sbi cards and payments services": "SBICARD", "prince pipes": "PRINCEPIPE",
           "bajaj holdings and investments": "BAJAJHLDNG", "mahindra n mahindra financial services": "M&MFIN", "bharat forge limited fv 2": "BHARATFORG", "hdb financial services": "HDBFS",
           "westlife foodworld": "WESTLIFE", "clean science technologies": "CLEAN", "apollo hospitals enterprises": "APOLLOHOSP", "sun pharmaceuticals": "SUNPHARMA", "sun pharmaceuticals industries": "SUNPHARMA", "rural electrification corporation": "RECLTD",
           "jindal steel & power": "JINDALSTEL", "jindal steel and power": "JINDALSTEL",
           "housing development finance corp bank": "HDFCBANK", "titan industries": "TITAN", "infosys technologies": "INFY", "zomato": "ETERNAL", "jk cements": "JKCEMENT", "idfc bank": "IDFCFIRSTB",
           "cholamadalam investment & finance co": "CHOLAFIN", "nhpc": "NHPC", "nhpcltd": "NHPC", "fine organics": "FINEORG", "clean science technologies": "CLEAN",
           "sterling and wilson solar": "SWSOLAR", "international gemmological institute (india)": "IGIL", "mahindra n mahindra financial services": "M&MFIN",
           "nippon life india assets management": "NAM-INDIA", "sumitomo chemicals": "SUMICHEM", "garden reach shipbuilders engineers": "GRSE",
           "bectors foods specialities": "BECTORFOOD", "archean chemicals": "ACI", "sun pharmaceutical inds": "SUNPHARMA", "tata global beverages": "TATACONSUM",
           "pvr": "PVRINOX", "shriram transport finance co": "SHRIRAMFIN", "gmr infrastructure": "GMRAIRPORT", "ongc": "ONGC", "shree cements": "SHREECEM", "dr lal pathlab": "LALPATHLAB",
           "sequent scientific": "VIYASH", "pcbl": "PCBL", "techno electric and engg. co": "TECHNOE", "navin fluorine": "NAVINFLUOR", "adani ports": "ADANIPORTS"}           # old or misspelt names, as insurers print them
ROW = re.compile(r"^(.+?)\s+(\d{1,3}\.\d{1,2})\s?%?$")


def _canara(text):
    """'BISWARUP MOHAPATRA ... Equity- 13 Debt- 0', 'RUHI PABARI ... Equity- 0 Debt- 6': who runs equity, by the counts printed in the same order."""
    names = [n for n in re.findall(r"(?m)^([A-Z]{3,} [A-Z]{3,})(?= Number| *\r?$)", text) if not re.search(r"FUND|BENCH|INSTRUMENT|EQUITY|DEBT|INDUSTRY|MARKET|SECURIT|RELATED|PROFILE|MATURITY|OTHERS", n)]
    counts = re.findall(r"Equity- ?(\d+) Debt", text)
    return ", ".join(n.title() for n, c in zip(names, counts) if int(c)) if len(names) == len(counts) else None


# head: the caption over the holdings column; name: the fund's name in the page's text, or size: the smallest type its title is set in; who: the equity manager; asof: the date
LAYOUT = {
    "bajajlife": dict(head=("Company/Issuer", "(%)"), size=11,
                      who=r"Fund Manager Name:? +([A-Z][a-z]+ [A-Z][a-z]+)", bench=r"Benchmark (?!Name)(.+)", asof=r"NAV as on (\d+-\w+-\d{4})"),
    "hdfclife": dict(head=("Equity", "Fund", "%"), name=r"^(.+?) as on ", who=r"(?m)M[rs]+\.? ([A-Z][a-z]+ [A-Z][a-z]+) (?!0 )\d+ ", bench=r"(?m)^#(.+)$",
                     asof=r"as on (\w+ \d+, \d{4})"),
    "axismaxlife": dict(head=("Security", "AUM"), name=r"^(.+)", who=r"Fund Managers?: Equity ?[-–] ?([A-Z][a-z]+ [A-Z][a-z]+)",
                        bench=r"Benchmark ?[-–] ?(.+)", asof=r"(\d+-\w{3}-\d\d)\b", total=r"Equities .*?(\d+\.\d+)%\s*$"),
    "pnbmetlife": dict(head=("Security", "(%)"), size=15, who=r"([A-Z][a-z]+ [A-Z][a-z]+) Equity ?- ?[1-9]",
                       bench=r"\*Benchmark is (.+)", asof=r"(?m)^(\w+ \d+, \d{4})$"),
    "kotaklife": dict(head=("Holdings", "Fund"), size=12, who=r"Equity ?: ?([A-Z][a-z]+ [A-Z][a-z]+)",
                      bench=r"Equity - [\d.]+% \(([^)]+)\)", asof=r"AS ON (\d+)\w\w (\w+ \d{4})"),
    "avivalife": dict(head=("Security", "(%)"), name=r"^\w+ Unit Linked\n(.+)", who=r"Fund Manager: ([A-Z][a-z]+ [A-Z][a-z]+(?:, [A-Z][a-z]+ [A-Z][a-z]+)*)",
                      bench=r"weightages? on (.+)", asof=r"NAV as on (\w+ \d+), ?(\d{4})"),
    "bhartiaxa": dict(head=("Security", "Fund"), pad=.11, name=r"^(.+)\nSFIN", who=r"Name of Fund Manager ?- ?(?:Debt: .+? Equity: )?([A-Z]\w+ [A-Z][a-z]+)(?: Co Fund Manager: ([A-Z]\w+ [A-Z][a-z]+))?", bench=r"Benchmark: ?(.+?),\*Inception",
                      month=r"(?i)Equity Roundup\W+(\w+ \d{4})"),
    "generali": dict(title=True, head=("SECURITIES", "HOLDINGS"), pad=.014, name=r"(?m)^(GENERALI CENTRAL .+?) SFIN", who=r"([A-Z][a-z]+ [A-Z][a-z]+) [1-9]\d* (?:-|\d+) (?:-|\d+)\b", bench=r"Benchmark ?: ?(.+)",
                     asof=r"PORTFOLIO AS ON (\d+-\w{3}-\d{4})"),
    "canarahsbc": dict(text=r"(?m)^(?=EQUITY \d)", name=r"The SFIN for (.+?) is\b", who=_canara, bench=r"(?m)^BENCHMARK: ?(.+?)\r?$", asof=r"TOP 10 HOLDINGS AS ON (\d+)\w\w (\w+ \d{4})"),
}


def find_name(L, text):
    m = re.search(L["name"], text)
    if m and L.get("title"):  # 'GENERALI CENTRAL APEX FUND'
        return re.sub(r"\b(Ii|Bse|Psu)\b", lambda x: x[0].upper(), m[1].title()).replace("Generali Central ", "")
    return m[1] if m else ""


def _words(page):
    return page.extract_words(extra_attrs=["size"], y_tolerance=1.5)


def _column(ws, width, first, last, between=None, pad=.035):
    """Lines of the column under the caption '<first> ... <last>', so the charts and tables beside it never mix in.
    between: a word that must stand between them (HDFC Life has 'Equity Fund ... Hybrid Fund' higher up)."""
    for a in (w for w in ws if w["text"] == first):
        b = next((w for w in ws if abs(w["top"] - a["top"]) < 3 and a["x1"] + 40 < w["x0"] < a["x0"] + .5 * width and w["text"] == last), None)
        if b and (not between or any(abs(w["top"] - a["top"]) < 3 and a["x1"] < w["x0"] < b["x0"] and w["text"] == between for w in ws)):
            lines = []
            for w in sorted((w for w in ws if w["top"] > a["top"] - 2 and w["x0"] > a["x0"] - 6 and w["x1"] < b["x1"] + pad * width), key=lambda w: w["top"]):
                if not lines or w["top"] - lines[-1][0]["top"] > 1.8:
                    lines.append([])
                lines[-1].append(w)
            return [" ".join(w["text"] for w in sorted(l, key=lambda w: w["x0"])) for l in lines]
    return []


def _holdings(lines, on=False):
    """([(company, weight)], equity total or None, others or None, whether the list ended) from the column's lines."""
    rows, total, others = [], None, None
    for t in lines:
        if re.match(r"(?i)^(money market|g-?sec|government|goverment|corporate|debt\b|deposits|grand|top 10|mmi|nca|portfolio total|cash)", t):
            if on:
                return rows, total, others, True
            continue
        m = ROW.match(re.sub(r"(\.\d\d%)\d+%$", r"\1", t))         # Generali: a chart label printed over a weight
        if re.match(r"(?i)^(equity|equities|security name|holdings)\b", t) and (not m or re.fullmatch(r"(?i)equity|equities( \(AT 1 Bond\))?", m[1])):
            on, total = True, float(m[2]) if m else total
            continue
        if not on or not m:
            continue
        if re.match(r"(?i)^others?$", m[1]):
            others = float(m[2])
        elif re.match(r"(?i)^total$", m[1]):
            return rows, float(m[2]) if total is None else total, others, True
        else:
            rows.append((m[1].strip(" *#^"), float(m[2])))
            continue
        if total is not None:
            return rows, total, others, True
    return rows, total, others, False


@lru_cache(1)
def _old_names():
    import pandas as pd
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "old_names.csv")
    return pd.read_csv(p, dtype=str).set_index("name")["isin"].to_dict() if os.path.exists(p) else {}


def _old_name(name):
    """A company merged or renamed since (HDFC, Escorts), by the name the fund houses' sheets printed beside its ISIN (scripts/old_names.py)."""
    from providers.sbi_holdings import key
    if re.search(r"(?i)partly paid|pref|warrant|rights", name):
        return None
    n = re.sub(r"(?i)\s+fv \d+$", "", name)                     # 'Cipla Limited Fv 2'
    return next((i for x in (n, re.sub(r"(?i) n ", " and ", n)) if (i := _old_names().get(key(x)))), None)


def _isin(name):
    from providers import upload as U
    if (m := re.match(r"(3[4-9]|4\d) (?=[A-Z])(.+)", name)):         # ABSL Insurance: the page number printed before a page's first row
        return _isin(m[2])
    old = RENAMED.get(re.sub(r"(?i)[\s.]*(ltd|limited)[\s.]*$", "", name).lower())
    code = (old if old.startswith("INE") else U._isins().get(old)) if old else U._isin(name)
    if code := code or _old_name(name):
        return code
    if len(name) < 34:
        return None
    import mandates as M                                          # PNB MetLife cuts long names: 'MULTI COMMODITY EXCHANGE OF INDIA LIMIT'
    k = M.norm(re.sub(r"\s+\S{1,6}$", "", name))
    hits = {v for n, v in U._isins().items() if len(k) > 14 and n.startswith(k)}
    return hits.pop() if len(hits) == 1 else None


def read(house, data):
    """([dict(fund, sfin, manager, benchmark, as_of, total, others, rows [(company, isin, weight)])], [left out])."""
    import pandas as pd
    import pdfplumber
    if house in FULL:
        return FULL[house](data)
    L, out, left, seen, month = LAYOUT[house], [], [], {}, None
    with pdfplumber.open(io.BytesIO(data)) as doc:
        for n, page in enumerate(doc.pages):
            text = page.extract_text() or ""
            if "text" in L:                                       # Canara: only the plain text layer keeps the list in order
                text = _plain(data)[n]
            if "month" in L and not month and re.search(L["month"], text):
                month = pd.to_datetime(re.search(L["month"], text)[1], errors="coerce") + pd.offsets.MonthEnd(0)
            codes = set(SFIN.findall(text))
            if len(codes) != 1:                                   # a summary page lists many funds
                page.close()
                continue
            ws = _words(page)
            lines = re.split(L["text"], text)[-1].splitlines() if "text" in L else _column(ws, page.width, *L["head"], pad=L.get("pad", .035))
            rows, total, others, ended = _holdings(lines)
            mark = [i for i, t in enumerate(lines) if re.match(r"EQUITY \d|Others \d", t)]
            unread = [t for t in lines[mark[0] + 1:mark[-1]] if not ROW.match(t) and "%" not in t] if house == "generali" and len(mark) > 1 else []
            if rows and not ended and n + 1 < len(doc.pages) and not SFIN.search(doc.pages[n + 1].extract_text() or ""):   # Bajaj: a long list runs on to the next page
                more, _, others, _ = _holdings(_column(_words(doc.pages[n + 1]), page.width, *L["head"]), on=True)
                rows += more
            title = " ".join(w["text"] for w in ws if w["size"] >= L["size"]) if "size" in L else find_name(L, text)
            title = re.sub(r"\s*\((Open|Closed)\b.*$|^(INDIVIDUAL|GROUP) FUND (?=\w)|\b(INDIVIDUAL|GROUP) FUND$|Bajaj Life Insurance Limited", "", re.sub(r"\s+", " ", title)).strip()
            page.close()
            if not rows:                                          # a debt or cash fund
                continue
            find = lambda k: L[k](text) if callable(L.get(k)) else next(((", " if k == "who" else " ").join(g for g in m.groups() if g).strip() for m in [re.search(L[k], text)] if m), None) if k in L else None
            fund, sfin, when = title, codes.pop(), month if "month" in L else pd.to_datetime(find("asof"), errors="coerce", dayfirst=True)
            if total is None and "total" in L:
                m = re.search(L["total"], text, re.M)
                total = float(m[1]) if m else None
            named = sum(w for _, w in rows)
            if unread and others is not None and 0 < total - named - others < 5 * len(unread):      # a chart is printed over these weights: named here, never guessed
                left.append(f"{fund}: weight not readable for {', '.join(unread)}; {total - named - others:.2f}% left in 'not itemised'")
                others = total - named
            if not fund or pd.isna(when):
                left.append(f"{sfin}: no fund name or date on its page")
            elif sfin in seen:
                left.append(f"{fund}: {sfin} is already {seen[sfin]}'s")
            elif total is None or any("%" in c for c, _ in rows) or named > total + .15 or (others is None and "total" not in L and total - named > .15) or (others is not None and abs(named + others - total) > .15 + .05 * len(rows) * (house in ("pnbmetlife", "canarahsbc"))):     # shares printed to 0.1
                left.append(f"{fund}: " + "".join(f"[{c}] " for c, _ in rows if "%" in c)[:90] + f"named {named:.2f}% + others {others} is not the printed equity of {total}")
            else:
                seen[sfin] = fund
                known = [(n, _isin(n), w) for n, w in rows]
                twice = {i for i, c in Counter(i for _, i, _ in known if i).items() if c > 1}
                left += [f"{fund}: {n} {w}% has no ISIN on file, left in 'not itemised'" for n, i, w in known if not i or i in twice]
                out.append(dict(fund=fund, sfin=sfin, manager=find("who"), benchmark=find("bench"), as_of=when, total=total,
                                rows=[r for r in known if r[1] and r[1] not in twice]))
    return out, left


def _plain(data):
    import pypdfium2
    doc = pypdfium2.PdfDocument(data)
    try:
        return [doc[i].get_textpage().get_text_range() for i in range(len(doc))]
    finally:
        doc.close()


def _split(page, cuts, top=0, foot=0):
    """The page's lines, column by column: [text]. cuts: where each column starts."""
    ws, out = [w for w in _words(page) if top < w["top"] < page.height - foot], []
    for a, b in zip(cuts, [*cuts[1:], page.width]):
        lines = []
        for w in sorted((w for w in ws if a <= w["x0"] < b), key=lambda w: w["top"]):
            if not lines or w["top"] - lines[-1][0]["top"] > 1.8:
                lines.append([])
            lines[-1].append(w)
        out += [" ".join(w["text"] for w in sorted(l, key=lambda w: w["x0"])) for l in lines]
    return out


def _key(t):
    return re.sub(r"[^a-z0-9]", "", t.lower())


def _full(funds):
    """Funds whose every share is printed -> the same shape as read(). funds: dicts with total and pairs [(company, weight)]."""
    out, left = [], []
    for f in funds:
        pairs, total = f.pop("pairs"), f["total"]
        if not pairs or not total:
            if pairs:
                left.append(f"{f['fund']}: no equity total could be read")
            continue
        named = sum(w for _, w in pairs)
        if abs(named - total) > .02 + .006 * len(pairs):             # every weight is rounded to 0.01
            left.append(f"{f['fund']}: its shares add up to {named:.2f}%, not the printed equity of {total}")
            continue
        known = [(n, _isin(n), w) for n, w in pairs]
        twice = {i for i, c in Counter(i for _, i, _ in known if i).items() if c > 1}
        left += [f"{f['fund']}: {n} {w}% has no ISIN on file, left in 'not itemised'" for n, i, w in known if not i or i in twice]
        units = sum(w for n, i, w in known if not i and re.search(r"(?i)\betf\b|mutual fund|exchange traded", n))                # IndiaFirst's bank ETFs
        out.append(dict(f, rows=[r for r in known if r[1] and r[1] not in twice], units=round(units, 2)))
    return out, left


def absli(data):
    """Aditya Birla Sun Life Insurance: a page a fund (SFIN, managers, benchmark), then an annexure with every holding, three columns a page."""
    import pandas as pd
    import pdfplumber
    funds, cur, section, held = {}, None, None, ""
    with pdfplumber.open(io.BytesIO(data)) as doc:
        for page, text in zip(doc.pages, _plain(data)):
            m = re.search(r"(?m)^(.+?) SFIN No\.\s*(UL\S+)", text)
            if m:
                who = re.search(r"FUND MANAGER: ?(.+)", text)
                names = re.findall(r"(?:M[rs]+\.? )?\b([A-Z][\w']+(?: [A-Z][\w']+)+) ?(\([^)]*\)|[–-] ?\w+)?", who[1]) if who else []
                when, bench = re.search(r"NAV as on (\d+)\w\w (\w+ \d{4})", text), re.search(r"BENCHMARK: ?(.+)", text)
                funds[_key(m[1])] = dict(fund=m[1].strip(), sfin=m[2], manager=", ".join(n for n, r in names if "Equity" in r or not re.search("Debt|Fixed", r)) or None,
                                         benchmark=bench[1].strip() if bench else None, as_of=pd.to_datetime(" ".join(when.groups()), dayfirst=True) if when else None, total=None, pairs=[])
            elif text.startswith("Annexure as on"):
                for t in _split(page, (0, 208, 396), top=45, foot=60):
                    row = ROW.match(t)
                    if not row:
                        hit = next((k for k in (_key(held + t), _key(t)) if k in funds), None)
                        if hit:
                            cur, section, held = funds[hit], None, ""
                        else:
                            held = "" if "adityabirla" in t else t       # a name that runs over two lines
                        continue
                    name, held = (held + " " + row[1]).strip(), ""
                    if re.match(r"(?i)^(equity|government securities|corporate debt|MMI, Deposits)", row[1]):
                        section = row[1].lower()
                        if cur and section == "equity":
                            cur["total"] = float(row[2])
                        elif section.startswith("mmi"):
                            cur = None                                   # a fund's last section: what follows needs its own heading
                    elif cur and section == "equity":
                        cur["pairs"].append((name, float(row[2])))
            page.close()
    return _full(funds.values())


def indiafirst(data):
    """IndiaFirst Life: a page a fund with its largest shares, and 'Annexure 1' with the rest of them, two columns a page."""
    import pandas as pd
    import pdfplumber
    funds, cur, annex, held = {}, None, False, ""
    with pdfplumber.open(io.BytesIO(data)) as doc:
        for page in doc.pages:
            text = page.extract_text() or ""
            m = re.search(r"^(.+?) \(SFIN: ?(UL\w+)\)", text)
            if m:
                rows, total = [], None
                for t in _column(sorted(_words(page), key=lambda w: w["top"]), page.width, "Nature", "Percentage", pad=.05):
                    row = ROW.match(t)
                    if row and re.match(r"Total . Equity", t):
                        total = float(row[2])
                        break
                    if row and not re.match(r"(?i)others\b", t):
                        rows.append((row[1].strip(), float(row[2])))
                sheet = re.search(r"Fact Sheet for ([A-Z][a-z]+ \d{4})", text)      # Dec 2025: one page lacks the exact date
                when = re.search(r"based on portfolio as on (\d\d)\.(\d\d)\.(\d{4})", text)
                who = [n for n, e, b in re.findall(r"([A-Z][a-z]+ [A-Z][a-z]+) Equity - ?(\d+), Debt - ?\d+, Balanced - ?(\d+)", text) if int(e)]
                bench = re.search(r"\*Benchmark \(?(.+?)\)?$", text, re.M)
                funds[_key(m[1])] = dict(fund=m[1].strip(), sfin=m[2], manager=", ".join(dict.fromkeys(who)) or None, benchmark=bench[1] if bench else None,
                                         as_of=pd.Timestamp(int(when[3]), int(when[2]), int(when[1])) if when else sheet and pd.to_datetime(sheet[1]) + pd.offsets.MonthEnd(0), total=total, pairs=rows)
            elif re.match(r"Annexure\b", text):
                for t in _split(page, (0, 300)):
                    row, head = ROW.match(t), re.sub(r"\s*\(Continued\)$", "", t)
                    if not row:
                        cur = funds.get(_key(held + head)) or funds.get(_key(head)) or (None if re.search(r"(?i)\bfund\b", head) else cur)
                        held = head if not re.match(r"(?i)security name|equity\b", head) else ""
                    elif re.match(r"(?i)^total\b", row[1]):
                        cur = None
                    elif cur is not None:
                        cur["pairs"].append((row[1].strip(), float(row[2])))
            page.close()
    return _full(funds.values())


def _lines(ws):
    """[(top, text)] of these words, a line at a time."""
    lines = []
    for w in sorted(ws, key=lambda w: w["top"]):
        if not lines or w["top"] - lines[-1][0]["top"] > 1.8:
            lines.append([])
        lines[-1].append(w)
    return [(l[0]["top"], " ".join(w["text"] for w in sorted(l, key=lambda w: w["x0"]))) for l in lines]


def _pairs(ws, top):
    """[(company, weight)] of one column of words below its caption. Names and weights are two text boxes that can sit some points apart:
    they are matched in order when there are as many of each, else only where they share a line."""
    ws = [w for w in ws if w["top"] > top + 3]
    foot = min((t for t, x in _lines(ws) if re.search(r"^(INDUSTRY|DEBT|Indepth)\b|%%", x)), default=1e9)
    ws = [w for w in ws if w["top"] < foot - 1]
    num = [bool(re.fullmatch(r"\d{1,3}\.\d\d", w["text"])) for w in ws]
    names, weights = _lines([w for w, n in zip(ws, num) if not n]), _lines([w for w, n in zip(ws, num) if n])
    if len(names) == len(weights):
        return [(n, float(w)) for (_, n), (_, w) in zip(names, weights)]
    return [(m[1].strip(), float(m[2])) for _, t in _lines(ws) if (m := ROW.match(t))]


def bandhanlife(data):
    """Bandhan Life 'In-Depth': a page a fund with every holding in two columns; the equity total is on the same page or the one after it."""
    import pandas as pd
    import pdfplumber
    funds, cur, when = {}, None, None
    with pdfplumber.open(io.BytesIO(data)) as doc:
        for raw in doc.pages:
            page, text = raw, raw.extract_text() or ""
            if "UULLIIFF" in text:                                           # one fund's title and captions are printed twice over
                page = raw.dedupe_chars()
                text = page.extract_text() or ""
            text = text.replace("Ni\ufffdy", "Nifty").replace("\ufffd", "ti")
            if when is None and (m := re.search(r"for (\w+ 20\d\d)\b", text)):     # the commentary's month: the cover carries the month after it
                when = pd.to_datetime(m[1], errors="coerce") + pd.offsets.MonthEnd(0)
            if m := re.search(r"\b(ULIF\d{5}/?\S+?138)\b", text):
                who = [n for g in re.findall(r"(?m)^Fund Manager ?: ?(.+)(?:\n([A-Z][a-z]+ [A-Z][a-z]+)$)?", text) for n in g if n]
                cur = funds.setdefault(m[1], dict(fund=re.sub(r"\s+", " ", re.split(r"SFIN|ULIF", text)[0]).strip().title(), sfin=m[1],
                                                  manager=", ".join(dict.fromkeys(who)) or None, benchmark=None, as_of=when, total=None, pairs=[]))
                ws = _words(page)
                heads = sorted((a["x0"] - 8, a["top"]) for a in ws if a["text"] == "EQUITY" and any(
                    b["text"] == "HOLDINGS" and abs(b["top"] - a["top"]) < 3 and 0 < b["x0"] - a["x1"] < 12 for b in ws))
                if len(heads) == 1:                                          # the twice-printed page: its second caption is unreadable
                    heads.append((page.width / 2, heads[0][1]))
                for (a, top), b in zip(heads, [*(x for x, _ in heads[1:]), page.width]):
                    cur["pairs"] += _pairs([w for w in ws if a <= w["x0"] < b], top)
            if cur and cur["total"] is None and (m := re.search(r"\bEQUITIES (\d.*?)(?: Returns.*)?$", text, re.M)):
                pct = re.findall(r"(\d+\.\d+)%", m[1])
                cur["total"] = float(pct[-1]) if pct else None
                bench = re.search(r"P ?eriod (?:Returns )?Fund (.+)", text)
                cur["benchmark"] = bench[1].strip() if bench else "Nifty Smallcap 250" if re.search(r"(?s)Nifty smallcap\b.{0,80}250 Index", text) else None
            raw.close()
    return _full(funds.values())


FULL = {"absli": absli, "indiafirst": indiafirst, "bandhanlife": bandhanlife}                        # these print every share they hold


def alchemy(text, as_of):
    """One Alchemy PMS factsheet: its named manager(s) and 'Top 10 Stocks by Weight'. No equity total is printed, so none is given."""
    text = text.replace("\r", "")
    top = re.search(r"(?i)top\s*10 stocks by weight\s*% weight\n((?:.+ \d+\.\d+%\n){5,10})", text + "\n")
    if not top or as_of.strftime("%B %-d, %Y" if os.name != "nt" else "%B %#d, %Y") not in text:
        return None, ["no top 10 for this month"]
    who = list(dict.fromkeys(re.findall(r"Fund Manager[ \t]*:?[ \t]*([A-Z][a-z]+ [A-Z][a-z]+)", text)))
    rows = [re.match(r"(.+) (\d+\.\d+)%", x).groups() for x in top[1].strip().split("\n")]
    named = [(n, _isin(n), float(w)) for n, w in rows]
    return (dict(sfin="", manager=" & ".join(who), benchmark="", as_of=as_of, total=None, rows=[r for r in named if r[1]]),
            [f"{n} {w}%: no ISIN" for n, i, w in named if not i])


def abakkus(text):
    """One Abakkus PMS factsheet: strategy, date, manager, top 10 with weights; the equity total is the sum of its market-cap split."""
    import pandas as pd
    text = text.replace("\r", "")
    day = re.search(r"Details as of (\w+ \d{1,2}, \d{4})", text[text.find("(PMS Strategy)"):])
    top = re.search(r"Securities Holding\n((?:.+ \d+\.\d+%\n){5,10})", text + "\n")
    name = re.search(r"Abakkus\s+[A-Z][\w ]+?\s+Approach", text)
    if not (day and top and name):
        return None, ["no top 10 in it"]
    split = {k: float(v) for k, v in re.findall(r"(LARGE|MID|SMALL|MICRO)\s+CAP,?\s+(\d+\.\d+)%", text)}
    cash = re.search(r"EQUIVALENT,?\s+(\d+\.\d+)%", text)
    total = round(sum(split.values()), 2)
    if not cash or abs(total + float(cash[1]) - 100) > 0.1:
        total = None                                              # the split does not add up to 100 with its cash: not used
    rows = [re.match(r"(.+) (\d+\.\d+)%", x).groups() for x in top[1].strip().split("\n")]
    named = [(n, _isin(n), float(w)) for n, w in rows]
    who = re.search(r"Strategy Manager (?:Mr\.|Ms\.|Mrs\.)?\s*([A-Z]\w+(?: [A-Z]\w+)+)", text)
    bench = re.search(r"Benchmark ([A-Z][\w ]+?TRI)", text)
    return (dict(fund=" ".join(name[0].split()), sfin="", manager=who[1] if who else "", benchmark=bench[1] if bench else "",
                 as_of=pd.to_datetime(day[1]), total=total, rows=[r for r in named if r[1]]), [f"{n} {w}%: no ISIN" for n, i, w in named if not i])


def svan(text):
    """SVAN Velocity PMS: one month's top 5 with weights and its cash. The sheet names only the firm; the manager is the principal officer
    (in charge of portfolio decisions) of its SEBI disclosure document."""
    import pandas as pd
    text = text.replace("\r", "")
    day = re.search(r"Data as of (\d\d)/(\d\d)/(\d{4})", text)
    top = re.search(r"Name of the Stock % of Net Assets\n((?:.+ \d+\.\d+%\n){5})", text + "\n")
    if not (day and top):
        return None, ["no top 5 in it"]
    cash = re.search(r"(?i)\ncash\n(\d+\.\d+)%", text)
    named = [(n, _isin(n), float(w)) for n, w in (re.match(r"(.+) (\d+\.\d+)%", x).groups() for x in top[1].strip().split("\n"))]
    return (dict(fund="SVAN Velocity", sfin="", manager="Jigar Shah", benchmark="BSE 500 TRI" if "BSE 500 TRI" in text else "",
                 as_of=pd.Timestamp(int(day[3]), int(day[2]), int(day[1])), total=round(100 - float(cash[1]), 2) if cash else None,
                 rows=[r for r in named if r[1]]), [f"{n} {w}%: no ISIN" for n, i, w in named if not i])


def itus(text):
    """Itus Fundamental Value Fund: one month's top 10 with weights and its portfolio manager. No equity total is printed, so none is given."""
    import pandas as pd
    text = text.replace("\r", "")
    day = re.search(r"(?i)factsheet\s*[-\u2013]\s*([a-z]+ \d{4})", text)
    top = re.search(r"Stock Name Exposure\n((?:.+ \d+\.\d+ ?%\n){5,10})", text + "\n")
    if not (day and top):
        return None, ["no top 10 in it"]
    named = [(n, _isin(n), float(w)) for n, w in (re.match(r"(.+?) (\d+\.\d+) ?%", x).groups() for x in top[1].strip().split("\n"))]
    who = re.search(r"Portfolio Manager: ([A-Z]\w+(?: [A-Z]\w+)+)", text)
    return (dict(fund="Itus Fundamental Value Fund", sfin="", manager=who[1] if who else "", benchmark="Nifty 50 TRI" if "Nifty 50 TRI" in text else "",
                 as_of=pd.to_datetime("1 " + day[1]) + pd.offsets.MonthEnd(0), total=None, rows=[r for r in named if r[1]]), [f"{n} {w}%: no ISIN" for n, i, w in named if not i])


QUEST = {"RISING LEADER|\\bSARL\\b": "Quest Smart Alpha Rising Leaders", "SASR II|SERIES II|ROTATION II": "Quest Smart Alpha Sector Rotation II",
         "\\bSASR\\b|SECTOR ROTATION": "Quest Smart Alpha Sector Rotation"}


def quest(pages, title=""):
    """One Quest AIF newsletter (text per page): its page of company weights lists the whole portfolio and its cash, so it must add up to 100."""
    import pandas as pd
    pages = [t.replace("\r", "") for t in pages]
    page = next((t for t in pages if re.search(r"(?i)company name.*weightage", t) and re.search(r"(?i)as on \d", t)), None)
    if not page:
        return None, ["no list of holdings in it"]
    day = re.search(r"(?i)as on (\d{1,2})(?:st|nd|rd|th)? (\w{3})\w* (\d{4})", page)
    fund = next((v for k, v in QUEST.items() if re.search(k, re.sub("[_-]", " ", title + " " + page).upper())), None)
    rows, cash, left = [], 0.0, []
    for x in page.split("\n"):
        m = re.match(r"^(.*[A-Za-z.)].*?) (\d{1,2}\.\d{1,2})\s?%?$", x.strip())
        if not m:
            continue
        name, w = m[1], float(m[2])
        if re.match(r"(?i)cash\b", name):
            cash += w
        elif re.search(r"(?i)NCRPS|preference|debenture", name):
            left.append(f"{name} {w}%: not equity")
            cash += w
        else:
            name = re.sub(r"(?i)\b(ltd\.?|limited)\s+\S.*$", r"\1", name)        # older letters print the theme after the name
            rows.append((name, _isin(name), w))
    total = round(sum(w for *_, w in rows), 2)
    if not fund or not rows or abs(total + cash - 100) > 1:
        return None, [f"{fund}: adds up to {total + cash:.2f}%, not 100"]
    if abs(total + cash - 100) > 0.1:
        left.append(f"{fund} {day[0]}: the newsletter's own weights add up to {total + cash:.2f}%")
    text = "\n".join(pages)
    who = re.search(r"(?i)fund manager\s*\n\s*(?:mr\.?|ms\.?)\s*([A-Z][A-Za-z]+(?: [A-Z][A-Za-z]+)+)", text)
    bench = re.search(r"(?i)benchmark\s*\n?\s*index\s*:?\s*([^\n]+)", text)
    return (dict(fund=fund, sfin="", manager=who[1].title() if who else "", benchmark=bench[1].strip() if bench else "",
                 as_of=pd.to_datetime(f"{day[1]} {day[2]} {day[3]}"), total=total, rows=[r for r in rows if r[1]]),
            left + [f"{n} {w}%: no ISIN" for n, i, w in rows if not i])


FUND_UNITS = "Fund units in the equity total"


def workbook(funds):
    """One sheet per fund, in the layout providers/amc.parse_sheet reads."""
    import pandas as pd
    b = io.BytesIO()
    with pd.ExcelWriter(b) as xw:
        for i, f in enumerate(funds):
            end = [["Total", None, None, None, None, f["total"]], ["Others: equity not itemised", None, None, None, None,
                   round(f["total"] - sum(w for *_, w in f["rows"]), 2)]] if f["total"] else []
            if f.get("units"):
                end.append([FUND_UNITS, None, None, None, None, f["units"]])
            if f["benchmark"]:                                            # below the table: parse_sheet does not look for it above the header row
                end.append(["Benchmark: " + f["benchmark"]])
            pd.DataFrame([["Name of the scheme", f["fund"]], ["Portfolio as on " + f["as_of"].strftime("%d %B %Y")], ["SFIN", f["sfin"]],
                          ["Fund manager", f["manager"]] if f["manager"] else [None],
                          ["Name of the Instrument", "ISIN", "Industry", "Quantity", "Market value", "% to NAV"], ["Equity & Equity related"],
                          *[[n, i_, None, None, None, w] for n, i_, w in f["rows"]], *end]
                         ).to_excel(xw, sheet_name=f"S{i + 1}", index=False, header=False)
    return b.getvalue()
