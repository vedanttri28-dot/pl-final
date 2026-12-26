"""What each scheme is allowed to own, what each stock is, and whether the two fit.

Every ask on the dashboard goes through fit(): a transport fund is only asked about transport names, a midcap fund only
about midcaps, an index fund about nothing. No Streamlit in here, so tests and scripts/mandates.py use it as it is.

  profile()  one scheme's mandate: SEBI category (AMFI scheme summary document) or, for insurers, its name and benchmark
  tag()      one stock: AMFI cap bucket and rank, sector, PSU, related party
  fit()      may this scheme be asked about this stock, and if not, why
  assess()   one scheme-month against its mandate: pass / warning / fail / not assessable, with the numbers

Sources: assets/cap_list.csv (AMFI's average-market-cap list, published every six months: there is no monthly one),
assets/universe.csv (NSE, Yahoo), data/<house>/mandates.json (written by scripts/mandates.py).
"""
from __future__ import annotations

import csv
import functools
import html
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
CAP_LIST = os.path.join(HERE, "assets", "cap_list.csv")
CONTACTS = os.path.join(HERE, "assets", "client_contacts.csv")     # private, gitignored: absent on a public server
CAPS = ("Large", "Mid", "Small")
UNLISTED = "Unlisted / Other"
NOT_STOCK = {"ETF"}

# ── the SEBI categories: core cap band(s), floors in % of net assets, stock limit ───────────────────────────────────
# floors: {cap: min %}. band: the caps a new idea may come from (None = any).
RULES = {
    "Large Cap":       dict(band=("Large",), floors={"Large": 80}, equity=(80, 100)),
    "Mid Cap":         dict(band=("Mid",), floors={"Mid": 65}, equity=(65, 100)),
    "Small Cap":       dict(band=("Small",), floors={"Small": 65}, equity=(65, 100)),
    "Large & Mid Cap": dict(band=("Large", "Mid"), floors={"Large": 35, "Mid": 35}, equity=(70, 100)),
    "Multi Cap":       dict(band=None, floors={"Large": 25, "Mid": 25, "Small": 25}, equity=(75, 100)),
    "Flexi Cap":       dict(band=None, floors={}, equity=(65, 100)),
    "ELSS":            dict(band=None, floors={}, equity=(80, 100)),
    "Focused":         dict(band=None, floors={}, equity=(65, 100), stocks=30),
    "Thematic":        dict(band=None, floors={}, equity=(80, 100)),
    "Value":           dict(band=None, floors={}, equity=(65, 100)),
    "Contra":          dict(band=None, floors={}, equity=(65, 100)),
    "Dividend Yield":  dict(band=None, floors={}, equity=(65, 100)),
    "Quant / Factor":  dict(band=None, floors={}, equity=(65, 100)),
    "Retirement / Children": dict(band=None, floors={}, equity=(0, 100)),
    "Pension Equity":  dict(band=None, floors={}, equity=(0, 100)),
    "Hybrid":          dict(band=None, floors={}, equity=(0, 100)),
    "Index / Passive": dict(band=None, floors={}, equity=(95, 100)),
    "Limited disclosure": dict(band=None, floors={}, equity=(0, 100)),
    "Unclassified":    dict(band=None, floors={}, equity=(0, 100)),
}

# ── themes: name pattern -> the sectors (the dashboard's own labels) that belong ────────────────────────────────────
_IND = {"Capital Goods", "Electricals", "Iron & Steel", "Non - Ferrous Metals", "Construction Materials"}
NET = "Internet platforms"                   # Eternal, Swiggy: in NSE's transport, digital and consumption indices alike
# Autos belong: NSE's Transportation & Logistics index is mostly vehicle makers.
_TRANSPORT = {"Logistics", "Aviation", "Ship Building", "Automobile & Ancillaries", NET}
_CONSUME = {"FMCG", "Retailing", "Consumer Durables", "Automobile & Ancillaries", "Hospitality", "Alcohol", "Diamond & Jewellery", NET,
            "Telecom", "Media & Entertainment", "Textile", "Healthcare", "Realty", "Aviation", "Agri", "Paper", "Power"}
