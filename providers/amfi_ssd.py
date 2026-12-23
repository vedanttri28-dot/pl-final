"""Fund managers (and SEBI category, benchmark, ISINs) from AMFI's Scheme Summary Documents.

AMFI publishes one Scheme Summary Document (SSD) per scheme, filed by the AMC:
    https://portal.amfiindia.com/spages/SSD_<scheme_id>.xml
The scheme ids of a fund house come from AMFI's own scheme-details page API:
    https://www.amfiindia.com/api/populate-scheme?MF_ID=<mf_id>
and each fund house's mf_id is in that page, next to the AMC's legal name (the same name providers/amc_registry.py
uses). This is the first source for managers: the AMC's own filing, through AMFI. Factsheet PDFs come after.

An SSD names today's team only. For an earlier month a manager counts only from his 'since' month on; a month
before every listed 'since' gets no manager (said so), never today's names backdated.

Cached under data/amfi/: mf_ids.json, schemes/<mf_id>.json, ssd/<scheme_id>.xml (re-read after 7 days).
"""
from __future__ import annotations

import csv
import html
import json
import os
import re
import time

from providers.amc import http_get

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.join(HERE, "data", "amfi")
PAGE = "https://www.amfiindia.com/otherdata/scheme-details"
SCHEMES = "https://www.amfiindia.com/api/populate-scheme?MF_ID={}"
SSD = "https://portal.amfiindia.com/spages/SSD_{}.xml"
MAX_AGE = 7 * 86400
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _cached(path, url, max_age=MAX_AGE, timeout=60):
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age:
        return open(path, "rb").read()
    try:
        b = http_get(url, timeout)
    except Exception:
        if os.path.exists(path):                 # offline: the last copy is still the AMC's filing
            return open(path, "rb").read()
        raise
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as fh:
        fh.write(b)
    os.replace(path + ".tmp", path)
    return b


def mf_ids():
    """{AMC legal name: mf_id} and {fund house name: mf_id}, from the scheme-details page."""
    b = _cached(os.path.join(ROOT, "scheme_details_page.html"), PAGE, 30 * 86400).decode("utf-8", "ignore")
    out = {}
    for mid, mf, amc in re.findall(r'\\"mf_id\\":\\"(\d+)\\",\\"mf_name\\":\\"([^"\\]+)\\",\\"amc_name\\":\\"([^"\\]+)\\"', b):
        out[html.unescape(amc).strip()] = mid
        out[html.unescape(mf).strip()] = mid
    return out


def schemes(mf_id):
    """[{scheme_id, scheme_name}] for one fund house (every scheme AMFI has, old ones too)."""
    b = _cached(os.path.join(ROOT, "schemes", f"{mf_id}.json"), SCHEMES.format(mf_id))
    return json.loads(b)


def _since(t):
    """'Since Jan 2017' / 'Since 01-Jan-2017' / '01-01-2017' -> '2017-01' (month precision), else None."""
    t = str(t).lower()
    m = re.search(r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[-/ ,.]*(?:\d{1,2}(?:st|nd|rd|th)?[-/ ,.]+)?(\d{4})", t)
    if m:
        return f"{m[2]}-{MONTHS[m[1]]:02d}"
    if re.fullmatch(r"\s*4\d{4}\s*", t):               # quant files the date as Excel's day number
        import datetime
        return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(t))).strftime("%Y-%m")
    m = re.search(r"\b\d{1,2}[-/.](\d{1,2})[-/.](\d{4})\b", t)
    if m and 1 <= int(m[1]) <= 12:
        return f"{m[2]}-{int(m[1]):02d}"
    return None


OFFICIAL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "official_managers.csv")
ROLE = r"(assistant fund manager|associate fund manager|co[- ]?fund manager|fund manager|dedicated fund manager[^)]*|overseas[^)]*|primary)"


