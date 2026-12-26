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

SFIN = re.compile(r"\bUL[A-Z]{2}-?\d{3,6}[-\w/.]{8,16}\w{4,}-?\d{3}\b")
RENAMED = {"apollo hospitals enterprises": "APOLLOHOSP", "sun pharmaceuticals": "SUNPHARMA", "sun pharmaceuticals industries": "SUNPHARMA", "rural electrification corporation": "RECLTD",
           "jindal steel & power": "JINDALSTEL", "jindal steel and power": "JINDALSTEL",
           "housing development finance corp bank": "HDFCBANK", "titan industries": "TITAN", "dr lal pathlab": "LALPATHLAB"}           # old or misspelt names, as insurers print them
ROW = re.compile(r"^(.+?)\s+(\d{1,3}\.\d{1,2})\s?%?$")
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
}


def find_name(L, text):
    m = re.search(L["name"], text)
    return m[1] if m else ""


def _words(page):
    return page.extract_words(extra_attrs=["size"], y_tolerance=1.5)


def _column(ws, width, first, last, between=None):
    """Lines of the column under the caption '<first> ... <last>', so the charts and tables beside it never mix in.
    between: a word that must stand between them (HDFC Life has 'Equity Fund ... Hybrid Fund' higher up)."""
    for a in (w for w in ws if w["text"] == first):
        b = next((w for w in ws if abs(w["top"] - a["top"]) < 3 and a["x1"] + 40 < w["x0"] < a["x0"] + .5 * width and w["text"] == last), None)
        if b and (not between or any(abs(w["top"] - a["top"]) < 3 and a["x1"] < w["x0"] < b["x0"] and w["text"] == between for w in ws)):
            lines = []
            for w in sorted((w for w in ws if w["top"] > a["top"] - 2 and w["x0"] > a["x0"] - 6 and w["x1"] < b["x1"] + .035 * width), key=lambda w: w["top"]):
                if not lines or w["top"] - lines[-1][0]["top"] > 1.8:
                    lines.append([])
                lines[-1].append(w)
            return [" ".join(w["text"] for w in sorted(l, key=lambda w: w["x0"])) for l in lines]
    return []


def _holdings(lines, on=False):
    """([(company, weight)], equity total or None, others or None, whether the list ended) from the column's lines."""
    rows, total, others = [], None, None
    for t in lines:
        if re.match(r"(?i)^(money market|g-?sec|government|corporate|debt\b|deposits|grand|top 10|mmi|nca|portfolio total|cash)", t):
            if on:
                return rows, total, others, True
            continue
        m = ROW.match(t)
        if re.match(r"(?i)^(equity|security name|holdings)\b", t) and (not m or re.fullmatch(r"(?i)equity", m[1])):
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


def _isin(name):
    from providers import upload as U
    old = RENAMED.get(re.sub(r"(?i)[\s.]*(ltd|limited)[\s.]*$", "", name).lower())
    code = U._isins().get(old) if old else U._isin(name)
    if code or len(name) < 34:
        return code
    import mandates as M                                          # PNB MetLife cuts long names: 'MULTI COMMODITY EXCHANGE OF INDIA LIMIT'
    k = M.norm(re.sub(r"\s+\S{1,6}$", "", name))
    hits = {v for n, v in U._isins().items() if len(k) > 14 and n.startswith(k)}
    return hits.pop() if len(hits) == 1 else None


def read(house, data):
    """([dict(fund, sfin, manager, benchmark, as_of, total, others, rows [(company, isin, weight)])], [left out])."""
    import pandas as pd
    import pdfplumber
    L, out, left, seen = LAYOUT[house], [], [], {}
    with pdfplumber.open(io.BytesIO(data)) as doc:
        for n, page in enumerate(doc.pages):
            text = page.extract_text() or ""
            codes = set(SFIN.findall(text))
            if len(codes) != 1:                                   # a summary page lists many funds
                page.close()
                continue
            ws = _words(page)
            rows, total, others, ended = _holdings(_column(ws, page.width, *L["head"]))
            if rows and not ended and n + 1 < len(doc.pages) and not SFIN.search(doc.pages[n + 1].extract_text() or ""):   # Bajaj: a long list runs on to the next page
                more, _, others, _ = _holdings(_column(_words(doc.pages[n + 1]), page.width, *L["head"]), on=True)
                rows += more
            title = " ".join(w["text"] for w in ws if w["size"] >= L["size"]) if "size" in L else find_name(L, text)
            title = re.sub(r"\s*\((Open|Closed)\b.*$|^(INDIVIDUAL|GROUP) FUND (?=\w)|\b(INDIVIDUAL|GROUP) FUND$|Bajaj Life Insurance Limited", "", re.sub(r"\s+", " ", title)).strip()
            page.close()
            if not rows:                                          # a debt or cash fund
                continue
            find = lambda k: next((" ".join(m.groups()).strip() for m in [re.search(L[k], text)] if m), None) if k in L else None
            fund, sfin, when = title, codes.pop(), pd.to_datetime(find("asof"), errors="coerce", dayfirst=True)
            if total is None and "total" in L:
                m = re.search(L["total"], text, re.M)
                total = float(m[1]) if m else None
            named = sum(w for _, w in rows)
            if not fund or pd.isna(when):
                left.append(f"{sfin}: no fund name or date on its page")
            elif sfin in seen:
                left.append(f"{fund}: {sfin} is already {seen[sfin]}'s")
            elif total is None or any("%" in c for c, _ in rows) or named > total + .15 or (others is None and "total" not in L and total - named > .15) or (others is not None and abs(named + others - total) > .15 + .05 * len(rows) * (house == "pnbmetlife")):
                left.append(f"{fund}: " + "".join(f"[{c}] " for c, _ in rows if "%" in c)[:90] + f"named {named:.2f}% + others {others} is not the printed equity of {total}")
            else:
                seen[sfin] = fund
                known = [(n, _isin(n), w) for n, w in rows]
                twice = {i for i, c in Counter(i for _, i, _ in known if i).items() if c > 1}
                left += [f"{fund}: {n} {w}% has no ISIN on file, left in 'not itemised'" for n, i, w in known if not i or i in twice]
                out.append(dict(fund=fund, sfin=sfin, manager=find("who"), benchmark=find("bench"), as_of=when, total=total,
                                rows=[r for r in known if r[1] and r[1] not in twice]))
    return out, left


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


def workbook(funds):
    """One sheet per fund, in the layout providers/amc.parse_sheet reads."""
    import pandas as pd
    b = io.BytesIO()
    with pd.ExcelWriter(b) as xw:
        for i, f in enumerate(funds):
            end = [["Total", None, None, None, None, f["total"]], ["Others: equity the insurer does not itemise", None, None, None, None,
                   round(f["total"] - sum(w for *_, w in f["rows"]), 2)]] if f["total"] else []
            pd.DataFrame([["Name of the scheme", f["fund"]], ["Portfolio as on " + f["as_of"].strftime("%d %B %Y")], ["SFIN", f["sfin"]],
                          ["Fund manager", f["manager"]] if f["manager"] else [None], ["Benchmark: " + f["benchmark"]] if f["benchmark"] else [None],
                          ["Name of the Instrument", "ISIN", "Industry", "Quantity", "Market value", "% to NAV"], ["Equity & Equity related"],
                          *[[n, i_, None, None, None, w] for n, i_, w in f["rows"]], *end]
                         ).to_excel(xw, sheet_name=f"S{i + 1}", index=False, header=False)
    return b.getvalue()