_FIN = {"Financials", "Ratings"}              # engine.py folds banks, lenders and insurers into Financials
THEMES = {      # order matters only for the label; a scheme named for two themes gets the union
    "Transport & Logistics": (r"transport|logistic", _TRANSPORT),
    "Banking & Financial Services": (r"\bbank|financ|\bbfsi\b", _FIN),
    "Technology": (r"technolog|\bteck\b|digital|\bit fund", {"IT", "Telecom", "Media & Entertainment", "Education & Training",
                                                               "Business Services", NET}),
    "Pharma & Healthcare": (r"pharma|health", {"Healthcare"}),
    "Auto": (r"\bauto", {"Automobile & Ancillaries"}),
    "Manufacturing": (r"manufactur", _IND | {"Automobile & Ancillaries", "Healthcare", "Chemicals", "Consumer Durables", "Textile",
                                              "Plastic Products", "Paper", "Ship Building", "Ferro Manganese", "Abrasives",
                                              "Inds. Gases & Fuels", "Crude Oil", "FMCG", "Alcohol", "Agri"}),
    "Infrastructure": (r"infra|build india|t\.?i\.?g\.?e\.?r", _IND | {"Infrastructure", "Power", "Crude Oil", "Telecom", "Logistics", "Realty",
                                                                "Gas Transmission", "Mining", "Aviation", "Ship Building",
                                                                "Inds. Gases & Fuels"}),
    "Energy & Resources": (r"energy|resource|\bpower\b", _IND | {"Power", "Crude Oil", "Gas Transmission", "Mining", "Inds. Gases & Fuels",
                                                         "Ferro Manganese", "Chemicals", "Paper"}),
    "Commodities": (r"\bcomma\b|commodit", {"Iron & Steel", "Non - Ferrous Metals", "Mining", "Crude Oil", "Chemicals", "Agri", "Paper",
                                            "Construction Materials", "Gas Transmission", "Ferro Manganese", "Power",
                                            "Inds. Gases & Fuels"}),
    "Consumption": (r"consum|gennext|rural|fmcg", _CONSUME),
    "Services": (r"\bservices\b", _FIN | {"IT", "Telecom", "Healthcare", "Logistics", "Aviation", "Hospitality", "Retailing",
                                          "Media & Entertainment", "Business Services", "Trading", "Realty", "Power", NET,
                                          "Education & Training"}),
    "Housing": (r"housing", _FIN | _IND | {"Realty", "Infrastructure", "Consumer Durables", "Plastic Products", "Chemicals"}),
}
# Themes our tags cannot test (parentage, screens, exports): only names already in the fund or its benchmark are asked.
UNTESTABLE = {"Defence": r"defen[cs]e", "MNC": r"\bmnc\b", "ESG": r"\besg\b|sustainab", "Innovation": r"innovat", "Conglomerate": r"conglomerate",
              "Exports": r"export", "Ethical / screened": r"ethical|^pure fund|shariah"}
EXCLUDED = {"Ethical / screened": {"Financials", "Alcohol", "Media & Entertainment"}}
# Named themes with no sector limit: business cycle, special situations.
OPEN_THEME = r"business cycle|special (opportunit|situation)|opportunities fund$|quality"

# Central and state government companies and public sector banks, by NSE symbol. Curated by hand (NSE's PSE, CPSE and PSU
# Bank indices plus other companies with a government majority). Subsidiaries of public banks (SBI Life, SBI Cards) are out.
PSU = frozenset("""SBIN BANKBARODA PNB CANBK UNIONBANK INDIANB BANKINDIA IOB CENTRALBK MAHABANK UCOBANK PSB J&KBANK LICI GICRE NIACL
PFC RECLTD IREDA IRFC HUDCO IFCI NTPC NTPCGREEN POWERGRID NHPC SJVN NLCINDIA COALINDIA ONGC OIL IOC BPCL HINDPETRO GAIL MRPL CHENNPETRO
HAL BEL BDL MAZDOCK COCHINSHIP GRSE BEML BHEL MIDHANI CONCOR IRCTC RVNL IRCON RITES RAILTEL SAIL NMDC NSLNISP NATIONALUM HINDCOPPER MOIL
KIOCL NBCC ENGINERSIN ITDC HMT MMTC STCINDIA RCF NFL FACT GMDCLTD GSPL GUJGASLTD GNFC GSFC TNPL MTNL ITI SCI SCILAL BALMLAWRIE
ANDREWYULE MSTCLTD DREDGECORP""".split())
PSU_NAMES = r"^(mahanadi coalfields|central mine planning|gspl transmission|gujarat energy|dredging corporation of india)"   # new or unlisted