def _split_fm(text):
    """One SSD field, as AMCs file it, -> ordered list of entries. Seen: 'Bhavik Dave FM 1, Sushil Budhia FM 2',
    'FM 1 Rupesh Patel , FM 2 Ritesh Rathod', 'FM -1 A, FM -2 B (Assistant Fund Manager)', 'FM 1 - A, FM 2 - B',
    'A, B', 'A & B', 'A and B'."""
    text = re.sub(r"\s+", " ", html.unescape(html.unescape(str(text or "")))).strip()       # Groww files '&amp;amp;'
    if not text or text.upper() in ("NA", "N.A.", "-"):
        return []
    text = re.sub(r"\(\s*(w\.?\s?e\.?\s?f|since|from|with effect)[^)]*\)", " ", text, flags=re.I)   # BOI: 'Mr. A (w.e.f September 27, 2022)'
    text = re.sub(r"(?<!FM's )\([^()]*\)", lambda m: re.sub(r"\s*(?:[,;&]|\band\b)\s*", " / ", m[0]), text)     # '(Fund Manager & Dealer)': one role
    text = re.sub(r"\b((?:Mr|Ms|Mrs|Dr)\.?\s+)\1+", r"\1", text)                                   # Sundaram: 'Mr. Mr. A'
    text = re.sub(r"\bfor\s+(?:equity|debt|arbitrage|overseas|commodit)[^,;:]{0,25}:\s*", ",", text, flags=re.I)                                # Invesco: 'For Debt :Mr. A'
    text = re.sub(r"\s*/\s*(?=(?:Mr|Ms|Mrs|Dr)\.?\s)", ",", text)                                   # Canara: 'Ms. A/Mr. B'
    text = re.sub(r"[^,;:]*:\s*(?=FM\s*-?\s*\d)", ",", text, flags=re.I)     # 'Debt Portion: FM 4 - A': a heading, not a person
    if re.search(r"\bFund Manager\s*\d+\s*:", text, re.I):                # Unifi: 'Fund Manager 1: Mr. A ( CIO & Fund Manager)'
        text = re.sub(r"\([^)]*\)", lambda m: m[0].replace("&", "/"), text)
        text = re.sub(r"\bFund Manager\s*\d+\s*:", ",", text, flags=re.I)
    text = re.sub(r"\bFM\s*-?\s*\d+\s*[-:)]?", ",", text, flags=re.I)       # the 'FM n' tags only separate
    text = re.sub(r"^.*?\bmanaged by\b", "", text, flags=re.I)              # 'the scheme shall be managed by Mr. A'
    text = re.sub(r"\s+(?=(?:Mr|Ms|Mrs|Dr)\.?\s)", ",", text)               # 'Viraj Kulkarni Mr. Gautam Kaul': two people
    parts = [p.strip(" -:./") for p in re.split(r"\s*(?:,|;|&|\band\b|\n)\s*", text)]
    return [p for p in parts if p and not re.fullmatch(r"(?i)foreign( securities| investments?)?|overseas.*", p)]


# one person, spelt differently across a house's own filings: left alone, each spelling becomes its own manager
SAME = {"S. Bharath": "S Bharath", "Bharath S": "S Bharath", "Bharath": "S Bharath", "Dipan S. Parikh": "Dipan Parikh",
        "R. Srinivasan": "R Srinivasan", "Sanjeev sharma": "Sanjeev Sharma",
        "Nandik Malik": "Nandik Mallik", "Krishnaa Narayan": "Krishnaa N"}


def _person(entry):
    """'Yatin Matta (Assistant Fund Manager)' -> ('Yatin Matta', 'Assistant Fund Manager')."""
    role = re.search(r"\(([^)]*)\)", entry)
    name = re.sub(r"\([^)]*\)", "", entry)
    name = re.sub(r"^(Mr|Ms|Mrs|Dr|Shri|Smt)(\.\s*|\s+)", "", name.strip(), flags=re.I)
    name = re.sub(rf"\s*-?\s*{ROLE}\s*$", "", name, flags=re.I).strip(' -"')
    name = re.sub(r"\s+-\s*(equity|debt|arbitrage|overseas|commodit\w*)\b.*$", "", name, flags=re.I)     # SBI: 'A - Arbitrage'
    name = re.sub(r"(?<=[a-z]{2})\.$", "", name)
    name = SAME.get(name, name)
    return name, (role[1].strip() if role else None)


def _norm(label):
    return re.sub(r"[^a-z0-9]", "", str(label).lower())


