"""Which benchmark every fund is officially measured against, and which index on file stands for it.

The official name comes from AMFI's scheme performance page (the disclosure SEBI requires: each scheme against its first-tier
benchmark), saved in assets/amfi_performance.csv by scripts/amfi_performance.py. Schemes AMFI does not list (insurers, pension
funds) keep the benchmark their own factsheet prints.

    parse(text)      official text -> dict(name, legs=[(index, share)], kind)
    official(house)  {fund key: AMFI row}
    resolve(...)     {fund: dict(name, index, kind, source, ...)} for one house
    with_weights()   a holdings frame with its index rows put right
    blend_rows()     rows for benchmarks that mix indices, or an index with debt

kind says how good the yardstick is, and the app shows it:
    exact       the index itself
    near        a twin index from the other exchange (BSE Bankex read through the NIFTY BANK)
    equity leg  a stock-and-bond benchmark: only its equity index, at its share of the benchmark (CRISIL Hybrid 35+65 = 65% BSE 200)
    stand-in    the index publishes no weights we can read: the NIFTY 500 is shown and beating it is never called skill
"""
from __future__ import annotations

import functools
import html
import json
import os
import re

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
PERF = os.path.join(HERE, "assets", "amfi_performance.csv")
WEIGHTS = os.path.join(HERE, "assets", "index_weights.csv")
SOURCES = os.path.join(HERE, "assets", "index_sources.csv")
STAND_IN = "NIFTY 500"

# every spelling (letters and digits only, after _norm) -> the name the index carries on file
_NAMES = {
    "NIFTY 50": "nifty50 niftyfifty nse50 cnxnifty", "NIFTY NEXT 50": "niftynext50 niftyjunior", "NIFTY 100": "nifty100", "NIFTY 200": "nifty200",
    "NIFTY 500": "nifty500 cnx500", "NIFTY LargeMidcap 250": "niftylargemidcap250 niftylargeandmidcap250",
    "Nifty Midcap 150": "niftymidcap150", "Nifty Midcap 100": "niftymidcap100", "NIFTY MIDCAP 50": "niftymidcap50",
    "Nifty Smallcap 250": "niftysmallcap250 niftysmallcap100", "NIFTY SMALLCAP 50": "niftysmallcap50",
    "Nifty MidSmallcap 400": "niftymidsmallcap400 niftymidsmall400", "Nifty Total Market": "niftytotalmarket",
    "Nifty 500 Multicap 50:25:25": "nifty500multicap502525 niftymulticap502525",
    "S&P Bse Sensex": "bsesensex sensex bse30", "S&P Bse 100": "bse100", "S&P Bse 200": "bse200", "S&P Bse 500": "bse500",
    "BSE 1000": "bse1000", "S&P BSE 150 MidCap": "bsemidcap150 bse150midcap",
    "S&P BSE 250 SmallCap": "bse250smallcap bsesmallcap250", "BSE 250 LargeMidCap": "bse250largemidcap bselargemidcap250",
    "NIFTY BANK": "niftybank banknifty bsebankex", "Nifty Financial Services": "niftyfinancialservices niftyfinancialservice niftyfinservice bsefinancialservices",
    "Nifty Private Bank": "niftyprivatebank", "Nifty PSU Bank": "niftypsubank",
    "NIFTY IT": "niftyit", "BSE Teck": "bseteck bsetech", "NIFTY AUTO": "niftyauto bseauto", "NIFTY PHARMA": "niftypharma",
    "Nifty Healthcare": "niftyhealthcare", "BSE Healthcare": "bsehealthcare", "NIFTY FMCG": "niftyfmcg", "NIFTY METAL": "niftymetal",
    "NIFTY ENERGY": "niftyenergy", "NIFTY REALTY": "niftyrealty", "NIFTY MEDIA": "niftymedia",
    "Nifty Infrastructure": "niftyinfrastructure niftyinfra", "BSE India Infrastructure": "bseindiainfrastructure",
    "Nifty India Consumption": "niftyindiaconsumption niftyconsumption", "Nifty India Manufacturing": "niftyindiamanufacturing bseindiamanufacturing",
    "Nifty MNC": "niftymnc", "Nifty Services Sector": "niftyservicessector niftyservicesector", "Nifty PSE": "niftypse", "BSE PSU": "bsepsu",
    "Nifty Commodities": "niftycommodities", "BSE Housing": "bsehousing niftyhousing",
    "Nifty India Defence": "niftyindiadefence", "Nifty Capital Markets": "niftycapitalmarkets",
    "BSE Select Business Groups": "bseselectbusinessgroups niftyconglomerate50", "BSE Quality": "bsequality", "Nifty 200 Quality 30": "nifty200quality30",
    "NIFTY100 ESG": "nifty100esg", "Nifty 500 Shariah": "nifty500shariah bse500shariah", "Nifty 100 Equal Weight": "nifty100equalweight nifty100equalweighted",
    "Nifty Dividend Opportunities 50": "niftydividendopportunities50", "NIFTY500 Value 50": "nifty500value50",
}
ALIAS = {a: name for name, spellings in _NAMES.items() for a in spellings.split()}
# a different index over much the same stocks, because this one's weights are not on file: said on screen, never silent
NEAR = {"bsebankex": "BSE Bankex", "bseauto": "BSE Auto", "bseindiamanufacturing": "BSE India Manufacturing", "bse500shariah": "BSE 500 Shariah",
        "bsefinancialservices": "BSE Financial Services", "niftyhousing": "Nifty Housing", "niftyconglomerate50": "Nifty Conglomerate 50",
        "niftysmallcap100": "Nifty Smallcap 100"}

