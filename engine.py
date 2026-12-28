# =============================================================================
# engine.py  —  Analytics engine for PL Alpha Radar
#
# The holdings file gives us weights, not prices. This module recovers the
# price information that is hidden inside the benchmark weights, then uses it
# to score every active bet each fund manager has taken.
#
# HOW IT WORKS
#
# 1. In a market-cap weighted index with no rebalancing, a constituent's
#    weight moves only because its price moved relative to the index:
#
#        w_i(t+1) / w_i(t)  =  (1 + r_i) / (1 + R_index)
#
#    So the weight ratio IS the stock's relative return versus that index.
#
# 2. That identity was validated on this dataset: for stocks present in both
#    NIFTY 50 and NIFTY 100, the ratio of their two weight-ratios is constant
#    to within a 0.54%-0.75% coefficient of variation in every single period.
#    Real market-cap weights, behaving exactly as the formula predicts.
#
# 3. Because that constant equals (1 + R_other) / (1 + R_N50), we can derive
#    every other index's return from one anchor series. The anchor is the
#    published NIFTY 50 monthly return (see SOURCES below).
#
# 4. With index returns known, each stock's absolute return follows from
#    step 1, and a fund's return follows from its weights.
#
# SOURCES
#   NIFTY 50 monthly returns   chartmine.ai/seasonality/nifty-50
#   Risk-free rate (91-day T-bill, ~5.5% avg over the window)
#                              RBI auction results, rbi.org.in
#   NAV / AUM levels           PolicyBazaar, Morningstar India
#   Holdings and index weights icici_data.csv (monthly holdings export)
#
# CAVEAT WORTH KNOWING
#   Returns here are derived, not measured off a price feed. They are accurate
#   enough to rank and attribute bets, which is what a sales desk needs. They
#   are not a substitute for an official performance record.
# =============================================================================

import io
import re
import functools
import os
from collections import Counter

import numpy as np
import pandas as pd

# ── ANCHOR: NIFTY 50 MONTHLY TOTAL CHANGE (%) ────────────────────────────────
# Source: chartmine.ai/seasonality/nifty-50 (close-to-close monthly % change)
NIFTY50_MONTHLY = {
    (2025, 1): -0.6, (2025, 2): -5.9, (2025, 3):  6.3, (2025, 4):  3.5,
    (2025, 5):  1.7, (2025, 6):  3.1, (2025, 7): -2.9, (2025, 8): -1.4,
    (2025, 9):  0.8, (2025,10):  4.5, (2025,11):  1.9, (2025,12): -0.3,
    (2026, 1): -3.1, (2026, 2): -0.6, (2026, 3):-11.3, (2026, 4):  7.5,
    (2026, 5): -1.9, (2026, 6):  1.4, (2026, 7):  2.2, (2026, 8): -1.2,
    (2026, 9): -6.1, (2026,10):  1.9, (2026,11): 13.4,
}

# Risk-free rate, annualised. 91-day T-bill cut-offs ran roughly 5.2%-5.9%
# across the window (RBI auction results); 5.5% is the working average.
RISK_FREE_ANNUAL = 5.5

# Two consecutive constituent lists for the same index should rank their
# members almost identically: index weights are market-cap driven and move a
# few per cent a month. A Spearman correlation below this means the two lists
# do not describe the same index in the same order, which is a broken export,
# not a market move. Pinning across such a pair produces a wildly wrong
# return, so those periods are refused instead. 0.50 is deliberately far
# below anything a real reconstitution produces (the worst genuine
# two-month gap in this data sits near 0.89), so only clear corruption is
# caught.
INDEX_SCRAMBLE_RHO = 0.50

# A one-period move larger than this is far more likely to be a corporate
# action than a price move, so it is excluded from return aggregation.
# Genuine moves of this size happen, but only in tiny positions, whereas a
# mis-read demerger in a 3% holding distorts a whole month.
CORPORATE_ACTION_THRESHOLD = 45.0

# Indices whose weights are broken in the export (they sum to zero)
BROKEN_INDICES = {"NIFTY FULL SMALLCAP100", "Nifty500 Multicap 50:25:25"}

# The anchor index, and the indices used to classify market-cap buckets
ANCHOR_INDEX = "NIFTY 50"

CAP_BUCKETS = [
    # (bucket label, index names that define it, priority)
    ("Large", ["NIFTY 50", "NIFTY 100", "S&P BSE LargeCap", "S&P Bse 100"]),
    ("Mid",   ["Nifty Midcap 150", "Nifty Midcap 100", "NIFTY MIDCAP 50",
               "S&P BSE 150 MidCap", "S&P Bse Midcap"]),
    ("Small", ["Nifty Smallcap 250", "NIFTY SMALLCAP 50", "S&P BSE 250 SmallCap"]),
]

SECTOR_INDEX_MAP = {
    "Financials": "Nifty Financial Services",   # Bank + Finance + Insurance, pooled
    "Bank": "NIFTY BANK",
    "Finance": "Nifty Financial Services",
    "Insurance": "Nifty Financial Services",
    "IT": "NIFTY IT",
    "Healthcare": "NIFTY PHARMA",
    "Automobile & Ancillaries": "NIFTY AUTO",
    "FMCG": "NIFTY FMCG",
    "Realty": "NIFTY REALTY",
    "Media & Entertainment": "NIFTY MEDIA",
    "Iron & Steel": "NIFTY METAL",
    "Non - Ferrous Metals": "NIFTY METAL",
    "Mining": "NIFTY METAL",
    "Power": "NIFTY ENERGY",
    "Crude Oil": "NIFTY ENERGY",
    "Gas Transmission": "NIFTY ENERGY",
}


# ─────────────────────────────────────────────────────────────────────────────
#  1. LOAD
# ─────────────────────────────────────────────────────────────────────────────
DATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "icici_data.csv")


_STOPW = {"ltd", "limited", "the", "and", "of", "co", "company", "corporation", "corp", "india", "inc", "plc"}


def company_names():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "company_names.csv")
    return _company_names(p, os.path.getmtime(p)) if os.path.exists(p) else {}


@functools.lru_cache(maxsize=1)
def _company_names(p, _mtime):
    """{spelling: (one name, BB code)} from assets/company_names.csv (scripts/company_names.py), {} when it is not there."""
    try:
        d = pd.read_csv(p, dtype=str).fillna("")
    except OSError:
        return {}
    return dict(zip(d["spelling"], zip(d["Company"], d["BB code"])))


def one_name(df):
    """Every spelling of a company becomes one name with one BB code, both from the same table: a code printed in the file gives way,
    since files carry old codes (LTIM IN) and other companies' codes (RBA IN on Vedanta Aluminium), and the PL rating is joined on it.
    Two spellings of one company in one book are two lines of it (a partly paid share, a second ISIN): their weights add up."""
    names = company_names()
    hit = df["Company"].map(names)
    ok = hit.notna()
    df["_src"] = df["Company"]
    df.loc[ok, "Company"] = hit[ok].str[0]
    if "BB code" in df.columns:
        known = ok & (hit.str[1].fillna("") != "")
        df.loc[known, "BB code"] = hit[known].str[1]
    return df


def _same_company(a, b):
    """Two spellings of one company: the first word agrees and most words
    overlap, or assets/aliases.csv lists one as an alias of the other."""
    import re as _re
    import aliases as _A
    tok = lambda x: [t for t in _re.sub(r"[^a-z0-9 ]", " ", str(x).lower().replace("&", " and ")).split()
                     if t not in _STOPW]
    ta, tb = tok(a), tok(b)
    if ta and tb and ta[0][:5] == tb[0][:5] and len(set(ta) & set(tb)) / min(len(set(ta)), len(set(tb))) >= .5:
        return True
    na, nb = _A.norm(a), _A.norm(b)
    for kind, prim, al in _A.rows():
        if kind != "stock":
            continue
        names = {_A.norm(prim)} | {_A.norm(x) for x in al}
        if na in names and nb in names:
            return True
    return False


BB_FIXES = []          # (company, bad code, owner) found by clean_bb_codes, for the Data tab


def clean_bb_codes(df):
    """Blank a Bloomberg code on rows of a company it does not belong to.

    The holdings file sometimes carries one company's code on another (the
    Vedanta demerger entities arrived with QUESS IN, CUBK IN, ...), which
    would attach the wrong PL rating. A code belongs to the company that
    carries it on the most rows. Another company may share it only when the
    two never appear on the same date (a rename: Macrotech -> Lodha).
    Otherwise the code is blanked on its rows: no rating rather than the
    wrong one.
    """
    BB_FIXES.clear()
    if "BB code" not in df.columns:
        return df
    code = df["BB code"].astype("string").str.strip().str.upper()
    ok = code.notna() & ~code.isin(["", "-", "NAN", "<NA>"])
    sub = df[ok].assign(_c=code[ok])
    sub = sub[sub.groupby("_c")["Company"].transform("nunique") > 1]             # nearly every code has one company: nothing to look at
    for c, g in sub.groupby("_c"):
        cos = g["Company"].value_counts()
        if len(cos) < 2:
            continue
        owner = cos.index[0]
        own_dates = set(g.loc[g["Company"] == owner, "Date"])
        for co in cos.index[1:]:
            if _same_company(co, owner):
                continue
            if set(g.loc[g["Company"] == co, "Date"]) & own_dates:
                df.loc[ok & (code == c) & (df["Company"] == co), "BB code"] = ""
                BB_FIXES.append((co, c, owner))
    return df


FUND_SPELLINGS = {"Dynamic P E Fund": "Dynamic P/E Fund", "Pension Multi Cap": "Pension Multi Cap Growth Fund"}

DEMERGED = {"itc hotels limited": ("ITC Hotels Ltd.", "ITCHOTEL IN"),
            "siemens energy india limited": ("Siemens Energy India Ltd.", "ENRIN IN"),
            "ntpc green energy limited": ("NTPC Green Energy Ltd.", "NTPCGREE IN")}       # three 2025 rows, and every house's NTPC Green became NTPC


def mend_source_rows(df):
    """ICICI's export, before anything reads it: the row's own source name ('Company_icici format') puts right three faults.
      * a blank Company: Flexi Growth Fund IV's whole June 2026 book has none, and was dropped
      * a Vedanta company written on another's row: May 2026 files Restaurant Brands Asia as Vedanta Aluminium, SRF and City Union Bank too
      * a demerged company filed under its parent (DEMERGED)"""
    if "Company_icici format" not in df.columns:
        return df
    src = df["Company_icici format"].astype("string").str.strip()
    named = src.notna() & (src != "")
    co = df["Company"].astype("string").str.strip()
    ved = r"vedanta|talwandi sabo|malco energy"                    # the last two are the old names of Vedanta Power and Vedanta Oil & Gas
    wrong = named & (co.isna() | (co == "") | (co.str.contains("vedanta", case=False, na=False) & ~src.str.contains(ved, case=False, na=False)))
    which = lambda s: s.str.lower().str.extract(r"vedanta (alum|power|oil|iron)", expand=False)
    wrong |= named & which(co).notna() & which(src).notna() & (which(co) != which(src))
    df.loc[wrong, "Company"] = src[wrong]
    for name, (company, bb) in DEMERGED.items():
        hit = src.str.lower() == name
        df.loc[hit, "Company"], df.loc[hit, "BB code"] = company, bb
    return df


def load_holdings(path=None):
    """Read and clean the holdings export. Returns a tidy long DataFrame."""
    built = False
    if path is None:
        import provider_ctx as PC  # the session's fund house; ICICI outside a session
        built = PC.current() != "icici"
        path = PC.info()["data"] if built else DATA_PATH
    df = pd.read_csv(path, encoding="utf-8-sig")
    df = mend_source_rows(df[df["Date"] != "Date"].copy())  # header rows are repeated inside the file by earlier appends
    for c in ("Fund", "FM"):
        df[c] = df[c].astype("string").str.strip()
    df["FM"] = df["FM"].fillna(df.groupby(["Fund", "Date"])["FM"].transform("first"))   # a row with no manager belongs to the rest of its book
    import aliases
    idx = df["FM"] == df["Fund"]
    df.loc[~idx, "FM"] = aliases.canon_fm(df.loc[~idx, "FM"])   # one spelling per manager, no 'Not Applicable'

    df["Date"] = pd.to_datetime(df["Date"], format="mixed", dayfirst=True, errors="coerce")
    df = df.dropna(subset=["Date", "Company"])

    df = one_name(df)

    # Months are appended to the bottom of this file as they arrive, so the
    # rows are not in date order. Every calculation downstream reads one
    # period against the next, so the sort happens here, once, before
    # anything else touches the frame. Sorting by Fund as well keeps each
    # book's rows together, which makes the double-book split below
    # deterministic rather than dependent on export order.
    df = df.sort_values(["Date", "Fund"], ascending=True,
                        kind="mergesort").reset_index(drop=True)

    # ── One sector label per company, for all time ───────────────────────
    # The source changed its sector taxonomy between vintages: 17 banks,
    # HDFC and Axis and Kotak among them, are filed under "Finance" in the
    # 2025 months and under "Bank" in the 2026 months. Left alone, a fund
    # looks like it held no banks for the first half of the window and a
    # quarter of the book in banks for the second half, so every sector
    # tilt, every Brinson attribution and every "what is he overweight"
    # line becomes an artifact of a relabelling rather than a position.
    #
    # The most recent label wins, because it is the taxonomy the desk will
    # recognise and the finer of the two. Applying it backwards makes the
    # sector series continuous, which is the whole point of a time series.
    # Within that latest month the most common label wins: one mislabelled row (NHPC filed once under
    # Consumer Durables in Nov 2026, next to eleven rows under Power) must not relabel the company.
    _lab = df.dropna(subset=["Sector"])
    _lab = _lab[_lab["Date"] == _lab.groupby("Company")["Date"].transform("max")]
    _last = (_lab.groupby(["Company", "Sector"]).size().rename("n").reset_index()
                 .sort_values(["Company", "n"], ascending=[True, False])
                 .drop_duplicates("Company").set_index("Company")["Sector"])
    _before = df["Sector"].copy()
    df["Sector"] = df["Company"].map(_last).fillna(df["Sector"])
    df.attrs["sector_relabelled"] = int((_before != df["Sector"]).sum())


    for c in ["Fund", "FM", "Company", "Sector"]:
        df[c] = (df[c].astype(str)
                 .str.replace("\xa0", "", regex=False)
                 .str.strip())

    df["Weight"] = pd.to_numeric(
        df["Weight"].astype(str).str.replace("%", "", regex=False).str.strip(),
        errors="coerce")
    df = df.dropna(subset=["Weight"])

    # Same fund, two spellings in the export
    df["Fund"] = df["Fund"].replace(FUND_SPELLINGS)

    df = _unstack_double_books(df)
    df = df.drop_duplicates(["Fund", "Date", "_src"])
    df["Weight"] = df.groupby(["Fund", "Date", "Company"])["Weight"].transform("sum")
    df = df.drop_duplicates(["Fund", "Date", "Company"])

    # Keep real month-end snapshots. ICICI's export tails off into stray daily
    # rows where only one or two funds report; those get dropped here. The other
    # houses' files are built one date a month, and a house may have two funds.
    if not built:
        per_date = df.groupby("Date")["Fund"].nunique()
        df = df[df["Date"].isin(per_date[per_date >= 5].index)]

    # A row is an index constituent when the "fund manager" is the index itself
    df["is_index"] = df["FM"] == df["Fund"]

    # ── One weight scale, whatever the file uses ────────────────────────
    # The CSV has held weights as "8.46%", as 8.46, and as 0.0846, sometimes
    # within one year. Everything downstream assumes percent, so a file
    # written in fractions would make every number in the app a hundred
    # times too small without erroring anywhere.
    #
    # The test is per book per month and reads the sum, not the maximum: a
    # list of weights sums to about 100 in percent or about 1 in fractions,
    # and that gap is unmissable, where a maximum of 0.9 could honestly be
    # either. A column-wide test would mangle a file carrying both.
    _sums = df.groupby(["Fund", "Date"])["Weight"].transform("sum")
    _frac = _sums.between(0.5, 2.0)
    if _frac.any():
        df.loc[_frac, "Weight"] = df.loc[_frac, "Weight"] * 100.0
        df.attrs["rescaled_to_percent"] = int(_frac.sum())
    else:
        df.attrs["rescaled_to_percent"] = 0

    # ── Drop corrupt index snapshots, here, once ────────────────────────
    # One NIFTY 500 block in this file has its weights scrambled against
    # the companies: June 2025 puts 4.1% in banks where every neighbouring
    # month puts 21%. index_returns() already refused to estimate returns
    # across it, but every other consumer -- active weights, active share,
    # attribution, the positioning tables -- went on reading it as gospel
    # and produced a one-month spike in whatever it touched.
    #
    # A block that cannot be trusted for returns cannot be trusted for
    # weights either, so it is removed at the door rather than guarded
    # against in a dozen places. What was dropped is recorded for the
    # Method page: silently deleting data is its own kind of wrong.
    _bad = corrupt_index_dates(df)
    if _bad:
        _mask = pd.Series(False, index=df.index)
        for _b, _d in _bad:
            _mask |= (df["is_index"] & (df["Fund"] == _b)
                      & (df["Date"] == _d))
        df.attrs["dropped_index_blocks"] = sorted(
            (str(b), pd.Timestamp(d).strftime("%b %Y")) for b, d in _bad)
        df.attrs["dropped_index_rows"] = int(_mask.sum())
        df = df[~_mask].reset_index(drop=True)
    else:
        df.attrs["dropped_index_blocks"] = []
        df.attrs["dropped_index_rows"] = 0
    df = df[~df["Fund"].isin(BROKEN_INDICES)]
    df["Sector"] = df["Sector"].replace("", "Unclassified").fillna("Unclassified")
    # One sector per alias group (assets/aliases.csv): Bank, Finance and
    # Insurance are pooled into Financials before any weight is summed.
    import aliases as _A
    df["Sector"] = df["Sector"].map(_A.canon_sector)
    df = df[df["Company"].str.lower() != "nan"]
    df = clean_bb_codes(df)

    # Every weight in the raw file is held directly. look_through() fills
    # this in for the part that arrives through an ETF, so a reader can
    # always tell a position somebody chose from one that came along inside
    # a wrapper.
    df["via_etf"] = 0.0
    # The Bloomberg ticker is carried through because it is the only
    # reliable key to PL's own research coverage: company name spellings
    # differ between the two files, tickers do not.
    if "BB code" in df.columns:
        df["BB code"] = (df["BB code"].astype("string")
                         .str.replace(r"\s+", " ", regex=True)
                         .str.strip().str.upper())
    else:
        df["BB code"] = pd.NA
    return df[["Fund", "FM", "Company", "Sector", "Date", "Weight",
               "is_index", "via_etf", "BB code"]]


def _nearest_snapshot(dates, target):
    """Pick the constituent snapshot to use for a date.

    Normally the latest snapshot on or before the target. Where the target
    predates every snapshot, the earliest is used instead rather than giving
    up: index composition drifts slowly, so June's Nifty Bank list is a fair
    stand-in for the previous November, whereas returning nothing silently
    disables ETF look-through for the early months and invents a ten-point
    rotation into banks the moment the first snapshot appears.
    """
    if not len(dates):
        return None
    prior = [d for d in dates if d <= target]
    return max(prior) if prior else min(dates)


def _unstack_double_books(df, over=110.0, eps=0.3):
    """Split fund-dates where the export stacked two portfolios in one block.

    On ten fund-dates the file lists a fund's holdings twice in a row: one
    complete book, then a second complete book, giving a weight sum near 195%.
    Left alone that inflates every weight, every active weight and every
    return for those months.

    The two are separable because each book is written in descending weight
    order. The second book begins at the single point where the weight jumps
    back up — 0.09% followed by 5.75%, say. Each affected fund-date has
    exactly one such reset, and the first book is the one whose holding count
    matches the surrounding months, so that is the one kept.

    Only fund-dates summing above `over` are touched; everything else is
    returned untouched.
    """
    # Runs before is_index is set on the frame, so derive it here. An index
    # row is one where the "fund manager" is the index itself.
    is_idx = df["FM"] == df["Fund"]
    funds = df[~is_idx]

    sums = funds.groupby(["Fund", "Date"])["Weight"].sum()
    suspect = sums[sums > over].index
    if len(suspect) == 0:
        return df

    drop = []
    for key in suspect:
        g = funds[(funds["Fund"] == key[0]) & (funds["Date"] == key[1])]
        w = g["Weight"].to_numpy()
        resets = [i for i in range(1, len(w)) if w[i] > w[i - 1] + eps]
        if not resets:
            continue
        drop.extend(g.index[resets[0]:].tolist())
    return df.drop(index=drop) if drop else df


# ─────────────────────────────────────────────────────────────────────────────
#  1b. ETF LOOK-THROUGH
# ─────────────────────────────────────────────────────────────────────────────
# Every fund in this complex runs 12%-14% in banking ETFs. Treated as single
# line items they are nonsense: each one looks like a large off-benchmark bet
# on a security the index has never heard of, no return can be derived for it,
# and the bank exposure it actually represents goes uncounted.
#
# Looking through replaces an ETF position with the index it tracks, scaled to
# the position size. A 3% holding in a Nifty Bank ETF becomes 3% spread across
# the Nifty Bank constituents at their index weights. Active weights, sector
# exposure, returns and coverage all become correct at once.
#
# It also resolves the ICICI Bank puzzle. These are ICICI Prudential Life's
# own funds and not one of them holds ICICI Bank directly, which looks like a
# huge underweight. They hold it through the bank ETFs instead.

ETF_UNDERLYING = [
    # (match these words in the holding name, index that it tracks)
    (("private", "bank"), "Nifty Private Bank"),
    (("psu", "bank"), "Nifty PSU Bank"),
    (("top", "10", "banks"), "NIFTY BANK"),   # BSE Top 10 Banks ≈ bank index
    (("bank",), "NIFTY BANK"),
    (("banking",), "NIFTY BANK"),
    (("technology",), "NIFTY IT"),
    (("it",), "NIFTY IT"),
]


def etf_mapping(df):
    """Map each ETF holding in the file to the index it tracks.

    Only names containing "ETF" are considered, so an operating company that
    happens to have a commodity in its name is never caught by accident.

    Returns {holding name: index name, ...} and a list of any unmapped ETFs.
    """
    available = set(df[df["is_index"]]["Fund"].unique())
    names = [c for c in df[~df["is_index"]]["Company"].unique()
             if "etf" in c.lower()]
    mapped, unmapped = {}, []
    for n in names:
        low = n.lower()
        hit = None
        for words, index_name in ETF_UNDERLYING:
            if all(w in low for w in words) and index_name in available:
                hit = index_name
                break
        if hit:
            mapped[n] = hit
        else:
            unmapped.append(n)
    return mapped, unmapped


