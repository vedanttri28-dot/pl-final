"""SBI Life monthly per-fund portfolio PDFs -> holdings rows.

Layout (one page, two columns split where the right-hand 'Issuer Name' head starts, left column first):
  * asset-class header, bold upright:      'Equity 90.57%', 'Money Market, Cash & Others 9.43%'
  * holding, italic:                       'Apollo Tyres Ltd. 0.27%'
  * sector subtotal, bold italic, printed AFTER its holdings: 'Auto & Ancillary 7.99%'
A holding's sector is the next subtotal below it. Every subtotal and header is checked against
the sum of its holdings; a mismatch is reported, never smoothed over.
"""
from __future__ import annotations

import re

import pdfplumber

PCT = re.compile(r"^-?\d+(?:\.\d+)?%$")
SPLIT_X = 300


def _lines(words, tol=3):
    """Group words into lines. A holding's value sits ~1pt above its name, so tolerance is 3pt
    (scaled with the page: some months are typeset on a page twice the usual width)."""
    out = []
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if out and abs(w["top"] - out[-1][0]) <= tol:
            out[-1][1].append(w)
        else:
            out.append([w["top"], [w]])
    return [sorted(ws, key=lambda w: w["x0"]) for _, ws in out]


def _kind(ws):
    f = " ".join(w["fontname"] for w in ws if not PCT.match(w["text"]))
    if "Italic" in f:
        return "subtotal" if "Bold" in f else "holding"
    return "header" if "Bold" in f else "text"


def parse(path):
    """Returns dict(fund, sfin, as_of, aum_cr, sections={header: pct}, rows=[{section, sector, name, weight}],
    problems=[...])."""
    with pdfplumber.open(path) as pdf:
        pg = pdf.pages[0]
        words = pg.extract_words(extra_attrs=["fontname", "size"])
        text = pg.extract_text() or ""
    head = re.search(r"^(.+?)\s*\((ULIF[^)]+?)\s*\)", text, re.M)
    as_of = re.search(r"As on:\s*([A-Za-z]+ \d{1,2}, \d{4})", text)
    aum = re.search(r"AUM.*?:\s*([\d ,.]+)", text)
    out = dict(fund=head.group(1).strip().title() if head else None,
               sfin=re.sub(r"\s+", "", head.group(2)) if head else None,
               as_of=as_of.group(1) if as_of else None,
               aum_cr=float(re.sub(r"[ ,]", "", aum.group(1))) if aum else None,
               sections={}, rows=[], problems=[])
    # Geometry from the page itself: the two 'Issuer' column heads give the table top and the column split.
    scale = (pg.width or 612) / 612
    heads = sorted((w for w in words if w["text"] == "Issuer"), key=lambda w: w["x0"])
    top = heads[0]["top"] + 4 * scale if heads else 58
    split = heads[1]["x0"] - 5 * scale if len(heads) > 1 else SPLIT_X * scale
    body = [w for w in words if w["top"] > top]  # below the 'Issuer Name / % to AUM' row
    section = None
    for col in ([w for w in body if w["x0"] < split], [w for w in body if w["x0"] >= split]):
        pending = []  # holdings waiting for their sector subtotal
        carry = ""    # a holding name that wrapped onto two lines
        for ws in _lines(col, 3 * scale):
            vals = [w for w in ws if PCT.match(w["text"])]
            name = " ".join(w["text"] for w in ws if not PCT.match(w["text"])).strip()
            if name.startswith("CIN:") or not (name or vals):
                continue
            kind = _kind(ws)
            if not vals:
                if kind == "holding":
                    carry = (carry + " " + name).strip()
                continue
            v = float(vals[-1]["text"].rstrip("%"))
            name = (carry + " " + name).strip()
            carry = ""
            if kind == "header":
                section = name
                out["sections"][name] = v
            elif kind == "subtotal" and not pending:  # a one-line bold item ('Cash , Reverse Repo, TREP')
                out["rows"].append(dict(section=section, sector=name, name=name, weight=v))
            elif kind == "subtotal":
                s = round(sum(r["weight"] for r in pending), 2)
                if abs(s - v) > 0.03 * max(1, len(pending)) ** 0.5 + 0.02:
                    out["problems"].append(f"{name}: holdings add to {s:.2f}%, subtotal printed {v:.2f}%")
                for r in pending:
                    r["sector"] = name
                pending = []
            elif kind == "holding":
                r = dict(section=section, sector=None, name=name, weight=v)
                out["rows"].append(r)
                pending.append(r)
        if pending:  # holdings with no subtotal after them in this column: the group continues next column
            out["_carry"] = pending
    for r in out.pop("_carry", []):
        if r["sector"] is None:
            out["problems"].append(f"{r['name']}: no sector subtotal found")
    for sec, v in out["sections"].items():
        s = round(sum(r["weight"] for r in out["rows"] if r["section"] == sec), 2)
        if abs(s - v) > 0.1:
            out["problems"].append(f"section {sec}: holdings add to {s:.2f}%, header printed {v:.2f}%")
    return out
