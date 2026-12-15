"""PL Capital's public research PDFs (plindia.com/research), fetched and read automatically.

* The list of PDFs comes from plindia.com/research/ and the home page (robots.txt allows both).
* Each new PDF is downloaded once into reports/public/ (PDFs never go into git: *.pdf is ignored).
* Page 1 is read by research.extract(): fixed patterns, no AI. Rating, target, CMP, date, headline.
* Results go to assets/pl_public_reports.csv, one row per PDF, with its link.

Nothing here changes PL's coverage sheet: the dashboard shows what the newest public report says
beside the sheet, labelled with the report's date and link.

Run by hand:  py pl_reports.py      (the app also runs it in the background every 6 hours)
"""
import os
import re
import sys
from datetime import datetime

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import research as RS  # noqa: E402
import webdata as W  # noqa: E402

OUT = os.path.join(HERE, "assets", "pl_public_reports.csv")
PDF_DIR = os.path.join(HERE, "reports", "public")
PAGES = ["https://www.plindia.com/research/", "https://www.plindia.com/"]
COLS = ["file", "url", "code", "kind", "file_date", "company", "bb", "rating", "tp", "cmp", "report_date",
        "headline", "read_note", "fetched"]
_PDF_RX = re.compile(rb'https?://(?:www\.)?plindia\.com/[Rr]es[Rr]eport/[^"\'\s<>]+?\.pdf')


def _code_and_date(fname):
    """'COFORGE-10-12-26-PL.pdf' -> ('COFORGE', '2026-12-10'); 'Chemicals%206-1-26-PL.pdf' -> ('CHEMICALS', ...)."""
    base = fname.replace("%20", " ")
    m = re.match(r"(.+?)[\s-](\d{1,2})-(\d{1,2})-(\d{2})-PL\.pdf$", base, re.I)
    if not m:
        return re.split(r"[-\s]\d", base)[0].upper(), ""
    code, d, mo, y = m.groups()
    try:
        return code.strip().upper(), datetime(2000 + int(y), int(mo), int(d)).strftime("%Y-%m-%d")
    except ValueError:
        return code.strip().upper(), ""


def list_pdfs():
    urls = set()
    for p in PAGES:
        r = W.http_get(p)
        if r and r[0] == 200 and r[1]:
            urls |= {u.decode() for u in _PDF_RX.findall(r[1])}
    # one URL per file name (the site links some files in two spellings)
    by_file = {}
    for u in sorted(urls):
        by_file.setdefault(u.rsplit("/", 1)[1].lower(), u)
    return sorted(by_file.values())


def refresh(names=None, bb_of_code=None, company_of_bb=None, limit=None):
    """Fetch and read every public PDF not read yet. names: research.extract's {company: [aliases]}.
    bb_of_code: {'COFORGE': 'COFORGE IN', ...}; company_of_bb: {'COFORGE IN': 'Coforge Ltd.'}.
    Returns the full table. Never raises: a PDF that fails is recorded with the reason."""
    names, bb_of_code, company_of_bb = names or {}, bb_of_code or {}, company_of_bb or {}
    old = pd.read_csv(OUT, dtype=str, keep_default_na=False) if os.path.exists(OUT) else pd.DataFrame(columns=COLS)
    have = set(old["file"].str.lower())
    try:
        pdfs = list_pdfs()
    except Exception:
        pdfs = []
    new = [u for u in pdfs if u.rsplit("/", 1)[1].lower() not in have][: limit or None]
    rows = []
    os.makedirs(PDF_DIR, exist_ok=True)
    for u in new:
        fname = u.rsplit("/", 1)[1]
        code, fdate = _code_and_date(fname)
        bb = bb_of_code.get(code, "")
        row = dict(file=fname, url=u, code=code, kind="company" if bb else "sector / theme", file_date=fdate,
                   company=company_of_bb.get(bb, ""), bb=bb, rating="", tp="", cmp="", report_date="", headline="",
                   read_note="", fetched=datetime.now().strftime("%Y-%m-%d %H:%M"))
        try:
            r = W.http_get(u)
            if not r or r[0] != 200 or not r[1] or not r[1][:5].startswith(b"%PDF"):
                row["read_note"] = "download failed"
            else:
                with open(os.path.join(PDF_DIR, fname.replace("%20", " ")), "wb") as fh:
                    fh.write(r[1])
                found, msgs = RS.extract(r[1], {row["company"]: names.get(row["company"], [])} if row["company"] else names)
                row.update(rating=found.get("rating", ""), tp=str(found.get("tp") or ""), cmp=str(found.get("cmp") or ""),
                           report_date=found.get("date", ""), headline=found.get("headline", "")[:300])
                if not row["company"] and found.get("company"):
                    row["company"] = found["company"]
                row["read_note"] = "; ".join(msgs)[:300]
        except Exception as e:                       # one bad PDF must not stop the rest
            row["read_note"] = f"could not read: {type(e).__name__}"
        rows.append(row)
    out = pd.concat([old, pd.DataFrame(rows, columns=COLS)], ignore_index=True) if rows else old
    if rows:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        out.to_csv(OUT, index=False)
    return out


if __name__ == "__main__":
    cov = pd.read_csv(os.path.join(HERE, "pl_coverage.csv"), dtype=str)
    b = {t.replace(" IN", "").strip().upper(): t.strip() for t in cov["ticker"].dropna()}
    t = refresh(bb_of_code=b, company_of_bb={v: c for v, c in zip(cov["ticker"].str.strip(), cov["company"])})
    print(f"{len(t)} PL public reports on file · {int((t['rating'] != '').sum())} with a rating read · "
          f"{int((t['kind'] == 'company').sum())} company reports")
