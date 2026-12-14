"""PL Model Portfolio, read from PL's India Strategy PDF.

The table ("Model Portfolio v/s Nifty") has five columns:
    Sectors | Mcap (Rs bn) | Nifty Weightage (%) | PL Weightage (%) | Weights
Sector rows carry Overweight / Underweight in the last column; stock rows
carry a market cap. pdfplumber's plain text splits numbers ("6 .4"), so
the table is read by word position: each word is put in the column whose
header it sits under, and the characters in a cell are joined.

Nothing is inferred. A number that is not printed stays blank, and the
checks (stock weights add up to their sector's PL weight; sectors add up
to ~100%) are reported, not hidden. Output: assets/pl_model_portfolio.csv.
"""
import os
import re

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_FILE = os.path.join(HERE, "assets", "pl_model_portfolio.csv")
COLS = ["kind", "sector", "name", "mcap_bn", "nifty_wt", "pl_wt", "stance", "source", "as_of"]
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"


def find_pdf(folder=HERE):
    """The newest India Strategy PDF in the folder, or None."""
    pdfs = [os.path.join(folder, f) for f in os.listdir(folder)
            if f.lower().endswith(".pdf") and "strategy" in f.lower()]
    return max(pdfs, key=os.path.getmtime) if pdfs else None


def _num(cell):
    t = cell.replace(",", "").replace(" ", "").strip()
    try:
        return float(t)
    except ValueError:
        return None


def _as_of(pdf, path):
    for pg in pdf.pages[:20]:
        m = re.search(rf"as of\s+({_MONTHS})\s+(\d{{1,2}}),\s*(\d{{4}})", pg.extract_text() or "")
        if m:
            return pd.Timestamp(f"{m.group(1)} {m.group(2)} {m.group(3)}").strftime("%Y-%m-%d")
    m = re.search(r"(\d{2})-(\d{2})-(\d{2})", os.path.basename(path))
    return f"20{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


def parse(path):
    """Returns (DataFrame with COLS, list of check messages). Raises on no table."""
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        page = None
        for pg in pdf.pages:
            t = pg.extract_text() or ""
            if "Model Portfolio" in t and "Weightage" in t and "Mcap" in t:
                page = pg
                break
        if page is None:
            raise ValueError("No 'Model Portfolio v/s Nifty' table found in the PDF.")
        as_of = _as_of(pdf, path)
        words = page.extract_words()
        chars = page.chars

    def hdr(text, nth=0):
        hits = sorted((w for w in words if w["text"] == text), key=lambda w: w["x0"])
        return hits[nth]
    x_name = hdr("Sectors")["x0"]
    x_nifty0, x_pl0 = hdr("Weightage", 0)["x0"] - 7, hdr("Weightage", 1)["x0"] - 7
    x_stance = hdr("Weights")["x0"] - 10
    x_mcap0 = hdr("Mcap")["x0"] - 18
    top0 = hdr("Sectors")["top"] + 14            # below the header block

    # Lines from words; names and stances are words with letters (names
    # never contain digits). Numbers are rebuilt character by character,
    # because PL's PDF splits them ("1 0,671") and word boxes straddle columns.
    lines = {}
    for w in words:
        if w["x0"] < x_name - 2 or w["top"] < top0:
            continue
        key = next((k for k in lines if abs(k - w["top"]) < 3), w["top"])
        lines.setdefault(key, {"words": [], "chars": []})["words"].append(w)
    for c in chars:
        if c["x0"] >= x_mcap0 and c["text"] in "0123456789.,-":
            key = next((k for k in lines if abs(k - c["top"]) < 3), None)
            if key is not None:
                lines[key]["chars"].append(c)

    rows, sector = [], None
    for top in sorted(lines):
        ws = sorted(lines[top]["words"], key=lambda w: w["x0"])
        cells = {"name": [], "mcap": [], "nifty": [], "pl": [], "stance": []}
        for w in ws:
            if re.search(r"[A-Za-z]", w["text"]) or (w["x0"] < x_mcap0 and not re.search(r"\d", w["text"])):
                cells["stance" if w["x0"] >= x_stance else "name"].append(re.sub(r"[\d,.]+$", "", w["text"]))
        for c in sorted(lines[top]["chars"], key=lambda c: c["x0"]):
            x = c["x0"]
            zone = ("mcap" if x < x_nifty0 else "nifty" if x < x_pl0 else "pl" if x < x_stance else None)
            if zone:
                cells[zone].append(c["text"])
        name = re.sub(r"\s+", " ", " ".join(cells["name"])).strip()
        # "Com p a n y": rejoin letters pdfplumber split apart
        name = re.sub(r"\b(\w+) ((?:\w ){1,}\w)\b", lambda m: m.group(1) + m.group(2).replace(" ", ""), name)
        if not name or name.startswith(("PL Model Portfolio", "PL Research")):
            continue
        stance = " ".join(cells["stance"]).strip()
        nifty, pl = _num("".join(cells["nifty"])), _num("".join(cells["pl"]))
        name = name.strip()
        if stance in ("Overweight", "Underweight", "Neutral"):
            sector = name
            rows.append(dict(kind="sector", sector=name, name=name, mcap_bn=None,
                             nifty_wt=nifty, pl_wt=pl, stance=stance))
        elif name == "Cash":
            rows.append(dict(kind="cash", sector="Cash", name="Cash", mcap_bn=None,
                             nifty_wt=nifty, pl_wt=pl, stance=""))
        elif sector and cells["mcap"]:
            rows.append(dict(kind="stock", sector=sector, name=name, mcap_bn=_num("".join(cells["mcap"])),
                             nifty_wt=nifty, pl_wt=pl, stance=""))
    df = pd.DataFrame(rows, columns=COLS[:-2])
    df["source"], df["as_of"] = os.path.basename(path), as_of
    return df[COLS], checks(df)