def look_through(df, mapping):
    """Replace ETF positions with the underlying index constituents.

    Only fund rows are touched; the indices themselves are left alone. Where a
    fund holds a stock both directly and inside an ETF, the two weights are
    added, which is the correct economic exposure.

    Returns a DataFrame in the same shape as the input.
    """
    if not mapping:
        return df

    idx = df[df["is_index"]]
    funds = df[~df["is_index"]]

    # Constituent weights per index, by snapshot date
    by_index = {}
    for b in set(mapping.values()):
        g = idx[idx["Fund"] == b]
        if g.empty:
            continue
        by_index[b] = ({d: sub for d, sub in g.groupby("Date")},
                       sorted(g["Date"].unique()))

    is_etf = funds["Company"].isin(mapping)
    keep = funds[~is_etf]
    etfs = funds[is_etf]
    if etfs.empty:
        return df

    rows = []
    for r in etfs.itertuples(index=False):
        target = mapping.get(r.Company)
        if target not in by_index:
            continue
        snaps, dates = by_index[target]
        pick = _nearest_snapshot(dates, r.Date)
        if pick is None:
            continue
        cons = snaps[pick]
        tot = cons["Weight"].sum()
        if tot <= 0:
            continue
        # The ticker travels with the constituent, not the wrapper, so a
        # name reached through an ETF still joins to PL's coverage. It is
        # read by column rather than through itertuples, whose attribute
        # names cannot carry the space in "BB code".
        _co = list(cons["Company"])
        _se = list(cons["Sector"])
        _wt = list(cons["Weight"])
        _bb = (list(cons["BB code"]) if "BB code" in cons.columns
               else [None] * len(_co))
        for _co_i, _se_i, _wt_i, _bb_i in zip(_co, _se, _wt, _bb):
            part = r.Weight * _wt_i / tot
            rows.append((r.Fund, r.FM, _co_i, _se_i, r.Date,
                         part, False, part, _bb_i))

    if not rows:
        return df

    exploded = pd.DataFrame(
        rows, columns=["Fund", "FM", "Company", "Sector", "Date",
                       "Weight", "is_index", "via_etf", "BB code"])

    keep = keep.copy()
    if "via_etf" not in keep.columns:
        keep["via_etf"] = 0.0
    merged = pd.concat([keep, exploded], ignore_index=True)
    # Weight is the whole economic exposure, which is what every
    # calculation should use. via_etf is how much of it the manager did not
    # buy directly. Summing both keeps the pair consistent after a stock is
    # held two ways at once, which is common: the direct position and a
    # slice of the same name inside a sector ETF.
    merged = (merged.groupby(["Fund", "Date", "Company"], as_index=False)
                    .agg(FM=("FM", "first"), Sector=("Sector", "first"),
                         Weight=("Weight", "sum"),
                         via_etf=("via_etf", "sum"),
                         **{"BB code": ("BB code", "first")}))
    merged["is_index"] = False
    if "via_etf" not in idx.columns:
        idx = idx.assign(via_etf=0.0)
    COLS = ["Fund", "FM", "Company", "Sector", "Date", "Weight", "is_index",
            "via_etf", "BB code"]
    return pd.concat([merged[COLS], idx[COLS]], ignore_index=True)


# ─────────────────────────────────────────────────────────────────────────────
#  2. INDEX RETURNS
# ─────────────────────────────────────────────────────────────────────────────
def _anchor_period_return(d0, d1):
    """Compound the published NIFTY 50 monthly returns between two dates.

    A snapshot dated the 28th-31st is treated as that month's close, so the
    return from d0 to d1 is the product of the months after d0 up to and
    including d1's month.
    """
    months, y, m = [], d0.year, d0.month
    while (y, m) != (d1.year, d1.month):
        m += 1
        if m == 13:
            y, m = y + 1, 1
        months.append((y, m))
    r = 1.0
    for key in months:
        r *= (1 + NIFTY50_MONTHLY.get(key, 0.0) / 100.0)
    return r - 1.0


def index_integrity(df):
    """Rank-correlate each index's consecutive constituent lists.

    One bad export block poisons every index pinned through it, and the
    symptom is a derived index return of minus seventy per cent, which is
    obviously wrong but only if somebody looks. This finds those pairs by
    measurement rather than by eye.

    Returns a DataFrame: Fund, d0, d1, rho, common, scrambled.
    """
    COLS = ["Fund", "d0", "d1", "rho", "common", "scrambled"]
    idx = df[df["is_index"]]
    if idx.empty:
        return pd.DataFrame(columns=COLS)
    w = {(b, d): g.set_index("Company")["Weight"]
         for (b, d), g in idx.groupby(["Fund", "Date"])}
    rows = []
    for b, g in idx.groupby("Fund"):
        ds = sorted(g["Date"].unique())
        for d0, d1 in zip(ds, ds[1:]):
            a, c = w.get((b, d0)), w.get((b, d1))
            if a is None or c is None:
                continue
            a = a[~a.index.duplicated()]
            c = c[~c.index.duplicated()]
            k = a.index.intersection(c.index)
            if len(k) < 20:        # too short to judge; left alone
                continue
            # Spearman is Pearson on the ranks, computed here rather than
            # through corr(method="spearman"), which hands off to scipy.
            # scipy is not a dependency of this app and asking for one more
            # wheel on every cold start is not worth a function we can write
            # in one line.
            rho = a[k].rank().corr(c[k].rank())
            rho = float(rho) if pd.notna(rho) else 1.0
            rows.append({"Fund": b, "d0": d0, "d1": d1, "rho": rho,
                         "common": len(k),
                         "scrambled": rho < INDEX_SCRAMBLE_RHO})
    return pd.DataFrame(rows, columns=COLS)


def corrupt_index_dates(df, integrity=None):
    """Index snapshots whose constituent weights are scrambled.

    index_integrity() flags a transition, which implicates the two dates
    on either side of it equally. A genuinely corrupt snapshot is the one
    that looks wrong coming in AND going out, so condemning only the
    intersection names the bad month instead of punishing its innocent
    neighbours.

    Returns a set of (index name, date) pairs.
    """
    ii = integrity if integrity is not None else index_integrity(df)
    if ii is None or ii.empty:
        return set()
    bad = ii[ii["scrambled"]]
    out = set()
    for b, g in bad.groupby("Fund"):
        arriving, leaving = set(g["d1"]), set(g["d0"])
        for d in arriving & leaving:
            out.add((b, d))
    return out


def index_returns(df):
    """Period return for every index, in %.

    The anchor index uses published monthly data. Every other index is pinned
    to a known index through the shared-constituent weight-drift constant,
    which this dataset satisfies to better than 1%.

    Pinning spreads outward in hops, because not every index touches the
    anchor: NIFTY NEXT 50 and the midcap indices share no constituents with
    NIFTY 50 at all. They reach it through NIFTY 100 and NIFTY 500, which
    overlap both. Each hop needs at least MIN_OVERLAP shared names.

    Returns {index_name: {(d0, d1): return_pct}}
    """
    MIN_OVERLAP = 5
    idx = df[df["is_index"]]

    # Periods whose own constituent list is scrambled cannot be pinned from
    # or onto, so they are dropped before anything is computed. Dropping a
    # period loses one observation; keeping it corrupts every index that
    # reaches the anchor through it.
    _bad = index_integrity(df)
    BAD = set() if _bad.empty else {
        (r.Fund, r.d0, r.d1) for r in
        _bad[_bad["scrambled"]].itertuples(index=False)}

    # Pre-slice weights once: (index, date) -> Series
    wmap = {(b, d): g.set_index("Company")["Weight"]
            for (b, d), g in idx.groupby(["Fund", "Date"])}
    dates_of = {b: sorted(g["Date"].unique()) for b, g in idx.groupby("Fund")}

    # Every period we need a return for, per index
    want = {b: list(zip(ds, ds[1:])) for b, ds in dates_of.items()}

    known = {ANCHOR_INDEX: {
        (d0, d1): _anchor_period_return(pd.Timestamp(d0), pd.Timestamp(d1)) * 100
        for d0, d1 in want.get(ANCHOR_INDEX, [])
        if (ANCHOR_INDEX, d0, d1) not in BAD}}

    def pin(target, src, d0, d1):
        """Derive target's return over (d0,d1) from src's known return.

        For a stock in both indices the weight ratios share the same (1+r_i),
        which therefore cancels:

            k = [w_t(t1)/w_t(t0)] / [w_s(t1)/w_s(t0)]
              = [(1+r_i)/(1+R_t)] / [(1+r_i)/(1+R_s)]
              = (1+R_s) / (1+R_t)

        so the target return is (1+R_s)/k - 1. Note the division: k is the
        SOURCE over the TARGET, not the other way round. Multiplying here
        instead inverts every cross-index return, which shows up as derived
        midcap returns falling in a month the midcap index actually rose.
        """
        if (target, d0, d1) in BAD or (src, d0, d1) in BAD:
            return None
        s0, s1 = wmap.get((src, d0)), wmap.get((src, d1))
        t0, t1 = wmap.get((target, d0)), wmap.get((target, d1))
        if s0 is None or s1 is None or t0 is None or t1 is None:
            return None
        common = s0.index.intersection(s1.index) \
                        .intersection(t0.index).intersection(t1.index)
        common = [c for c in common if s0[c] > 0.05 and t0[c] > 0.05]
        if len(common) < MIN_OVERLAP:
            return None
        k = ((t1[common] / t0[common]) / (s1[common] / s0[common])).median()
        if not np.isfinite(k) or k <= 0:
            return None
        r_src = known[src][(d0, d1)] / 100.0
        return ((1 + r_src) / k - 1) * 100

    # Spread outward until nothing new can be pinned
    for _ in range(6):
        progress = False
        for target in sorted(want):
            for d0, d1 in want[target]:
                if (d0, d1) in known.get(target, {}):
                    continue
                # Prefer a source with the widest constituent list
                sources = sorted(
                    (s for s in known if (d0, d1) in known[s]),
                    key=lambda s: -len(wmap.get((s, d0), ())))
                for src in sources:
                    if src == target:
                        continue
                    v = pin(target, src, d0, d1)
                    if v is not None:
                        known.setdefault(target, {})[(d0, d1)] = v
                        progress = True
                        break
        if not progress:
            break

    return known


# ─────────────────────────────────────────────────────────────────────────────
#  3. STOCK RETURNS
# ─────────────────────────────────────────────────────────────────────────────
def stock_returns(df, idx_rets):
    """Absolute return per stock per period, in %.

    Each index a stock belongs to yields an independent estimate. We take the
    median across estimates, which washes out any single index's rebalancing
    noise. A stock entering or leaving an index is skipped for that estimate,
    so an index deletion is never mistaken for a price collapse.

    Returns a DataFrame: Company, d0, d1, ret_pct, n_sources
    """
    idx = df[df["is_index"]]
    rows = []

    for b, periods in idx_rets.items():
        sub = idx[idx["Fund"] == b]
        if sub.empty:
            continue
        by_date = {d: g.set_index("Company")["Weight"]
                   for d, g in sub.groupby("Date")}
        for (d0, d1), r_idx in periods.items():
            w0, w1 = by_date.get(d0), by_date.get(d1)
            if w0 is None or w1 is None:
                continue
            common = w0.index.intersection(w1.index)
            # A tiny starting weight makes the ratio unstable
            common = [c for c in common if w0[c] > 0.02 and w1[c] > 0.0]
            if not common:
                continue
            rel = (w1[common] / w0[common])
            absr = (rel * (1 + r_idx / 100.0) - 1) * 100
            for c, v in absr.items():
                rows.append((c, d0, d1, v))

    if not rows:
        return pd.DataFrame(columns=["Company", "d0", "d1", "ret_pct", "n_sources"])

    raw = pd.DataFrame(rows, columns=["Company", "d0", "d1", "ret_pct"])
    agg = (raw.groupby(["Company", "d0", "d1"])["ret_pct"]
              .agg(["median", "count"]).reset_index())
    agg.columns = ["Company", "d0", "d1", "ret_pct", "n_sources"]
    agg = agg[agg["ret_pct"].between(-95, 300)]

    # A demerger, split or large bonus issue moves an index weight without
    # moving shareholder value, and the weight-drift identity cannot tell the
    # difference. Vedanta is the clear case in this file: its NIFTY 100 weight
    # fell from 0.90% to 0.34% in April 2026 while "Vedanta Aluminium Metal
    # Ltd." appeared as a new constituent, which reads as a 59% collapse. It
    # was a demerger, and holders were made whole in the new entity.
    #
    # These observations are marked rather than silently kept. Fund returns
    # exclude them, and the weight they represent is reported as unpriced, so
    # the effect on coverage is visible instead of buried in the return.
    agg["extreme"] = agg["ret_pct"].abs() > CORPORATE_ACTION_THRESHOLD
    return agg


def cap_classification(df):
    """Map each stock to Large / Mid / Small from its index membership.

    Checked most-recent-date-first and in bucket priority order, so a stock
    promoted out of the midcap index is classified by where it sits now.
    """
    idx = df[df["is_index"]]
    latest_by_index = {}
    for b, g in idx.groupby("Fund"):
        d = g["Date"].max()
        latest_by_index[b] = set(g[g["Date"] == d]["Company"].unique())

    out = {}
    all_stocks = set(df[~df["is_index"]]["Company"].unique())
    for bucket, index_names in CAP_BUCKETS:
        members = set()
        for nm in index_names:
            members |= latest_by_index.get(nm, set())
        for s in members & all_stocks:
            out.setdefault(s, bucket)
    for s in all_stocks:
        out.setdefault(s, "Unlisted / Other")
    return out


# ─────────────────────────────────────────────────────────────────────────────
#  4. FUND RETURNS AND ATTRIBUTION
# ─────────────────────────────────────────────────────────────────────────────
def _ret_lookup(stk_rets, include_extreme=False):
    """Map (company, period) -> return, skipping probable corporate actions.

    Pass include_extreme=True only to inspect what was excluded.
    """
    has_flag = "extreme" in stk_rets.columns
    return {(r.Company, r.d0, r.d1): r.ret_pct
            for r in stk_rets.itertuples(index=False)
            if include_extreme or not has_flag or not r.extreme}


def fund_period_returns(df, stk_rets, bench_name):
    """Holdings-based return for every fund, period by period, in %.

    The fund's return is the weighted average return of the stocks it held at
    the start of the period, renormalised over the covered weight. Coverage is
    reported so a thinly-covered period can be discounted.

    Returns a DataFrame: Fund, d0, d1, fund_ret, bench_ret, active_ret, coverage
    """
    lut = _ret_lookup(stk_rets)
    funds = df[~df["is_index"]]
    bench = df[df["is_index"] & (df["Fund"] == bench_name)]

    fund_dates = sorted(funds["Date"].unique())
    bench_by_date = {d: g.set_index("Company")["Weight"]
                     for d, g in bench.groupby("Date")}
    bench_dates = sorted(bench_by_date)

    rows = []
    for d0, d1 in zip(fund_dates, fund_dates[1:]):
        # Benchmark return over the same window, from the same machinery.
        # Sector indices are only snapshotted a few times, so fall back to the
        # most recent prior constituent list. Composition drifts slowly, and
        # the return is recomputed from the constituents either way.
        pick = _nearest_snapshot(bench_dates, d0)
        bret = np.nan
        if pick is not None:
            b0 = bench_by_date[pick]
            num = den = 0.0
            for c, w in b0.items():
                r = lut.get((c, d0, d1))
                if r is not None:
                    num += w * r
                    den += w
            if den > 0:
                bret = num / den

        for f, g in funds[funds["Date"] == d0].groupby("Fund"):
            w = g.set_index("Company")["Weight"]
            num = den = 0.0
            for c, wt in w.items():
                r = lut.get((c, d0, d1))
                if r is not None:
                    num += wt * r
                    den += wt
            if den <= 0:
                continue
            fret = num / den
            rows.append({
                "Fund": f, "d0": d0, "d1": d1,
                "fund_ret": fret,
                "bench_ret": bret,
                "active_ret": fret - bret if pd.notna(bret) else np.nan,
                "coverage": 100 * den / w.sum() if w.sum() else 0,
            })
    return pd.DataFrame(rows)


def call_scorecard(df, stk_rets, bench_name, caps):
    """Score every active bet: was the manager right or wrong?

    For each fund, period and stock we take the active weight at the start of
    the period and the stock's relative return over it. Their product is the
    contribution to active return, in basis points. A bet is a HIT when the
    sign of the active weight matches the sign of the relative return -- he
    was overweight something that beat the index, or underweight something
    that lagged it.

    Returns a DataFrame of one row per bet.
    """
    lut = _ret_lookup(stk_rets)
    funds = df[~df["is_index"]]
    bench = df[df["is_index"] & (df["Fund"] == bench_name)]
    bench_by_date = {d: g.set_index("Company")["Weight"]
                     for d, g in bench.groupby("Date")}
    bench_dates = sorted(bench_by_date)
    sector_lut = dict(zip(funds["Company"], funds["Sector"]))

    fund_dates = sorted(funds["Date"].unique())
    rows = []

    for d0, d1 in zip(fund_dates, fund_dates[1:]):
        # Benchmark weights: exact date, else most recent prior snapshot
        pick = _nearest_snapshot(bench_dates, d0)
        if pick is None:
            continue
        bw = bench_by_date[pick]

        # Benchmark return for the period, to convert to relative returns
        num = den = 0.0
        for c, w in bw.items():
            r = lut.get((c, d0, d1))
            if r is not None:
                num += w * r
                den += w
        if den <= 0:
            continue
        bret = num / den

        for f, g in funds[funds["Date"] == d0].groupby("Fund"):
            fw = g.set_index("Company")["Weight"]
            universe = fw.index.union(bw.index)
            for c in universe:
                r = lut.get((c, d0, d1))
                if r is None:
                    continue
                f_w = float(fw.get(c, 0.0))
                b_w = float(bw.get(c, 0.0))
                active = f_w - b_w
                if abs(active) < 0.05:          # not a real bet
                    continue
                rel = r - bret                   # stock vs benchmark, in pp
                contrib_bps = active * rel       # %w x pp = bps of alpha
                rows.append({
                    "Fund": f, "d0": d0, "d1": d1, "Company": c,
                    "Sector": sector_lut.get(c, "Unclassified"),
                    "Cap": caps.get(c, "Unlisted / Other"),
                    "fund_wt": f_w, "bench_wt": b_w, "active_wt": active,
                    "stock_ret": r, "rel_ret": rel,
                    "contrib_bps": contrib_bps,
                    "side": "Overweight" if active > 0 else "Underweight",
                    "verdict": "Hit" if contrib_bps > 0 else "Miss",
                })
    return pd.DataFrame(rows)


def trade_outcomes(df, stk_rets, caps):
    """Did his buying and selling add value, and does he chase or fade momentum?

    For each consecutive pair of snapshots we look at the weight change he
    made, then at what the stock did NEXT period. That answers two separate
    questions a broker cares about:

      - timing skill: did he add before the stock outperformed?
      - behaviour:    does he add to winners (momentum) or losers (contrarian)?

    Returns a DataFrame: Fund, decision_date, Company, chg_bps, prior_rel,
    next_rel, timing (Good/Bad), style (Momentum/Contrarian)
    """
    lut = _ret_lookup(stk_rets)
    funds = df[~df["is_index"]]
    fund_dates = sorted(funds["Date"].unique())

    wide = {(f, d): g.set_index("Company")["Weight"]
            for (d, f), g in funds.groupby(["Date", "Fund"])}

    rows = []
    for i in range(1, len(fund_dates) - 1):
        d_prev, d_now, d_next = fund_dates[i-1], fund_dates[i], fund_dates[i+1]
        for f in funds["Fund"].unique():
            w_prev = wide.get((f, d_prev))
            w_now = wide.get((f, d_now))
            if w_prev is None or w_now is None:
                continue
            uni = w_prev.index.union(w_now.index)
            for c in uni:
                a = float(w_prev.get(c, 0.0))
                b = float(w_now.get(c, 0.0))
                chg = (b - a) * 100          # bps of portfolio weight
                if abs(chg) < 10:
                    continue
                prior = lut.get((c, d_prev, d_now))
                nxt = lut.get((c, d_now, d_next))
                if prior is None or nxt is None:
                    continue
                rows.append({
                    "Fund": f, "decision_date": d_now, "Company": c,
                    "Cap": caps.get(c, "Unlisted / Other"),
                    "chg_bps": chg,
                    "prior_ret": prior, "next_ret": nxt,
                    "action": ("Bought" if a == 0 else
                               "Sold out" if b == 0 else
                               "Added" if chg > 0 else "Trimmed"),
                    "timing": "Good" if chg * nxt > 0 else "Bad",
                    "style": "Momentum" if chg * prior > 0 else "Contrarian",
                })
    return pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
#  5. RISK METRICS
# ─────────────────────────────────────────────────────────────────────────────
def risk_metrics(fund_rets):
    """Sharpe, Treynor, Jensen's alpha and Information Ratio per fund.

    Monthly periods are annualised on the actual month count each period spans
    (two of the gaps in this export cover two months), so the compounding is
    not distorted by the missing snapshots.

      Sharpe  = (Rp - Rf) / sigma_p
      Treynor = (Rp - Rf) / beta
      Jensen  = Rp - [Rf + beta (Rm - Rf)]
      IR      = (Rp - Rm) / tracking error

    All four are annualised and expressed in %. Sharpe, Treynor and IR are
    ratios (unitless); Jensen's alpha is in % per year.
    """
    COLS = ["Fund", "months", "cum_return", "bench_cum_return", "ann_return",
            "bench_ann_return", "volatility", "bench_volatility", "beta",
            "sharpe", "treynor", "jensen_alpha", "info_ratio",
            "tracking_error", "growth_of_100", "bench_growth_of_100",
            "avg_coverage"]
    if fund_rets.empty:
        return pd.DataFrame(columns=COLS)

    out = []
    for f, g in fund_rets.groupby("Fund"):
        g = g.dropna(subset=["fund_ret", "bench_ret"]).sort_values("d0")
        if len(g) < 4:
            continue

        months = np.array([
            max(1, round((pd.Timestamp(b) - pd.Timestamp(a)).days / 30.44))
            for a, b in zip(g["d0"], g["d1"])])
        rp = g["fund_ret"].to_numpy() / 100.0
        rm = g["bench_ret"].to_numpy() / 100.0

        # Per-month rates, so unequal periods are comparable
        rp_m = (1 + rp) ** (1 / months) - 1
        rm_m = (1 + rm) ** (1 / months) - 1
        rf_m = (1 + RISK_FREE_ANNUAL / 100.0) ** (1 / 12) - 1

        n_months = months.sum()
        cum_p = np.prod(1 + rp) - 1
        cum_m = np.prod(1 + rm) - 1
        ann_p = (1 + cum_p) ** (12 / n_months) - 1
        ann_m = (1 + cum_m) ** (12 / n_months) - 1

        sd_p = rp_m.std(ddof=1) * np.sqrt(12)
        sd_m = rm_m.std(ddof=1) * np.sqrt(12)
        var_m = rm_m.var(ddof=1)
        beta = (np.cov(rp_m, rm_m, ddof=1)[0, 1] / var_m) if var_m > 0 else np.nan

        act_m = rp_m - rm_m
        te = act_m.std(ddof=1) * np.sqrt(12)

        rf = RISK_FREE_ANNUAL / 100.0
        out.append({
            "Fund": f,
            "months": int(n_months),
            "cum_return": cum_p * 100,
            "bench_cum_return": cum_m * 100,
            "ann_return": ann_p * 100,
            "bench_ann_return": ann_m * 100,
            "volatility": sd_p * 100,
            "bench_volatility": sd_m * 100,
            "beta": beta,
            "sharpe": (ann_p - rf) / sd_p if sd_p > 0 else np.nan,
            "treynor": (ann_p - rf) / beta * 100 if beta and beta > 0 else np.nan,
            "jensen_alpha": (ann_p - (rf + beta * (ann_m - rf))) * 100
                            if pd.notna(beta) else np.nan,
            "info_ratio": (ann_p - ann_m) / te if te > 0 else np.nan,
            "tracking_error": te * 100,
            "growth_of_100": 100 * (1 + cum_p),
            "bench_growth_of_100": 100 * (1 + cum_m),
            "avg_coverage": g["coverage"].mean(),
        })
    return pd.DataFrame(out, columns=COLS) if out else pd.DataFrame(columns=COLS)


