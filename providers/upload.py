"""A holdings file a person adds by hand, for a house whose site will not give its files to a script.

Two layouts are read:
  * the monthly portfolio workbook SEBI makes every AMC publish (.xlsx, .xls or .zip), as downloaded
  * a simple table, one row per holding: Fund, Month, Company, Weight %, and optionally ISIN, Industry, Manager

add() checks the file in full before keeping it. A good one goes to inbox/<house>/, where the house's normal import picks
it up (providers/amc.py); anything unclear is refused with the reason, and nothing is guessed. Uploads stay on this
computer: inbox/ is not in git.
"""
from __future__ import annotations

import csv
import functools
import hashlib
import io
import os
import re
import zipfile
from collections import Counter

import pandas as pd

from providers import amc as A

COLS = {"fund": r"^(fund|scheme|strategy|portfolio)( name)?$", "month": r"^(month|date|as on|as of)$", "company": r"^(company|stock|security|name of the instrument|instrument)( name)?$",
        "weight": r"^(weight|% to nav|% of nav|% to net assets|% of portfolio|allocation)\s*(%|\(%\))?$", "isin": r"^isin( code| no\.?)?$",
        "industry": r"^(industry|sector)$", "manager": r"^(fund )?managers?$"}
MAX_UNPACKED = 400 * 1024 * 1024


class Refused(ValueError):
    """The file cannot be used; the message says why, for the person who added it."""


def sample():
    """The simple table as a small workbook, to fill in."""
    b = io.BytesIO()
    pd.DataFrame([["My Flexi Cap Fund", "Nov 2026", "HDFC Bank Ltd.", 8.5, "INE040A01034", "Financials", "First Last & Second Name"],
                  ["My Flexi Cap Fund", "Nov 2026", "Infosys Ltd.", 5.2, "INE009A01021", "IT", "First Last & Second Name"]],
                 columns=["Fund", "Month", "Company", "Weight %", "ISIN (optional)", "Industry (optional)", "Manager (optional)"]
                 ).to_excel(b, index=False)
    return b.getvalue()