# Companies of the house's own group, by name. Insurers may not be asked about them; for AMCs it is a flag (SEBI caps group
# exposure, it does not ban it).
GROUP = {"icici": r"^icici", "icicipension": r"^icici", "sbi": r"^sbi |^state bank of india", "sbimf": r"^sbi |^state bank of india",
         "hdfc": r"^hdfc", "bandhan": r"^bandhan", "baroda": r"^bank of baroda", "boi": r"^bank of india", "canara": r"^canara",
         "union": r"^union bank", "motilal": r"^motilal", "360one": r"^360 one", "sundaram": r"^sundaram", "licmf": r"^life insurance corp|^lic ",
         "absl": r"^aditya birla|^grasim|^hindalco|^ultratech|^vodafone idea|^century textiles",
         "tata": r"^tata |^titan|^trent|^voltas|^indian hotels|^rallis|^nelco", "franklin": r"^franklin", "abakkus": r"^abakkus",
         "groww": r"^billionbrains|^groww", "hsbc": r"^hsbc", "dsp": r"^dsp", "shriram": r"^shriram",
         "hdfclife": r"^hdfc", "lic": r"^life insurance corp|^lic |^idbi", "axismaxlife": r"^axis bank|^max financial", "kotaklife": r"^kotak",
         "bajajlife": r"^bajaj (finserv|finance|auto|housing|holdings)|^maharashtra scooters", "tataaia": r"^tata |^titan|^trent|^voltas|^indian hotels",
         "absli": r"^aditya birla|^grasim|^hindalco|^ultratech|^vodafone idea", "pnbmetlife": r"^punjab national bank|^pnb ",
         "canarahsbc": r"^canara", "indiafirst": r"^bank of baroda", "bhartiaxa": r"^bharti |^bharti$", "generali": r"^central bank of india",
         "axispension": r"^axis bank", "tatapension": r"^tata |^titan|^trent|^voltas|^indian hotels", "abslpension": r"^aditya birla|^grasim|^hindalco|^ultratech|^vodafone idea", "bandhanlife": r"^bandhan"}
INSURERS = {"icici", "sbi"}


NSE_SECTOR = {"Capital Goods": "Capital Goods", "Financial Services": "Financials", "Healthcare": "Healthcare", "Chemicals": "Chemicals",
              "Automobile and Auto Components": "Automobile & Ancillaries", "Fast Moving Consumer Goods": "FMCG",
              "Information Technology": "IT", "Consumer Durables": "Consumer Durables", "Metals & Mining": "Iron & Steel",
              "Power": "Power", "Construction": "Infrastructure", "Oil Gas & Consumable Fuels": "Crude Oil", "Realty": "Realty",
              "Construction Materials": "Construction Materials", "Textiles": "Textile", "Telecommunication": "Telecom",
              "Media Entertainment & Publication": "Media & Entertainment"}


def sector_name(s):
    s = re.sub(r"\s+", " ", str(s or "Others")).strip()
    return "Financials" if s in ("Bank", "Finance", "Insurance") else s


def norm(x):
    x = re.sub(r"\([^)]*\)", " ", str(x).lower().replace("&", " and "))
    x = re.sub(r"\b(limited|ltd|the|company|co|corporation|corpn|corp|india|of)\b", " ", re.sub(r"[^a-z0-9 ]", " ", x))
    return "".join(x.split())