# ─────────────────────────────────────────────────────────────────────────────
#  6. POSITION-LEVEL HELPERS (used by the UI)
# ─────────────────────────────────────────────────────────────────────────────
def bench_weights(df, bench_name, date):
    """Benchmark weights on a date, falling back to the latest prior snapshot."""
    b = df[df["is_index"] & (df["Fund"] == bench_name)]
    if b.empty:
        return pd.Series(dtype=float)
    pick = _nearest_snapshot(sorted(b["Date"].unique()), date)
    if pick is None:
        return pd.Series(dtype=float)
    return b[b["Date"] == pick].set_index("Company")["Weight"]


def positions(df, fund, date, bench_name, caps=None):
    """Fund vs benchmark on one date, with active weights."""
    bw = bench_weights(df, bench_name, date)
    g = df[~df["is_index"] & (df["Fund"] == fund) & (df["Date"] == date)]
    if g.empty:
        return pd.DataFrame()
    fw = g.set_index("Company")["Weight"]
    sect = g.set_index("Company")["Sector"]

    uni = fw.index.union(bw.index)
    # A benchmark name the fund does not own has no row in the fund's book,
    # so its sector used to come back empty and was filed as "Unclassified".
    # Summed across the index that produced a fake 5-8pp underweight in a
    # sector that does not exist. The index rows carry the sector, so take
    # it from there.
    missing = uni.difference(sect.index)
    if len(missing):
        b = df[df["is_index"] & (df["Fund"] == bench_name)
               & df["Company"].isin(missing)]
        sect = pd.concat([sect, b.drop_duplicates("Company")
                                 .set_index("Company")["Sector"]])
    r = pd.DataFrame(index=uni)
    r["fund_wt"] = fw.reindex(uni, fill_value=0.0)
    r["bench_wt"] = bw.reindex(uni, fill_value=0.0)
    r["active_wt"] = r["fund_wt"] - r["bench_wt"]
    r["Sector"] = sect.reindex(uni).fillna("Unclassified")
    if caps:
        r["Cap"] = [caps.get(i, "Unlisted / Other") for i in r.index]
    r["Status"] = np.where(r["active_wt"] > 0.1, "Overweight",
                   np.where(r["active_wt"] < -0.1, "Underweight", "Neutral"))
    r = r.reset_index().rename(columns={"index": "Company"})
    return r.sort_values("active_wt", ascending=False)


def active_share(df, fund, date, bench_name, normalise=True):
    """Active share, in %. Half the sum of absolute active weights.

    Cremers and Petajisto define this on two weight vectors that each sum
    to 100%. The holdings file does not oblige: a book reports 97% most
    months, 94% when the disclosure is partial, and one allocation fund
    reports 36% because the rest sits in debt that never appears here.

    Left alone, that shortfall is read as "underweight everything" and
    lands in the active share. The number then moves when the fund's cash
    moves and says nothing about stock selection, which is the one thing
    active share exists to measure. So both sides are rescaled to 100
    first, and what comes out describes the equity sleeve: of the money he
    has actually put in shares, how much sits somewhere other than the
    index.

    Pass normalise=False for the raw figure, which is worth seeing beside
    it when a book is a long way from fully invested.
    """
    p = positions(df, fund, date, bench_name)
    if p.empty:
        return np.nan
    fw, bw = p["fund_wt"].astype(float), p["bench_wt"].astype(float)
    if normalise:
        fs, bs = float(fw.sum()), float(bw.sum())
        if fs > 0:
            fw = fw * 100.0 / fs
        if bs > 0:
            bw = bw * 100.0 / bs
    return 0.5 * float((fw - bw).abs().sum())


def signals(df, bench_name, caps=None):
    """Latest-month position changes per fund, in bps of portfolio weight."""
    funds = df[~df["is_index"]]
    dates = sorted(funds["Date"].unique())
    if len(dates) < 2:
        return pd.DataFrame()
    d1, d0 = dates[-1], dates[-2]

    # A fund that simply did not report in the later month would otherwise
    # show every holding as "Exited" — a complete liquidation that never
    # happened. Compare only funds present on both dates.
    both = (set(funds[funds["Date"] == d0]["Fund"])
            & set(funds[funds["Date"] == d1]["Fund"]))
    funds = funds[funds["Fund"].isin(both)]
    if funds.empty:
        return pd.DataFrame()

    cur = funds[funds["Date"] == d1].set_index(["Fund", "Company"])["Weight"]
    prv = funds[funds["Date"] == d0].set_index(["Fund", "Company"])["Weight"]
    uni = cur.index.union(prv.index)

    r = pd.DataFrame({
        "cur_wt": cur.reindex(uni, fill_value=0.0),
        "prev_wt": prv.reindex(uni, fill_value=0.0),
    }).reset_index()
    r["chg_bps"] = (r["cur_wt"] - r["prev_wt"]) * 100

    r["signal"] = np.select(
        [(r["prev_wt"] == 0) & (r["cur_wt"] > 0),
         (r["cur_wt"] == 0) & (r["prev_wt"] > 0),
         r["chg_bps"] > 15,
         r["chg_bps"] < -15],
        ["New position", "Exited", "Adding", "Trimming"],
        default="Unchanged")

    bw = bench_weights(df, bench_name, d1)
    r["bench_wt"] = r["Company"].map(bw).fillna(0.0)
    r["active_wt"] = r["cur_wt"] - r["bench_wt"]
    r["stance"] = np.where(r["active_wt"] > 0.1, "OW",
                   np.where(r["active_wt"] < -0.1, "UW", "Neutral"))
    if caps:
        r["Cap"] = r["Company"].map(lambda c: caps.get(c, "Unlisted / Other"))

    sect = dict(zip(funds["Company"], funds["Sector"]))
    r["Sector"] = r["Company"].map(lambda c: sect.get(c, "Unclassified"))
    return r[r["signal"] != "Unchanged"].copy()


# ─────────────────────────────────────────────────────────────────────────────
#  7. COMPARISON CURVES  (fund vs index, stock vs index, sector vs index)
# ─────────────────────────────────────────────────────────────────────────────
def growth_curves(fund_rets, funds=None):
    """Growth of Rs 100 for one or more funds and their benchmark.

    Returns a long DataFrame: Date, Series, value, kind
    where kind is "Fund" or "Benchmark". Every curve starts at 100 on the
    first snapshot date, so lines are directly comparable.
    """
    fr = fund_rets.dropna(subset=["fund_ret"]).sort_values("d0")
    if funds:
        fr = fr[fr["Fund"].isin(funds)]
    if fr.empty:
        return pd.DataFrame(columns=["Date", "Series", "value", "kind"])

    rows = []
    for f, g in fr.groupby("Fund"):
        g = g.sort_values("d0")
        v = 100.0
        rows.append({"Date": g["d0"].iloc[0], "Series": f,
                     "value": v, "kind": "Fund"})
        for r in g.itertuples(index=False):
            v *= (1 + r.fund_ret / 100.0)
            rows.append({"Date": r.d1, "Series": f,
                         "value": v, "kind": "Fund"})

    # One benchmark curve, taken from whichever fund series is longest
    g = fr[fr["Fund"] == fr.groupby("Fund").size().idxmax()].sort_values("d0")
    g = g.dropna(subset=["bench_ret"])
    if not g.empty:
        v = 100.0
        rows.append({"Date": g["d0"].iloc[0], "Series": "Benchmark",
                     "value": v, "kind": "Benchmark"})
        for r in g.itertuples(index=False):
            v *= (1 + r.bench_ret / 100.0)
            rows.append({"Date": r.d1, "Series": "Benchmark",
                         "value": v, "kind": "Benchmark"})

    return pd.DataFrame(rows)


def stock_curves(stk_rets, idx_rets, companies, bench_name):
    """Growth of Rs 100 for individual stocks against the benchmark.

    Only periods the benchmark also covers are used, so each stock line and
    the benchmark line span the same window and can be read off against
    each other.

    Returns a long DataFrame: Date, Series, value, kind
    """
    bench_periods = idx_rets.get(bench_name, {})
    if not bench_periods:
        return pd.DataFrame(columns=["Date", "Series", "value", "kind"])
    periods = sorted(bench_periods)

    rows = []
    for c in companies:
        sub = stk_rets[stk_rets["Company"] == c]
        if sub.empty:
            continue
        lut = {(r.d0, r.d1): r.ret_pct for r in sub.itertuples(index=False)}
        # Needs the full window, else the line is not comparable
        if not all(p in lut for p in periods):
            continue
        v = 100.0
        rows.append({"Date": periods[0][0], "Series": c,
                     "value": v, "kind": "Stock"})
        for p in periods:
            v *= (1 + lut[p] / 100.0)
            rows.append({"Date": p[1], "Series": c, "value": v, "kind": "Stock"})

    v = 100.0
    rows.append({"Date": periods[0][0], "Series": bench_name,
                 "value": v, "kind": "Benchmark"})
    for p in periods:
        v *= (1 + bench_periods[p] / 100.0)
        rows.append({"Date": p[1], "Series": bench_name,
                     "value": v, "kind": "Benchmark"})

    return pd.DataFrame(rows)


def sector_returns(df, stk_rets, bench_name):
    """Sector-level returns and weights, for the fund and the benchmark.

    For each fund, period and sector we compute the weight held and the
    weighted return of that sector sleeve, plus the same for the benchmark.
    This separates two different questions: was he right to be overweight
    the sector, and was he right about which stocks inside it.

    Returns a DataFrame: Fund, d0, d1, Sector, fund_wt, fund_ret,
    bench_wt, bench_ret, bench_total
    """
    lut = _ret_lookup(stk_rets)
    funds = df[~df["is_index"]]
    bench = df[df["is_index"] & (df["Fund"] == bench_name)]
    if bench.empty:
        return pd.DataFrame()

    bench_by_date = {d: g for d, g in bench.groupby("Date")}
    bench_dates = sorted(bench_by_date)
    fund_dates = sorted(funds["Date"].unique())

    def sleeve(frame, d0, d1):
        """Weight and weighted return per sector for one holdings frame."""
        acc = {}
        for r in frame.itertuples(index=False):
            ret = lut.get((r.Company, d0, d1))
            s = acc.setdefault(r.Sector, [0.0, 0.0, 0.0])
            s[0] += r.Weight                       # total weight
            if ret is not None:
                s[1] += r.Weight * ret             # weight x return
                s[2] += r.Weight                   # covered weight
        return {k: (v[0], v[1] / v[2] if v[2] > 0 else np.nan, v[2])
                for k, v in acc.items()}

    rows = []
    for d0, d1 in zip(fund_dates, fund_dates[1:]):
        pick = _nearest_snapshot(bench_dates, d0)
        if pick is None:
            continue
        bframe = bench_by_date[pick]
        bsec = sleeve(bframe, d0, d1)
        bw_tot = sum(v[0] for v in bsec.values())
        num = sum(v[1] * v[2] for v in bsec.values() if pd.notna(v[1]))
        den = sum(v[2] for v in bsec.values() if pd.notna(v[1]))
        b_total = num / den if den > 0 else np.nan

        for f, g in funds[funds["Date"] == d0].groupby("Fund"):
            fsec = sleeve(g, d0, d1)
            fw_tot = sum(v[0] for v in fsec.values())
            for s in set(fsec) | set(bsec):
                fw, fr_, _ = fsec.get(s, (0.0, np.nan, 0.0))
                bw, br_, _ = bsec.get(s, (0.0, np.nan, 0.0))
                rows.append({
                    "Fund": f, "d0": d0, "d1": d1, "Sector": s,
                    "fund_wt": 100 * fw / fw_tot if fw_tot else 0.0,
                    "fund_ret": fr_,
                    "bench_wt": 100 * bw / bw_tot if bw_tot else 0.0,
                    "bench_ret": br_,
                    "bench_total": b_total,
                })
    return pd.DataFrame(rows)


def brinson_attribution(sec_rets, fund=None):
    """Split active return into sector allocation versus stock selection.

    Brinson-Fachler, per sector, summed over the whole window:

        Allocation = (Wp - Wb) x (Rb_sector - Rb_total)
                     was he right to over/under-weight the sector?
        Selection  = Wb x (Rp_sector - Rb_sector)
                     was he right about which stocks inside it?
        Interaction= (Wp - Wb) x (Rp_sector - Rb_sector)

    All three are in basis points of active return.

    Returns a DataFrame: Fund, Sector, allocation_bps, selection_bps,
    interaction_bps, total_bps, avg_active_wt
    """
    if sec_rets.empty:
        return pd.DataFrame()
    s = sec_rets.copy()
    if fund:
        s = s[s["Fund"] == fund]
    s = s.dropna(subset=["bench_ret", "bench_total"])

    wp, wb = s["fund_wt"] / 100.0, s["bench_wt"] / 100.0
    rp, rb = s["fund_ret"], s["bench_ret"]
    rbt = s["bench_total"]

    s["allocation_bps"] = (wp - wb) * (rb - rbt) * 100
    sel = wb * (rp.fillna(rb) - rb) * 100
    inter = (wp - wb) * (rp.fillna(rb) - rb) * 100
    s["selection_bps"] = sel
    s["interaction_bps"] = inter
    s["total_bps"] = s["allocation_bps"] + sel + inter
    s["active_wt"] = s["fund_wt"] - s["bench_wt"]

    out = (s.groupby(["Fund", "Sector"])
            .agg(allocation_bps=("allocation_bps", "sum"),
                 selection_bps=("selection_bps", "sum"),
                 interaction_bps=("interaction_bps", "sum"),
                 total_bps=("total_bps", "sum"),
                 avg_active_wt=("active_wt", "mean"),
                 avg_fund_wt=("fund_wt", "mean"),
                 avg_bench_wt=("bench_wt", "mean"))
            .reset_index())
    return out.sort_values("total_bps", ascending=False)


def sector_curves(sec_rets, fund, sectors=None):
    """Growth of Rs 100 for a fund's sector sleeves against the same sectors
    in the benchmark. Shows where his stock picking inside a sector worked.

    Returns a long DataFrame: Date, Series, value, kind, Sector
    """
    s = sec_rets[sec_rets["Fund"] == fund].dropna(subset=["fund_ret"])
    if s.empty:
        return pd.DataFrame(columns=["Date", "Series", "value", "kind", "Sector"])
    if sectors:
        s = s[s["Sector"].isin(sectors)]

    rows = []
    for sec, g in s.groupby("Sector"):
        g = g.sort_values("d0")
        for label, col, kind in (("His " + sec, "fund_ret", "Fund"),
                                 ("Index " + sec, "bench_ret", "Benchmark")):
            gg = g.dropna(subset=[col])
            if gg.empty:
                continue
            v = 100.0
            rows.append({"Date": gg["d0"].iloc[0], "Series": label,
                         "value": v, "kind": kind, "Sector": sec})
            for r in gg.itertuples(index=False):
                v *= (1 + getattr(r, col) / 100.0)
                rows.append({"Date": r.d1, "Series": label,
                             "value": v, "kind": kind, "Sector": sec})
    return pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
#  8. BROKER-FACING SUMMARIES
# ─────────────────────────────────────────────────────────────────────────────
def hit_rates(score):
    """Per fund: how often his active bets worked, and what they earned.

    hit_rate counts bets; weighted_hit_rate weights each bet by how much
    active return it actually moved, so a right call on a 3% overweight
    counts for more than a right call on a 0.1% one.
    """
    COLS = ["Fund", "bets", "hits", "alpha_bps", "best_bps", "worst_bps",
            "hit_rate", "weighted_hit_rate"]
    if score.empty:
        return pd.DataFrame(columns=COLS)

    s = score.copy()
    s["is_hit"] = (s["verdict"] == "Hit").astype(float)
    s["absc"] = s["contrib_bps"].abs()
    s["hit_absc"] = s["absc"] * s["is_hit"]

    out = (s.groupby("Fund")
            .agg(bets=("is_hit", "size"),
                 hits=("is_hit", "sum"),
                 alpha_bps=("contrib_bps", "sum"),
                 best_bps=("contrib_bps", "max"),
                 worst_bps=("contrib_bps", "min"),
                 _absc=("absc", "sum"),
                 _hit_absc=("hit_absc", "sum"))
            .reset_index())
    out["hit_rate"] = 100 * out["hits"] / out["bets"]
    out["weighted_hit_rate"] = np.where(
        out["_absc"] > 0, 100 * out["_hit_absc"] / out["_absc"], np.nan)
    out = out.drop(columns=["_absc", "_hit_absc"])

    # Split by which side of the bet it was
    for side, label in (("Overweight", "ow"), ("Underweight", "uw")):
        sub = s[s["side"] == side]
        if sub.empty:
            continue
        agg = (sub.groupby("Fund")
                  .agg(**{f"{label}_bets": ("is_hit", "size"),
                          f"{label}_alpha_bps": ("contrib_bps", "sum"),
                          f"{label}_hits": ("is_hit", "sum")})
                  .reset_index())
        agg[f"{label}_hit_rate"] = (100 * agg[f"{label}_hits"]
                                    / agg[f"{label}_bets"])
        agg = agg.drop(columns=[f"{label}_hits"])
        out = out.merge(agg, on="Fund", how="left")
    return out


def holdings_continuity(df):
    """Check each fund's latest snapshot against its previous one.

    A real book keeps most of its names month to month. When a snapshot
    retains only a small share of the prior one, that is almost always a
    restatement, a fund merger or an export problem rather than trading, and
    it would otherwise show up as enormous turnover and put the fund top of
    the call list for no reason.

    Also flags a snapshot whose name list exactly matches another fund's,
    which is the signature of a duplicated export.

    Returns a DataFrame: Fund, prev_date, months_gap, n_prev, n_now,
    retained, retention_pct, turnover_per_month, twin, flag
    """
    funds = df[~df["is_index"]]
    latest = funds["Date"].max()
    cur_all = funds[funds["Date"] == latest]

    # Name sets at the latest date, to spot duplicated exports
    sets = {f: frozenset(g["Company"]) for f, g in cur_all.groupby("Fund")}

    rows = []
    for f, g in funds.groupby("Fund"):
        ds = sorted(g["Date"].unique())
        if len(ds) < 2 or ds[-1] != latest:
            continue
        d_prev, d_now = ds[-2], ds[-1]
        a = set(g[g["Date"] == d_prev]["Company"])
        b = set(g[g["Date"] == d_now]["Company"])
        kept = len(a & b)
        months = max(1, round((pd.Timestamp(d_now) - pd.Timestamp(d_prev)).days
                              / 30.44))
        w_prev = g[g["Date"] == d_prev].set_index("Company")["Weight"]
        w_now = g[g["Date"] == d_now].set_index("Company")["Weight"]
        uni = w_prev.index.union(w_now.index)
        turn = ((w_now.reindex(uni, fill_value=0)
                 - w_prev.reindex(uni, fill_value=0)).abs().sum()) * 100

        twin = next((o for o, s in sets.items()
                     if o != f and s == sets.get(f)), None)

        # Only low continuity is a data problem. An identical name list is
        # normal here: this complex runs the same strategy inside several
        # unit-linked wrappers, so Maximiser / II / V hold the same book at
        # slightly different weights. That is worth knowing but is not a
        # fault, and penalising it would mark most of the complex suspect.
        ret = 100 * kept / len(a) if a else np.nan
        flag = []
        if pd.notna(ret) and ret < 60:
            flag.append(f"only {ret:.0f}% of the previous book carried over — "
                        f"likely a restatement")
        if months > 1:
            flag.append(f"{months}-month gap")

        rows.append({
            "Fund": f, "prev_date": d_prev, "months_gap": months,
            "n_prev": len(a), "n_now": len(b), "retained": kept,
            "retention_pct": ret,
            "turnover_bps_per_month": turn / months,
            "twin": twin,
            "suspect": bool(pd.notna(ret) and ret < 60),
            "flag": "; ".join(flag),
        })
    return pd.DataFrame(rows)


def fund_families(df):
    """Group funds that hold the same names on the latest date.

    This complex runs one strategy inside several unit-linked wrappers, so
    several "different" funds are the same book. For a sales desk that is
    worth knowing twice over: one call can cover the whole family, and the
    same idea should not be pitched three times as though it were three
    independent decisions.

    Returns a list of lists, largest family first, singletons dropped.
    """
    funds = df[~df["is_index"]]
    latest = funds["Date"].max()
    cur = funds[funds["Date"] == latest]
    groups = {}
    for f, g in cur.groupby("Fund"):
        groups.setdefault(frozenset(g["Company"]), []).append(f)
    fams = [sorted(v) for v in groups.values() if len(v) > 1]
    return sorted(fams, key=len, reverse=True)


