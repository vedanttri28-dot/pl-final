"""Names: one primary name per sector (and stock), any number of aliases.

assets/aliases.csv, columns kind, primary, aliases. Aliases are separated
by "|" or "/". Sector rows are applied when the holdings load, so e.g.
Bank, Finance and Insurance are pooled into Financials everywhere.
Pure Python (no Streamlit): engine.py imports it.
"""
import csv
import os
import re
from functools import lru_cache

ALIAS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "aliases.csv")
_DROP = {"ltd", "limited", "the", "co", "corp", "corporation", "inc", "plc"}


def norm(s):
    """Key for matching: lower case, & -> and, punctuation, suffixes and spaces dropped."""
    s = str(s or "").lower().replace("&", " and ")
    toks = [t for t in re.split(r"[^a-z0-9]+", s) if t and t not in _DROP]
    return "".join(toks)


def split_aliases(s):
    return [a.strip() for a in re.split(r"[|/]", str(s or "")) if a.strip()]


@lru_cache(maxsize=1)
def rows():
    if not os.path.exists(ALIAS_FILE):
        return ()
    with open(ALIAS_FILE, encoding="utf-8") as fh:
        return tuple((r.get("kind", "").strip().lower(), r.get("primary", "").strip(),
                      tuple(split_aliases(r.get("aliases"))))
                     for r in csv.DictReader(fh) if r.get("primary"))


@lru_cache(maxsize=1)
def _sector_map():
    m = {}
    for kind, primary, al in rows():
        if kind == "sector":
            for a in (primary,) + al:
                m[norm(a)] = primary
    return m


def canon_sector(name):
    """The primary sector name for any alias; unknown names pass through."""
    if not isinstance(name, str):
        return name
    clean = " ".join(name.split())                  # "Diamond  &  Jewellery" -> "Diamond & Jewellery"
    if clean.upper() == "OTHERS":                    # "OTHERS" and "Others" were two sectors
        clean = "Others"
    return _sector_map().get(norm(clean), clean)


def build_stock_index(entries, recency=None):
    """entries: {primary company name: [automatic aliases]} (BB code, ticker,
    NSE symbol, short name, PL's name...). Adds the user's `stock` rows.

    Returns dict:
      lookup    {norm(alias): primary}, ambiguous aliases left out
      extra     {primary: [user aliases]}, shown in search labels
      conflicts [(alias, [primaries])], an alias that names two companies
      unmatched [primary text of user rows that match no company]

    recency: {company: latest fund disclosure}. When one alias fits two
    spellings of a name (the index file and the fund file often differ),
    the one the funds hold most recently wins; a true tie stays a conflict.
    """
    recency = recency or {}
    auto = {}
    for prim, al in entries.items():
        for a in [prim] + [x for x in al if x]:
            auto.setdefault(norm(a), set()).add(prim)
    lookup, conflicts = {}, []
    for k, v in auto.items():
        if not k:
            continue
        if len(v) == 1:
            lookup[k] = next(iter(v))
            continue
        ranked = sorted(v, key=lambda c: str(recency.get(c, "")), reverse=True)
        if str(recency.get(ranked[0], "")) > str(recency.get(ranked[1], "")):
            lookup[k] = ranked[0]
        else:
            conflicts.append((k, sorted(v)))

    user, extra, unmatched = {}, {}, []
    for kind, primary, al in rows():
        if kind != "stock":
            continue
        prim = primary if primary in entries else lookup.get(norm(primary))
        if prim is None:
            unmatched.append(primary)
            continue
        for a in al:
            user.setdefault(norm(a), set()).add(prim)
            extra.setdefault(prim, []).append(a)
    for k, v in user.items():
        if len(v) == 1:
            lookup[k] = next(iter(v))            # the user's word wins
        else:
            conflicts.append((k, sorted(v)))
            lookup.pop(k, None)
    return dict(lookup=lookup, extra=extra, conflicts=conflicts, unmatched=unmatched)


def resolve(index, text):
    """Primary company for any alias, or None. Exact match on the normalised
    key, then once more without a trailing 'india' (PDFs often add it)."""
    k = norm(text)
    if not k:
        return None
    hit = index["lookup"].get(k)
    if hit is None and k.endswith("india"):
        hit = index["lookup"].get(k[: -len("india")])
    if hit is None:                         # "INFY IN", "INFY.NS", "INFY.BO" -> INFY
        bare = re.sub(r"(\s+IN|\.NS|\.BO)$", "", str(text).strip(), flags=re.I)
        if bare != str(text).strip():
            hit = index["lookup"].get(norm(bare))
    return hit