# stock-and-bond indices: (pattern on _norm text, equity index, group holding the equity share, or the share itself)
_BLENDS = [(r"^crisilhybrid(\d\d)(\d\d)", "S&P Bse 200", 2), (r"^crisilshorttermdebthybrid(\d\d)(\d\d)", "S&P Bse 200", 2),
           (r"^nifty50hybridcompositedebt(\d\d)(\d\d)", "NIFTY 50", 1), (r"^(nifty|crisil)(50)?equitysavings", "NIFTY 50", .35),
           (r"^crisilbalancedfundaggressive", "S&P Bse 200", .65), (r"^nifty50arbitrage", "NIFTY 50", None)]


LOOSE = {"niftyhousing", "niftyconglomerate50", "niftysmallcap100"}     # twins that drift 1-6 points a year from the real one: no verdicts


def _norm(text):
    t = html.unescape(str(text or "")).lower().replace("&", " and ")
    t = re.sub(r"\bs\s+and\s+p\b|\btotal\s+returns?(\s+index)?\b|\bfree float\b|\b(tri|tr|index|indices|the|of|benchmark|moderate|aggressive|conservative)\b", " ", t)
    return re.sub(r"[^a-z0-9]", "", t)


def _word(text):
    """The index a piece of text names in full, or None. Exact after clean-up: 'Nifty 500 Quality 50' is not the NIFTY 500."""
    n = _norm(text)
    if n in ALIAS:
        return ALIAS[n]
    m = re.fullmatch(r"(large|mid|small|largemid)cap(100|150|250)", n)      # 'Small Cap 250' with the exchange left out
    return ALIAS.get("nifty" + n) if m else None


def parse(text):
    """dict(name, legs, kind, note). legs: [(index on file, share of the benchmark)], shares below 1 for blends."""
    raw = re.sub(r"\s+", " ", html.unescape(str(text or ""))).strip(" .-:")
    raw = re.sub(r"^risk\W?o\W?meter\W*", "", raw, flags=re.I)                # a label the sheet reader picked up with the name
    name = re.sub(r"^S&P (?=BSE)", "", raw)                       # BSE dropped the S&P name in 2024
    name = re.sub(r"\s*\(?\b(TRI|Total Returns? Index|TR)\b\)?(\s*Index)?\s*$", "", name, flags=re.I).strip(" -") or None
    none = dict(name=name, legs=[(STAND_IN, 1.0)], kind="stand-in", note=None)
    if not name or name.lower() in ("nan", "none", "na", "n/a"):
        return dict(none, name=None, note="no benchmark published for this fund")
    hit = _word(raw)
    if hit:
        near = NEAR.get(_norm(raw))
        if _norm(raw) in LOOSE:
            return dict(name=name, legs=[(hit, 1.0)], kind="stand-in", note=f"weights of {near} are not on file; shown against the {hit}, the nearest index that is, so a gap to it is not a verdict on the manager")
        return dict(name=name, legs=[(hit, 1.0)], kind="near" if near else "exact", note=f"{near}'s weights are not on file; shown against its closest twin, the {hit}" if near else None)
    n = _norm(raw)
    for pat, ix, share in _BLENDS:
        m = re.search(pat, n)
        if m and share is not None:
            s = share if isinstance(share, float) else int(m.group(share)) / 100
            # CRISIL writes 85+15 and 35+65: the bigger-equity wording is debt+equity, so 'Aggressive' always carries more equity
            if ix == "S&P Bse 200" and not isinstance(share, float):
                s = _crisil_share(raw, int(m.group(1)), int(m.group(2)))
            return dict(name=name, legs=[(ix, s)], kind="equity leg", note=f"the rest of this benchmark is debt, gold or cash; its equity part is {s:.0%} {ix}")
    legs = []
    marked = re.sub(r"(\(\s*\d+(?:\.\d+)?\s*%\s*\))(?=\s*[A-Za-z])", r"\1 +", raw) if re.match(r"\s*[A-Za-z]", raw) else raw   # 'Nifty 50 (80%) LiquiFEX (20%)'
    for part in re.split(r"\s*(?:\+|;|/|\band\b(?=\s*\(?\d)|&(?=\s*\(?\d))\s*", marked):
        pct = re.search(r"(\d+(?:\.\d+)?)\s*%", part)
        ix = _word(re.sub(r"\(?\d+(?:\.\d+)?\s*%\)?\*?", " ", part)) if pct else None
        if ix:
            legs.append((ix, float(pct.group(1)) / 100))
    if legs:
        eq = " and ".join(f"{s:.0%} {i}" for i, s in legs)
        if sum(s for _, s in legs) > .985:                                      # all equity: '67% NIFTY 50 / 33% NIFTY NEXT 50'
            return dict(name=name, legs=legs, kind="exact", note=None)
        return dict(name=name, legs=legs, kind="equity leg", note=f"the rest of this benchmark is debt, gold, silver or foreign stocks; its Indian equity part is {eq}")
    return dict(none, note=f"weights of {name} are not on file; shown against the {STAND_IN}, so a gap to it is not a verdict on the manager")