def target_score(df, score, signals_df, nav_table, caps):
    """Rank funds by how worth calling they are, with the reasons visible.

    A sales desk wants managers who are actually transacting, who take
    positions away from the index (so they need ideas), who go outside the
    index (so they are open to new names), and who run enough money for the
    ticket to matter. Each component is scaled 0-100 across the peer group
    and then blended, so the ranking is relative to this universe rather
    than to an arbitrary threshold.

    Turnover is measured per month, so a fund whose last two snapshots are
    two months apart is not credited with twice the activity. Funds whose
    latest snapshot fails the continuity check are marked suspect and pushed
    down the ranking rather than silently dropped -- the desk should see
    them, but should not be sent to call them first on the strength of what
    is probably a restatement.
    """
    funds = df[~df["is_index"]]
    latest = funds["Date"].max()
    cont = holdings_continuity(df)
    cont_lut = cont.set_index("Fund").to_dict("index") if not cont.empty else {}
    rows = []
    for f in sorted(funds[funds["Date"] == latest]["Fund"].unique()):
        sg = signals_df[signals_df["Fund"] == f] if not signals_df.empty \
            else pd.DataFrame()
        turnover = sg["chg_bps"].abs().sum() if not sg.empty else 0.0
        new_pos = int((sg["signal"] == "New position").sum()) if not sg.empty else 0
        exits = int((sg["signal"] == "Exited").sum()) if not sg.empty else 0

        p = funds[(funds["Fund"] == f) & (funds["Date"] == latest)]
        off_bench = 0
        if not score.empty:
            s = score[(score["Fund"] == f)]
            off_bench = int((s["bench_wt"] == 0).sum())

        nav = nav_table.get(f, {})
        c = cont_lut.get(f, {})
        months = c.get("months_gap", 1) or 1
        rows.append({
            "Fund": f,
            "turnover_bps": turnover,
            "turnover_per_month": turnover / months,
            "new_positions": new_pos,
            "exits": exits,
            "months_gap": months,
            "retention_pct": c.get("retention_pct", np.nan),
            "suspect": bool(c.get("suspect", False)),
            "flag": c.get("flag", ""),
            "holdings": int(len(p)),
            "off_bench_bets": off_bench,
            "aum_cr": nav.get("aum_cr"),
        })
    t = pd.DataFrame(rows)
    if t.empty:
        return t

    def scale(s):
        s = s.astype(float)
        lo, hi = s.min(), s.max()
        return pd.Series(50.0, index=s.index) if hi <= lo else 100 * (s - lo) / (hi - lo)

    t["s_turnover"] = scale(t["turnover_per_month"])
    t["s_activity"] = scale((t["new_positions"] + t["exits"]) / t["months_gap"])
    t["s_offbench"] = scale(t["off_bench_bets"])
    t["s_size"] = scale(t["aum_cr"].fillna(t["aum_cr"].median() if
                                           t["aum_cr"].notna().any() else 0))
    t["target_score"] = (0.35 * t["s_turnover"] + 0.25 * t["s_activity"]
                         + 0.25 * t["s_offbench"] + 0.15 * t["s_size"])
    # A snapshot that failed the continuity check is probably a restatement.
    # Keep the fund visible, but do not send the desk to call it first.
    t.loc[t["suspect"], "target_score"] *= 0.35
    return t.sort_values("target_score", ascending=False)


def crowding(df, bench_name, min_funds=3):
    """Where the whole complex is positioned, in % active weight.

    A name every fund is overweight is a crowded trade: little left to sell
    them, and a lot of potential supply if sentiment turns. A name every fund
    is underweight is the opposite. Both are conversation starters.
    """
    funds = df[~df["is_index"]]
    latest = funds["Date"].max()
    bw = bench_weights(df, bench_name, latest)
    cur = funds[funds["Date"] == latest]

    rows = []
    for c, g in cur.groupby("Company"):
        b = float(bw.get(c, 0.0))
        act = g["Weight"] - b
        rows.append({
            "Company": c,
            "Sector": g["Sector"].iloc[0],
            "holders": int(len(g)),
            "avg_fund_wt": g["Weight"].mean(),
            "bench_wt": b,
            "avg_active_wt": act.mean(),
            "n_overweight": int((act > 0.1).sum()),
            "n_underweight": int((act < -0.1).sum()),
        })
    # Benchmark names nobody holds are the most extreme underweight there is
    for c in bw.index:
        if c not in set(cur["Company"]):
            rows.append({
                "Company": c, "Sector": "—", "holders": 0,
                "avg_fund_wt": 0.0, "bench_wt": float(bw[c]),
                "avg_active_wt": -float(bw[c]),
                "n_overweight": 0,
                "n_underweight": int(cur["Fund"].nunique()),
            })
    out = pd.DataFrame(rows)
    return out[out["holders"] + out["n_underweight"] >= min_funds]


# ─────────────────────────────────────────────────────────────────────────────
#  9. VALUATION
# ─────────────────────────────────────────────────────────────────────────────
# The holdings file carries no fundamentals, and no free source publishes
# P/E for all 540 names in it. What IS published is the P/E, P/B and dividend
# yield of every NSE index. So each sector is priced at its sector index and
# the portfolio is aggregated from those.
#
# This gives a sector-implied valuation, not a true bottom-up one: it answers
# "is he tilted towards the expensive or the cheap parts of the market", which
# is the question a sales desk actually asks. It cannot tell you he owns the
# cheap bank rather than the dear one. The dashboard says so plainly.
#
# P/E and P/B are aggregated through their reciprocals. A portfolio's earnings
# yield is the weighted average of its holdings' earnings yields, so the P/E
# is the weighted HARMONIC mean, not the arithmetic one. Averaging P/Es
# directly overstates the portfolio multiple, badly when any holding is on a
# high multiple. Dividend yield is a true weighted arithmetic average.

def portfolio_valuation(df, fund, date, sector_index_map, valuation_lookup):
    """Sector-implied P/E, P/B and dividend yield for one fund on one date.

    Returns a dict with the three multiples, the share of portfolio weight
    that could be priced, and the per-sector detail behind it.
    """
    g = df[~df["is_index"] & (df["Fund"] == fund) & (df["Date"] == date)]
    if g.empty:
        return None
    return _valuation_from_weights(
        g.groupby("Sector")["Weight"].sum(), sector_index_map, valuation_lookup)


def benchmark_valuation(df, bench_name, date, sector_index_map,
                        valuation_lookup):
    """The same aggregation applied to the benchmark, so the two compare.

    If the benchmark is itself an index we hold a published valuation for,
    that published figure is used instead and flagged as direct.
    """
    direct = valuation_lookup(bench_name)
    if direct and direct.get("pe"):
        return {"pe": direct.get("pe"), "pb": direct.get("pb"),
                "dy": direct.get("dy"), "coverage": 100.0,
                "direct": True, "detail": pd.DataFrame()}
    b = df[df["is_index"] & (df["Fund"] == bench_name)]
    if b.empty:
        return None
    pick = _nearest_snapshot(sorted(b["Date"].unique()), date)
    if pick is None:
        return None
    snap = b[b["Date"] == pick]
    out = _valuation_from_weights(
        snap.groupby("Sector")["Weight"].sum(), sector_index_map,
        valuation_lookup)
    if out:
        out["direct"] = False
    return out


def _valuation_from_weights(sector_weights, sector_index_map,
                            valuation_lookup):
    """Aggregate sector weights into portfolio multiples.

    sector_weights   Series indexed by sector, values are weights in %
    sector_index_map {sector: index name}
    valuation_lookup callable(index name) -> {"pe","pb","dy"} or None
    """
    total = float(sector_weights.sum())
    if total <= 0:
        return None

    rows = []
    e_yield = b_yield = dy_sum = 0.0
    w_pe = w_pb = w_dy = 0.0

    for sector, w in sector_weights.items():
        idx = sector_index_map.get(sector)
        v = valuation_lookup(idx) if idx else None
        pe = v.get("pe") if v else None
        pb = v.get("pb") if v else None
        dy = v.get("dy") if v else None
        rows.append({"Sector": sector, "weight": 100 * w / total,
                     "index": idx, "pe": pe, "pb": pb, "dy": dy})
        if pe and pe > 0:
            e_yield += w / pe
            w_pe += w
        if pb and pb > 0:
            b_yield += w / pb
            w_pb += w
        if dy is not None:
            dy_sum += w * dy
            w_dy += w

    detail = pd.DataFrame(rows).sort_values("weight", ascending=False)
    return {
        # harmonic: weighted average earnings yield, inverted back to a P/E
        "pe": (w_pe / e_yield) if e_yield > 0 else None,
        "pb": (w_pb / b_yield) if b_yield > 0 else None,
        "dy": (dy_sum / w_dy) if w_dy > 0 else None,
        "coverage": 100 * w_pe / total,
        "detail": detail,
    }


def valuation_tilt(df, fund, date, sector_index_map, valuation_lookup,
                   pe_vs_median):
    """Is he tilted towards sectors that are cheap or dear versus their own
    history? Weighted by how far he sits from the benchmark in each sector.

    Returns the weighted average "percent vs own 5-year median P/E" across
    his active sector positions, plus the detail. A negative number means his
    overweights sit in sectors trading below their own history.
    """
    g = df[~df["is_index"] & (df["Fund"] == fund) & (df["Date"] == date)]
    if g.empty:
        return None, pd.DataFrame()
    fw = g.groupby("Sector")["Weight"].sum()
    fw = 100 * fw / fw.sum()

    rows, num, den = [], 0.0, 0.0
    for sector, w in fw.items():
        idx = sector_index_map.get(sector)
        if not idx:
            continue
        d = pe_vs_median(idx)
        if d is None:
            continue
        rows.append({"Sector": sector, "weight": w, "index": idx,
                     "pe_vs_median": d})
        num += w * d
        den += w
    return (num / den if den > 0 else None), pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
#  10. NAV SERIES
# ─────────────────────────────────────────────────────────────────────────────
# ICICI Pru Life publishes a NAV history page per fund, but the table is drawn
# by JavaScript, so it cannot be fetched. The workable route is a small CSV the
# desk fills in by hand from those pages. If nav_master.csv is present and has
# real rows, NAV-based returns become available and are OFFICIAL. If not, the
# dashboard says so and falls back to the published period returns.

NAV_MASTER_COLUMNS = ["fund_name", "date", "nav", "aum_cr", "source",
                      "fetched_on"]


def load_nav_master(path=None):
    """Read nav_master.csv if it holds any real rows.

    Returns (DataFrame, status) where status explains what the UI should say.
    The DataFrame is empty when there is nothing usable.
    """
    if path is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "nav_master.csv")
    empty = pd.DataFrame(columns=["Fund", "Date", "nav", "aum_cr", "source"])
    if not os.path.exists(path):
        return empty, "missing"
    try:
        raw = pd.read_csv(path, encoding="utf-8-sig", comment="#")
    except Exception:
        return empty, "unreadable"
    # Same rule as the holdings file: rows get appended, so sort before use.
    if raw.empty:
        return empty, "empty"

    cols = {c.strip().lower(): c for c in raw.columns}
    need = ["fund_name", "date", "nav"]
    if not all(n in cols for n in need):
        return empty, "bad_columns"

    out = pd.DataFrame({
        "Fund": raw[cols["fund_name"]].astype(str).str.strip(),
        "Date": pd.to_datetime(raw[cols["date"]], dayfirst=True,
                               errors="coerce"),
        "nav": pd.to_numeric(raw[cols["nav"]], errors="coerce"),
    })
    out["aum_cr"] = (pd.to_numeric(raw[cols["aum_cr"]], errors="coerce")
                     if "aum_cr" in cols else np.nan)
    out["source"] = (raw[cols["source"]].astype(str)
                     if "source" in cols else "nav_master.csv")
    out = out.dropna(subset=["Fund", "Date", "nav"])
    out = out[out["nav"] > 0].sort_values(["Fund", "Date"])
    if out.empty:
        return empty, "empty"
    # One fund with a single date cannot produce a return
    usable = out.groupby("Fund")["Date"].nunique()
    return out, ("ok" if (usable >= 2).any() else "too_few")


def nav_return(nav_df, fund, start=None, end=None):
    """Return between two NAV dates, in %. Uses the nearest date on or before
    each endpoint, so the desk can ask for any window."""
    if nav_df.empty:
        return None
    g = nav_df[nav_df["Fund"] == fund].sort_values("Date")
    if len(g) < 2:
        return None
    s = g if start is None else g[g["Date"] >= pd.Timestamp(start)]
    e = g if end is None else g[g["Date"] <= pd.Timestamp(end)]
    if s.empty or e.empty:
        return None
    n0, n1 = s["nav"].iloc[0], e["nav"].iloc[-1]
    return None if n0 <= 0 else (n1 / n0 - 1) * 100


def nav_curve(nav_df, funds, start=None, end=None, base=100.0):
    """NAV indexed to a common base, for plotting several funds together.

    Always returns the same columns, even when nothing matched, so callers
    can filter on them without checking first.
    """
    COLS = ["Date", "Series", "value"]
    if nav_df.empty:
        return pd.DataFrame(columns=COLS)
    rows = []
    for f in funds:
        g = nav_df[nav_df["Fund"] == f].sort_values("Date")
        if start is not None:
            g = g[g["Date"] >= pd.Timestamp(start)]
        if end is not None:
            g = g[g["Date"] <= pd.Timestamp(end)]
        if len(g) < 2:
            continue
        n0 = g["nav"].iloc[0]
        for r in g.itertuples(index=False):
            rows.append({"Date": r.Date, "Series": f,
                         "value": base * r.nav / n0})
    return pd.DataFrame(rows, columns=COLS)


# ─────────────────────────────────────────────────────────────────────────────
#  11. EXCESS RETURN AGAINST EACH FUND'S OWN BENCHMARK
# ─────────────────────────────────────────────────────────────────────────────
def excess_curves(df, stk_rets, mandate_map, default_bench):
    """Cumulative excess return per fund, each against ITS OWN benchmark.

    Funds in this complex are not measured against the same index — Bluechip
    answers to NIFTY 50, Maximiser V to BSE 100, Mid Cap to Nifty Midcap 100.
    Plotting them all against one index would flatter some and punish others,
    so each fund is run against the index it is actually judged on.

    mandate_map   {fund: index name as it appears in the holdings file}
    default_bench used where a fund's mandated index is not in the file

    Returns a DataFrame: Fund, Date, excess_cum (%), bench_used
    """
    # One pass per distinct benchmark rather than one per fund
    groups = {}
    for f in df[~df["is_index"]]["Fund"].unique():
        groups.setdefault(mandate_map.get(f) or default_bench, []).append(f)

    rows = []
    for bench, funds in groups.items():
        fr = fund_period_returns(df, stk_rets, bench)
        if fr.empty:
            continue
        fr = fr[fr["Fund"].isin(funds)]
        for f, g in fr.groupby("Fund"):
            g = g.dropna(subset=["active_ret"]).sort_values("d0")
            if g.empty:
                continue
            rows.append({"Fund": f, "Date": g["d0"].iloc[0],
                         "excess_cum": 0.0, "bench_used": bench})
            v = 1.0
            for r in g.itertuples(index=False):
                v *= (1 + r.active_ret / 100.0)
                rows.append({"Fund": f, "Date": r.d1,
                             "excess_cum": (v - 1) * 100,
                             "bench_used": bench})
    return pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
#  12. HIT / MISS, TRADE QUALITY, CONVICTION
# ─────────────────────────────────────────────────────────────────────────────
def monthly_hit_miss(score):
    """Did the manager's biggest active bet work, month by month?

    For each fund and period we take the single largest overweight he was
    carrying and ask whether that stock beat the benchmark over the period.
    That is the cleanest reading of "what did he get right this month".

    Returns a DataFrame: Fund, d0, d1, Company, active_wt, rel_ret, verdict
    """
    if score.empty:
        return pd.DataFrame(columns=["Fund", "d0", "d1", "Company",
                                     "active_wt", "rel_ret", "verdict"])
    ow = score[score["active_wt"] > 0]
    if ow.empty:
        return pd.DataFrame(columns=["Fund", "d0", "d1", "Company",
                                     "active_wt", "rel_ret", "verdict"])
    idx = ow.groupby(["Fund", "d0", "d1"])["active_wt"].idxmax()
    top = ow.loc[idx, ["Fund", "d0", "d1", "Company", "active_wt",
                       "rel_ret"]].copy()
    top["verdict"] = np.where(top["rel_ret"] > 0, "Hit", "Miss")
    return top.sort_values(["Fund", "d0"])


def batting_average(hm):
    """Share of months the largest overweight worked, per fund, in %."""
    if hm.empty:
        return pd.DataFrame(columns=["Fund", "months", "hits", "batting_pct"])
    g = hm.assign(h=(hm["verdict"] == "Hit").astype(float)).groupby("Fund")
    out = g.agg(months=("h", "size"), hits=("h", "sum")).reset_index()
    out["batting_pct"] = 100 * out["hits"] / out["months"]
    return out


def batting_by_sector(score):
    """Win rate and net contribution by sector, in % of bets and bps."""
    if score.empty:
        return pd.DataFrame()
    s = score.assign(h=(score["verdict"] == "Hit").astype(float))
    out = (s.groupby(["Fund", "Sector"])
            .agg(bets=("h", "size"), hits=("h", "sum"),
                 contrib_bps=("contrib_bps", "sum"),
                 avg_active=("active_wt", "mean")).reset_index())
    out["win_pct"] = 100 * out["hits"] / out["bets"]
    return out


def trade_quality(trades):
    """The 2x2 a broker actually wants: did buying and selling add value?

      Bought and won   he added, the stock then beat the index
      Bought and lost  he added, the stock then lagged
      Sold and avoided he cut, the stock then lagged  (good call)
      Sold and missed  he cut, the stock then beat it (the play he missed)

    Returns a DataFrame: Fund, quadrant, trades, avg_next_ret, total_bps
    """
    if trades.empty:
        return pd.DataFrame(columns=["Fund", "quadrant", "trades",
                                     "avg_next_ret", "total_bps"])
    t = trades.copy()
    bought = t["chg_bps"] > 0
    won = t["next_ret"] > 0
    t["quadrant"] = np.select(
        [bought & won, bought & ~won, ~bought & ~won, ~bought & won],
        ["Bought and won", "Bought and lost",
         "Sold and avoided", "Sold and missed"], default="—")
    # Weight moved times what happened next, in basis points
    t["bps"] = t["chg_bps"] / 100.0 * t["next_ret"]
    return (t.groupby(["Fund", "quadrant"])
             .agg(trades=("bps", "size"), avg_next_ret=("next_ret", "mean"),
                  total_bps=("bps", "sum")).reset_index())


def conviction_bets(score, min_active=2.0, min_periods=6):
    """Stocks he has held well above index weight, persistently.

    These are the positions he will defend in a meeting, and the names where
    block interest has a ready buyer.

    Returns a DataFrame: Fund, Company, Sector, Cap, periods, avg_active_wt,
    contrib_bps, win_pct
    """
    if score.empty:
        return pd.DataFrame()
    s = score[score["active_wt"] >= min_active].copy()
    if s.empty:
        return pd.DataFrame()
    s["h"] = (s["verdict"] == "Hit").astype(float)
    out = (s.groupby(["Fund", "Company", "Sector", "Cap"])
            .agg(periods=("h", "size"), avg_active_wt=("active_wt", "mean"),
                 contrib_bps=("contrib_bps", "sum"), hits=("h", "sum"))
            .reset_index())
    out = out[out["periods"] >= min_periods]
    if out.empty:
        return out
    out["win_pct"] = 100 * out["hits"] / out["periods"]
    return out.sort_values(["Fund", "avg_active_wt"], ascending=[True, False])


def long_short_split(score):
    """Long-only funds hold no shorts, so the honest analogue is the overweight
    book against the underweight-versus-benchmark book.

    Returns a DataFrame: Fund, side, bets, contrib_bps, win_pct, avg_active_wt
    """
    if score.empty:
        return pd.DataFrame()
    s = score.assign(h=(score["verdict"] == "Hit").astype(float))
    out = (s.groupby(["Fund", "side"])
            .agg(bets=("h", "size"), hits=("h", "sum"),
                 contrib_bps=("contrib_bps", "sum"),
                 avg_active_wt=("active_wt", "mean")).reset_index())
    out["win_pct"] = 100 * out["hits"] / out["bets"]
    return out


# ─────────────────────────────────────────────────────────────────────────────
#  13. CONCENTRATION, TURNOVER, SIGNAL STRENGTH
# ─────────────────────────────────────────────────────────────────────────────
def concentration(df, fund, date, top=10):
    """Share of the portfolio in its largest positions, in %."""
    g = df[~df["is_index"] & (df["Fund"] == fund) & (df["Date"] == date)]
    if g.empty:
        return np.nan
    tot = g["Weight"].sum()
    return np.nan if tot <= 0 else 100 * g.nlargest(top, "Weight")["Weight"].sum() / tot


def turnover_proxy(df, fund=None):
    """Average one-way weight change per month, as % of portfolio.

    Half the sum of absolute weight changes between consecutive snapshots,
    divided by the months between them. Half, because selling one name to buy
    another shows up twice in the raw sum.
    """
    funds = df[~df["is_index"]]
    if fund:
        funds = funds[funds["Fund"] == fund]
    rows = []
    for f, g in funds.groupby("Fund"):
        dates = sorted(g["Date"].unique())
        if len(dates) < 2:
            continue
        vals = []
        for d0, d1 in zip(dates, dates[1:]):
            a = g[g["Date"] == d0].set_index("Company")["Weight"]
            b = g[g["Date"] == d1].set_index("Company")["Weight"]
            uni = a.index.union(b.index)
            months = max(1, round((pd.Timestamp(d1) - pd.Timestamp(d0)).days
                                  / 30.44))
            chg = (b.reindex(uni, fill_value=0)
                   - a.reindex(uni, fill_value=0)).abs().sum()
            vals.append(0.5 * chg / months)
        if vals:
            rows.append({"Fund": f, "turnover_pct_per_month": float(np.mean(vals))})
    return pd.DataFrame(rows)


SIGNAL_FORMULA = (
    "Signal strength = 0.40 x Active share + 0.35 x Largest sector tilt "
    "+ 0.25 x Turnover, each rescaled 0-100 across the peer group, then "
    "multiplied by 0.35 if the latest snapshot failed the continuity check."
)


def signal_strength(df, bench_name, caps=None):
    """How much this manager is moving, and how far he sits from his index.

    The formula is printed in the UI rather than hidden, so the desk can argue
    with it. Each component is rescaled across the peer group, so the score is
    relative to this universe rather than to an arbitrary threshold.

    Returns a DataFrame: Fund, active_share, largest_tilt, turnover,
    signal_strength, plus the continuity flag.
    """
    funds = df[~df["is_index"]]
    latest = funds["Date"].max()
    names = sorted(funds[funds["Date"] == latest]["Fund"].unique())

    cont = holdings_continuity(df)
    cont_lut = cont.set_index("Fund").to_dict("index") if not cont.empty else {}
    turn = turnover_proxy(df).set_index("Fund")["turnover_pct_per_month"].to_dict()

    bw = bench_weights(df, bench_name, latest)
    bsec = {}
    b = df[df["is_index"] & (df["Fund"] == bench_name)]
    if not b.empty:
        prior = [d for d in sorted(b["Date"].unique()) if d <= latest]
        if prior:
            snap = b[b["Date"] == max(prior)]
            tot = snap["Weight"].sum()
            if tot > 0:
                bsec = (100 * snap.groupby("Sector")["Weight"].sum() / tot).to_dict()

    rows = []
    for f in names:
        g = funds[(funds["Fund"] == f) & (funds["Date"] == latest)]
        tot = g["Weight"].sum()
        tilt = 0.0
        if tot > 0 and bsec:
            fsec = 100 * g.groupby("Sector")["Weight"].sum() / tot
            diffs = {s: fsec.get(s, 0.0) - bsec.get(s, 0.0)
                     for s in set(fsec.index) | set(bsec)}
            if diffs:
                tilt = max(abs(v) for v in diffs.values())
        c = cont_lut.get(f, {})
        rows.append({
            "Fund": f,
            "active_share": active_share(df, f, latest, bench_name),
            "largest_tilt": tilt,
            "turnover": turn.get(f, np.nan),
            "concentration": concentration(df, f, latest),
            "holdings": int(len(g)),
            "suspect": bool(c.get("suspect", False)),
            "flag": c.get("flag", ""),
        })
    t = pd.DataFrame(rows)
    if t.empty:
        return t

    def scale(s):
        s = pd.to_numeric(s, errors="coerce")
        lo, hi = s.min(), s.max()
        if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
            return pd.Series(50.0, index=s.index)
        return 100 * (s - lo) / (hi - lo)

    t["signal_strength"] = (0.40 * scale(t["active_share"])
                            + 0.35 * scale(t["largest_tilt"])
                            + 0.25 * scale(t["turnover"]))
    t.loc[t["suspect"], "signal_strength"] *= 0.35
    return t.sort_values("signal_strength", ascending=False)


