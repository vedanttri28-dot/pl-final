"""PL equity reports -> the talking points.

A broker drops PL company reports (PDFs) into reports/ or uploads them on
the Data tab. Page 1 is read with pdfplumber and the fields are pre-filled
by fixed patterns (no AI):

    company   the known company whose name appears most on page 1
    rating    BUY / ACCUMULATE / HOLD / REDUCE / SELL
    tp, cmp   "TP: Rs 1,100", "Target Price ₹1,100", "CMP: Rs 950" ...
    date      "December 12, 2026", "12 December 2026", "12-12-2026"
    headline  the largest-font line on page 1 (the report's title)

Nothing is saved until a person has checked the form. Saved notes live in
assets/research_notes.csv, newest per company wins, and every use of one is
labelled with its date and file.
"""
import io
import os
import re

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPORTS_DIR = os.path.join(HERE, "reports")
NOTES_FILE = os.environ.get("PL_RESEARCH_NOTES") or os.path.join(HERE, "assets", "research_notes.csv")
COLS = ["company", "bb", "date", "rating", "tp", "cmp", "headline", "source", "added"]
RATINGS = ["BUY", "ACCUMULATE", "HOLD", "REDUCE", "SELL"]
_MON = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*"
_NUM = r"([\d,]+(?:\.\d+)?)"
_CUR = r"(?:RS\.?|INR|₹)?\s*"          # matched against upper-cased text


def load_notes():
    if not os.path.exists(NOTES_FILE):
        return pd.DataFrame(columns=COLS)
    n = pd.read_csv(NOTES_FILE, dtype=str, keep_default_na=False)
    for c in COLS:
        if c not in n.columns:
            n[c] = ""
    return n[COLS]


def latest_by_company(notes):
    """{company: newest note row (dict)}."""
    if notes.empty:
        return {}
    n = notes.copy()
    n["_d"] = pd.to_datetime(n["date"], errors="coerce")
    n = n.sort_values(["_d", "added"]).drop_duplicates("company", keep="last")
    return {r["company"]: r for r in n.drop(columns="_d").to_dict("records")}


def notes_csv(notes, row):
    """The notes file with `row` added, as CSV text."""
    out = pd.concat([notes, pd.DataFrame([row], columns=COLS)], ignore_index=True)
    return out.to_csv(index=False)


def pending_files(notes):
    """PDFs in reports/ that no saved note came from yet."""
    if not os.path.isdir(REPORTS_DIR):
        return []
    done = set(notes["source"]) if not notes.empty else set()
    return sorted(f for f in os.listdir(REPORTS_DIR) if f.lower().endswith(".pdf") and f not in done)


def _num(x):
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _page1(data):
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pg = pdf.pages[0]
        text = pg.extract_text() or ""
        lines = {}
        for c in pg.chars:
            if not c["text"].strip() and not lines:
                continue
            key = next((k for k in lines if abs(k - c["top"]) < 2.5), c["top"])
            lines.setdefault(key, []).append(c)
    rows = []
    for top, cs in lines.items():
        cs.sort(key=lambda c: c["x0"])
        t, last = "", None
        for c in cs:
            if last is not None and c["x0"] - last > 1.5 and not t.endswith(" "):
                t += " "
            t += c["text"]
            last = c["x1"]
        t = re.sub(r"\s+", " ", t).strip()
        if t:
            rows.append((sum(c["size"] for c in cs) / len(cs), top, t))
    return text, rows


def extract(data, names):
    """data: PDF bytes. names: {company: [names / codes to look for]}.
    Returns a dict of pre-filled fields (any may be blank) and a list of
    notes on what was or was not found."""
    text, rows = _page1(data)
    up = text.upper()
    found, notes = {}, []

    best, score = None, 0
    for co, al in names.items():
        s = 0
        for a in al:
            if a and len(a) >= 3:
                s += len(re.findall(r"(?<![A-Za-z0-9])" + re.escape(a) + r"(?![A-Za-z0-9])", text, flags=re.I)) * len(a)
        if s > score:
            best, score = co, s
    found["company"] = best or ""
    notes.append(f"Company: {best}" if best else "Company: not recognised, pick it below")

    # PL's own header, letter-spaced: "R A T I N G BUY | C M P INR 269 | T P INR 321"
    hdr = re.search(r"R\s?A\s?T\s?I\s?N\s?G\s+(" + "|".join(RATINGS) + r")\s*\|\s*C\s?M\s?P\s*" + _CUR + _NUM
                    + r"\s*\|\s*T\s?P\s*" + _CUR + _NUM, up)
    m = re.search(r"RATING\s*[:\-|]?\s*(" + "|".join(RATINGS) + r")\b", up) or \
        re.search(r"\b(" + "|".join(RATINGS) + r")\b", up)
    found["rating"] = hdr.group(1) if hdr else (m.group(1) if m else "")
    m = re.search(r"\b(?:TP|TARGET PRICE|TARGET)\s*[:\-|]?\s*" + _CUR + _NUM, up)
    found["tp"] = _num(hdr.group(3)) if hdr else (_num(m.group(1)) if m else None)
    m = re.search(r"\b(?:CMP|CURRENT MARKET PRICE|(?<!TARGET )PRICE)\s*[:\-|]?\s*" + _CUR + _NUM, up)
    found["cmp"] = _num(hdr.group(2)) if hdr else (_num(m.group(1)) if m else None)
    m = (re.search(_MON + r"\s+\d{1,2},\s*\d{4}", text) or re.search(r"\d{1,2}\s+" + _MON + r",?\s+\d{4}", text)
         or re.search(r"\d{1,2}[-/]\d{1,2}[-/]\d{4}", text))
    d = pd.to_datetime(m.group(0), dayfirst=True, errors="coerce") if m else pd.NaT
    found["date"] = d.strftime("%Y-%m-%d") if pd.notna(d) else ""
    cands = [r for r in rows if len(r[2].split()) >= 4 and not re.search(r"RATING|CMP|TP\b|TARGET", r[2].upper())]
    found["headline"] = max(cands, key=lambda r: (round(r[0], 1), -r[1]))[2] if cands else ""
    for k in ("rating", "tp", "cmp", "date", "headline"):
        if not found[k]:
            notes.append(f"{k.upper()}: not found on page 1, fill it in or leave blank")
    return found, notes