@functools.lru_cache(maxsize=1)
def _isins():
    """{company name key or NSE symbol: ISIN}"""
    import mandates as M
    out = {}
    with open(os.path.join(A.HERE, "assets", "universe.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out[M.norm(r["company"])] = out[r["symbol"]] = r["isin"].strip()
    return out


def _isin(name):
    import mandates as M
    m = _isins()
    return m.get(M.norm(name)) or m.get(M.symbol(name) or "")


def _month(v):
    d = v if isinstance(v, pd.Timestamp) else pd.to_datetime(str(v).strip(), errors="coerce", dayfirst=not re.match(r"\d{4}-", str(v).strip()))
    if pd.isna(d) or not pd.Timestamp("2005-01-01") <= pd.Timestamp(d) <= pd.Timestamp.now() + pd.Timedelta(days=31):
        raise Refused(f"'{v}' is not a month I can read. Write it like Nov 2026.")
    return pd.Timestamp(d).strftime("%Y-%m")


def _table(rows):
    """[dict] if these sheet rows are the simple table, else None."""
    for i, r in enumerate(rows[:10]):
        lab = [re.sub(r"\s*\(optional\)", "", A._txt(v).lower()).strip() for v in r]
        at = {k: next((j for j, x in enumerate(lab) if re.match(p, x)), None) for k, p in COLS.items()}
        if all(at[k] is not None for k in ("fund", "month", "company", "weight")):
            get = lambda row, k: row[at[k]] if at[k] is not None and at[k] < len(row) else None
            out = [{k: get(row, k) for k in COLS} for row in rows[i + 1:]]
            return [x for x in out if A._txt(x["company"]) and A._txt(x["fund"])]
    return None


def _from_table(recs):
    """{month: workbook bytes} in the SEBI layout, so the one importer reads both kinds of file."""
    unknown, seen, books = [], set(), {}
    weights = [A.I._num(r["weight"]) for r in recs]
    bad = [A._txt(r["company"]) for r, w in zip(recs, weights) if w is None or w < 0]
    if bad:
        raise Refused(f"No usable weight for: {', '.join(bad[:8])}.")
    totals = Counter()
    for r, w in zip(recs, weights):
        r["m"], r["w"], r["f"] = _month(r["month"]), w, A._txt(r["fund"])
        totals[(r["f"], r["m"])] += w
        code = A._txt(r["isin"]).upper()
        r["isin"] = code if re.fullmatch(r"IN[A-Z0-9]{10}", code) else _isin(A._txt(r["company"]))
        if not r["isin"]:
            unknown.append(A._txt(r["company"]))
        elif (r["f"], r["m"], r["isin"]) in seen:
            raise Refused(f"{A._txt(r['company'])} is listed twice for {r['f']}, {r['m']}.")
        seen.add((r["f"], r["m"], r["isin"]))
    if unknown:
        names = list(dict.fromkeys(unknown))
        raise Refused(f"{len(names)} companies not recognised: {', '.join(names[:10])}. Fill in their ISIN and add the file again.")
    if max(totals.values()) <= 1.5:                       # Excel stores 8.5% as 0.085
        totals = {k: v * 100 for k, v in totals.items()}
        for r in recs:
            r["w"] *= 100
    for (f, m), t in totals.items():
        if t > 101:
            raise Refused(f"{f}, {m}: weights add to {t:.1f}%.")
    for m in sorted({r["m"] for r in recs}):
        b = io.BytesIO()
        with pd.ExcelWriter(b) as xw:
            for i, f in enumerate(dict.fromkeys(r["f"] for r in recs if r["m"] == m)):
                mine = [r for r in recs if r["m"] == m and r["f"] == f]
                who = next((A._txt(r["manager"]) for r in mine if A._txt(r["manager"])), "")
                end = (pd.Timestamp(m + "-01") + pd.offsets.MonthEnd(0)).strftime("%d %B %Y")
                t = round(sum(r["w"] for r in mine), 4)
                pd.DataFrame([["Name of the scheme", f], [f"Portfolio as on {end}"], ["Fund manager", who] if who else [None],
                              ["Name of the Instrument", "ISIN", "Industry", "Quantity", "Market value", "% to NAV"], ["Equity & Equity related"],
                              *[[A._txt(r["company"]), r["isin"], A._txt(r["industry"]), None, None, r["w"]] for r in mine],
                              ["Total", None, None, None, None, t]]).to_excel(xw, sheet_name=f"S{i + 1}", index=False, header=False)
        books[m] = b.getvalue()
    return books


def _schemes(house, data, name):
    """({scheme: equity rows}, {months printed inside}) as the importer will read them."""
    got, months = {}, set()
    for _, cells in A._books(data, name):
        p = A.parse_sheet(cells, A.conf(house)["prefix"])
        if p and p["scheme"] and p["rows"]:
            got.setdefault(p["scheme"], len(p["rows"]))
            if p["as_of"]:
                months.add(p["as_of"][:7])
    return got, months


def add(house, name, data):
    """Check one file and keep it. Returns ({month: {scheme: holdings}}, undo) or raises Refused, having kept nothing."""
    if house not in A.AMCS and house not in A.OWN:
        raise Refused("Unknown fund house.")
    ext = os.path.splitext(str(name).lower())[1]
    if ext not in (".xlsx", ".xls", ".zip"):
        raise Refused("Add an Excel file (.xlsx or .xls), or a .zip of them.")
    try:
        if ext != ".xls":
            with zipfile.ZipFile(io.BytesIO(data)) as z:    # an .xlsx is a zip too
                if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                    raise Refused("The file is too large once unpacked.")
        sheets = list(A._books(data, name.lower()))
    except Refused:
        raise
    except Exception as e:
        raise Refused(f"The file does not open as Excel ({type(e).__name__}). Save it again as .xlsx and retry.") from None
    recs = next((t for _, rows in sheets if (t := _table(rows)) is not None), None)
    if recs == []:
        raise Refused("The table has its headings but no holdings under them.")
    if recs:
        books = {m: (b, ".xlsx") for m, b in _from_table(recs).items()}
    else:
        got, months = _schemes(house, data, name.lower())
        if not got:
            raise Refused("No scheme with Indian equity holdings and ISINs found in it. Use the house's monthly portfolio workbook, "
                          "or fill in the sample table.")
        if len(months) > 1:
            raise Refused(f"It mixes months ({', '.join(sorted(months))}). Add one month per file, or use the sample table.")
        m = next(iter(months), None) or A.month_from(name)
        if not m:
            raise Refused("No month found in the sheet or the file name. Put the month in the file name, like Nov 2026.")
        books = {m: (data, ext)}

    d = os.path.join(A.INBOX, house)
    os.makedirs(d, exist_ok=True)
    out, plan = {}, []
    for m, (b, x) in books.items():
        out[m] = _schemes(house, b, "a" + x)[0]
        fn = f"portfolio_{pd.Timestamp(m + '-01') + pd.offsets.MonthEnd(0):%d-%b-%Y}_{int(hashlib.sha256(b).hexdigest(), 16) % 10 ** 6:06d}{x}"
        old = []
        for u in A.inbox(house).get(m, []):
            p = u[len("file:///"):] if os.name == "nt" else u[len("file://"):]
            have = set(_schemes(house, open(p, "rb").read(), p)[0])
            if have <= set(out[m]):
                old.append(p)                              # the new file has every scheme the old one had: it takes over
            elif have & set(out[m]):
                raise Refused(f"{', '.join(sorted(have & set(out[m]))[:3])} for {m} is already in {os.path.basename(p)}, which also has other "
                              "schemes. Add a file with all of that month's schemes to replace it.")
        plan.append((os.path.join(d, fn), b, old))
    moved, written = [], []
    for p, b, old in plan:
        for o in old:                                      # set aside, never deleted
            keep = os.path.join(d, "replaced", os.path.basename(o))
            os.makedirs(os.path.dirname(keep), exist_ok=True)
            os.replace(o, keep)
            moved.append((keep, o))
        with open(p, "wb") as f:
            f.write(b)
        written.append(p)

    def undo():
        for p in written:
            if os.path.exists(p):
                os.remove(p)
        for keep, o in moved:
            os.replace(keep, o)
    return out, undo