def active_share_own(df, mandate_map, default_bench, date):
    """Active share of every fund against ITS OWN mandated benchmark.

    Measuring a midcap fund against a largecap index reports an active share
    near 100% and says nothing about the manager. Each fund is compared with
    the index it is actually judged on.

    Returns a DataFrame: Fund, active_share, bench_used
    """
    funds = sorted(df[~df["is_index"] & (df["Date"] == date)]["Fund"].unique())

    # Names no book has ever held. Where one of those carries weight in a
    # benchmark, the resulting underweight is a licence condition rather
    # than a decision, and it still lands in the active share. Reporting
    # how much of the number comes from there is the difference between
    # "he runs a differentiated book" and "he is not allowed to own the
    # largest bank in his index".
    held_ever = set(df[~df["is_index"]]["Company"].dropna().unique())

    counts = (df[~df["is_index"]].groupby(["Fund", "Date"])["Company"]
                .nunique())
    median_n = counts.groupby("Fund").median()

    rows = []
    for f in funds:
        b = mandate_map.get(f) or default_bench
        p = positions(df, f, date, b)
        if p.empty:
            rows.append({"Fund": f, "active_share": np.nan,
                         "active_share_raw": np.nan, "invested_pct": np.nan,
                         "forced_pp": np.nan, "forced_pct": np.nan,
                         "bench_used": b, "partial": False})
            continue

        fw, bw = p["fund_wt"].astype(float), p["bench_wt"].astype(float)
        invested = float(fw.sum())
        raw = 0.5 * float((fw - bw).abs().sum())
        fs, bs = invested, float(bw.sum())
        fwn = fw * 100.0 / fs if fs > 0 else fw
        bwn = bw * 100.0 / bs if bs > 0 else bw
        norm = 0.5 * float((fwn - bwn).abs().sum())

        forced = p[(~p["Company"].isin(held_ever)) & (p["bench_wt"] > 0)]
        f_idx = forced.index
        fpp = (0.5 * float((fwn.loc[f_idx] - bwn.loc[f_idx]).abs().sum())
               if len(f_idx) else 0.0)

        n_now = int(p[p["fund_wt"] > 0].shape[0])
        med = float(median_n.get(f, n_now) or n_now)
        partial = bool(invested < 97.0 or (med > 0 and n_now < 0.75 * med))

        rows.append({"Fund": f, "active_share": norm,
                     "active_share_raw": raw, "invested_pct": invested,
                     "forced_pp": fpp,
                     "forced_pct": (100 * fpp / norm) if norm else np.nan,
                     "bench_used": b, "partial": partial})
    return pd.DataFrame(rows)


def last_action(signals_df):
    """The single biggest weight change per fund in the latest month."""
    if signals_df.empty:
        return pd.DataFrame(columns=["Fund", "Company", "chg_bps", "signal"])
    s = signals_df.assign(a=signals_df["chg_bps"].abs())
    idx = s.groupby("Fund")["a"].idxmax()
    return s.loc[idx, ["Fund", "Company", "chg_bps", "signal", "stance"]]


def cap_exposure(df, caps):
    """Large / Mid / Small weight per fund per date, in % of portfolio."""
    funds = df[~df["is_index"]].copy()
    funds["Cap"] = funds["Company"].map(lambda c: caps.get(c, "Unlisted / Other"))
    g = (funds.groupby(["Fund", "Date", "Cap"])["Weight"].sum()
              .reset_index())
    tot = funds.groupby(["Fund", "Date"])["Weight"].sum().rename("total")
    g = g.merge(tot, on=["Fund", "Date"])
    g["pct"] = 100 * g["Weight"] / g["total"]
    return g


def equity_sleeve(df):
    """How much of each fund is actually in listed equity we can price.

    Most of these funds are fully invested equity books and sum to 96-100%.
    A dynamic-allocation fund is not: it moves between equity and debt, so
    its reported equity holdings can sum to well under half the book. Every
    derived return here renormalises over the covered weight, which means it
    is the return on the EQUITY SLEEVE, not on the fund. For a fully
    invested book those are the same number. For an allocation fund they are
    not, and saying so is the difference between a useful dashboard and a
    misleading one.

    Returns a DataFrame: Fund, min_equity_wt, mean_equity_wt, latest_equity_wt,
    is_sleeve (True when the book is materially not all equity).
    """
    COLS = ["Fund", "min_equity_wt", "mean_equity_wt", "latest_equity_wt",
            "is_sleeve"]
    funds = df[~df["is_index"]]
    if funds.empty:
        return pd.DataFrame(columns=COLS)
    w = funds.groupby(["Fund", "Date"])["Weight"].sum()
    latest = funds["Date"].max()
    rows = []
    for f, g in w.groupby(level=0):
        lv = g.get((f, latest), np.nan)
        rows.append({"Fund": f, "min_equity_wt": float(g.min()),
                     "mean_equity_wt": float(g.mean()),
                     "latest_equity_wt": float(lv) if pd.notna(lv) else None,
                     # 90% is the line: reporting noise and a few unlisted
                     # names knock a fully invested book to about 94%, but
                     # nothing short of a real debt allocation takes it below
                     # 90% for a whole period.
                     "is_sleeve": bool(g.min() < 90.0)})
    return pd.DataFrame(rows)[COLS].sort_values("min_equity_wt")


def manager_rollup(df, board, mandate_map=None):
    """Collapse the fund list down to the people a desk actually rings.

    Twenty-four books are run by five human beings. A call list organised by
    fund tells a broker to ring Balwindar Singh seven times; a call list
    organised by manager tells him to ring Balwindar Singh once and what to
    say. The second is the job.

    It also answers the question that decides how you pitch: are a manager's
    books one strategy wrapped seven ways, or genuinely different mandates?
    That is measured, not assumed, by overlapping the latest holdings of
    each pair of his books. Near-identical books mean one conversation.
    Genuinely different books mean he has discretion worth probing
    separately.

    Returns a DataFrame, one row per manager.
    """
    COLS = ["Manager", "books", "funds", "distinct_strategies", "aum_known",
            "median_active_share", "best_fund", "best_excess", "worst_fund",
            "worst_excess", "spread_pp", "top_overweight", "top_ow_pp",
            "names_held", "one_book"]
    funds = df[~df["is_index"]]
    if funds.empty or board is None or board.empty:
        return pd.DataFrame(columns=COLS)

    latest = funds["Date"].max()
    snap = funds[funds["Date"] == latest]
    rows = []
    for mgr, g in board.groupby("manager"):
        names = sorted(g["Fund"].unique())
        books = {f: snap[snap["Fund"] == f].set_index("Company")["Weight"]
                 for f in names}
        books = {f: w[~w.index.duplicated()] for f, w in books.items()
                 if len(w) > 3}

        # Pairwise overlap: share of weight sitting in the same names at the
        # same size. Two wrappers of one book score near 1.0.
        groups = []
        for f, w in books.items():
            placed = False
            for grp in groups:
                ref = books[grp[0]]
                common = ref.index.intersection(w.index)
                if len(common):
                    ov = float(np.minimum(ref[common], w[common]).sum()) / 100.0
                    if ov > 0.90:
                        grp.append(f)
                        placed = True
                        break
            if not placed:
                groups.append([f])

        # The one position he would be asked about first: the name carrying
        # the largest active weight once every book is scored against its
        # own mandate, averaged across the books that hold it. Averaged
        # rather than summed, so a name held in one of seven books does not
        # outrank a conviction carried across all seven.
        top_name, top_pp = None, None
        if mandate_map:
            acc = {}
            for f in names:
                b = mandate_map.get(f)
                w = books.get(f)
                if not b or w is None:
                    continue
                bw = bench_weights(df, b, latest)
                if not len(bw):
                    continue
                act = w.subtract(bw.reindex(w.index).fillna(0.0))
                for c, v in act.items():
                    acc.setdefault(c, []).append(float(v))
            # ETF wrappers are dropped from this one line. With
            # look-through on they are already gone; with it off, "his
            # largest position is the SBI Nifty Bank ETF" is true and
            # useless, because nobody pitches a block of an ETF.
            if acc:
                avg = {c: sum(v) / len(names) for c, v in acc.items()
                       if "ETF" not in c.upper()}
                top_name = max(avg, key=avg.get)
                top_pp = float(avg[top_name])
                if top_pp <= 0:
                    top_name, top_pp = None, None

        ex = g["alpha_1y"].dropna()
        best = g.loc[ex.idxmax()] if len(ex) else None
        worst = g.loc[ex.idxmin()] if len(ex) else None
        held = int(snap[snap["Fund"].isin(names)]["Company"].nunique())
        aum = g["aum"].dropna().sum() if "aum" in g else 0.0

        rows.append({
            "Manager": mgr,
            "books": len(names),
            "funds": ", ".join(names),
            "distinct_strategies": len(groups) if groups else len(names),
            "aum_known": float(aum) if aum else None,
            "median_active_share": float(g["active_share"].median())
                if "active_share" in g else None,
            "best_fund": best["Fund"] if best is not None else None,
            "best_excess": float(ex.max()) if len(ex) else None,
            "worst_fund": worst["Fund"] if worst is not None else None,
            "worst_excess": float(ex.min()) if len(ex) else None,
            "spread_pp": float(ex.max() - ex.min()) if len(ex) > 1 else None,
            "top_overweight": top_name, "top_ow_pp": top_pp,
            "names_held": held,
            "one_book": (len(groups) == 1 and len(names) > 1),
        })
    out = pd.DataFrame(rows, columns=COLS)
    return out.sort_values("books", ascending=False).reset_index(drop=True)


# ─────────────────────────────────────────────────────────────────────────────
#  THEMES — the groupings a desk actually talks in
# ─────────────────────────────────────────────────────────────────────────────
# The file's sector labels are an accounting taxonomy, not a sales
# vocabulary. Nobody on a desk asks "who is overweight Capital Goods"; they
# ask who is playing defence. And defence does not exist as a sector here:
# BEL and HAL sit in Capital Goods, Mazagon and Cochin Shipyard in Ship
# Building, Bharat Forge in Automobile & Ancillaries, Solar Industries in
# Chemicals. The theme is real, it is held by 19 of the 23 funds, and the
# sector view cannot see it.
#
# These are substring patterns against the company name, matched case
# insensitively. A name may belong to more than one theme on purpose:
# Bharat Forge is genuinely both defence and auto. Keep the patterns
# specific enough not to collide — "Indian Bank" must not catch "Indian
# Hotels" — which is why several carry a trailing qualifier.
THEMES = {
    "Defence": [
        "Hindustan Aeronautics", "Bharat Electronics", "Bharat Dynamics",
        "Mazagon Dock", "Cochin Shipyard", "Garden Reach", "Data Patterns",
        "Astra Micro", "Paras Defence", "Zen Technologies", "MTAR",
        "Solar Industries", "Premier Explosives", "Apollo Micro",
        "Azad Engineering", "Bharat Forge",
    ],
    "PSU banks": [
        "State Bank of India", "Bank Of Baroda", "Canara Bank",
        "Punjab National", "Union Bank", "Indian Bank", "Indian Overseas",
        "Bank Of Maharashtra", "Central Bank of India", "UCO Bank",
        "Bank Of India", "Punjab & Sind",
    ],
    "Capital markets": [
        "Angel One", "BSE Ltd", "Central Depository", "Computer Age",
        "CAMS", "KFin", "Nuvama", "Motilal Oswal", "360 One", "Anand Rathi",
        "Prudent Corporate", "ICRA", "CRISIL", "Care Ratings",
        "Nippon Life India Asset", "HDFC Asset Management",
        "UTI Asset Management", "Aditya Birla Sun Life AMC",
        "National Stock Exchange", "Multi Commodity",
    ],
    "New-age platforms": [
        "Zomato", "Eternal", "Swiggy", "Paytm", "One 97", "Nykaa",
        "FSN E-Comm", "PB Fintech", "Delhivery", "Honasa", "Cartrade",
        "Zaggle", "IndiaMART", "Info Edge", "Just Dial", "Firstcry",
        "Brainbees", "Ixigo", "Le Travenues", "MakeMyTrip",
    ],
    "Power transition": [
        "Suzlon", "Inox Wind", "Waaree", "Premier Energies", "NTPC Green",
        "Adani Green", "JSW Energy", "Tata Power", "KPI Green",
        "Borosil Renew", "Websol", "Sterling and Wilson", "Genus Power",
        "Hitachi Energy", "Siemens Energy",
    ],
    "Auto electrification": [
        "Ola Elec", "Exide", "Amara Raja", "Sona BLW", "Uno Minda",
        "Samvardhana", "Bharat Forge", "Minda Corp", "Craftsman Automation",
    ],
    "Railways": [
        "Rail Vikas", "RVNL", "IRCTC", "Indian Railway Finance",
        "Indian Railway Catering", "Titagarh", "Texmaco", "Jupiter Wagons",
        "RITES", "IRCON", "BEML", "Container Corp",
    ],
}


def theme_exposure(df, mandate_map=None, default_bench=None, min_names=2):
    """Every fund's weight in each theme, against the same theme in its
    benchmark.

    A theme cuts across sectors, so this cannot be read off the sector
    tables. It is computed from the latest snapshot only: themes are a
    "where is he positioned right now" question, not a history question.

    A theme is reported for a fund only when at least `min_names` of its
    constituents appear in that fund's benchmark, so a theme the index
    barely covers is not presented as a huge active bet on a rounding
    error.

    Returns a DataFrame: Theme, Fund, Benchmark, names_held, fund_wt,
    bench_wt, active_pp.
    """
    COLS = ["Theme", "Fund", "Benchmark", "names_held", "fund_wt",
            "bench_wt", "active_pp"]
    funds = df[~df["is_index"]]
    idx = df[df["is_index"]]
    if funds.empty:
        return pd.DataFrame(columns=COLS)
    latest = funds["Date"].max()
    snap = funds[funds["Date"] == latest]
    mandate_map = mandate_map or {}

    pats = {t: re.compile("|".join(re.escape(p) for p in ps), re.I)
            for t, ps in THEMES.items()}

    bench_cache = {}

    def bench_snap(b):
        if b in bench_cache:
            return bench_cache[b]
        g = idx[(idx["Fund"] == b) & (idx["Date"] <= latest)]
        g = g[g["Date"] == g["Date"].max()] if not g.empty else g
        bench_cache[b] = g
        return g

    rows = []
    for fund, g in snap.groupby("Fund"):
        b = mandate_map.get(fund, default_bench)
        bg = bench_snap(b) if b else pd.DataFrame()
        for t, rx in pats.items():
            fm = g[g["Company"].str.contains(rx, na=False)]
            bm = (bg[bg["Company"].str.contains(rx, na=False)]
                  if not bg.empty else pd.DataFrame())
            if len(bm) < min_names and fm.empty:
                continue
            fw = float(fm["Weight"].sum())
            bw = float(bm["Weight"].sum()) if not bm.empty else 0.0
            rows.append({"Theme": t, "Fund": fund, "Benchmark": b,
                         "names_held": int(fm["Company"].nunique()),
                         "fund_wt": fw, "bench_wt": bw,
                         "active_pp": fw - bw})
    out = pd.DataFrame(rows, columns=COLS)
    return out.sort_values(["Theme", "active_pp"], ascending=[True, False])


def unowned_universe(df, caps=None):
    """Index names that not one fund in the book owns.

    Half the benchmark universe is invisible on a screen that only lists
    what somebody already holds, and the invisible half is the interesting
    one: a name carrying real index weight that twenty-three managers at
    one house have all declined is either an opportunity or a consensus
    avoid, and either is worth a call.

    Returns a DataFrame: Company, Sector, Cap, index_wt, in_indices.
    """
    COLS = ["Company", "Sector", "Cap", "index_wt", "in_indices"]
    funds, idx = df[~df["is_index"]], df[df["is_index"]]
    if funds.empty or idx.empty:
        return pd.DataFrame(columns=COLS)
    latest = funds["Date"].max()
    held = set(funds[funds["Date"] == latest]["Company"])

    best, where, sec = {}, {}, {}
    for b, g in idx.groupby("Fund"):
        gg = g[g["Date"] <= latest]
        if gg.empty:
            continue
        gg = gg[gg["Date"] == gg["Date"].max()]
        for c, w, s in zip(gg["Company"], gg["Weight"], gg["Sector"]):
            if w > best.get(c, -1):
                best[c] = float(w)
            where.setdefault(c, set()).add(b)
            sec.setdefault(c, s)

    caps = caps or {}
    rows = [{"Company": c, "Sector": sec.get(c), 
             "Cap": caps.get(c, "Unlisted / Other"),
             "index_wt": w, "in_indices": ", ".join(sorted(where[c]))}
            for c, w in best.items() if c not in held]
    return (pd.DataFrame(rows, columns=COLS)
            .sort_values("index_wt", ascending=False).reset_index(drop=True))


# ─────────────────────────────────────────────────────────────────────────────
#  INGESTION — adding a new month without breaking the history
# ─────────────────────────────────────────────────────────────────────────────
INGEST_COLS = ["Fund", "FM", "Company_icici format", "Company", "Sector",
               "BB code", "Date", "Weight"]


# Column titles seen (or likely) in the monthly files, by the column they mean. Matching ignores case,
# spaces and punctuation; anything not listed is matched by closeness (difflib) and the note says so.
HEADER_SYNONYMS = {
    "Fund": ["fund", "fund name", "fundname", "scheme", "scheme name", "portfolio", "portfolio name", "fund_name"],
    "FM": ["fm", "fund manager", "fund managers", "manager", "managed by", "fm name"],
    "Company_icici format": ["company_icici format", "company icici format", "company (icici format)",
                             "icici format", "company as per icici", "security name", "instrument", "instrument name"],
    "Company": ["company", "company name", "name of company", "name of the company", "issuer", "issuer name",
                "stock", "stock name", "scrip", "scrip name", "security", "equity"],
    "Sector": ["sector", "industry", "sector name", "industry name", "sector classification"],
    "BB code": ["bb code", "bbcode", "bloomberg", "bloomberg code", "bloomberg ticker", "bbg", "bbg code", "ticker"],
    "Date": ["date", "as on", "as on date", "as of", "as of date", "month", "portfolio date", "holding date",
             "report date", "month end"],
    "Weight": ["weight", "weight %", "weightage", "% weight", "%", "% to aum", "% of aum", "% to nav", "% of nav",
               "% to net assets", "% of net assets", "allocation", "allocation %", "holding %", "% holding", "pct"],
}


def _hkey(x):
    return re.sub(r"[^a-z0-9%]", "", str(x).strip().lower())


def align_headers(columns):
    """{source column: our column} for the columns we can place, plus notes on every non-exact match.
    Exact titles first, then known synonyms, then the closest title (difflib, ratio >= 0.75). Each of our
    columns is taken once, so 'Company' and 'Company_icici format' never collapse into one."""
    import difflib
    syn = {_hkey(v): want for want, vs in HEADER_SYNONYMS.items() for v in vs + [want]}
    out, notes, taken = {}, [], set()
    cols = [c for c in columns if str(c).strip() and not str(c).startswith("Unnamed")]
    for c in cols:                                   # exact title
        if str(c).strip() in INGEST_COLS and str(c).strip() not in taken:
            out[c] = str(c).strip(); taken.add(out[c])
    for c in cols:                                   # synonym
        if c in out:
            continue
        w = syn.get(_hkey(c))
        if w is None and _hkey(c).startswith("weight"):
            w = "Weight"
        if w and w not in taken:
            out[c] = w; taken.add(w)
            if str(c).strip().lower() != w.lower():
                notes.append(f"'{str(c).strip()}' read as {w}")
    for c in cols:                                   # closest title
        if c in out:
            continue
        m = difflib.get_close_matches(_hkey(c), [k for k, w in syn.items() if w not in taken], n=1, cutoff=0.75)
        if m:
            out[c] = syn[m[0]]; taken.add(out[c])
            notes.append(f"'{str(c).strip()}' looks like {out[c]} (closest match), check it")
    return out, notes


def _find_header(xl_or_df, sheet=None, max_rows=15):
    """The row the column titles are on: some files put a title or a blank line above the table."""
    raw = xl_or_df.parse(sheet, header=None, nrows=max_rows) if sheet is not None else xl_or_df
    for i in range(min(max_rows, len(raw))):
        m, _ = align_headers([str(v) for v in raw.iloc[i].tolist() if pd.notna(v)])
        if {"Fund", "Company", "Weight"} <= set(m.values()) or {"Company", "Sector", "Weight"} <= set(m.values()):
            return i
    return None


def read_monthly_file(data, filename=""):
    """Pull the flat holdings sheet out of a monthly workbook or CSV.

    The source workbooks do not agree with themselves about what the sheet is called (Sheet1, Data, data
    across three consecutive months) nor, now and then, about the column titles. So the sheet and the
    header row are found by their content, and titles are matched by align_headers(): exact, then known
    synonyms ('Fund Name', '% to AUM', 'Bloomberg Code'...), then the closest title. Every title that was
    not an exact match is listed in the note.

    `data` is bytes or a file-like object. Returns (DataFrame, note).
    """
    name = str(filename).lower()
    buf = lambda: io.BytesIO(data) if isinstance(data, bytes) else data
    if name.endswith((".csv", ".txt")):
        import csv
        raw = data if isinstance(data, bytes) else data.read()
        data = raw
        lines = list(csv.reader(io.StringIO(raw.decode("utf-8-sig", "replace"))))[:15]
        probe = pd.DataFrame([ln + [None] * (max(map(len, lines), default=0) - len(ln)) for ln in lines])
        h = _find_header(probe) or 0
        df = pd.read_csv(buf(), skiprows=h, encoding="utf-8-sig")
        hit = "csv"
    else:
        xl = pd.ExcelFile(buf())
        df, hit = None, None
        for sh in xl.sheet_names:
            h = _find_header(xl, sh)
            if h is not None:
                df, hit = xl.parse(sh, skiprows=h), sh
                break
        if df is None:
            return None, ("No sheet in this workbook has holdings columns (fund, company, sector, date, weight, "
                          f"under any usual title). Sheets found: {', '.join(xl.sheet_names[:8])}.")
    ren, hnotes = align_headers(df.columns)
    df = df.rename(columns=ren)
    missing = [c for c in ["Fund", "Company", "Sector", "Date", "Weight"] if c not in df.columns]
    if missing:
        return None, (f"Missing required columns: {', '.join(missing)}. Columns in the file: "
                      f"{', '.join(str(c) for c in list(ren) + [c for c in df.columns if c not in ren.values()])[:300]}.")
    for c in INGEST_COLS:
        if c not in df.columns:
            df[c] = None
    note = f"Read from '{hit}'." + (" Column titles matched: " + "; ".join(hnotes) + "." if hnotes else "")
    return df[INGEST_COLS], note