def _sheet_fields(t):
    """{normalised label: value} from an SSD filed as a SpreadsheetML workbook; {} for the tagged layout."""
    if "<Fund_Manager_Name>" in t:
        return {}
    out = {}
    if "Row" not in t:         # quant: <Fund_Manager_1-Name>x</...>; Taurus and Unifi: a label tag followed by a value tag
        for tag, v in re.findall(r"<(Fund_Manager_\d+-\w+)>([^<]*)</", t):
            out.setdefault(_norm(tag), html.unescape(v).strip())
        for lab, v in re.findall(r"<(?:Node1|SCHEME_x0020_SUMMARY_x0020_DOCUMENT)>([^<]+)</[^>]+>\s*<(?:Node2|F3)>([^<]*)</", t):
            out.setdefault(_norm(lab), html.unescape(v).strip())
        return out
    for row in re.split(r"<(?:ss:)?Row\b", t)[1:]:     # split, not a lazy (.*?)</Row> match: that goes quadratic on <Row/>
        row = re.split(r"</(?:ss:)?Row>", row, maxsplit=1)[0]
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c.split(">", 1)[-1])).strip()
                 for c in re.split(r"<(?:ss:)?Cell\b", row)[1:]]
        cells = [c for c in cells if c and not re.fullmatch(r"\d+(\.\d+)?", c)]   # drop the row number
        if len(cells) >= 2:
            out.setdefault(_norm(cells[0]), cells[1])
    return out


def parse(xml, scheme_id=None):
    """dict(name, category, benchmark, allotment, isins, managers=[{name, role, since, source}])."""
    t = xml.decode("utf-8", "ignore") if isinstance(xml, bytes) else xml
    t = re.sub(r'(<\w+) type="\w+">', r"\1>", t)     # SBI: '<Fund_Name type="string">'
    items = re.findall(r"<item>\s*<Name>(.*?)</item>", " ".join(re.findall(r"<Fund_Manager_\d+>.*?</Fund_Manager_\d+>", t, re.S)), re.S)
    rows = _sheet_fields(t)            # some AMCs file the SSD as an Excel 2003 XML sheet: number | label | value

    def g(tag):
        m = re.search(rf"<{tag}>(.*?)</{tag}>", t, re.S)
        if m:
            return html.unescape(re.sub(r"\s+", " ", m[1])).strip()
        k = _norm(tag)
        v = rows.get(k) or next((v for lk, v in rows.items() if lk.startswith(k[:24]) or k.startswith(lk[:24])), "")
        return re.sub(r"[ \t]+", " ", v).strip()
    if items:                          # SBI: one <item> per manager, each with its own role and date
        part = lambda it, tag: html.unescape((re.search(rf"<{tag}>(.*?)</{tag}>", it, re.S) or ["", ""])[1]).strip()
        names = [html.unescape(it.split("</Name>")[0]).strip() for it in items]
        roles, since = ([part(it, x) for it in items] for x in ("FundManagerType", "FundManagerFromDate"))
        raw_names, raw_roles, raw_since = "; ".join(names), "; ".join(roles), "; ".join(since)
    elif rows and not rows.get("fundmanagername"):   # 'Fund Manager 1 Name', 'Fund Manager 2 Name', ...
        # 'Fund Manager 1 Name' or, at ABSL, 'Fund Manager I Name' / 'Fund Manager II Name'
        roman = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8}
        order = lambda n: int(n) if n.isdigit() else roman.get(n, 99)
        nums = sorted({m[1] for k in rows for m in [re.match(r"fundmanager(\d+|[iv]+)name$", k)] if m}, key=order)
        pick = lambda suf: "; ".join(rows.get(f"fundmanager{n}{suf}", "") for n in nums if rows.get(f"fundmanager{n}{suf}"))
        raw_names, raw_roles, raw_since = pick("name"), pick("typeprimarycomanagedescription"), pick("fromdate")
        names, roles, since = [], [], []
        for n in nums:                          # each slot keeps its own role and date ('November 3, 2023')
            ppl = _split_fm(rows.get(f"fundmanager{n}name", ""))
            names += ppl
            roles += [rows.get(f"fundmanager{n}typeprimarycomanagedescription", "")] * len(ppl)
            since += [rows.get(f"fundmanager{n}fromdate", "") if len(ppl) == 1 else ""] * len(ppl)
    else:
        raw_names, raw_roles, raw_since = (g(x) for x in ("Fund_Manager_Name", "Fund_Manager_Type_PrimaryComanageDescription",
                                                           "Fund_Manager_From_Date"))
        names, roles, since = _split_fm(raw_names), _split_fm(raw_roles), _split_fm(raw_since)
    src = SSD.format(scheme_id) if scheme_id else None
    mgrs, seen = [], set()
    for i, entry in enumerate(names):
        name, own_role = _person(entry)
        name = re.sub(r"\s*FM\s*-?\s*\d+\s*$", "", name, flags=re.I).strip()      # 'Not ApplicableFM 2'
        if (not name or not re.search(r"[A-Za-z]{2}", name) or name.casefold() in seen
                or re.fullmatch(r"(not applicable|n\.?a\.?|nil|none|-+)", name, re.I)          # an empty FM slot
                or re.search(r"\b(january|february|march|april|may|june|july|august|september|october|november|"
                             r"december)\b|\d", name, re.I)                                # a date, not a person
                or re.match(r"(associate |assistant |co-? ?)?fund manager\b", name, re.I)     # Bajaj: 'Fund Manager – Commodities'
                or re.search(r"\b(dealer|analyst|equity|debt|research|head|cio|officer|trader)\b", name, re.I)):  # a title
            continue
        seen.add(name.casefold())
        role = own_role or (roles[i] if i < len(roles) else roles[0] if len(roles) == 1 else "") or "Fund Manager"
        role = ("Assistant Fund Manager" if re.search(r"assist", role, re.I) else
                "Co-Fund Manager" if re.search(r"\bco", role, re.I) else
                "Fund Manager" if re.search(r"primary|fund manager", role, re.I) else role)
        at = raw_since.find(name)                # 'managed by A with effect from <date> and B with effect from <date>'
        when = (raw_since[at + len(name):at + len(name) + 60] if at >= 0 else
                since[i] if i < len(since) else since[0] if len(since) == 1 else "")
        mgrs.append(dict(name=name, role=role, since=_since(when), source=src))
    return dict(name=g("Fund_Name") or None, category=g("Category_as_Per_SEBI_Categorization_Circular") or None,
                benchmark=g("Benchmark_Tier_1") or None, risk=g("Riskometer_as_on_Date") or None,
                objective=g("Description_Objective_of_the_scheme")[:600] or None, allotment=g("Allotment_Date") or None,
                isins=re.findall(r"IN[FE][A-Z0-9]{9}", g("ISINs")), managers=mgrs)