def _crisil_share(raw, a, b):
    """Equity share of a CRISIL hybrid. The name is debt+equity ('35+65 Aggressive', '85+15 Conservative'), except '65+35' and
    '75+25' where Conservative means the smaller number."""
    if re.search(r"conservative", raw, re.I):
        return min(a, b) / 100
    if re.search(r"aggressive", raw, re.I):
        return max(a, b) / 100
    return b / 100


def key(s):
    from providers.amfi_ssd import _key
    return _key(s)


@functools.lru_cache(maxsize=4)
def _perf(_mtime):
    return pd.read_csv(PERF)


def performance():
    """AMFI's official page as saved: one row per scheme with benchmark, 1/3/5/10-year returns and daily AUM."""
    try:
        return _perf(os.path.getmtime(PERF))
    except OSError:
        return pd.DataFrame(columns=["as_of", "house", "fund", "scheme", "benchmark", "category", "aum_cr"])


def official(house):
    """{fund key: AMFI row as a dict} for one house."""
    p = performance()
    return {key(r["fund"]): r for r in p[p["house"] == house].to_dict("records")}


def index_name(p):
    """The name the benchmark's rows carry on file: the index itself, or the blend's own name."""
    return p["legs"][0][0] if len(p["legs"]) == 1 and p["legs"][0][1] == 1 else p["name"]


def filed(house):
    """{fund key: benchmark text of the scheme summary document filed with AMFI}, saved by scripts/mandates.py."""
    import mandates as M
    try:
        with open(M.path(house, "filed_benchmarks.json"), encoding="utf-8") as fh:
            return {key(f): t for f, t in json.load(fh).items()}
    except (OSError, ValueError):
        return {}


def choose(page=None, document=None, own=None, as_of=None):
    """(parse(), source, date) from the three places a benchmark is stated. AMFI's page wins, unless the filed scheme document and the
    house's own file agree with each other against it: the page still had Groww ELSS on the BSE 500 a year after it moved to the Nifty 500.
    The house's monthly file goes before the filed document, which is updated least (Jio Large Cap: filed Nifty 100, really BSE 100)."""
    said = [(parse(t), src, day) for t, src, day in ((page, "AMFI scheme performance page (SEBI first-tier benchmark)", as_of),
                                                    (own, "the fund house's own document", None),
                                                    (document, "scheme summary document filed with AMFI", None)) if t and parse(t)["name"]]
    if len(said) == 3 and said[1][0]["legs"] == said[2][0]["legs"] != said[0][0]["legs"]:
        said = said[1:]
    return said[0] if said else (parse(None), "not published", None)