def ingest_month(new, existing=None):
    """Clean one month of holdings so it can be appended safely.

    This applies, in order, every trap that has actually bitten this data:

      1. Weight scale. April 2025 stores per cent (8.35); May to October
         2025 store fractions (0.0835) and let Excel's formatting do the
         display. Scale is judged per book per date, so a genuinely small
         book is never rescaled by accident.
      2. Ticker convention. Reliance has been both RIL IN and RELIANCE IN.
         Existing tickers win so the file stays internally consistent.
      3. Blank and junk rows, and non-breaking spaces in names.
      4. A month already on file: the same document again is skipped; different numbers for that month
         replace the old ones (listed in df.attrs["replace"] as (fund, 'YYYY-MM') for the caller to drop).

    Returns (clean DataFrame, list of human-readable notes).
    """
    notes = []
    df = new.copy()
    for c in ["Fund", "FM", "Company", "Sector", "Company_icici format"]:
        df[c] = (df[c].astype(str).str.replace("\xa0", "", regex=False)
                 .str.strip())
    df["Date"] = pd.to_datetime(df["Date"], format="mixed", dayfirst=True, errors="coerce")
    df["Weight"] = pd.to_numeric(
        df["Weight"].astype(str).str.rstrip("%").str.strip(), errors="coerce")

    before = len(df)
    df = df.dropna(subset=["Date", "Company", "Weight"])
    df = df[~df["Company"].str.lower().isin(["nan", "", "none", "total"])]
    if before - len(df):
        notes.append(f"Dropped {before - len(df)} blank or unusable rows.")

    n0 = len(df)
    df = df.drop_duplicates(["Fund", "Date", "Company", "Weight"], keep="last")
    if n0 - len(df):
        notes.append(f"Dropped {n0 - len(df)} rows repeated inside the file itself (same fund, date, company, weight).")

    tot = df.groupby(["Fund", "Date"])["Weight"].transform("sum")
    frac = tot <= 2.0
    if frac.any():
        df.loc[frac, "Weight"] = df.loc[frac, "Weight"] * 100.0
        notes.append(
            f"Rescaled {int(frac.sum())} rows from fractions to per cent: "
            f"those books summed to about 1.0 rather than 100, which means "
            f"the source stored the raw value and let Excel's per cent "
            f"formatting do the display. Left alone they would have been "
            f"100x too small.")

    sums = df.groupby(["Fund", "Date"])["Weight"].sum()
    odd = sums[(sums < 50) | (sums > 115)]
    if len(odd):
        notes.append(
            f"{len(odd)} book(s) sum to something unusual (" +
            ", ".join(f"{f} {v:.0f}%" for (f, _), v in odd.head(4).items()) +
            "). An allocation fund legitimately sums low because part of "
            "the book is debt. Anything above 115% is more likely two "
            "portfolios stacked in one sheet.")

    if existing is not None and len(existing):
        auth = (existing.dropna(subset=["BB code"])
                .drop_duplicates("Company")
                .set_index("Company")["BB code"].to_dict())
        was = df["BB code"].astype(str).str.strip()
        df["BB code"] = [auth.get(c, b) for c, b in zip(df["Company"], was)]
        n = int((df["BB code"].astype(str).str.strip() != was).sum())
        if n:
            notes.append(f"Aligned {n} Bloomberg tickers to the convention "
                         f"already used in the file.")
        # Same month again. Months are compared by calendar month, per fund, so 30-11 and 29-11 are one month.
        #   identical rows  -> the same document uploaded twice: skipped
        #   different rows  -> a newer version of that month: it replaces the old rows (df.attrs["replace"])
        ex = existing.assign(_m=pd.to_datetime(existing["Date"], format="mixed", dayfirst=True,
                                                errors="coerce").dt.to_period("M"),
                             _w=pd.to_numeric(existing["Weight"].astype(str).str.rstrip("%"), errors="coerce"))
        df["_m"] = df["Date"].dt.to_period("M")
        same, newer = [], []
        for (fund, m), g in df.groupby(["Fund", "_m"]):
            old = ex[(ex["Fund"] == fund) & (ex["_m"] == m)]
            if old.empty:
                continue
            a = old.groupby("Company")["_w"].sum().round(2)
            b = g.groupby("Company")["Weight"].sum().round(2)
            (same if a.index.equals(b.sort_index().index) and (a.sort_index() - b.sort_index()).abs().max() < 0.015
             else newer).append((fund, m))
        if same:
            drop = df.set_index(["Fund", "_m"]).index.isin(same)
            df = df[~drop]
            ms = sorted({m.strftime("%b %Y") for _, m in same})
            notes.append(f"Skipped {len(same)} book(s) for {', '.join(ms)}: exactly what is already on file "
                         "(the same document uploaded twice). Kept once.")
        if newer:
            ms = sorted({m.strftime("%b %Y") for _, m in newer})
            notes.append(f"{len(newer)} book(s) for {', '.join(ms)} are already on file with different numbers: "
                         "the newer upload replaces them on Save (the old rows stay in the backup).")
        df = df.drop(columns="_m")
        df.attrs["replace"] = [(f, str(m)) for f, m in newer]

    if df.empty:
        notes.append("Nothing left to add after those checks.")
        return df, notes

    notes.append(
        f"Ready to add {len(df):,} rows covering " +
        ", ".join(pd.Timestamp(d).strftime("%b %Y")
                  for d in sorted(df["Date"].unique())[:8]) +
        f" across {df['Fund'].nunique()} funds and indices.")
    return df, notes


def to_csv_rows(df):
    """Format a cleaned month the way the master CSV stores it."""
    out = df.copy()
    out["Date"] = pd.to_datetime(out["Date"]).dt.strftime("%d-%m-%Y")
    out["Weight"] = pd.to_numeric(out["Weight"]).map(lambda v: f"{v:.2f}%")
    return out[INGEST_COLS]


def any_curves(fund_rets, idx_rets, funds=(), indices=(), base=100.0):
    """Rebased value-of-100 curves for any mix of funds and indices.

    Funds and indices arrive in different shapes — funds as a frame of
    period returns, indices as a dict of (d0, d1) -> per cent — so this
    normalises both onto one date axis and rebases every series to the
    same starting value. Without a common base two curves cannot be read
    against each other, which is the whole point of putting them on one
    chart.

    Returns (long DataFrame: Date, Series, value, kind, stats DataFrame).
    """
    COLS = ["Date", "Series", "value", "kind"]
    SCOLS = ["Series", "kind", "periods", "total_pct", "best_pct",
             "worst_pct", "vol_pct", "end_value"]
    rows = []

    for f in funds or []:
        g = (fund_rets[fund_rets["Fund"] == f]
             .dropna(subset=["fund_ret"]).sort_values("d0"))
        if g.empty:
            continue
        v = base
        rows.append({"Date": g["d0"].iloc[0], "Series": f,
                     "value": v, "kind": "Fund"})
        for r in g.itertuples(index=False):
            v *= (1 + r.fund_ret / 100.0)
            rows.append({"Date": r.d1, "Series": f, "value": v,
                         "kind": "Fund"})

    for b in indices or []:
        per = idx_rets.get(b) or {}
        if not per:
            continue
        ks = sorted(per)
        v = base
        rows.append({"Date": ks[0][0], "Series": b, "value": v,
                     "kind": "Index"})
        for k in ks:
            v *= (1 + per[k] / 100.0)
            rows.append({"Date": k[1], "Series": b, "value": v,
                         "kind": "Index"})

    curves = pd.DataFrame(rows, columns=COLS)
    if curves.empty:
        return curves, pd.DataFrame(columns=SCOLS)

    stats = []
    for (nm, kd), g in curves.groupby(["Series", "kind"]):
        g = g.sort_values("Date")
        step = g["value"].pct_change().dropna() * 100
        stats.append({
            "Series": nm, "kind": kd, "periods": int(len(step)),
            "total_pct": float(g["value"].iloc[-1] / base - 1) * 100,
            "best_pct": float(step.max()) if len(step) else None,
            "worst_pct": float(step.min()) if len(step) else None,
            "vol_pct": float(step.std() * np.sqrt(12)) if len(step) > 1 else None,
            "end_value": float(g["value"].iloc[-1]),
        })
    return curves, pd.DataFrame(stats, columns=SCOLS).sort_values(
        "total_pct", ascending=False)


# ═════════════════════════════════════════════════════════════════════════════
# ENTITY DOSSIERS
#
# Everything above this line is organised fund-first: pick a book, ask how it
# did. A sales desk also walks the other way round. A stock comes up on a
# call and the questions are who owns it, who has been adding, whether the
# call worked, and whether we raise it again. Same frames, pivoted on the
# entity instead of the fund.
# ═════════════════════════════════════════════════════════════════════════════


def stock_universe(df, caps=None, bench_name=None):
    """Every listed name in the file, held or not, with who owns it now.

    Two populations are stitched together here. Names some fund has held at
    some point, and names that only ever turn up inside an index constituent
    list. A broker asking "what about X" does not know or care which of the
    two X is, so the lookup has to carry both, or it dead-ends on the first
    question about something the desk does not own.

    Returns one row per company:
      Company, Sector, Cap, status, holders, desk_wt, avg_wt, max_wt,
      top_holder, bench_wt, active_pp, n_indices, indices, months_held,
      first_held, last_held
    """
    caps = caps or {}
    funds = df[~df["is_index"]]
    idx = df[df["is_index"]]
    if funds.empty and idx.empty:
        return pd.DataFrame()

    latest = funds["Date"].max() if not funds.empty else idx["Date"].max()
    cur = funds[funds["Date"] == latest]
    n_funds = max(int(cur["Fund"].nunique()), 1)

    # One sector label per name. Fund rows carry the better taxonomy, so the
    # most recent non-null wins and index-only names fall back to theirs.
    sec = (df.dropna(subset=["Sector"]).sort_values("Date")
             .drop_duplicates("Company", keep="last")
             .set_index("Company")["Sector"])

    # Index membership from each index's own most recent published list, not
    # from whatever date happens to be last in the file.
    memb = {}
    for b, g in idx.groupby("Fund"):
        d = g["Date"].max()
        last = g[g["Date"] == d]
        for c, w in zip(last["Company"], last["Weight"]):
            memb.setdefault(c, []).append((b, float(w)))

    bw = (bench_weights(df, bench_name, latest)
          if bench_name else pd.Series(dtype=float))

    now = {c: g for c, g in cur.groupby("Company")}
    ever = funds.groupby("Company").agg(
        months_held=("Date", "nunique"),
        first_held=("Date", "min"),
        last_held=("Date", "max"))

    rows = []
    for c in sorted(set(df["Company"].dropna().unique())):
        g = now.get(c)
        e = ever.loc[c] if c in ever.index else None
        ml = memb.get(c, [])
        if g is not None and len(g):
            holders = int(len(g))
            tot = float(g["Weight"].sum())
            avg = float(g["Weight"].mean())
            mx = float(g["Weight"].max())
            top = str(g.loc[g["Weight"].idxmax(), "Fund"])
            status = "Held"
        else:
            holders, tot, avg, mx, top = 0, 0.0, 0.0, 0.0, ""
            status = "Sold out" if e is not None else "Never held"
        b = float(bw.get(c, 0.0)) if len(bw) else float("nan")
        desk = tot / n_funds
        rows.append({
            "Company": c,
            "Sector": sec.get(c, "Unclassified"),
            "Cap": caps.get(c, "Unlisted / Other"),
            "status": status,
            "holders": holders,
            "desk_wt": desk,
            "avg_wt": avg,
            "max_wt": mx,
            "top_holder": top,
            "bench_wt": b,
            "active_pp": (desk - b) if b == b else float("nan"),
            "n_indices": len(ml),
            "indices": ", ".join(sorted(b for b, _ in ml)),
            "months_held": int(e["months_held"]) if e is not None else 0,
            "first_held": e["first_held"] if e is not None else pd.NaT,
            "last_held": e["last_held"] if e is not None else pd.NaT,
        })
    return pd.DataFrame(rows)


def stock_dossier(df, company, mandate_map=None, default_bench=None,
                  caps=None):
    """Who holds one name, at what weight, and against whose benchmark.

    Each fund is scored against the benchmark it is actually mandated to,
    not against one index picked for the whole desk. A 2% position is an
    overweight in one book and an underweight in another, and getting that
    backwards on a call is worse than saying nothing.

    Returns a dict with keys meta, holders, history, desk.
    """
    mandate_map = mandate_map or {}
    caps = caps or {}
    funds = df[~df["is_index"]]
    mine = funds[funds["Company"] == company]

    sec = "Unclassified"
    if not mine.empty and mine["Sector"].notna().any():
        sec = str(mine.sort_values("Date")["Sector"].dropna().iloc[-1])
    elif (df["Company"] == company).any():
        s = df[(df["Company"] == company)]["Sector"].dropna()
        if len(s):
            sec = str(s.iloc[-1])

    idx = df[df["is_index"]]
    in_idx = []
    for b, g in idx.groupby("Fund"):
        d = g["Date"].max()
        last = g[g["Date"] == d]
        hit = last[last["Company"] == company]
        if len(hit):
            in_idx.append((b, float(hit["Weight"].iloc[0])))
    in_idx.sort(key=lambda t: -t[1])

    meta = {"Company": company, "Sector": sec,
            "Cap": caps.get(company, "Unlisted / Other"),
            "indices": in_idx,
            "months_held": int(mine["Date"].nunique()),
            "first_held": mine["Date"].min() if not mine.empty else pd.NaT,
            "last_held": mine["Date"].max() if not mine.empty else pd.NaT}

    if funds.empty:
        return {"meta": meta, "holders": pd.DataFrame(),
                "history": pd.DataFrame(), "desk": pd.DataFrame()}

    latest = funds["Date"].max()
    cur = mine[mine["Date"] == latest]

    hrows = []
    bw_cache = {}
    for f in sorted(funds[funds["Date"] == latest]["Fund"].unique()):
        b = mandate_map.get(f, default_bench)
        if b not in bw_cache:
            bw_cache[b] = (bench_weights(df, b, latest)
                           if b else pd.Series(dtype=float))
        bwt = float(bw_cache[b].get(company, 0.0)) if len(bw_cache[b]) else 0.0
        hit = cur[cur["Fund"] == f]
        w = float(hit["Weight"].iloc[0]) if len(hit) else 0.0
        if w == 0.0 and bwt == 0.0:
            continue                      # neither holds it nor benchmarked
        mgr = funds[funds["Fund"] == f]["FM"]
        act = w - bwt
        hrows.append({
            "Fund": f,
            "Manager": str(mgr.iloc[0]) if len(mgr) else "",
            "Benchmark": b or "",
            "fund_wt": w,
            "bench_wt": bwt,
            "active_pp": act,
            "stance": ("Overweight" if act > 0.1 else
                       "Underweight" if act < -0.1 else "Neutral"),
            "held": w > 0,
        })
    holders = pd.DataFrame(hrows)
    if not holders.empty:
        holders = holders.sort_values("active_pp", ascending=False)

    history = (mine.groupby(["Date", "Fund"])["Weight"].sum()
                   .reset_index().sort_values("Date"))

    rep = funds.groupby("Date")["Fund"].nunique().rename("n_reporting")
    desk = (mine.groupby("Date")
                .agg(desk_total=("Weight", "sum"),
                     avg_wt=("Weight", "mean"),
                     holders=("Fund", "nunique"))
                .join(rep, how="right").fillna(0.0).reset_index())
    desk["desk_wt"] = desk["desk_total"] / desk["n_reporting"].clip(lower=1)
    desk = desk.sort_values("Date")

    return {"meta": meta, "holders": holders, "history": history,
            "desk": desk}


def stock_calls(score, company):
    """Every active bet on one name, across every fund and every month.

    One row per fund per month: the active weight going in, what the stock
    did relative to the index, and the basis points that cost or earned.
    This is the table behind "what did he get right on this name".
    """
    if score is None or score.empty:
        return pd.DataFrame()
    s = score[score["Company"] == company].copy()
    if s.empty:
        return s
    return s.sort_values("contrib_bps", ascending=False)


def stock_flows(signals_df, company):
    """Who added and who cut one name in the latest month."""
    if signals_df is None or signals_df.empty:
        return pd.DataFrame()
    s = signals_df[signals_df["Company"] == company].copy()
    if s.empty:
        return s
    return s.sort_values("chg_bps", ascending=False)


def stock_outcome(trades, company):
    """Each buy and sell of one name, and what the stock did next."""
    if trades is None or trades.empty:
        return pd.DataFrame()
    t = trades[trades["Company"] == company].copy()
    if t.empty:
        return t
    return t.sort_values("decision_date")


def stock_vs_bench_curve(stk_rets, idx_rets, company, bench_name, base=100.0):
    """Rs 100 in one stock against Rs 100 in the index, same months.

    stock_curves() above demands the full window and drops anything with a
    gap, which is right for a league table and wrong here: a broker asking
    about one name would rather see the eleven months that exist than a
    blank panel. Only months both sides cover are drawn, and the caller is
    told how many that was.
    """
    per = idx_rets.get(bench_name, {})
    sub = stk_rets[stk_rets["Company"] == company]
    if not per or sub.empty:
        return pd.DataFrame(columns=["Date", "Series", "value", "kind"]), 0
    lut = {(r.d0, r.d1): r.ret_pct for r in sub.itertuples(index=False)}
    use = [p for p in sorted(per) if p in lut]
    if len(use) < 2:
        return pd.DataFrame(columns=["Date", "Series", "value", "kind"]), len(use)

    rows, v_s, v_b = [], base, base
    rows.append({"Date": use[0][0], "Series": company, "value": v_s,
                 "kind": "stock"})
    rows.append({"Date": use[0][0], "Series": bench_name, "value": v_b,
                 "kind": "index"})
    for p in use:
        v_s *= (1 + lut[p] / 100.0)
        v_b *= (1 + per[p] / 100.0)
        rows.append({"Date": p[1], "Series": company, "value": v_s,
                     "kind": "stock"})
        rows.append({"Date": p[1], "Series": bench_name, "value": v_b,
                     "kind": "index"})
    return pd.DataFrame(rows), len(use)


REPITCH_FORMULA = (
    "Net desk flow is the sum of every fund's weight change in this name "
    "over the latest month, in basis points. Relative move is the stock's "
    "return against the benchmark over the same month. The verdict is read "
    "off the two together: adding into strength is a theme to supply, "
    "adding into weakness is a thesis to defend, selling into strength is "
    "supply to be aware of, and selling into weakness is a call to leave "
    "alone until it settles.")


def repitch(df, score, signals_df, stk_rets, company, bench_name):
    """Should the desk raise this name again, and on what grounds?

    This is a reading of two measured numbers, not a recommendation on the
    stock. Nothing here says whether the share is cheap. It says what the
    people on the other end of the phone have just done with it, which is
    the part a broker cannot get anywhere else.

    Returns a dict: verdict, tone, action, flow_bps, rel_pct, holders,
    cum_bps, grounds.
    """
    funds = df[~df["is_index"]]
    latest = funds["Date"].max() if not funds.empty else None
    holders = 0
    if latest is not None:
        holders = int(funds[(funds["Date"] == latest)
                            & (funds["Company"] == company)]["Fund"].nunique())

    fl = stock_flows(signals_df, company)
    flow = float(fl["chg_bps"].sum()) if not fl.empty else 0.0
    n_add = int((fl["chg_bps"] > 1).sum()) if not fl.empty else 0
    n_cut = int((fl["chg_bps"] < -1).sum()) if not fl.empty else 0

    rel = float("nan")
    sub = stk_rets[stk_rets["Company"] == company]
    per = sorted(set(zip(sub["d0"], sub["d1"]))) if not sub.empty else []
    if per:
        last = per[-1]
        r_s = float(sub[(sub["d0"] == last[0])
                        & (sub["d1"] == last[1])]["ret_pct"].iloc[0])
        # Absolute for now. If the scorecard covers this name the loop
        # below replaces it with the relative number, which is the one
        # that actually answers "did his bet work".
        rel = r_s

    cum = 0.0
    sc = stock_calls(score, company)
    if not sc.empty:
        cum = float(sc["contrib_bps"].sum())
        rl = sc.sort_values("d1")
        rel = float(rl["rel_ret"].iloc[-1])

    HOT, COLD = 25.0, -25.0
    if holders == 0:
        verdict = "Not owned by the desk"
        tone = "neutral"
        action = ("Fresh pitch. Nobody here holds it, so there is no past "
                  "call to defend and no position to defend against.")
    elif flow >= HOT and rel == rel and rel > 0:
        verdict = "Adding, and it is working"
        tone = "good"
        action = ("Re-pitch. The desk is building into a name that is "
                  "beating the index, so bring research, access and supply.")
    elif flow >= HOT:
        verdict = "Adding into weakness"
        tone = "neutral"
        action = ("Re-pitch, but lead with the thesis. They are averaging "
                  "down, so what they want is the case defended, not the "
                  "price explained.")
    elif flow <= COLD and rel == rel and rel > 0:
        verdict = "Selling into strength"
        tone = "bad"
        action = ("Do not re-pitch the long. They are taking profit, which "
                  "makes this a source of supply rather than demand.")
    elif flow <= COLD:
        verdict = "Cutting"
        tone = "bad"
        action = ("Leave it. They are selling a name that is already "
                  "lagging. Raise it again when the flow turns.")
    else:
        verdict = "Held, no change"
        tone = "neutral"
        action = ("Monitor. The position is there but nothing moved this "
                  "month, so there is no new reason for the call.")

    grounds = []
    grounds.append(f"{holders} of the funds hold it at the latest snapshot.")
    if not fl.empty:
        grounds.append(f"Net desk flow {flow:+,.0f} bps last month "
                       f"({n_add} adding, {n_cut} cutting).")
    if rel == rel:
        grounds.append(f"Last month it moved {rel:+.1f}% against its index.")
    if cum:
        grounds.append(f"Across the whole window the desk's active position "
                       f"in this name is worth {cum:+,.0f} bps of active "
                       f"return.")
    return {"verdict": verdict, "tone": tone, "action": action,
            "flow_bps": flow, "rel_pct": rel, "holders": holders,
            "cum_bps": cum, "grounds": grounds}