# ── stocks ──────────────────────────────────────────────────────────────────────────────────────────────────────────
@functools.lru_cache(maxsize=2)
def _lists(mtime=None):
    """{as-of 'YYYY-MM': ({nse symbol: rank}, {name key: rank})}"""
    out = {}
    with open(CAP_LIST, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            sym, nam = out.setdefault(r["asof"], ({}, {}))
            if r["symbol"]:
                sym[r["symbol"]] = int(r["rank"])
            nam.setdefault(norm(r["company"]), int(r["rank"]))
    return out


@functools.lru_cache(maxsize=1)
def _symbols():
    """({BB code: NSE symbol}, {name key: NSE symbol}, {NSE symbol: sectors by NSE and Yahoo})"""
    bb, nam, sec = {}, {}, {}
    for r in csv.DictReader(open(os.path.join(HERE, "assets", "universe.csv"), encoding="utf-8")):
        nam[norm(r["company"])] = r["symbol"]
        s = {NSE_SECTOR.get(r["nse_industry"])} | ({NET} if r["yahoo_industry"] in ("Internet Retail", "Internet Content & Information") else set())
        sec[r["symbol"]] = frozenset(s - {None})
    for r in csv.DictReader(open(os.path.join(HERE, "assets", "nse_symbols.csv"), encoding="utf-8")):
        if r["symbol"]:
            bb[r["BB code"]] = r["symbol"].split(".")[0]
    return bb, nam, sec


def symbol(company, bb=None):
    b, n, _ = _symbols()
    bb = str(bb or "").strip()
    return b.get(bb) or n.get(norm(company)) or (bb.split()[0] if bb.endswith(" IN") else None)


def list_for(month=None):
    """The AMFI list in force for a month-end: funds have a month to move to a new list, so June's rules from July-end."""
    have = sorted(_lists())
    if not have:
        return None
    ok = [a for a in have if not month or a < month]
    return ok[-1] if ok else have[0]


def rank(company, bb=None, month=None):
    a = list_for(month)
    if a is None:
        return None
    sym, nam = _lists()[a]
    return sym.get(symbol(company, bb)) or nam.get(norm(company))


def bucket(r):
    return UNLISTED if r is None else "Large" if r <= 100 else "Mid" if r <= 250 else "Small"


@functools.lru_cache(maxsize=60000)
def tag(company, bb=None, sector=None, house=None, month=None):
    """dict(cap, rank, sector, sectors, psu, related, stock). sectors: the dashboard's label and NSE's industry; a stock is in
    a theme if either says so (ICICI's labels file Cummins under autos, NSE under capital goods)."""
    r, sym, sector = rank(company, bb, month), symbol(company, bb), sector_name(sector)
    g = GROUP.get(house)
    return dict(cap=bucket(r), rank=r, sector=sector, sectors=frozenset({sector}) | _symbols()[2].get(sym, frozenset()),
                psu=sym in PSU or bool(re.search(PSU_NAMES, str(company), re.I)),
                related=bool(g and re.search(g, str(company).strip(), re.I)),
                stock=sector not in NOT_STOCK and not re.search(r"\betf\b|mutual fund|bees$", str(company), re.I))


# ── schemes ─────────────────────────────────────────────────────────────────────────────────────────────────────────
_KIND = [("Index / Passive", r"\bindex\b|\betf\b|exchange traded|fund of fund|\bfof"),
         ("Hybrid", r"hybrid|balanced|asset allocation|equity savings|regular savings|arbitrage|multi asset"),
         ("Large & Mid Cap", r"large\s*(&|and|&amp;)\s*mid"),
         ("Multi Cap", r"multi\s*-?\s*cap"), ("Flexi Cap", r"flexi\s*-?\s*cap"), ("Small Cap", r"small\s*-?\s*cap"),
         ("Mid Cap", r"mid\s*-?\s*cap"), ("Large Cap", r"large\s*-?\s*cap|blue\s?chip"), ("Focused", r"\bfocus"),
         ("ELSS", r"\belss\b|tax saver|long term advantage|equity linked savings"), ("Contra", r"\bcontra\b"),
         ("Value", r"\bvalue\b"), ("Dividend Yield", r"dividend yield"),
         ("Quant / Factor", r"\bquant(amental)?\b|momentum|factor|minimum variance"),
         ("Retirement / Children", r"retirement|child|life cycle"), ("Pension Equity", r"\bnps\b|^scheme e\b")]


def _kind(text, themes=True):
    t = str(text or "")
    if themes and not re.search(_KIND[0][1] + "|" + _KIND[1][1], t, re.I) and theme_of(t)[0]:
        return "Thematic"
    return next((k for k, rx in _KIND if re.search(rx, t, re.I)), None)


def theme_of(name):
    """(labels, sectors allowed or None, sectors excluded, testable) from a scheme name."""
    lab = [k for k, (rx, _) in THEMES.items() if re.search(rx, name, re.I)]
    if "Banking & Financial Services" in lab and "Services" in lab:
        lab.remove("Services")
    if re.search(r"\bpsu\b", name, re.I):
        return ["PSU"], None, set(), True
    un = [k for k, rx in UNTESTABLE.items() if re.search(rx, name, re.I)]
    if un:
        return un, None, set().union(*(EXCLUDED.get(k, set()) for k in un)), False
    if lab:
        return lab, set().union(*(THEMES[k][1] for k in lab)), set(), True
    if re.search(OPEN_THEME, name, re.I):
        return ["Sector-agnostic"], None, set(), True
    return [], None, set(), True


def _partial(house):
    """The house publishes only each fund's largest holdings."""
    from providers.amc_registry import AMCS
    return bool(AMCS.get(house, {}).get("partial"))


def profile(house, fund, category=None, benchmark=None, description=None, risk=None, url=None, equity=None, kind=None):
    """The mandate of one scheme. kind: 'AMC' | 'Life insurer' | 'PMS' | 'AIF' ...; equity: (min, max) when the house prints it."""
    insurer = kind == "Life insurer"
    name = re.sub(r"\s+", " ", str(fund)).strip()
    category, benchmark, risk = (html.unescape(x) if isinstance(x, str) else x for x in (category, benchmark, risk))
    limited = kind in ("PMS", "AIF", "General insurer")
    by_name, by_cat = _kind(name), _kind(category, themes=False)
    if not by_cat and re.search(r"sector|thematic", str(category or ""), re.I):
        by_cat = "Thematic"
    if by_cat in ("Index / Passive", "Hybrid"):
        typ = by_cat                                    # 'Children's Fund' filed as hybrid is hybrid
    else:
        typ = by_name or by_cat
    if typ == "Thematic" and by_cat and by_cat not in ("Thematic", "Index / Passive", "Hybrid"):
        typ = by_cat                                    # 'Quality Fund' filed as Flexi Cap
    conf = "high" if by_cat else "medium" if by_name else "low"
    if insurer:
        conf = "medium" if by_name else "low"           # no filed category for ULIP funds: name and benchmark only
    basis = ("AMFI scheme summary document" if by_cat else "scheme name")
    if not typ:                                         # an insurer's own fund name says nothing: read its benchmark
        typ = "Flexi Cap" if kind in ("AMC", "Life insurer") else "Unclassified"
        basis = "no mandate wording found: treated as any-cap"
    lab, sectors, excl, testable = theme_of(name) if typ == "Thematic" else ([], None, set(), True)
    if typ == "Thematic" and not lab:
        lab, testable, conf = ["Theme not identified"], False, "low"
    if limited:
        typ, conf, basis = (typ if by_name else "Limited disclosure"), "low", "strategy name only"
    R = RULES[typ]
    top = re.search(r"top (\d{3})\b", name, re.I)
    band = R["band"]
    psu = lab == ["PSU"]
    lock = ("3 years" if typ == "ELSS" or re.search(r"\belss\b|tax (saver|fund)", name, re.I) else
            "5 years or to retirement / majority" if typ == "Retirement / Children" else
            "5 years (ULIP)" if insurer else None)
    universe = ("its index" if typ == "Index / Passive" else " + ".join(
        [f"{'/'.join(band).lower()} cap" if band else "any cap"] + ([f"top {top[1]} by market cap"] if top else [])
        + (["government-owned companies"] if psu else [", ".join(lab) + " sectors"] if sectors else
           [f"{', '.join(lab)}: not testable from sector tags"] if not testable else [])))
    return dict(schemeId=f"{house}:{name}", providerId=house, fund=name, sebiCategory=category, mandateType=typ,
                capBandRules=dict(R["floors"]), band=list(band) if band else None, maxRank=int(top[1]) if top else None,
                sectorThemeRules=dict(themes=lab, sectors=sorted(sectors) if sectors else None, excluded=sorted(excl),
                                      min=80 if typ == "Thematic" and (sectors or psu) else None, testable=testable),
                minMaxEquity=list(equity or R["equity"]), equitySource="house's own band" if equity else "category rule",
                stockCountLimit=None if insurer else R.get("stocks"), lockIn=lock, benchmark=benchmark, riskProfile=risk,
                styleTags=[typ] if typ in ("Value", "Contra", "Dividend Yield", "Quant / Factor") else [], psuFlag=psu,
                allowedUniverse=universe, description=description, sourceUrl=url, confidence=conf, basis=basis,
                kind=kind, limited=limited or _partial(house), sleeve="hybrid" if typ == "Hybrid" else "passive" if typ == "Index / Passive" else "equity")


def label(p):
    """The mandate group shown on screen: 'Mid Cap', 'Thematic · Technology'. Ratings never mix two of these."""
    th = p["sectorThemeRules"]["themes"]
    return p["mandateType"] + (" · " + " + ".join(th) if p["mandateType"] == "Thematic" else "")


@functools.lru_cache(maxsize=128)
def _saved(house, _mtime):
    with open(path(house), encoding="utf-8") as f:
        return json.load(f)


def path(house, what="mandates.json"):
    return os.path.join(HERE, "data", house, what)


def profiles(house, funds, kind="AMC"):
    """{fund: profile}. A fund the last build has not seen is classified from its name now, so nothing goes unchecked."""
    try:
        s = _saved(house, os.path.getmtime(path(house)))
    except (OSError, ValueError):
        s = {}
    return {f: s.get(f) or profile(house, f, kind=kind) for f in funds}


# ── do they fit ─────────────────────────────────────────────────────────────────────────────────────────────────────
MAX_STOCK = 10.0


def limit(p):
    """The most a fund may hold in one company, % of net assets: 10 for a diversified scheme, None for a sector, thematic or index
    fund. In the houses' own files no diversified fund buys past it (a few drift to 10.5% on price), and sector funds do."""
    return None if p["sleeve"] == "passive" or p["sectorThemeRules"]["themes"] else MAX_STOCK


def fit(p, t, known=True):
    """(ok, reason). known: the stock is already in the fund or its benchmark (matters for themes we cannot test)."""
    if t["related"] and p["kind"] == "Life insurer":
        return False, "related party: the insurer's own group"
    if not t["stock"]:
        return False, "fund unit or ETF, not a stock: information only"
    if p["sleeve"] == "passive":
        return False, "index fund: tracks its index, no active asks"
    if p["limited"] and not known:
        return False, "limited disclosure: only the disclosed holdings can be rated"
    if p["band"] and t["cap"] not in p["band"]:
        if t["cap"] == UNLISTED:
            return False, "not on AMFI's latest list (new or unlisted): cap unknown"
        return False, f"{t['cap'].lower()} cap (rank {t['rank']}): outside the {'/'.join(p['band']).lower()} cap band"
    if p["maxRank"] and (t["rank"] or 10 ** 6) > p["maxRank"]:
        return False, f"rank {t['rank'] or 'unknown'}: outside the top {p['maxRank']}"
    th = p["sectorThemeRules"]
    if p["psuFlag"] and not t["psu"]:
        return False, "not government-owned: outside the PSU mandate"
    if th["sectors"] and not t["sectors"] & set(th["sectors"]):
        return False, f"out of theme: {t['sector']} is not {' / '.join(th['themes'])}"
    if t["sector"] in th["excluded"]:
        return False, f"out of theme: {t['sector']} is screened out of {' / '.join(th['themes'])}"
    if not th["testable"] and not known:
        return False, f"{' / '.join(th['themes'])} cannot be checked from sector tags: only names already held or in the benchmark"
    return True, ""


def _floor(v, need, unknown):
    return "pass" if v >= need else "warning" if v + unknown >= need or v >= need - 5 else "fail"


ORDER = {"pass": 0, "warning": 1, "fail": 2}


def assess(p, holdings):
    """One scheme-month. holdings: [(weight % of net assets, tag[, part held through an ETF])], as disclosed, never rescaled.
    A floor fails only when what we can see proves it: cash and stock futures are not in these files, so a shortfall they
    could cover is a warning.

    dict(status, checks=[(what, status, detail)], in_pct, out_pct, n_out, n, caps). 'n/a' when the disclosure is too thin."""
    hs = [(float(h[0]), h[1]) for h in holdings if h[0] and h[0] > 0]
    own = sum(h[0] - (h[2] if len(h) > 2 else 0) for h in holdings if h[1]["related"] and h[1]["stock"])      # held directly
    stocks = [(w, t) for w, t in hs if t["stock"]]
    eq = sum(w for w, _ in hs)
    caps = {c: sum(w for w, t in stocks if t["cap"] == c) for c in (*CAPS, UNLISTED)}
    unknown = caps[UNLISTED] + max(0, 100 - sum(w for w, _ in stocks))   # untagged names, fund units, cash and futures
    out = [(w, t) for w, t in stocks if not fit(p, t)[0]] if p["sleeve"] != "passive" else []
    res = dict(in_pct=sum(w for w, _ in stocks) - sum(w for w, _ in out), out_pct=sum(w for w, _ in out), n_out=len(out),
               n=len(stocks), caps=caps, equity=eq)
    ck = []
    if p["limited"] or not hs:
        return dict(res, status="n/a", checks=[("Disclosure", "n/a", "only part of the portfolio is public: compliance is not judged")])
    lo, hi = p["minMaxEquity"]
    if p["sleeve"] != "passive":
        for c, need in p["capBandRules"].items():
            ck.append((f"{c} cap at least {need}%", _floor(caps[c], need, unknown), f"{caps[c]:.1f}% held"))
        th = p["sectorThemeRules"]
        if th["min"]:
            v = sum(w for w, t in stocks if (t["psu"] if p["psuFlag"] else t["sectors"] & set(th["sectors"])))
            ck.append((f"{' + '.join(th['themes'])} at least {th['min']}%", _floor(v, th["min"], unknown), f"{v:.1f}% held, by our sector tags"))
        elif not th["testable"]:
            ck.append((" + ".join(th["themes"]), "warning", "theme cannot be tested from sector tags"))
        if p["stockCountLimit"]:
            ck.append((f"At most {p['stockCountLimit']} stocks", "pass" if len(stocks) <= p["stockCountLimit"] else "warning",
                       f"{len(stocks)} held"))
    if p["sleeve"] != "hybrid" or p["equitySource"] != "category rule":
        ck.append((f"Equity {lo:g} to {hi:g}%", _floor(eq, lo, 100 - eq) if eq <= hi + 1 else "warning", f"{eq:.1f}% held"))
    if own > 0.05 and p["kind"] == "Life insurer":
        ck.append(("No own-group stock", "warning", f"{own:.1f}% held directly"))
    if p["kind"] == "Life insurer" and p["equitySource"] == "category rule":
        # IRDAI sets no cap floors for ULIP funds: the SEBI band is a yardstick here, so it can warn but not fail
        ck = [(a, "warning" if s == "fail" else s, d + " · SEBI band as a yardstick") for a, s, d in ck]
    return dict(res, status=max((s for _, s, _ in ck), key=ORDER.get, default="pass"), checks=ck)


def split_sleeves(profs):
    """Pure equity and hybrid books are never averaged together: the equity ones when both are present, plus what was left out."""
    eq = [f for f, p in profs.items() if p["sleeve"] != "hybrid"]
    return (eq, [f for f in profs if f not in eq]) if eq else (list(profs), [])


def groups(profs):
    """{mandate label: [funds]}, biggest group first: how a manager's funds are shown and rated."""
    g = {}
    for f in sorted(profs):
        g.setdefault(label(profs[f]), []).append(f)
    return dict(sorted(g.items(), key=lambda kv: (-len(kv[1]), kv[0])))


# ── contacts (a private local file; every rule works without naming anyone) ─────────────────────────────────────────
def contacts(house=None):
    """[{name, house, category, distribution, type, status}] from the private local file, or [] where it does not exist."""
    try:
        with open(CONTACTS, encoding="utf-8-sig") as f:
            return [r for r in csv.DictReader(f) if house is None or r["house"] == house]
    except OSError:
        return []


DECIDES = r"fund manager|chief investment|head of equity"
RESEARCH = r"analyst|research"


def contact_fit(c, p=None, managers=()):
    """('ok' | 'review' | 'no', reason) for one contact, and for one of the house's schemes if given."""
    if str(c.get("status") or "Active").lower() != "active":
        return "no", "contact is not active"
    if str(c.get("distribution")).strip().lower() == "no":
        return "no", "marked as not on the distribution list"
    typ = str(c.get("type") or "").strip()
    if typ and typ != "Domestic Institution":
        return "no", f"distribution type is {typ}, not a domestic institution"
    if p is not None and c.get("house") != p["providerId"]:
        return "no", "scheme belongs to a different institution"
    cat = str(c.get("category") or "")
    if p is not None and re.search(r"fund manager", cat, re.I) and managers and not any(same_person(c["name"], m) for m in managers):
        return "no", "not a manager of this scheme"
    if not typ:
        return "review", "distribution type is blank in the contact file"
    if re.search(DECIDES, cat, re.I):
        return "ok", f"{cat}: decides on the book"
    if re.search(RESEARCH, cat, re.I):
        return "ok", f"{cat}: covers names for the book"
    return "review", f"{cat or 'no category'}: not the person who decides on a stock"


def same_person(a, b):
    k = lambda n: [w for w in re.sub(r"[^a-z ]", " ", str(n).lower()).split() if len(w) > 1]
    a, b = k(a), k(b)
    return bool(a and b) and (a[0], a[-1]) == (b[0], b[-1])