def checks(df):
    out = []
    secs, stocks = df[df["kind"] == "sector"], df[df["kind"] == "stock"]
    tot = secs["pl_wt"].fillna(0).sum() + df.loc[df["kind"] == "cash", "pl_wt"].fillna(0).sum()
    out.append(("ok" if abs(tot - 100) <= 0.5 else "warn",
                f"{len(secs)} sectors, {len(stocks)} stocks; sector PL weights add to {tot:.1f}%."))
    for _, s in secs.iterrows():
        st_sum = stocks.loc[stocks["sector"] == s["sector"], "pl_wt"].fillna(0).sum()
        if s["pl_wt"] is not None and abs(st_sum - s["pl_wt"]) > 0.15:
            out.append(("warn", f"{s['sector']}: stocks add to {st_sum:.1f}% vs sector {s['pl_wt']:.1f}%."))
    if len(out) == 1:
        out.append(("ok", "Every sector's stocks add up to its PL weight."))
    return out


def load():
    """The saved model portfolio, or an empty frame."""
    if not os.path.exists(MODEL_FILE):
        return pd.DataFrame(columns=COLS)
    return pd.read_csv(MODEL_FILE)


def build(path=None):
    """Parse the PDF and return (df, checks, csv text). Does not save."""
    path = path or find_pdf()
    if not path:
        raise FileNotFoundError("No India Strategy PDF in the folder.")
    df, chk = parse(path)
    return df, chk, df.to_csv(index=False)


PAGES_FILE = os.path.join(os.path.dirname(MODEL_FILE), "pl_model_pages.json")


def _keys(sector):
    parts = re.split(r"\s+(?:and|&)\s+", sector)
    return [sector] + [p for p in parts if p != sector and len(p) >= 4]


def sector_pages(path, sectors, limit=6):
    """{sector: [page numbers]} where a line of the PDF starts with the
    sector's name (case-sensitive, whole word), i.e. where PL writes about
    it. Only page numbers are kept, so the broker reads PL's own words.
    Cached in assets/pl_model_pages.json per PDF file name."""
    import json
    name = os.path.basename(path or "")
    try:
        with open(PAGES_FILE, encoding="utf-8") as fh:
            cached = json.load(fh)
        if cached.get("pdf") == name and set(cached.get("pages", {})) >= set(sectors):
            return {s: cached["pages"][s] for s in sectors}
    except Exception:
        pass
    out = {s: [] for s in sectors}
    try:
        import pdfplumber
        pats = {s: [re.compile(r"^" + re.escape(k) + r"(?![A-Za-z])(?!\s+[\d.]+\s)") for k in _keys(s)]
                for s in sectors}
        with pdfplumber.open(path) as pdf:
            for i, pg in enumerate(pdf.pages, 1):
                lines = [ln.strip() for ln in (pg.extract_text() or "").splitlines()]
                for s in sectors:
                    if len(out[s]) < limit and any(p.match(ln) for p in pats[s] for ln in lines):
                        out[s].append(i)
        with open(PAGES_FILE, "w", encoding="utf-8") as fh:
            json.dump({"pdf": name, "pages": out}, fh, indent=1)
    except Exception:
        pass
    return out