def sector_dossier(df, stk_rets, sector, mandate_map=None, default_bench=None,
                   caps=None):
    """One sector, from both ends: the names inside it and the funds in it.

    Returns a dict with keys stocks, funds, meta.
    """
    mandate_map = mandate_map or {}
    caps = caps or {}
    funds = df[~df["is_index"]]
    if funds.empty:
        return {"stocks": pd.DataFrame(), "funds": pd.DataFrame(), "meta": {}}

    latest = funds["Date"].max()
    names = sorted(set(df[df["Sector"] == sector]["Company"].dropna()))
    cur = funds[(funds["Date"] == latest) & (funds["Sector"] == sector)]
    n_rep = max(int(funds[funds["Date"] == latest]["Fund"].nunique()), 1)

    bw = (bench_weights(df, default_bench, latest)
          if default_bench else pd.Series(dtype=float))

    # Window return per name, compounded over whatever months it has.
    ret = {}
    if stk_rets is not None and not stk_rets.empty:
        s = stk_rets[stk_rets["Company"].isin(names)]
        for c, g in s.groupby("Company"):
            v = 1.0
            for r in g.sort_values("d1").itertuples(index=False):
                v *= (1 + r.ret_pct / 100.0)
            ret[c] = (v - 1) * 100.0

    srows = []
    for c in names:
        g = cur[cur["Company"] == c]
        tot = float(g["Weight"].sum())
        b = float(bw.get(c, 0.0)) if len(bw) else 0.0
        srows.append({
            "Company": c,
            "Cap": caps.get(c, "Unlisted / Other"),
            "holders": int(g["Fund"].nunique()),
            "desk_wt": tot / n_rep,
            "bench_wt": b,
            "active_pp": tot / n_rep - b,
            "window_ret": ret.get(c, float("nan")),
        })
    stocks = pd.DataFrame(srows)
    if not stocks.empty:
        stocks = stocks.sort_values("desk_wt", ascending=False)

    frows = []
    bw_cache = {}
    for f in sorted(funds[funds["Date"] == latest]["Fund"].unique()):
        g = cur[cur["Fund"] == f]
        w = float(g["Weight"].sum())
        b = mandate_map.get(f, default_bench)
        if b not in bw_cache:
            bwb = bench_weights(df, b, latest) if b else pd.Series(dtype=float)
            if len(bwb):
                lab = (df[df["is_index"] & (df["Fund"] == b)]
                       .dropna(subset=["Sector"]))
                d = lab["Date"].max() if not lab.empty else None
                if d is not None:
                    bwb = bwb.copy()
                    m = lab[lab["Date"] == d]
                    keep = set(m[m["Sector"] == sector]["Company"])
                    bw_cache[b] = float(bwb[bwb.index.isin(keep)].sum())
                else:
                    bw_cache[b] = float("nan")
            else:
                bw_cache[b] = float("nan")
        bsec = bw_cache[b]
        mgr = funds[funds["Fund"] == f]["FM"]
        frows.append({
            "Fund": f,
            "Manager": str(mgr.iloc[0]) if len(mgr) else "",
            "Benchmark": b or "",
            "fund_wt": w,
            "bench_wt": bsec,
            "active_pp": (w - bsec) if bsec == bsec else float("nan"),
            "names_held": int(g["Company"].nunique()),
        })
    fundsf = pd.DataFrame(frows)
    if not fundsf.empty:
        fundsf = fundsf.sort_values("active_pp", ascending=False)

    meta = {"Sector": sector, "n_names": len(names),
            "n_names_held": int(cur["Company"].nunique()),
            "desk_wt": float(cur["Weight"].sum()) / n_rep,
            "index": SECTOR_INDEX_MAP.get(sector)}
    return {"stocks": stocks, "funds": fundsf, "meta": meta}


def sector_rotation(df, sector):
    """Desk-aggregate weight in one sector, month by month.

    Averaged across every fund reporting that month, so a month in which
    fewer books reported does not read as the desk cutting the sector.
    """
    funds = df[~df["is_index"]]
    if funds.empty:
        return pd.DataFrame()
    rep = funds.groupby("Date")["Fund"].nunique().rename("n_reporting")
    mine = funds[funds["Sector"] == sector]
    g = (mine.groupby("Date")
             .agg(total=("Weight", "sum"), holders=("Fund", "nunique"),
                  names=("Company", "nunique"))
             .join(rep, how="right").fillna(0.0).reset_index())
    g["desk_wt"] = g["total"] / g["n_reporting"].clip(lower=1)
    return g.sort_values("Date")


def house_view(df, bench_name, caps=None):
    """What the whole book is doing, collapsed across every fund.

    The desk sells one house's funds, so "what is ICICI Pru Life adding"
    is a real question with one answer. Weights are averaged across the
    funds reporting, which treats each book as one vote rather than
    letting the biggest book speak for the house.

    Returns a dict: sectors, flows, meta.
    """
    caps = caps or {}
    funds = df[~df["is_index"]]
    if funds.empty:
        return {"sectors": pd.DataFrame(), "flows": pd.DataFrame(),
                "meta": {}}
    latest = funds["Date"].max()
    cur = funds[funds["Date"] == latest]
    n_rep = max(int(cur["Fund"].nunique()), 1)

    bw = bench_weights(df, bench_name, latest)
    lab = df[df["is_index"] & (df["Fund"] == bench_name)].dropna(
        subset=["Sector"])
    bsec = pd.Series(dtype=float)
    if not lab.empty and len(bw):
        d = lab["Date"].max()
        m = lab[lab["Date"] == d][["Company", "Sector"]]
        j = m.set_index("Company").join(bw.rename("w"), how="inner")
        bsec = j.groupby("Sector")["w"].sum()

    ds = cur.groupby("Sector").agg(total=("Weight", "sum"),
                                   names=("Company", "nunique"),
                                   books=("Fund", "nunique")).reset_index()
    ds["desk_wt"] = ds["total"] / n_rep
    ds["bench_wt"] = [float(bsec.get(s, 0.0)) if len(bsec) else float("nan")
                      for s in ds["Sector"]]
    ds["active_pp"] = ds["desk_wt"] - ds["bench_wt"]
    sectors = ds[["Sector", "desk_wt", "bench_wt", "active_pp", "names",
                  "books"]].sort_values("active_pp", ascending=False)

    prev = sorted(funds["Date"].unique())
    flows = pd.DataFrame()
    if len(prev) >= 2:
        d0, d1 = prev[-2], prev[-1]
        both = (set(funds[funds["Date"] == d0]["Fund"])
                & set(funds[funds["Date"] == d1]["Fund"]))
        sub = funds[funds["Fund"].isin(both)]
        a = sub[sub["Date"] == d1].groupby("Company")["Weight"].sum()
        b = sub[sub["Date"] == d0].groupby("Company")["Weight"].sum()
        uni = a.index.union(b.index)
        chg = ((a.reindex(uni, fill_value=0.0)
                - b.reindex(uni, fill_value=0.0)) * 100
               / max(len(both), 1))
        sl = (sub.dropna(subset=["Sector"]).sort_values("Date")
                 .drop_duplicates("Company", keep="last")
                 .set_index("Company")["Sector"])
        flows = pd.DataFrame({
            "Company": uni,
            "Sector": [sl.get(c, "Unclassified") for c in uni],
            "Cap": [caps.get(c, "Unlisted / Other") for c in uni],
            "chg_bps": chg.values,
            "holders": [int((sub[(sub["Date"] == d1)
                                 & (sub["Company"] == c)]["Fund"].nunique()))
                        for c in uni],
        })
        flows = flows[flows["chg_bps"].abs() > 0.5].sort_values(
            "chg_bps", ascending=False)

    meta = {"books": n_rep, "names": int(cur["Company"].nunique()),
            "date": latest, "benchmark": bench_name,
            "managers": int(cur["FM"].nunique())}
    return {"sectors": sectors, "flows": flows, "meta": meta}


def index_dossier(df, index_name, caps=None, bench_wt_date=None):
    """Constituents of one index, and how much of each the desk owns.

    Answers the question a broker gets asked backwards: not "what does he
    own" but "of this index, what is the house missing".
    """
    caps = caps or {}
    idx = df[df["is_index"] & (df["Fund"] == index_name)]
    funds = df[~df["is_index"]]
    if idx.empty:
        return pd.DataFrame(), {}
    d = bench_wt_date or idx["Date"].max()
    pick = _nearest_snapshot(sorted(idx["Date"].unique()), d)
    cons = idx[idx["Date"] == pick]

    latest = funds["Date"].max() if not funds.empty else None
    cur = funds[funds["Date"] == latest] if latest is not None else funds
    n_rep = max(int(cur["Fund"].nunique()), 1) if len(cur) else 1
    held = cur.groupby("Company").agg(total=("Weight", "sum"),
                                      holders=("Fund", "nunique"))

    rows = []
    for r in cons.itertuples(index=False):
        c = r.Company
        h = held.loc[c] if c in held.index else None
        desk = float(h["total"]) / n_rep if h is not None else 0.0
        rows.append({
            "Company": c,
            "Sector": r.Sector if pd.notna(r.Sector) else "Unclassified",
            "Cap": caps.get(c, "Unlisted / Other"),
            "index_wt": float(r.Weight),
            "desk_wt": desk,
            "active_pp": desk - float(r.Weight),
            "holders": int(h["holders"]) if h is not None else 0,
        })
    out = pd.DataFrame(rows).sort_values("index_wt", ascending=False)
    meta = {"index": index_name, "as_at": pick, "members": len(out),
            "held": int((out["holders"] > 0).sum()),
            "covered_pct": float(out[out["holders"] > 0]["index_wt"].sum())}
    return out, meta


def structural_exclusions(df, bench_name):
    """Benchmark names no fund has ever held, and what they cost.

    An insurer's ULIP funds cannot hold their own promoter group, so these
    books carry a permanent hole where the sponsor sits. In this file that
    hole is ICICI Bank, the largest bank in the index. It never appears in
    any of the twenty-four books in any month, which is a licence condition
    rather than a view, and it means every "underweight banks" reading of
    these funds is part constraint and part call.

    A broker who knows the split can defend the manager on the part he
    does not control. One who does not will read the whole underweight as
    a bad call.

    Returns a DataFrame of excluded benchmark members, heaviest first.
    """
    funds = df[~df["is_index"]]
    held_ever = set(funds["Company"].dropna().unique())
    idx = df[df["is_index"] & (df["Fund"] == bench_name)]
    if idx.empty:
        return pd.DataFrame(columns=["Company", "Sector", "index_wt"])
    d = idx["Date"].max()
    last = idx[idx["Date"] == d]
    miss = last[~last["Company"].isin(held_ever)]
    out = (miss[["Company", "Sector", "Weight"]]
           .rename(columns={"Weight": "index_wt"})
           .sort_values("index_wt", ascending=False)
           .reset_index(drop=True))
    out["Sector"] = out["Sector"].fillna("Unclassified")
    return out


# The source file's own sector labels are not the words a sales desk uses.
# Reliance is filed under "Crude Oil", Adani Enterprises under "Trading",
# and the banks are split between "Bank" and "Finance". Somebody typing
# "energy", "financials" or "metals" into a lookup finds nothing, concludes
# the name is not in there, and stops using the lookup.
#
# So each label carries the words people actually say. These are search
# aliases only: nothing is reclassified, no weight moves, and the label on
# screen stays the one the insurer published.
SECTOR_ALIASES = {
    "Finance": ["Financials", "NBFC", "Lending", "Diversified financials",
                "Capital markets", "Brokers", "AMC", "Housing finance"],
    "Bank": ["Banks", "Banking", "Financials", "Private banks", "PSU banks"],
    "Insurance": ["Insurers", "Life insurance", "General insurance",
                  "Financials"],
    "Automobile & Ancillaries": ["Auto", "Autos", "Cars", "Two wheelers",
                                 "Auto components", "Auto ancillaries",
                                 "EV", "Tyres", "Commercial vehicles"],
    "Healthcare": ["Pharma", "Pharmaceuticals", "Hospitals", "Diagnostics",
                   "Medical devices", "CRAMS", "CDMO", "API"],
    "Capital Goods": ["Industrials", "Engineering", "Machinery",
                      "Defence", "Capex", "EPC", "Railways"],
    "IT": ["Technology", "Tech", "Software", "IT services", "SaaS", "BPO",
           "New age", "Internet", "Platforms"],
    "Chemicals": ["Specialty chemicals", "Agrochemicals", "Fertilisers",
                  "Paints", "Petrochemicals"],
    "FMCG": ["Consumer staples", "Consumer", "Staples", "Food",
             "Personal care", "Household"],
    "Infrastructure": ["Infra", "Roads", "Ports", "Airports",
                       "Construction", "EPC"],
    "Retailing": ["Retail", "Consumer discretionary", "E-commerce",
                  "Quick commerce", "Apparel retail", "New age"],
    "Power": ["Utilities", "Energy", "Electricity", "Renewables", "Solar",
              "Thermal", "Transmission", "Power transition"],
    "Business Services": ["Services", "Staffing", "Consulting",
                          "Data centres", "Exchanges"],
    "Iron & Steel": ["Steel", "Metals", "Ferrous", "Commodities"],
    "Construction Materials": ["Cement", "Building materials", "Tiles",
                               "Pipes"],
    "Realty": ["Real estate", "Property", "Developers", "Housing", "REIT"],
    "Textile": ["Textiles", "Apparel", "Garments", "Yarn", "Home textiles"],
    "Hospitality": ["Hotels", "Travel", "Tourism", "Restaurants", "QSR",
                    "Leisure"],
    "Consumer Durables": ["Durables", "Appliances", "White goods",
                          "Electronics", "Consumer discretionary", "Cables"],
    "Telecom": ["Telecommunications", "Telcos", "Mobile", "Towers",
                "Broadband"],
    "Trading": ["Conglomerates", "Diversified", "Holding companies",
                "Commodity trading"],
    "Logistics": ["Transport", "Shipping", "Freight", "Warehousing",
                  "Courier", "Supply chain", "Cold chain"],
    "Crude Oil": ["Oil", "Oil and gas", "Energy", "Refining",
                  "Upstream", "OMC", "Petroleum"],
    "Media & Entertainment": ["Media", "Entertainment", "Broadcasting",
                              "Film", "Advertising", "Gaming"],
    "Non - Ferrous Metals": ["Metals", "Aluminium", "Copper", "Zinc",
                             "Commodities", "Base metals"],
    "Gas Transmission": ["Gas", "City gas", "CGD", "LNG", "Pipelines",
                         "Energy"],
    "Electricals": ["Electrical equipment", "Wires and cables", "Lighting",
                    "Industrials"],
    "Agri": ["Agriculture", "Agri inputs", "Seeds", "Sugar", "Plantation"],
    "Alcohol": ["Breweries", "Spirits", "Liquor", "Beverages", "Alcobev"],
    "Diversified": ["Conglomerates", "Holding companies", "Multi sector"],
    "ETF": ["Exchange traded funds", "Index funds", "Passive", "Funds"],
    "Mining": ["Minerals", "Coal", "Commodities", "Natural resources"],
    "Ship Building": ["Shipyards", "Defence", "Marine", "Shipping"],
    "Plastic Products": ["Plastics", "Packaging", "Polymers", "Pipes"],
    "Diamond & Jewellery": ["Jewellery", "Diamonds", "Gems", "Gold",
                              "Luxury", "Titan"],
    "Aviation": ["Airlines", "Air travel", "Airports", "Travel"],
    "Abrasives": ["Industrial consumables", "Grinding", "Industrials"],
    "Inds. Gases & Fuels": ["Industrial gases", "Gases", "Fuels",
                            "Hydrogen", "Oxygen"],
    "Ferro Manganese": ["Ferro alloys", "Alloys", "Metals", "Steel inputs"],
    "Education & Training": ["Education", "Edtech", "Skilling", "Schools"],
    "Paper": ["Paper and packaging", "Pulp", "Packaging"],
    "Ratings": ["Rating agencies", "Credit ratings", "Financials",
                "CRISIL", "ICRA"],
    "Others": ["Unclassified", "Miscellaneous"],
    "Miscellaneous": ["Others", "Unclassified"],
}


def sector_alias_label(sector, limit=5):
    """The sector's own label followed by the words people actually say.

    Streamlit's selectbox filters on the visible text of an option, so the
    aliases have to be in the label itself for typing "energy" to surface
    "Crude Oil". The real label comes first, so the list still reads as the
    published taxonomy rather than as a thesaurus.
    """
    al = SECTOR_ALIASES.get(sector, [])
    if not al:
        return sector
    return f"{sector}  /  " + " / ".join(al[:limit])


def sector_search_index():
    """Every sector keyed by its display label, aliases included."""
    return {sector_alias_label(s): s for s in SECTOR_ALIASES}


def trade_history(df, company=None, sector=None, funds=None):
    """How much each book has bought or sold, month by month.

    Pass a company for one name, or a sector for the whole sleeve. The
    arithmetic is identical either way, which is the point: a stock page
    and a sector page should answer "has he been buying or selling this"
    the same way, or the reader has to learn two things instead of one.

    "Who holds it" is a photograph. "Who has been buying it" is the thing
    a broker can actually open a call with, and the two can point in
    opposite directions: a large position being quietly cut is a seller,
    not a holder.

    A fund that simply did not report in a month would otherwise read as
    having liquidated and then repurchased the whole position. So each
    book is walked along its own reporting dates only, and a month where
    the book reported but the name is absent is a genuine zero.

    Returns (moves, summary):
      moves   Fund, d0, d1, prev_wt, wt, chg_bps, action
      summary Fund, first_wt, last_wt, net_bps, bought_bps, sold_bps,
              adds, cuts, months_held, action
    """
    EMPTY = (pd.DataFrame(columns=["Fund", "d0", "d1", "prev_wt", "wt",
                                   "chg_bps", "action"]),
             pd.DataFrame(columns=["Fund", "first_wt", "last_wt", "net_bps",
                                   "bought_bps", "sold_bps", "adds", "cuts",
                                   "months_held", "action"]))
    f = df[~df["is_index"]]
    if funds is not None:
        f = f[f["Fund"].isin(list(funds))]
    if f.empty:
        return EMPTY

    if company is not None:
        mine = f[f["Company"] == company]
    elif sector is not None:
        mine = f[f["Sector"] == sector]
    else:
        raise ValueError("trade_history needs either a company or a sector")
    # Summed, so a sector sleeve of forty names collapses to one weight per
    # book per month and reads exactly like a single position.
    held = mine.groupby(["Fund", "Date"])["Weight"].sum()
    if held.empty:
        return EMPTY

    moves, summary = [], []
    for fund, g in f.groupby("Fund"):
        dates = sorted(g["Date"].unique())
        if len(dates) < 2:
            continue
        series = [(d, float(held.get((fund, d), 0.0))) for d in dates]
        if not any(w > 0 for _, w in series):
            continue                      # this book never touched it

        for (d0, w0), (d1, w1) in zip(series, series[1:]):
            chg = (w1 - w0) * 100
            if abs(chg) < 0.5:            # half a basis point is noise
                act = "Held"
            elif w0 == 0:
                act = "New position"
            elif w1 == 0:
                act = "Exited"
            else:
                act = "Added" if chg > 0 else "Trimmed"
            moves.append({"Fund": fund, "d0": d0, "d1": d1, "prev_wt": w0,
                          "wt": w1, "chg_bps": chg, "action": act})

        ws = [w for _, w in series]
        chgs = [(b - a) * 100 for a, b in zip(ws, ws[1:])]
        first = next((w for w in ws if w > 0), 0.0)
        net = (ws[-1] - ws[0]) * 100
        if ws[-1] == 0 and any(w > 0 for w in ws):
            act = "Sold out"
        elif ws[0] == 0 and ws[-1] > 0:
            act = "Built from nothing"
        elif net > 25:
            act = "Net buyer"
        elif net < -25:
            act = "Net seller"
        else:
            act = "Stood still"
        summary.append({
            "Fund": fund, "first_wt": first, "last_wt": ws[-1],
            "net_bps": net,
            "bought_bps": sum(c for c in chgs if c > 0),
            "sold_bps": sum(c for c in chgs if c < 0),
            "adds": int(sum(1 for c in chgs if c > 0.5)),
            "cuts": int(sum(1 for c in chgs if c < -0.5)),
            "months_held": int(sum(1 for w in ws if w > 0)),
            "action": act})

    mv = pd.DataFrame(moves)
    sm = pd.DataFrame(summary)
    if not sm.empty:
        sm = sm.sort_values("net_bps", ascending=False).reset_index(drop=True)
    return (mv if not mv.empty else EMPTY[0],
            sm if not sm.empty else EMPTY[1])


def sector_curve(secr, sector, base=100.0):
    """Rs 100 in one sector against Rs 100 in the benchmark.

    The sector's own return each month is taken from the benchmark side of
    the attribution frame, not from any one fund's holdings, so the line
    describes the sector itself rather than how one manager happened to
    play it. Where funds run different mandates the median is used, which
    is the sector as the typical book here sees it.

    Returns (long frame: Date, Series, value, kind), months used.
    """
    cols = ["Date", "Series", "value", "kind"]
    if secr is None or secr.empty:
        return pd.DataFrame(columns=cols), 0
    sub = secr[secr["Sector"] == sector]
    if sub.empty:
        return pd.DataFrame(columns=cols), 0

    per = (sub.groupby(["d0", "d1"])
              .agg(sec=("bench_ret", "median"),
                   tot=("bench_total", "median"))
              .reset_index().sort_values("d1"))
    per = per.dropna(subset=["sec", "tot"])
    if len(per) < 2:
        return pd.DataFrame(columns=cols), len(per)

    rows, v_s, v_b = [], base, base
    d0 = per["d0"].iloc[0]
    rows.append({"Date": d0, "Series": sector, "value": v_s, "kind": "sector"})
    rows.append({"Date": d0, "Series": "Benchmark", "value": v_b,
                 "kind": "index"})
    for r in per.itertuples(index=False):
        v_s *= (1 + r.sec / 100.0)
        v_b *= (1 + r.tot / 100.0)
        rows.append({"Date": r.d1, "Series": sector, "value": v_s,
                     "kind": "sector"})
        rows.append({"Date": r.d1, "Series": "Benchmark", "value": v_b,
                     "kind": "index"})
    return pd.DataFrame(rows), len(per)


