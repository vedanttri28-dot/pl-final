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
    return _canon_sector(name)


@lru_cache(maxsize=8192)   # a few dozen distinct sector strings, asked for ~270k times on a cold start
def _canon_sector(name):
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


# ── fund manager names: one spelling per person ─────────────────────────────
_FM_JUNK = re.compile(r"^(not applicable|n\.?a\.?|nil|none|-+)$|\d|\b(january|february|march|april|june|july|august|"
                      r"september|october|november|december)\b"
                      r"|\b(dealer|analyst|equity|debt|research|head|cio|officer|trader|foreign|overseas)\b", re.I)   # a job title, not a person


def _fm_person(p):
    p = re.sub(r"\s+", " ", str(p)).strip(" ,;()[]-./*\"'")
    p = re.sub(r"^(equity|debt|fixed income|overseas|foreign|commodit(y|ies)|gold)\s*(portion|investments?)?\s*[-:–]\s*",
               "", p, flags=re.I)                                        # 'Equity - Mr. Sachin Trivedi': the role, then him
    p = re.sub(r"^(Mr|Ms|Mrs|Dr|Shri|Smt)(\.\s*|\s+)", "", p, flags=re.I)
    p = re.sub(r"^(Mr|Ms|Mrs|Dr)(?=[A-Z][a-z])", "", p)                        # 'MrGopal Agrawal'
    return "" if not p or _FM_JUNK.search(p) else p


def _fm_key(p):
    t = [w for w in re.sub(r"[^a-z ]", " ", p.lower()).split() if len(w) > 1 or w == p.lower()]
    return (t[0], t[-1]) if len(t) >= 2 else tuple(t)


def _near(a, b):
    """Surnames one letter apart (dropped, added, changed or two swapped), both 6+ letters: a typo, not two people."""
    if min(len(a), len(b)) < 6 or abs(len(a) - len(b)) > 1 or a == b:
        return a == b
    if len(a) == len(b):
        diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1          # 'Agarwal' / 'Agrawal'
                                  and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    s, l = sorted((a, b), key=len)
    return any(l[:i] + l[i + 1:] == s for i in range(len(l)))


def _longer(ps, qs):
    """Every word of one spelling is in the other ('Renjith Sivaram' in 'Renjith Sivaram Radhakrishnan')."""
    w = lambda x: set(re.sub(r"[^a-z ]", " ", x.lower()).split())
    return any(len(w(a)) >= 2 and len(w(b)) >= 2 and (w(a) <= w(b) or w(b) <= w(a)) for a in ps for b in qs)


def canon_fm(series):
    """A FM column with one spelling per person: 'Sachin Dinesh Trivedi' and 'Sachin Trivedi', 'Dipan S. Parikh' and
    'Dipan Parikh', 'Raghavan Mj' and 'Raghavan MJ' are one person each (same first and last name). The shortest
    form wins, then the most used. Empty slots ('Not Applicable') and dates are dropped; a placeholder
    ('<fund> · manager not parsed') and an index row (FM == Fund) pass through unchanged."""
    import collections
    import pandas as pd
    s = pd.Series(series, dtype="string")
    split = lambda v: [x for x in (_fm_person(q) for q in re.split(r"\s*&\s*|\s*,\s*|\s+and\s+", v)) if x]
    uniq = s.dropna().unique()
    count = collections.Counter()
    for v in uniq:
        if " · " not in v:
            count.update(split(v))
    groups = collections.defaultdict(list)
    for p in count:
        groups[_fm_key(p)].append(p)
    # same first name and a surname that is one typo away ('Kulkari' / 'Kulkarni') or a longer form of the same name
    # ('Renjith Sivaram Radhakrishnan' / 'Renjith Sivaram'): one person
    keys = sorted(groups, key=lambda k: -sum(count[p] for p in groups[k]))
    for i, k in enumerate(keys):
        if k not in groups or len(k) != 2:
            continue
        for k2 in keys[i + 1:]:
            if k2 in groups and len(k2) == 2 and k2[0] == k[0] and (_near(k[1], k2[1]) or _longer(groups[k], groups[k2])):
                groups[k] += groups.pop(k2)
    best = {}
    for ps in groups.values():
        win = min(ps, key=lambda x: (len(x.split()), -count[x], -sum(c.isupper() for c in x)))
        best.update({p: win for p in ps})
    out = {}
    for v in uniq:
        if " · " in v:
            out[v] = v
            continue
        team = list(dict.fromkeys(best.get(p, p) for p in split(v)))
        out[v] = " & ".join(team) if team else v
    return s.map(lambda v: out.get(v, v) if isinstance(v, str) else v)