def resolve(house, funds, printed=None, have=()):
    """{fund: parse() + index, source, as_of}, the benchmark picked by choose(). have: indices the holdings file itself carries.
    A benchmark with no weights anywhere becomes a stand-in."""
    off, doc, out, known = official(house), filed(house), {}, set(weights()) | set(have)
    for f in funds:
        r = off.get(key(f))
        p, src, day = choose(r and r["benchmark"], doc.get(key(f)), (printed or {}).get(f), r and r["as_of"])
        if not all(i in known for i, _ in p["legs"]):
            p = dict(p, legs=[(STAND_IN, 1.0)], kind="stand-in",
                     note=f"weights of {p['name']} are not on file; shown against the {STAND_IN}, so a gap to it is not a verdict on the manager")
        out[f] = dict(p, source=src, as_of=day, index=index_name(p))
    return out


@functools.lru_cache(maxsize=2)
def _weights(_mtime):
    w = pd.read_csv(WEIGHTS)
    return {k: g for k, g in w.groupby("Index")}


def weights():
    try:
        return _weights(os.path.getmtime(WEIGHTS))
    except OSError:
        return {}


def month_dates(snap):
    """{month: date} for a house build: `snap` (the workbook's index dates) plus the last weekday of every other month whose index
    weights are on file, so a month the ICICI workbook skipped (Jan, May, Sep 2026) is no longer dropped from every other house."""
    months = {m for g in weights().values() for m in g["Month"].unique()}
    return {m: (pd.Timestamp(m + "-01") + pd.offsets.BMonthEnd(0)) for m in months} | snap


def with_weights(raw, wanted):
    """The holdings frame with its index rows put right: for every index in `wanted` or already in the file, the month-end weights
    an index fund publishes replace the workbook's own (whose sector sheets ignore the index's stock caps: ICICI Bank at 28% of the
    NIFTY BANK, not 15%, and whose March 2026 NIFTY 50 has no HDFC Bank). The workbook's rows stay for a month no fund covers."""
    from aliases import canon_sector
    ix = raw["is_index"]
    label = {f: _word(f) or f for f in raw.loc[ix, "Fund"].unique()}         # April 2025 spells it 'S&P BSE 100', May 'S&P Bse 100'
    raw = raw.assign(Fund=raw["Fund"].where(~ix, raw["Fund"].map(label)), FM=raw["FM"].where(~ix, raw["Fund"].map(label)))
    W, idx = weights(), raw[ix]
    dates = {d.strftime("%Y-%m"): d for d in sorted(raw.loc[~raw["is_index"], "Date"].unique())}
    sector = raw.dropna(subset=["Sector"]).sort_values(["is_index", "Date"], ascending=[False, True]).drop_duplicates("Company", keep="last")
    sector = dict(zip(sector["Company"], sector["Sector"]))          # one sector per company, the holdings file's
    use = [ix for ix in dict.fromkeys(list(idx["Fund"].unique()) + list(wanted)) if ix in W]
    if not use or not dates:
        return raw
    new = pd.concat([W[ix] for ix in use])
    new = new[new["Month"].isin(dates)]
    new = new.assign(Fund=new["Index"], FM=new["Index"], Date=new["Month"].map(dates), is_index=True, via_etf=0.0)
    new["Sector"] = new["Company"].map(sector).fillna(new["Sector"].map(canon_sector))
    old = raw["is_index"] & pd.MultiIndex.from_arrays([raw["Fund"], raw["Date"].dt.strftime("%Y-%m")]).isin(set(zip(new["Fund"], new["Month"])))
    return pd.concat([raw[~old], new[raw.columns]], ignore_index=True)


def blend_rows(lt, benches):
    """Rows for the benchmarks that are not an index of their own: a hybrid's equity index at its share, a two-index mix."""
    own = {k: g for k, g in lt[lt["is_index"]].groupby("Fund")}
    out, done = [], set()
    for b in benches:
        if b["index"] in done or len(b["legs"]) == 1 and b["legs"][0][1] == 1:
            continue
        done.add(b["index"])
        if not all(i in own for i, _ in b["legs"]):
            continue
        parts = [own[i].assign(Weight=lambda x, s=s: x["Weight"] * s) for i, s in b["legs"]]
        common = set.intersection(*(set(p["Date"]) for p in parts))      # a month missing one leg would understate the blend
        g = pd.concat(parts)
        g = (g[g["Date"].isin(common)].groupby(["Date", "Company"], as_index=False)
              .agg(**{"Sector": ("Sector", "first"), "BB code": ("BB code", "first"), "Weight": ("Weight", "sum")}))
        out.append(g.assign(Fund=b["index"], FM=b["index"], is_index=True, via_etf=0.0))
    return pd.concat(out, ignore_index=True)[lt.columns] if out else lt.iloc[:0]