def sector_ownership(df, mandate_map=None, default_bench=None, caps=None):
    """Every sector, who owns it, and which way the desk is moving in it.

    The stock-level version of this answers "what does the desk crowd
    into". At sector level the same question is the one a macro call
    starts from, and it is the level most client conversations actually
    happen at: nobody rings up to discuss a single mid-cap, but plenty
    ring up about financials.

    Each fund is compared against its own mandated benchmark, so a 12%
    bank weight counts as an overweight in one book and an underweight in
    another, which is what it is.

    Returns one row per sector:
      Sector, names, desk_wt, bench_wt, active_pp, books_in, books_ow,
      books_uw, drift_bps, bought_bps, sold_bps
    """
    mandate_map = mandate_map or {}
    funds = df[~df["is_index"]]
    if funds.empty:
        return pd.DataFrame()

    latest = funds["Date"].max()
    cur = funds[funds["Date"] == latest]
    book_names = sorted(cur["Fund"].unique())
    n_rep = max(len(book_names), 1)

    # Each book's benchmark sector weights, computed once per benchmark
    # rather than once per book, since most books share a handful.
    bench_sec = {}
    for b in {mandate_map.get(f, default_bench) for f in book_names}:
        if not b:
            continue
        bw = bench_weights(df, b, latest)
        lab = df[df["is_index"] & (df["Fund"] == b)].dropna(subset=["Sector"])
        if lab.empty or not len(bw):
            continue
        d = lab["Date"].max()
        m = lab[lab["Date"] == d][["Company", "Sector"]]
        j = m.set_index("Company").join(bw.rename("w"), how="inner")
        bench_sec[b] = j.groupby("Sector")["w"].sum()

    sectors = sorted(set(df["Sector"].dropna().unique()))
    rows = []
    for sec in sectors:
        held = cur[cur["Sector"] == sec]
        desk_total = float(held["Weight"].sum())
        books_in = int(held["Fund"].nunique())

        ow = uw = 0
        bws = []
        for f in book_names:
            b = mandate_map.get(f, default_bench)
            bw = float(bench_sec.get(b, pd.Series(dtype=float)).get(sec, 0.0))
            fw = float(held[held["Fund"] == f]["Weight"].sum())
            bws.append(bw)
            if fw - bw > 0.1:
                ow += 1
            elif fw - bw < -0.1:
                uw += 1

        _, sm = trade_history(df, sector=sec)
        drift = float(sm["net_bps"].sum()) if not sm.empty else 0.0
        bought = float(sm["bought_bps"].sum()) if not sm.empty else 0.0
        sold = float(sm["sold_bps"].sum()) if not sm.empty else 0.0

        bench_wt = float(np.mean(bws)) if bws else float("nan")
        rows.append({
            "Sector": sec,
            "names": int(df[df["Sector"] == sec]["Company"].nunique()),
            "desk_wt": desk_total / n_rep,
            "bench_wt": bench_wt,
            "active_pp": desk_total / n_rep - bench_wt,
            "books_in": books_in,
            "books_ow": ow,
            "books_uw": uw,
            "drift_bps": drift / n_rep,
            "bought_bps": bought / n_rep,
            "sold_bps": sold / n_rep,
        })
    out = pd.DataFrame(rows)
    return out.sort_values("desk_wt", ascending=False).reset_index(drop=True)


def active_weight_history(df, company=None, sector=None, mandate_map=None,
                          default_bench=None):
    """Active weight month by month, per book, for one name or one sector.

    A snapshot says where a manager stands. It does not say whether he
    walked there slowly, arrived last month, or has been backing away for
    half a year, and those are three different conversations. This is the
    same active weight the positioning tables show, computed at every
    date instead of only the last one.

    Each book is measured against its own mandated benchmark at each date,
    and the benchmark list used is the one published at or before that
    date, so a stock entering the index mid-window does not read as the
    manager suddenly going underweight.

    Returns a long DataFrame: Fund, Manager, Date, fund_wt, bench_wt,
    active_pp.
    """
    mandate_map = mandate_map or {}
    funds = df[~df["is_index"]]
    if funds.empty or (company is None and sector is None):
        return pd.DataFrame(columns=["Fund", "Manager", "Date", "fund_wt",
                                     "bench_wt", "active_pp"])

    if company is not None:
        mine = funds[funds["Company"] == company]
    else:
        mine = funds[funds["Sector"] == sector]

    idx = df[df["is_index"]]
    cache = {}

    def bench_wt(b, d):
        """Weight of this name, or this sector, in benchmark b at date d."""
        key = (b, d)
        if key in cache:
            return cache[key]
        sub = idx[idx["Fund"] == b]
        if sub.empty:
            cache[key] = 0.0
            return 0.0
        pick = _nearest_snapshot(sorted(sub["Date"].unique()), d)
        if pick is None:
            cache[key] = 0.0
            return 0.0
        block = sub[sub["Date"] == pick]
        if company is not None:
            hit = block[block["Company"] == company]
        else:
            hit = block[block["Sector"] == sector]
        cache[key] = float(hit["Weight"].sum())
        return cache[key]

    mgr = (funds.drop_duplicates("Fund").set_index("Fund")["FM"]
                .astype(str).to_dict())
    held = mine.groupby(["Fund", "Date"])["Weight"].sum()

    rows = []
    for f, g in funds.groupby("Fund"):
        b = mandate_map.get(f) or default_bench
        if not b:
            continue
        for d in sorted(g["Date"].unique()):
            fw = float(held.get((f, d), 0.0))
            bw = bench_wt(b, d)
            if fw == 0.0 and bw == 0.0:
                continue
            rows.append({"Fund": f, "Manager": mgr.get(f, ""), "Date": d,
                         "fund_wt": fw, "bench_wt": bw,
                         "active_pp": fw - bw})
    out = pd.DataFrame(rows)
    return out.sort_values(["Fund", "Date"]).reset_index(drop=True) \
        if not out.empty else out


def tilt_history(df, funds, mandate_map=None, default_bench=None,
                 by="Sector"):
    """What one book, or one manager's books, are tilted on, over time.

    active_weight_history() asks about one name across every book. This is
    the transpose: one book, or one person's set of books, across every
    name or every sector. Same arithmetic, read the other way round.

    Where several books are passed they are averaged, each counting once,
    so a manager's view is not set by whichever of his funds happens to be
    largest.

    Returns a long DataFrame: Date, key, fund_wt, bench_wt, active_pp
    where key is the sector or the company.
    """
    mandate_map = mandate_map or {}
    funds = [f for f in (funds or []) if f]
    cols = ["Date", "key", "fund_wt", "bench_wt", "active_pp"]
    if not funds:
        return pd.DataFrame(columns=cols)

    book = df[~df["is_index"] & df["Fund"].isin(funds)]
    if book.empty:
        return pd.DataFrame(columns=cols)
    idx = df[df["is_index"]]
    cache = {}

    def bench_map(b, d):
        """Benchmark weight per sector, or per company, at date d."""
        k = (b, d)
        if k in cache:
            return cache[k]
        sub = idx[idx["Fund"] == b]
        if sub.empty:
            cache[k] = pd.Series(dtype=float)
            return cache[k]
        pick = _nearest_snapshot(sorted(sub["Date"].unique()), d)
        if pick is None:
            cache[k] = pd.Series(dtype=float)
            return cache[k]
        block = sub[sub["Date"] == pick]
        cache[k] = block.groupby(by)["Weight"].sum()
        return cache[k]

    rows = []
    for d, day in book.groupby("Date"):
        present = sorted(day["Fund"].unique())
        if not present:
            continue
        acc = {}
        for f in present:
            b = mandate_map.get(f) or default_bench
            fw = day[day["Fund"] == f].groupby(by)["Weight"].sum()
            bw = bench_map(b, d) if b else pd.Series(dtype=float)
            keys = fw.index.union(bw.index)
            for k in keys:
                a = float(fw.get(k, 0.0))
                c = float(bw.get(k, 0.0))
                e = acc.setdefault(k, [0.0, 0.0])
                e[0] += a
                e[1] += c
        n = len(present)
        for k, (a, c) in acc.items():
            rows.append({"Date": d, "key": k, "fund_wt": a / n,
                         "bench_wt": c / n, "active_pp": (a - c) / n})
    out = pd.DataFrame(rows)
    return out.sort_values(["Date", "key"]).reset_index(drop=True) \
        if not out.empty else pd.DataFrame(columns=cols)


# ═════════════════════════════════════════════════════════════════════════════
# WHAT THEY ARE ALLOWED TO OWN
#
# These are a life insurer's unit-linked funds, so they are bound by the
# IRDAI (Investment) Regulations 2016, not by SEBI's mutual fund rules. Two
# limits in those regulations explain most of what looks odd in this file:
#
#   Promoter group   5% of investment assets, for a single promoter group
#                    company and for all of them put together.
#   Industry sector  30% for financial and insurance activities, raised
#                    from 25% by IRDAI in April 2022.
#
# And the part that makes the ETFs make sense, from IRDAI's own circular:
# exposure to stocks through an ETF is not reckoned against the exposure
# norms prescribed for individual stocks under Regulation 9. So a book that
# is at its limit on a name, or barred from holding it at all, can still
# take the exposure through an index fund, and that exposure does not count
# against the stock-level cap.
#
# That is not a loophole anyone is hiding. It is the stated treatment, and
# it is why these books hold banking ETFs at all.
#
# THREE APPROXIMATIONS, because the holdings file is not a compliance
# return and must not be read as one:
#   1. The regulations measure against "investment assets", the whole
#      balance sheet. This file carries equity weights as a share of each
#      fund. For a fully invested equity ULIP the two are close; for an
#      allocation fund they are not.
#   2. Promoter group membership is matched on the company name. That
#      catches the obvious ones and will miss a group company trading under
#      an unrelated name.
#   3. "Financial and insurance activities" is approximated by this file's
#      own sector labels. The regulatory definition is its own thing.
#
# So these figures show the shape of a constraint, and they are the right
# thing to raise on a call. They are not a compliance test, and the only
# compliance test that counts is the insurer's own.
# ═════════════════════════════════════════════════════════════════════════════
IRDAI_PROMOTER_CAP = 5.0
IRDAI_BFSI_CAP = 30.0
BFSI_SECTORS = {"Bank", "Finance", "Insurance", "Ratings"}
PROMOTER_TOKENS = ("ICICI",)


def regulatory_profile(df, promoter_tokens=None,
                       bfsi=None, date=None):
    """How close each book runs to the limits it is bound by.

    The column that matters is the gap between direct and total. Direct is
    what counts against the stock-level norms; total is the economic
    exposure. Where the two diverge, a limit is doing the work.

    Returns one row per fund: Fund, book, bfsi_direct, bfsi_total,
    bfsi_direct_pct, bfsi_total_pct, bfsi_headroom, promoter_direct,
    promoter_total, promoter_direct_pct, promoter_names.
    """
    bfsi = set(bfsi or BFSI_SECTORS)
    funds = df[~df["is_index"]]
    if funds.empty:
        return pd.DataFrame()
    d = date or funds["Date"].max()
    cur = funds[funds["Date"] == d].copy()
    if "via_etf" not in cur.columns:
        cur["via_etf"] = 0.0
    cur["direct"] = (cur["Weight"] - cur["via_etf"]).clip(lower=0.0)

    if promoter_tokens is None:
        import provider_ctx as PC
        promoter_tokens = PC.info()["promoter"]
    toks = tuple(t.upper() for t in promoter_tokens)
    up = cur["Company"].astype(str).str.upper()
    cur["is_promoter"] = up.str.contains("|".join(toks), regex=True)
    cur["is_bfsi"] = cur["Sector"].isin(bfsi)

    rows = []
    for f, g in cur.groupby("Fund"):
        book = float(g["Weight"].sum()) or 1.0
        b, p = g[g["is_bfsi"]], g[g["is_promoter"]]
        bd, bt = float(b["direct"].sum()), float(b["Weight"].sum())
        pd_, pt = float(p["direct"].sum()), float(p["Weight"].sum())
        rows.append({
            "Fund": f, "book": book,
            "bfsi_direct": bd, "bfsi_total": bt,
            "bfsi_direct_pct": 100 * bd / book,
            "bfsi_total_pct": 100 * bt / book,
            "bfsi_headroom": IRDAI_BFSI_CAP - 100 * bd / book,
            "promoter_direct": pd_, "promoter_total": pt,
            "promoter_direct_pct": 100 * pd_ / book,
            "promoter_names": ", ".join(sorted(p[p["Weight"] > 0]["Company"]
                                               .unique())[:4]),
        })
    return pd.DataFrame(rows).sort_values("bfsi_direct_pct",
                                          ascending=False).reset_index(
                                              drop=True)


def constrained_names(df, bench_name, promoter_tokens=None,
                      date=None):
    """Benchmark names the books reach only through a wrapper, or not at all.

    Three states, and they are different conversations:
      never held      in the benchmark, in no book, by any route
      ETF only        exposure exists, but nobody bought the share
      direct          an ordinary position

    Returns a DataFrame of the first two, heaviest in the index first.
    """
    funds = df[~df["is_index"]]
    idx = df[df["is_index"] & (df["Fund"] == bench_name)]
    if funds.empty or idx.empty:
        return pd.DataFrame()
    d = date or funds["Date"].max()
    pick = _nearest_snapshot(sorted(idx["Date"].unique()), d)
    if pick is None:
        return pd.DataFrame()
    cons = idx[idx["Date"] == pick]

    cur = funds[funds["Date"] == d].copy()
    if "via_etf" not in cur.columns:
        cur["via_etf"] = 0.0
    cur["direct"] = (cur["Weight"] - cur["via_etf"]).clip(lower=0.0)
    agg = cur.groupby("Company").agg(total=("Weight", "sum"),
                                     direct=("direct", "sum"),
                                     books=("Fund", "nunique"))
    ever = set(funds["Company"].unique())
    n_books = max(int(cur["Fund"].nunique()), 1)
    if promoter_tokens is None:
        import provider_ctx as PC
        promoter_tokens = PC.info()["promoter"]
    toks = tuple(t.upper() for t in promoter_tokens)

    rows = []
    for r in cons.itertuples(index=False):
        c = r.Company
        a = agg.loc[c] if c in agg.index else None
        direct = float(a["direct"]) if a is not None else 0.0
        total = float(a["total"]) if a is not None else 0.0
        if direct > 0.001:
            continue                       # an ordinary position
        rows.append({
            "Company": c,
            "Sector": r.Sector if pd.notna(r.Sector) else "Unclassified",
            "index_wt": float(r.Weight),
            "desk_wt": total / n_books,
            "books": int(a["books"]) if a is not None else 0,
            "status": ("ETF only" if total > 0.001
                       else "Never held" if c not in ever
                       else "Sold out"),
            "promoter_group": any(t in str(c).upper() for t in toks),
        })
    out = pd.DataFrame(rows)
    return (out.sort_values("index_wt", ascending=False).reset_index(drop=True)
            if not out.empty else out)


# ═════════════════════════════════════════════════════════════════════════════
# PL'S OWN RESEARCH, JOINED TO WHAT THE MANAGERS HOLD
#
# The dashboard so far answers what a manager owns and whether it worked.
# It could not answer the question a broker actually gets asked next, which
# is "so what do you think of it". That answer has to come from PL's own
# coverage, because a view this desk cannot source is a view it cannot sell.
#
# The join is on the Bloomberg ticker. Company name spellings differ between
# the holdings file and the valuation sheet; tickers do not.
#
# Nothing here invents a recommendation. Every rating is PL's. All this does
# is cross the PL rating with the manager's current position, which is the
# only part a broker has to work out for himself before a call.
# ═════════════════════════════════════════════════════════════════════════════
COVERAGE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "pl_coverage.csv")

# FY2026 ended March 2026 and is the last year of actuals in the December
# 2026 sheet. FY2027 is the year in progress.
FY_TRAILING, FY_CURRENT, FY_FORWARD = 2026, 2027, 2028

POSITIVE_RATINGS = {"BUY", "ACCUMULATE"}
NEGATIVE_RATINGS = {"REDUCE", "SELL"}


# The file is not in the public repository (desk.PL_OWN). Without it every page must still find its columns.
_YEARLY = ("revenue", "pat", "ebitda", "eps", "bv", "roe", "roce", "pe", "pbv", "ev_ebitda", "ev_sales", "ev", "mcap")
COVERAGE_COLS = ["ticker", "company", "pl_sector", "rating", "cmp", "tp", "upside", "mcap_bn", "shares_os",
                 *(f"{k}_{y}" for k in _YEARLY for y in range(2024, 2030)), *(f"eps_growth_{y}" for y in range(2026, 2030)),
                 *(f"{k}_{m}" for k in ("abs", "rel") for m in ("1m", "3m", "6m", "12m")), "pe_trailing", "pe_current", "pe_forward",
                 "roe_forward", "evebitda_forward", "eps_cagr", "rating_rank", "is_positive"]


def load_coverage(path=None):
    """PL's coverage universe: rating, target price and the valuations.

    Produced by parse_coverage.py from the valuation workbook. Returns an
    empty frame rather than raising when the file is absent, so the app
    runs without it and simply shows nothing where coverage would go.
    """
    p = path or COVERAGE_PATH
    if not os.path.exists(p):
        return pd.DataFrame(columns=COVERAGE_COLS)
    cov = pd.read_csv(p)
    if "ticker" in cov.columns:
        cov["ticker"] = (cov["ticker"].astype("string")
                         .str.replace(r"\s+", " ", regex=True)
                         .str.strip().str.upper())
    return cov


def coverage_join(df, cov, fund=None, date=None, bench_name=None,
                  caps=None, exclude=None):
    """One book, with PL's view attached to every holding it has one for.

    exclude is the set of names the fund is not free to hold, so they are
    marked and kept out of any suggested action. Recommending that an
    insurer's fund buy its own promoter is not advice, it is noise.
    """
    if cov is None or cov.empty:
        return pd.DataFrame()
    funds = df[~df["is_index"]]
    if fund:
        funds = funds[funds["Fund"] == fund]
    if funds.empty:
        return pd.DataFrame()
    d = date or funds["Date"].max()
    cur = funds[funds["Date"] == d].copy()
    if cur.empty:
        return pd.DataFrame()

    if bench_name:
        bw = bench_weights(df, bench_name, d)
        cur["bench_wt"] = cur["Company"].map(bw).fillna(0.0)
    else:
        cur["bench_wt"] = np.nan
    cur["active_pp"] = cur["Weight"] - cur["bench_wt"]
    if "via_etf" not in cur.columns:
        cur["via_etf"] = 0.0
    cur["direct"] = (cur["Weight"] - cur["via_etf"]).clip(lower=0.0)

    keep = ["ticker", "company", "pl_sector", "rating", "rating_rank",
            "is_positive", "cmp", "tp", "upside", "pe_trailing",
            "pe_current", "pe_forward", "roe_forward", "evebitda_forward",
            "eps_cagr", "rel_12m", "abs_12m", "mcap_bn"]
    keep = [c for c in keep if c in cov.columns]
    out = cur.merge(cov[keep], left_on="BB code", right_on="ticker",
                    how="left")
    out["covered"] = out["rating"].notna()
    ex = set(exclude or ())
    out["constrained"] = out["Company"].isin(ex)
    if caps:
        out["Cap"] = out["Company"].map(caps).fillna("Unlisted / Other")
    return out


def coverage_actions(joined, ow_threshold=0.0):
    """What to raise on the call, from the PL rating and his position.

    Four states, and they are four different conversations:

      Add        we like it, he is light or absent
      Reinforce  we like it, he already owns it above the index
      Trim       we do not like it, he owns it above the index
      No action  we are neutral, or his position already matches the view

    A name he cannot hold is excluded outright. So is anything without a
    PL rating: silence is not a recommendation, it is a gap in coverage,
    and the two should never look the same on a page.
    """
    if joined is None or joined.empty:
        return pd.DataFrame()
    j = joined[joined["covered"] & ~joined["constrained"]].copy()
    if j.empty:
        return j

    r = j["rating"].astype(str).str.upper()
    ow = j["active_pp"].fillna(0.0) > ow_threshold
    held = j["Weight"].fillna(0.0) > 0.01

    j["action"] = "No action"
    j.loc[r.isin(POSITIVE_RATINGS) & ~ow, "action"] = "Add"
    j.loc[r.isin(POSITIVE_RATINGS) & ow, "action"] = "Reinforce"
    j.loc[r.isin(NEGATIVE_RATINGS) & ow, "action"] = "Trim"
    j.loc[r.isin(NEGATIVE_RATINGS) & ~held, "action"] = "No action"

    # Rank by how much is at stake: the upside we see, scaled by how far
    # his position already sits from ours.
    gap = (j["active_pp"].fillna(0.0)).abs().clip(upper=5.0)
    j["priority"] = (j["upside"].fillna(0.0).abs() / 10.0) * (1 + gap)
    j.loc[j["action"] == "No action", "priority"] = 0.0
    return j.sort_values(["priority", "upside"], ascending=False)


def coverage_gaps(df, cov, fund=None, date=None, min_wt=0.0,
                  exclude=None):
    """Two lists a broker needs and cannot get anywhere else.

    held_uncovered  he owns it, PL has no view. Every row is a question we
                    cannot answer on the phone, and a candidate for the
                    next initiation.
    covered_unheld  PL likes it, he owns none of it. These are the fresh
                    pitches, and they are the easiest call to make because
                    there is no past position to defend.
    """
    empty = (pd.DataFrame(), pd.DataFrame())
    if cov is None or cov.empty:
        return empty
    funds = df[~df["is_index"]]
    if fund:
        funds = funds[funds["Fund"] == fund]
    if funds.empty:
        return empty
    d = date or funds["Date"].max()
    cur = funds[funds["Date"] == d]
    ct = set(cov["ticker"].dropna())
    ex = set(exclude or ())

    held = (cur[~cur["BB code"].isin(ct) & ~cur["Company"].isin(ex)]
            .groupby(["Company", "Sector", "BB code"], as_index=False)
            .agg(weight=("Weight", "sum"), books=("Fund", "nunique")))
    held = held[held["weight"] > min_wt].sort_values("weight",
                                                     ascending=False)

    owned = set(cur["BB code"].dropna())
    unheld = cov[~cov["ticker"].isin(owned)
                 & cov["rating"].astype(str).str.upper()
                 .isin(POSITIVE_RATINGS)].copy()
    cols = [c for c in ["company", "ticker", "pl_sector", "rating", "cmp",
                        "tp", "upside", "pe_forward", "roe_forward",
                        "rel_12m", "mcap_bn"] if c in unheld.columns]
    unheld = unheld[cols].sort_values("upside", ascending=False)
    return held.reset_index(drop=True), unheld.reset_index(drop=True)


def book_valuation(joined, weight_col="Weight"):
    """What the book costs, on PL's own numbers.

    Portfolio P/E is the weighted harmonic mean, which is the only correct
    way to average a ratio with price on top: it is the earnings yield of
    the book, inverted. A simple average lets one expensive small position
    drag the whole number somewhere the portfolio never went.

    Computed over the rated part of the book only, and the share that
    covers is returned alongside, because a multiple on 40% of a portfolio
    is not the portfolio's multiple.
    """
    out = {"covered_pct": np.nan, "pe_trailing": np.nan,
           "pe_current": np.nan, "pe_forward": np.nan,
           "roe_forward": np.nan, "upside": np.nan, "names": 0}
    if joined is None or joined.empty:
        return out
    total = float(joined[weight_col].sum())
    if total <= 0:
        return out

    for key, col in (("pe_trailing", "pe_trailing"),
                     ("pe_current", "pe_current"),
                     ("pe_forward", "pe_forward")):
        sub = joined[joined[col].notna() & (joined[col] > 0)]
        w = sub[weight_col].astype(float)
        if w.sum() > 0:
            out[key] = float(w.sum() / (w / sub[col].astype(float)).sum())

    for key in ("roe_forward", "upside"):
        if key in joined.columns:
            sub = joined[joined[key].notna()]
            w = sub[weight_col].astype(float)
            if w.sum() > 0:
                out[key] = float((w * sub[key].astype(float)).sum() / w.sum())

    rated = joined[joined["covered"]]
    out["covered_pct"] = 100 * float(rated[weight_col].sum()) / total
    out["names"] = int(rated["Company"].nunique())
    return out