def ssd(scheme_id):
    return parse(_cached(os.path.join(ROOT, "ssd", f"{scheme_id}.xml"), SSD.format(scheme_id)), scheme_id)


def official(scheme_id):
    """Managers read from the AMC's own fund page or factsheet, for a scheme whose AMFI summary document is missing (a
    new fund) or out of date (Motilal Oswal's still name people who left). Used ahead of AMFI's.
    assets/official_managers.csv: scheme_id, fund, manager, role, since, source."""
    with open(OFFICIAL, encoding="utf-8") as f:
        return [dict(name=r["manager"], role=r["role"], since=r["since"], source=r["source"])
                for r in csv.DictReader(f) if r["scheme_id"] == str(scheme_id)]


HISTORY = os.path.join(os.path.dirname(OFFICIAL), "manager_history.csv")


def history():
    """{scheme_id: [managers with since and until]} from assets/manager_history.csv, read from dated factsheets, scheme
    documents and change notices. AMFI only files today's team, so this is who ran the fund before. A row with no
    'until' is a current manager AMFI's file leaves blank, and is used only while AMFI names nobody."""
    out = {}
    with open(HISTORY, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.setdefault(r["scheme_id"], []).append(dict(name=r["manager"], role=r["role"], since=r["since"] or None,
                                                           until=r["until"] or None, source=r["source"], fund=r["fund"]))
    return out


def _key(s):
    s = re.sub(r"\([^)]*\)", " ", str(s))                    # '(Existing Number of Segregated Portfolios - 2)'
    s = re.sub(r"\bAlloc\b", "Allocation", re.sub(r"\bAdvt\b", "Advantage", s, flags=re.I), flags=re.I)   # Wealth Company's sheet names
    s = re.sub(r"\b(fund|scheme|plan)\b", " ", str(s).lower().replace("&", " and "))
    s = re.sub(r"\bchild(?:ren)?['\u2019]?s?(?: care| gift)?\b", "child", s)    # ICICI: 'Child Care Fund' is AMFI's 'Childrens Fund'
    return re.sub(r"[^a-z0-9]", "", s)


class Teams:
    """Managers for one fund house's funds, by the fund's short name, from AMFI's SSDs. Reads an SSD only for a
    fund it is asked about, once per run."""

    def __init__(self, amc_legal_name, short_name, log=print, house=None):
        self.short, self.log, self._got, self.missing = short_name, log, {}, set()
        try:
            mid = mf_ids().get(amc_legal_name) if amc_legal_name else None
            self.index, self.past = {}, history()
            for s in schemes(mid) if mid else []:
                self.index.setdefault(_key(short_name(s["scheme_name"])), []).append(s["scheme_id"])
            here = {x for v in self.index.values() for x in v}
            for sid, rows in self.past.items():         # a fund's earlier name leads to the same scheme; a house AMFI
                for r in rows if sid in here or (house and sid.startswith(house + "/")) else []:   # does not list: 'house/fund'
                    self.index.setdefault(_key(short_name(r["fund"])), [sid])
            for v in self.index.values():
                v.sort(key=lambda x: int(x) if x.isdigit() else 0, reverse=True)          # AMFI keeps dead ids beside the live one: newest first
            if not mid and amc_legal_name:
                log(f"AMFI SSD: no mf_id for {amc_legal_name!r}")
        except Exception as e:
            log(f"AMFI SSD: scheme list unreadable ({e!r})")
            self.index, self.past = {}, {}

    def team(self, fund, month):
        """[managers on this fund in month 'YYYY-MM'] per the SSD; [] if AMFI has no SSD for it or nobody listed
        had started by then."""
        sid = self.index.get(_key(fund))
        if not sid:
            self.missing.add(fund)
            return []
        sids, sid = sid, sid[0]
        if sid not in self._got:
            self._got[sid], err = [], None
            for x in (x for x in sids if x.isdigit()):
                try:
                    self._got[sid] = official(x) or ssd(x)["managers"]
                except Exception as e:
                    err = err or e
                if self._got[sid]:
                    break
            if err and not self._got[sid]:
                self.log(f"AMFI SSD {sids} ({fund}): unreadable ({err!r})")
        team = [dict(m, joint=None) for m in self._got[sid] if not m["since"] or m["since"] <= month]
        for m in (r for x in sids for r in self.past.get(x, [])):
            if ((m["since"] or "") <= month and (month <= m["until"] if m["until"] else not self._got[sid])
                    and m["name"] not in [t["name"] for t in team]):
                team.append({k: v for k, v in dict(m, joint=None).items() if k not in ("until", "fund")})
        # before today's equity managers started, the debt manager alone is not who ran the stocks: say unknown instead
        return [] if all(m["role"] in ("Debt portion", "Overseas portion") for m in team) else team


NOT_EQUITY = re.compile(r"liquid|overnight|money market|gilt|bond|duration|credit risk|corporate debt|banking (and|&) psu|"
                        r"floater|fixed (term|maturity)|\bFMP\b|interval|ultra short|low duration|\bETF\b|index fund|"
                        r"fund of funds?|\bFOF\b|arbitrage|gold|silver|nifty|sensex|\bseries\b|capital protection|"
                        r"dynamic bond|income fund|savings fund|segregated|\bCRISIL\b|target maturity|psu bond|\bSDL\b|"
                        r"dynamic term|medium (to long )?term|short term|government securities|floating|"
                        r"\blong term fund\b|\bcash\b", re.I)


def roster(amc_legal_name, log=print):
    """[{Fund, Managers, Since}] for every open equity / hybrid scheme AMFI lists for a fund house: who runs what,
    straight from the scheme summary documents, for a house whose portfolio files are not in yet."""
    from concurrent.futures import ThreadPoolExecutor
    ids = mf_ids()
    if amc_legal_name not in ids:
        raise KeyError(f"AMFI has no fund house named {amc_legal_name!r}")
    sc = schemes(ids[amc_legal_name])
    sc = sc if isinstance(sc, list) else sc.get("data", [])
    sc = [x for x in sc if not NOT_EQUITY.search(x.get("scheme_name") or "")]

    def one(x):
        try:
            return ssd(x.get("scheme_id"))
        except Exception as e:
            log(f"{x.get('scheme_name')}: scheme summary unreadable ({e})")
            return None

    out, seen, past = [], set(), history()
    with ThreadPoolExecutor(8) as ex:
        for x, r in zip(sc, ex.map(one, sc)):
            name = re.sub(r"\s+", " ", html.unescape((r or {}).get("name") or x.get("scheme_name") or "")).strip()
            if r and not r["managers"]:                  # AMFI's file is blank: the scheme document itself
                r["managers"] = [m for m in past.get(str(x.get("scheme_id")), []) if not m["until"]]
            if not r or not r["managers"] or name.casefold() in seen or NOT_EQUITY.search(name):
                continue
            seen.add(name.casefold())
            out.append(dict(Fund=name, Managers=" & ".join(m["name"] for m in r["managers"]),
                            Since="; ".join(f"{m['name']}: {m['since']}" for m in r["managers"] if m.get("since"))))
    return sorted(out, key=lambda d: d["Fund"])

