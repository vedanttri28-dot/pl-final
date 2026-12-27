"""Data layer for the Fund terminal.

All numeric heavy lifting comes from engine.py (tested): cleaning, ETF
look-through, cap buckets. This module
assembles those pieces for the UI and adds:

  * drift-adjusted trades (a weight change minus what the price move alone
    would have done),
  * a global time window and benchmark override that every view reads,
  * every fund's official benchmark (benchmarks.py) with real index weights,
  * the PRICING CHAIN: month-end to month-end over the house's own dates.

Returns come from real closing prices adjusted for dividends and splits
(assets/month_prices.csv), not from how index weights moved: that method had
Swiggy up 187% in a month it fell 3%, and left a fifth of small caps
unpriced. scripts/verify.py checks the result against AMFI's official
benchmark returns.

No financial figure is invented. Missing means NaN, and the UI prints n/a.
"""
from __future__ import annotations

import os
import re

import numpy as np
import pandas as pd
import streamlit as st

import benchmarks as B
import engine as E
import mandates as M
import refdata as R
import provider_ctx as PC
import shares as SH


def benchmarks_of(funds, have=()):
    """{fund: benchmarks.resolve() entry}: its official benchmark, the index on file that stands for it, and how well it does."""
    house = PC.current()
    if house == "icici":
        printed = {f: p["bench_name"] for f, p in R.OFFICIAL_PERF.items()}
    else:
        import json
        try:
            printed = {f: v.get("printed") for f, v in json.load(open(PC.info()["benchmarks"], encoding="utf-8")).items()}
        except (OSError, ValueError):
            printed = {}
    return B.resolve(house, funds, printed, have)


def data_gaps():
    """The provider's known data problems (missing months, truncated source documents), or empty."""
    p = PC.info().get("gaps")
    try:
        return pd.read_csv(p) if p and os.path.exists(p) else pd.DataFrame()
    except (OSError, ValueError):
        return pd.DataFrame()


def cut_off():
    """{(fund, 'YYYY-MM')} whose published stock list stops early (SBI Life, May to Oct 2026): a stock absent there is unknown, not sold."""
    g = data_gaps()
    g = g[g["Missing_pct"].fillna(0) >= .5] if len(g) else g
    return set(zip(g["Fund"], g["Month"])) if len(g) else set()


HERE = os.path.dirname(os.path.abspath(__file__))
PRICES = os.path.join(HERE, "assets", "month_prices.csv")
VALUATION_FILE = os.path.join(HERE, "valuation_data.csv")

MANDATE = "Each fund's mandate"
DEFAULT_BENCH = "NIFTY 50"
MIN_TRADE_PP = 0.05
CAP_ORDER = ["Large", "Mid", "Small", "Unlisted / Other"]

# Sector -> the index it is judged against. Sectors not listed fall back to
# the fund's own benchmark.
SECTOR_BENCH = dict(E.SECTOR_INDEX_MAP)
SECTOR_BENCH.update({"Retailing": "Nifty India Consumption",
                     "Consumer Durables": "Nifty India Consumption"})

# Benchmark override choices, in reading order: broad, size, sector.
BENCH_CHOICES = [
    "NIFTY 50", "NIFTY 100", "NIFTY 200", "NIFTY 500", "S&P Bse Sensex",
    "S&P Bse 100", "S&P Bse 200", "S&P Bse 500", "NIFTY NEXT 50",
    "Nifty Midcap 100", "Nifty Midcap 150", "Nifty Smallcap 250",
    "NIFTY BANK", "Nifty Financial Services", "NIFTY IT", "NIFTY AUTO",
    "NIFTY PHARMA", "NIFTY FMCG", "NIFTY METAL", "NIFTY ENERGY",
    "NIFTY REALTY", "NIFTY MEDIA",
]
SECTOR_INDICES = {"NIFTY BANK", "Nifty Financial Services", "NIFTY IT",
                  "NIFTY AUTO", "NIFTY PHARMA", "NIFTY FMCG", "NIFTY METAL",
                  "NIFTY ENERGY", "NIFTY REALTY", "NIFTY MEDIA"}


# ─────────────────────────────────────────────────────────────────────────────
#  Core load
# ─────────────────────────────────────────────────────────────────────────────
@st.cache_data(show_spinner="Loading holdings, looking through ETFs, pricing…", max_entries=8)   # one per house (and hybrid view): ~100 MB each, so not all houses at once
def load_core():
    raw = E.load_holdings()
    fund_names = sorted(raw[~raw["is_index"]]["Fund"].unique())
    bench = benchmarks_of(fund_names, raw[raw["is_index"]]["Fund"].unique())
    raw = B.with_weights(raw, {i for b in bench.values() for i, _ in b["legs"]} | set(SECTOR_BENCH.values()) | {i for _, i in E.ETF_UNDERLYING})
    etf_map, etf_unmapped = E.etf_mapping(raw)
    dates = sorted(raw[~raw["is_index"]]["Date"].unique())
    chain = list(zip(dates, dates[1:]))           # the pricing chain: month-end to month-end, unbroken
    lut = price_returns(raw, chain)
    lt = E.look_through(raw, etf_map)
    lt = pd.concat([lt, B.blend_rows(lt, bench.values())], ignore_index=True)
    caps = E.cap_classification(lt)               # index membership, corrected below by AMFI's own ranking
    _bb = lt.dropna(subset=["BB code"]).drop_duplicates("Company", keep="last").set_index("Company")["BB code"].to_dict()
    for _c in lt["Company"].dropna().unique():
        _r = M.rank(_c, _bb.get(_c))
        if _r:
            caps[_c] = M.bucket(_r)

    funds = lt[~lt["is_index"]].copy()
    funds["Cap"] = funds["Company"].map(caps).fillna("Unlisted / Other")
    indices = sorted(lt[lt["is_index"]]["Fund"].unique())

    fund_bench = {f: b["index"] for f, b in bench.items()}
    fund_fm = (funds.sort_values("Date").drop_duplicates("Fund", keep="last")
                    .set_index("Fund")["FM"].to_dict())
    fund_dates = {f: sorted(g["Date"].unique()) for f, g in funds.groupby("Fund")}

    # One sector per company across fund AND index rows (fund label wins)
    sector_all = (lt.sort_values(["is_index", "Date"], ascending=[False, False])
                    .drop_duplicates("Company").set_index("Company")["Sector"].to_dict())

    return dict(raw=raw, lt=lt, funds=funds, caps=caps, etf_map=etf_map,
                etf_unmapped=etf_unmapped,
                etf_raw=raw[~raw["is_index"] & raw["Company"].isin(etf_map)],
                fund_bench=fund_bench, bench=bench, fund_fm=fund_fm, fund_dates=fund_dates,
                dates=dates, indices=indices,
                sector_all=sector_all, chain=chain,
                lut=lut)


def price_returns(raw, chain):
    """{(company, d0, d1): return %} between a house's month-ends, from real closing prices adjusted for dividends and splits
    (assets/month_prices.csv). Checked against AMFI's official benchmark returns by scripts/verify.py. No price, no return: the
    stock counts as unpriced and coverage says so."""
    try:
        px = pd.read_csv(PRICES, index_col="Company")
    except OSError:
        return {}
    px.columns = pd.to_datetime(px.columns)
    pairs = set(chain) | {p for _, g in raw[~raw["is_index"]].groupby("Fund")["Date"] for d in [sorted(g.unique())] for p in zip(d, d[1:])}
    of = {d.strftime("%Y-%m"): d for d in px.columns}            # a house dated 29 May reads the 30 May close
    out = {}
    for d0, d1 in pairs:
        p0, p1 = (d if d in px else of.get(d.strftime("%Y-%m")) for d in (d0, d1))
        if p0 is not None and p1 is not None:
            r = ((px[p1] / px[p0] - 1) * 100).dropna()
            out.update(zip(((c, d0, d1) for c in r.index), r))
    return out


def bench_of(core, fund, override=MANDATE):
    if override and override != MANDATE and override in core["indices"]:
        return override
    return core["fund_bench"][fund]


def fund_date_at(core, fund, end):
    """The fund's latest disclosure on or before `end`, or None."""
    ds = [d for d in core["fund_dates"].get(fund, []) if d <= end]
    return ds[-1] if ds else None


def active_funds(core, end):
    return sorted(f for f in core["fund_bench"] if fund_date_at(core, f, end) is not None)


def chain_in(core, start, end):
    """Chain periods lying wholly inside [start, end]."""
    return [(a, b) for a, b in core["chain"] if a >= start and b <= end]


# ─────────────────────────────────────────────────────────────────────────────
#  Valuations (valuation_data.csv if present, else PL ratings; never mocked)
# ─────────────────────────────────────────────────────────────────────────────
VAL_COLS = ["BB code", "Company", "pl_sector", "rating", "cmp", "tp", "upside",
            "pe_trailing", "pe_current", "pe_forward", "pb", "pb_fwd", "ev_ebitda", "ev_ebitda_fwd", "div_yield",
            "roe_trailing", "roe_forward", "roce_forward", "eps_cagr", "mcap_bn", "abs_1m", "rel_1m", "note", "source"]


# ─────────────────────────────────────────────────────────────────────────────
#  Which year is each valuation column? Read from the sheet, never assumed.
# ─────────────────────────────────────────────────────────────────────────────
# column in our frame -> (coverage summary column or None, metric prefix in the
# sheet's year columns, the year column to fall back to)
_YEAR_OF = {"pe_trailing": ("pe_trailing", "pe_"), "pe_current": ("pe_current", "pe_"),
            "pe_forward": ("pe_forward", "pe_"), "roe_forward": ("roe_forward", "roe_"),
            "ev_ebitda_fwd": ("evebitda_forward", "ev_ebitda_"), "eps_cagr": ("eps_cagr", "eps_growth_")}
VAL_NAMES = {"pe_trailing": "Trailing P/E", "pe_current": "Forward P/E", "pe_forward": "Forward P/E",
             "pb": "Trailing P/B", "pb_fwd": "Forward P/B", "ev_ebitda": "Trailing EV/EBITDA",
             "ev_ebitda_fwd": "Forward EV/EBITDA", "roe_trailing": "ROE", "roe_forward": "ROE",
             "roce_forward": "ROCE", "eps_cagr": "EPS growth"}


def sheet_date():
    """The PL ratings sheet's date, as the upload log has it. Without a log: when the file was last written, which on a server is only the day it was copied there."""
    try:
        import desk
        d = pd.to_datetime(desk.load_rating_log()["as_of"], errors="coerce").dropna()
        if len(d):
            return d.iloc[-1].normalize()
    except (OSError, KeyError, ValueError):
        pass
    try:
        return pd.Timestamp(os.path.getmtime(E.COVERAGE_PATH), unit="s").normalize()
    except OSError:
        return pd.Timestamp.today().normalize()


def fy_tag(year, asof=None):
    """'FY26A' when FY results are out by the sheet date (FY ends 31 Mar;
    allow two months to report), else 'FY27E' (ratings sheet estimate)."""
    asof = asof or sheet_date()
    done = pd.Timestamp(int(year), 3, 31) + pd.Timedelta(days=60) <= asof
    return f"FY{int(year) % 100:02d}{'A' if done else 'E'}"


@st.cache_data(show_spinner=False)
def val_years(key="v1"):
    """{our column: 'FY26A' / 'FY27E' ...}, detected by matching each summary
    column in pl_coverage.csv to the year column it equals."""
    cov = E.load_coverage()
    out = {}
    if cov.empty:
        return out
    asof = sheet_date()
    for col, (src, pre) in _YEAR_OF.items():
        if src not in cov:
            continue
        best, hit = None, 0.0
        for y in range(2020, 2035):
            yc = f"{pre}{y}"
            if yc in cov:
                a, b = pd.to_numeric(cov[src], errors="coerce"), pd.to_numeric(cov[yc], errors="coerce")
                m = a.notna() & b.notna()
                share = float(np.isclose(a[m], b[m], rtol=1e-6, atol=1e-6).mean()) if m.any() else 0.0
                if share > hit:
                    best, hit = y, share
        if best is not None and hit >= .9:
            out[col] = fy_tag(best, asof)
    yr = {"pb": E.FY_TRAILING, "ev_ebitda": E.FY_TRAILING, "pb_fwd": E.FY_CURRENT,
          "roe_trailing": E.FY_TRAILING, "roce_forward": E.FY_CURRENT}
    for col, y in yr.items():
        out[col] = fy_tag(y, asof)
    return out


def vlabel(col, with_kind=False):
    """'Trailing P/E (FY26A)' / 'Forward P/E (FY27E)' / 'ROE (FY27E)'."""
    tag = val_years().get(col, "")
    name = VAL_NAMES.get(col, col)
    # the word follows the data: an estimate is never called trailing
    if tag.endswith("E") and name.startswith("Trailing"):
        name = name.replace("Trailing", "Forward", 1)
    elif tag.endswith("A") and name.startswith("Forward"):
        name = name.replace("Forward", "Trailing", 1)
    lab = f"{name} ({tag})" if tag else name
    if with_kind:
        return lab, ("actual reported" if tag.endswith("A") else "ratings sheet estimate" if tag.endswith("E") else "")
    return lab

# A free-text analyst column, if the coverage sheet ever carries one. Matched
# ignoring case, spaces and underscores. Its text is shown verbatim.
NOTE_COLUMNS = ("thesis", "remark", "remarks", "rationale", "analystnote")


def _note_column(df):
    for c in df.columns:
        if str(c).lower().replace(" ", "").replace("_", "") in NOTE_COLUMNS:
            return c
    return None


def why_line(row, sector_median_pe=None):
    """The one-liner beside a rating. Strictly data, never generated prose.

    1. The analyst's own text, verbatim, when the coverage file has a
       Thesis / Remark / Rationale / Analyst_Note column and it is filled.
    2. Otherwise only the hard numbers we hold, e.g.
       "Upside: +15.2% | PE: 18.0x (vs 22.0x Median) | ROE: 14.0%".
       A missing number is left out, not estimated.

    Returns (text, kind) with kind "note" or "facts" ("" when nothing).
    """
    if row is None:
        return "", ""
    note = row.get("note") if hasattr(row, "get") else None
    if isinstance(note, str) and note.strip():
        return note.strip(), "note"
    parts = []
    up, pe, roe = row.get("upside"), row.get("pe_trailing"), row.get("roe_forward")
    if pd.notna(up):
        parts.append(f"Upside: {up:+.1f}%")
    if pd.notna(pe) and pe > 0:
        med = (f" (vs {sector_median_pe:.1f}x Median)"
               if sector_median_pe is not None and pd.notna(sector_median_pe) else "")
        parts.append(f"{vlabel('pe_trailing')}: {pe:.1f}x{med}")
    if pd.notna(roe):
        parts.append(f"{vlabel('roe_forward')}: {roe:.1f}%")
    return " | ".join(parts), ("facts" if parts else "")


def sector_median_pe(val):
    """{sheet sector: median trailing PE} from the coverage file."""
    if val.empty:
        return {}
    return val.groupby("pl_sector")["pe_trailing"].median().to_dict()


@st.cache_data(show_spinner=False)
def load_valuations():
    if os.path.exists(VALUATION_FILE):
        v = pd.read_csv(VALUATION_FILE)
        low = {c.lower().replace(" ", "").replace("/", "").replace("_", ""): c
               for c in v.columns}

        def pick(*names):
            return next((low[n] for n in names if n in low), None)
        m = {"BB code": pick("bbcode", "ticker"), "Company": pick("company", "name"),
             "pe_trailing": pick("pe", "trailingpe", "petrailing"),
             "pb": pick("pb", "pbv", "pricetobook"), "ev_ebitda": pick("evebitda"),
             "div_yield": pick("divyield", "dividendyield", "dy"),
             "note": _note_column(v)}
        out = pd.DataFrame({k: (v[c] if c else np.nan) for k, c in m.items()})
        out["source"] = "valuation_data.csv"
        for c in VAL_COLS:
            if c not in out.columns:
                out[c] = np.nan
        out["BB code"] = out["BB code"].astype(str).str.strip().str.upper()
        return out[VAL_COLS]

    cov = E.load_coverage()
    if cov.empty:
        return pd.DataFrame(columns=VAL_COLS)
    return pd.DataFrame({
        "BB code": cov["ticker"], "Company": cov["company"],
        "pl_sector": cov["pl_sector"], "rating": cov["rating"],
        "cmp": cov["cmp"], "tp": cov["tp"], "upside": cov["upside"],
        "pe_trailing": cov["pe_trailing"], "pe_current": cov.get("pe_current"), "pe_forward": cov.get("pe_forward"),
        # years: see val_years() / vlabel(); FY2026 is the last year of actuals
        "pb": cov.get(f"pbv_{E.FY_TRAILING}"), "pb_fwd": cov.get(f"pbv_{E.FY_CURRENT}"),
        "ev_ebitda": cov.get(f"ev_ebitda_{E.FY_TRAILING}"), "ev_ebitda_fwd": cov.get("evebitda_forward"),
        "div_yield": np.nan,                       # not in the PL ratings
        "roe_trailing": cov.get(f"roe_{E.FY_TRAILING}"), "roe_forward": cov.get("roe_forward"),
        "roce_forward": cov.get(f"roce_{E.FY_CURRENT}"), "eps_cagr": cov.get("eps_cagr"),
        "mcap_bn": cov.get("mcap_bn"),
        "abs_1m": cov.get("abs_1m"), "rel_1m": cov.get("rel_1m"),
        "note": cov[_note_column(cov)] if _note_column(cov) else np.nan,
        "source": "PL ratings",
    })[VAL_COLS]


FORWARD = os.path.join(HERE, "assets", "forward_valuation.csv")


@st.cache_data(show_spinner=False)
def _forward(mtime):
    f = pd.read_csv(FORWARD, dtype={"symbol": str}).set_index("symbol")
    names = pd.read_csv(os.path.join(HERE, "assets", "company_names.csv"), dtype=str).dropna(subset=["symbol"])
    by_name = {c: s for c, s in zip(names["Company"], names["symbol"]) if s in f.index}
    return f, by_name


def forward():
    """(Yahoo consensus multiples by NSE symbol, {company name: symbol}); empty before scripts/forward_valuation.py has run."""
    try:
        return _forward(os.path.getmtime(FORWARD))
    except OSError:
        return pd.DataFrame(columns=["pe_fwd", "pe_ttm", "as_of"]), {}


def company_bb(core):
    """Company -> BB code: the shared name table, then the house's own rows, then its index rows. A stock this house has never
    held has no row of its own, and without a code it lost its PL rating: exactly the 'PL rating Buy, they own none' names."""
    def codes(d):
        d = d.dropna(subset=["BB code"])
        d = d[~d["BB code"].astype(str).str.upper().isin(["-", "", "NAN", "<NA>"])]
        return d.sort_values("Date").drop_duplicates("Company", keep="last").set_index("Company")["BB code"].to_dict()
    return {**codes(core["lt"]), **codes(core["funds"]), **{co: bb for co, bb in E.company_names().values() if bb}}


# ─────────────────────────────────────────────────────────────────────────────
#  Returns over the pricing chain
# ─────────────────────────────────────────────────────────────────────────────
@st.cache_data(show_spinner=False)
def chain_bench_returns(_core, bench, key="v2"):
    """{(d0, d1): %} for any index over the chain, from its constituents at
    the nearest snapshot times each stock's implied return (engine method)."""
    lut = _core["lut"]
    b = _core["lt"][_core["lt"]["is_index"] & (_core["lt"]["Fund"] == bench)]
    if b.empty:
        return {}
    by_date = {d: g.set_index("Company")["Weight"] for d, g in b.groupby("Date")}
    snaps = sorted(by_date)
    out = {}
    for d0, d1 in _core["chain"]:
        pick = E._nearest_snapshot(snaps, d0)
        num = den = 0.0
        for c, w in by_date[pick].items():
            r = lut.get((c, d0, d1))
            if r is not None:
                num += w * r
                den += w
        if den > 0:
            out[(d0, d1)] = num / den
    return out


@st.cache_data(show_spinner=False)
def chain_fund_returns(_core, key="v2"):
    """Holdings-based fund return per chain period: weights at the start of
    the period times each stock's implied return, over the priced weight.
    Columns: Fund, d0, d1, fund_ret, coverage."""
    lut = _core["lut"]
    f = _core["funds"]
    rows = []
    for d0, d1 in _core["chain"]:
        for fund, g in f[f["Date"] == d0].groupby("Fund"):
            num = den = 0.0
            for c, w in zip(g["Company"], g["Weight"]):
                r = lut.get((c, d0, d1))
                if r is not None:
                    num += w * r
                    den += w
            if den > 0:
                rows.append((fund, d0, d1, num / den, 100 * den / g["Weight"].sum()))
    return pd.DataFrame(rows, columns=["Fund", "d0", "d1", "fund_ret", "coverage"])


def _compound(dates, rets, base=100.0):
    v, out = base, [base]
    for r in rets:
        v = v * (1 + r / 100) if pd.notna(r) else np.nan
        out.append(v)
    return out


def value_of_100(core, fund, bench, start, end):
    """Fund vs benchmark, ₹100 at the first chain date in the window."""
    per = chain_in(core, start, end)
    fr = chain_fund_returns(core)
    fr = fr[fr["Fund"] == fund].set_index(["d0", "d1"])["fund_ret"]
    br = chain_bench_returns(core, bench)
    per = [p for p in per if p in fr.index and p in br]
    if not per:
        return pd.DataFrame(columns=["Date", "Fund", "Benchmark"])
    return pd.DataFrame({"Date": [per[0][0]] + [p[1] for p in per],
                         "Fund": _compound(None, [fr[p] for p in per]),
                         "Benchmark": _compound(None, [br[p] for p in per])})


def stock_lines(core, company, sector, bench, start, end):
    """Rebased lines: the stock, its sector index, and the benchmark.

    Each series compounds only over periods where it is priced; a series
    that cannot be priced for a period stops (NaN) rather than pretending it
    was flat.
    """
    per = chain_in(core, start, end)
    if not per:
        return pd.DataFrame(), None
    sec_idx = SECTOR_BENCH.get(sector)
    lut = core["lut"]
    out = {"Date": [per[0][0]] + [p[1] for p in per]}
    out["Stock"] = _compound(None, [lut.get((company, *p), np.nan) for p in per])
    if sec_idx and sec_idx != bench:
        sr = chain_bench_returns(core, sec_idx)
        out[sec_idx] = _compound(None, [sr.get(p, np.nan) for p in per])
    br = chain_bench_returns(core, bench)
    out[bench] = _compound(None, [br.get(p, np.nan) for p in per])
    return pd.DataFrame(out), sec_idx


# ─────────────────────────────────────────────────────────────────────────────
#  Trades, net of passive drift
# ─────────────────────────────────────────────────────────────────────────────
@st.cache_data(show_spinner="Separating real trades from price drift…", max_entries=8)   # one per house (and hybrid view): ~100 MB each, so not all houses at once
def trades(_core, key="v3"):
    """Every real trade per fund per disclosure period.

        expected_i = w0_i * (1 + r_i) / (1 + R_p)     trade = w1_i - expected_i

    r_i is the stock's implied return, R_p the book's. Where the period has
    no implied return (inside a multi-month chain span) the stock is
    assumed to have drifted with the book, i.e. expected = w0.

    The outcome is judged over the chain period that STARTS at the trade's
    disclosure date (next_ret, with d2 its end). Relative return vs a
    benchmark is added later in trades_view(), so the benchmark override
    does not force a recompute. Columns: Fund, FM, d0, d1, d2, Company,
    Sector, Cap, w0, w1, raw_pp, trade_pp, action, next_ret,
    change (number of shares bought or sold, net of bonus and splits)
    """
    lut, funds = _core["lut"], _core["funds"]
    sect, caps = _core["sector_all"], _core["caps"]
    next_chain = {a: b for a, b in _core["chain"]}
    rows, cut = [], cut_off()
    for f, g in funds.groupby("Fund"):
        by_d = {d: dict(zip(s["Company"], s["Weight"])) for d, s in g.groupby("Date")}        # plain numbers: a Series a step took ten times as long
        ds = sorted(by_d)
        for i in range(1, len(ds)):
            d0, d1 = ds[i - 1], ds[i]
            d2 = next_chain.get(d1)
            w0, w1 = by_d[d0], by_d[d1]
            uni = list(w0) if list(w0) == list(w1) else sorted(w0.keys() | w1.keys())
            w0u = np.array([w0.get(c, 0.0) for c in uni], dtype=float)
            w1u = np.array([w1.get(c, 0.0) for c in uni], dtype=float)
            r = np.array([lut.get((c, d0, d1), np.nan) for c in uni], dtype=float)
            priced = ~np.isnan(r) & (w0u > 0)
            den = w0u[priced].sum()
            Rp = (w0u[priced] * r[priced]).sum() / den if den > 0 else 0.0
            expected = w0u * (1 + np.where(np.isnan(r), Rp, r) / 100) / (1 + Rp / 100)
            trade = w1u - expected
            blind0, blind1 = ((f, d.strftime("%Y-%m")) in cut for d in (d0, d1))
            for j in np.flatnonzero(np.abs(trade) >= MIN_TRADE_PP):
                c, a0, a1, t = uni[j], float(w0u[j]), float(w1u[j]), float(trade[j])
                if (a0 == 0 and blind0) or (a1 == 0 and blind1):
                    continue                             # the list was cut off: neither a new buy nor an exit can be claimed
                rows.append((f, _core["fund_fm"].get(f, ""), d0, d1, d2, c,
                             sect.get(c, "Unclassified"), caps.get(c, "Unlisted / Other"),
                             a0, a1, a1 - a0, t,
                             "New" if a0 == 0 and a1 > 0 else "Exit" if a1 == 0 and a0 > 0
                             else "Add" if t > 0 else "Trim",
                             lut.get((c, d1, d2), np.nan) if d2 is not None else np.nan))
    t = pd.DataFrame(rows, columns=[
        "Fund", "FM", "d0", "d1", "d2", "Company", "Sector", "Cap", "w0", "w1",
        "raw_pp", "trade_pp", "action", "next_ret"])
    h = SH.held(PC.current())[["Fund", "Date", "Company", "change"]].rename(columns={"Date": "d1"})
    return t.merge(h, on=["Fund", "d1", "Company"], how="left") if len(t) else t.assign(change=np.nan)


def trades_view(core, tr, override, start, end):
    """Trades disclosed inside the window, with outcome vs each fund's
    (or the override) benchmark. Adds next_rel, pnl_bps, verdict."""
    t = tr[(tr["d0"] >= start) & (tr["d1"] <= end)].copy()
    if t.empty:
        return t.assign(next_rel=[], pnl_bps=[], verdict=[])
    benches = {f: bench_of(core, f, override) for f in t["Fund"].unique()}
    rets = {b: chain_bench_returns(core, b) for b in set(benches.values())}
    t["next_rel"] = [nr - rets[benches[f]].get((d1, d2), np.nan)
                     if pd.notna(nr) and pd.notna(d2) else np.nan
                     for f, d1, d2, nr in zip(t["Fund"], t["d1"], t["d2"], t["next_ret"])]
    t["pnl_bps"] = t["trade_pp"] * t["next_rel"]
    t["verdict"] = np.where(t["next_rel"].isna(),
                            np.where(t["d2"].isna(), "Pending", "Unpriced"),
                            np.where(t["pnl_bps"] > 0, "Hit", "Miss"))
    return t


def flow_trades(core, tview, end, lens):
    """The trades the flow views read: the last disclosure period ending at
    `end` ("latest") or the whole window ("window")."""
    if lens == "window" or tview.empty:
        return tview
    return tview[tview["d1"] == end]


# ─────────────────────────────────────────────────────────────────────────────
#  Positioning
# ─────────────────────────────────────────────────────────────────────────────
def positions(core, fund, end, override=MANDATE):
    # Cached: Explorer and X-Ray ask for the same fund/month dozens of times a run.
    # datastore.save() clears every cache, so an edit never shows a stale book.
    return _positions(core, fund, end, override)


@st.cache_data(show_spinner=False, max_entries=4000)
def _positions(_core, fund, end, override):
    core = _core
    d = fund_date_at(core, fund, end)
    if d is None:
        return pd.DataFrame()
    p = E.positions(core["lt"], fund, d, bench_of(core, fund, override), core["caps"])
    if p.empty:
        return p
    g = core["funds"][(core["funds"]["Fund"] == fund) & (core["funds"]["Date"] == d)]
    p["via_etf"] = p["Company"].map(g.set_index("Company")["via_etf"]).fillna(0.0)
    # Belt and braces after the engine fix: one sector per name everywhere
    p["Sector"] = p["Company"].map(core["sector_all"]).fillna(p["Sector"])
    # Direct holding only: number of shares, Rs crore, shares bought or sold since the month before. Blank = not disclosed, 0 = not held
    h = SH.held(PC.current())
    known, h = len(h) > 0, h[(h["Fund"] == fund) & (h["Date"] == d)].set_index("Company")
    for c in ("shares", "value", "change", "isin", "industry"):
        p[c] = p["Company"].map(h[c])
    if known:
        out = p["fund_wt"] <= 0
        p.loc[out, ["shares", "value"]] = 0.0
        p.loc[out, "change"] = p.loc[out, "change"].fillna(0.0)
    return p


def sector_tilts(core, fund, end, override=MANDATE):
    p = positions(core, fund, end, override)
    if p.empty:
        return p
    s = p.groupby("Sector")[["fund_wt", "bench_wt"]].sum()
    s["active_pp"] = s["fund_wt"] - s["bench_wt"]
    s["stocks"] = p[p["fund_wt"] > 0].groupby("Sector")["Company"].nunique().reindex(s.index).fillna(0).astype(int)
    return s.reset_index().sort_values("active_pp")


@st.cache_data(show_spinner=False)
def active_shares(_core, end, override, key="v2"):
    out = {}
    for f in _core["fund_bench"]:
        d = fund_date_at(_core, f, end)
        if d is not None:
            out[f] = E.active_share(_core["lt"], f, d, bench_of(_core, f, override))
    return out


def cap_curve(weights):
    """Cap weights in % in the fixed order Large -> Mid -> Small -> Unlisted / Other.

    Regression: the cap curve used to follow whatever order the input came in (groupby
    sorts alphabetically: Large, Mid, Small, Unlisted happened to work, but an empty
    total returned the raw, unordered series) and dropped buckets a fund did not hold,
    so a fund with no Small caps drew a two-point curve in the wrong order. Now every
    bucket is always present, missing ones are 0, unknown labels count as Unlisted / Other,
    and the order never depends on the input. Shared by ICICI and SBI Life.
    """
    s = pd.Series(weights, dtype=float) if not isinstance(weights, pd.Series) else weights.astype(float)
    s = s.rename(lambda k: k if k in CAP_ORDER else "Unlisted / Other").groupby(level=0).sum()
    s = s.reindex(CAP_ORDER).fillna(0.0)
    tot = s.sum()
    return s / tot * 100 if tot else s


def cap_mix(core, fund, date):
    g = core["funds"][(core["funds"]["Fund"] == fund) & (core["funds"]["Date"] == date)]
    return cap_curve(g.groupby("Cap")["Weight"].sum())


def cap_shift(core, fund, start, end):
    """Cap mix at the window's start vs its end, and Mid+Small change in pp."""
    ds = [d for d in core["fund_dates"].get(fund, []) if start <= d <= end]
    if len(ds) < 2:
        return None
    a, b = cap_mix(core, fund, ds[0]), cap_mix(core, fund, ds[-1])
    down = (b.get("Mid", 0) + b.get("Small", 0)) - (a.get("Mid", 0) + a.get("Small", 0))
    return dict(then=ds[0], now=ds[-1], mix_then=a, mix_now=b, down_pp=down)


def cap_history(core, fund, start, end):
    ds = [d for d in core["fund_dates"].get(fund, []) if start <= d <= end]
    return pd.DataFrame([cap_mix(core, fund, d).rename(d) for d in ds])


def sector_pick_vs_index(core, fund, start, end, override=MANDATE):
    """Per sector: his picks vs the sector's own index, over the chain."""
    lut = core["lut"]
    per = chain_in(core, start, end)
    g = core["funds"][core["funds"]["Fund"] == fund]
    by_d = {d: s for d, s in g.groupby("Date")}
    per = [p for p in per if p[0] in by_d]
    last = fund_date_at(core, fund, end)
    if not per or last is None:
        return pd.DataFrame()
    fb = bench_of(core, fund, override)
    rows = []
    for sector in by_d[last]["Sector"].unique():
        idx_name = SECTOR_BENCH.get(sector, fb)
        br = chain_bench_returns(core, idx_name)
        vf = vb = 1.0
        n = 0
        for d0, d1 in per:
            s = by_d[d0][by_d[d0]["Sector"] == sector]
            num = den = 0.0
            for c, w in zip(s["Company"], s["Weight"]):
                r = lut.get((c, d0, d1))
                if r is not None:
                    num += w * r
                    den += w
            b = br.get((d0, d1))
            if den <= 0 or b is None:
                continue
            vf *= 1 + num / den / 100
            vb *= 1 + b / 100
            n += 1
        if n:
            rows.append({"Sector": sector, "sector_index": idx_name,
                         "fund_ret": (vf - 1) * 100, "index_ret": (vb - 1) * 100,
                         "edge_pp": (vf - vb) * 100, "periods": n})
    return pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
#  Misc
# ─────────────────────────────────────────────────────────────────────────────
@st.cache_data(show_spinner=False)
def factsheet(key="v1"):
    """ICICI's own monthly Summary sheet, one row per fund (assets/fund_factsheet.csv):
    AUM in ₹ mn, equity % and debt % this month and last, benchmark as ICICI names it."""
    p = PC.info()["factsheet"]
    return pd.read_csv(p) if os.path.exists(p) else pd.DataFrame()


@st.cache_data(show_spinner=False)
def top_sectors(key="v1"):
    """Each fund's factsheet 'Top 10 Sectors' (NIC industry classes, as ICICI publishes them)."""
    p = PC.info()["top_sectors"]
    return pd.read_csv(p) if os.path.exists(p) else pd.DataFrame()


@st.cache_resource(show_spinner=False)
def _aum_map(path, mtime):
    """{fund: AUM ₹ cr} from the factsheet's latest month per fund. A resource, not cache_data: cache_data copies
    the whole table on every call, and pages ask for AUM dozens of times (UTI's command page: 82 calls, 23 s)."""
    fs = pd.read_csv(path)
    if fs.empty or "AUM_mn" not in fs:
        return {}
    fs = fs.assign(_m=pd.to_datetime(fs["Month"], format="%b %Y", errors="coerce")).sort_values("_m")
    last = fs.dropna(subset=["AUM_mn"]).groupby("Fund").tail(1)   # latest month, whatever the file order (SBI keeps every month)
    return {f: float(v) / 10 for f, v in zip(last["Fund"], last["AUM_mn"])}


def fund_aum(fund):
    """AUM in ₹ crore: the house's latest Summary sheet (₹ mn ÷ 10), else the older reference figure."""
    p = PC.info()["factsheet"]
    if os.path.exists(p):
        m = _aum_map(p, os.path.getmtime(p))
        if fund in m:
            return m[fund]
    v = R.NAV_AUM.get(fund, {}).get("aum") if PC.current() == "icici" else None
    return float(v) if v else None


def promoter_names(core):
    return {c for c in core["funds"]["Company"].unique()
            if any(t in str(c).upper() for t in PC.info()["promoter"])}


def etf_holders(core, company, end):
    """Which ETFs (by tracked index) bring this stock into the funds."""
    lt = core["funds"]
    g = lt[(lt["Company"] == company) & (lt["via_etf"] > 0)]
    g = g[g["Date"] == g["Fund"].map(lambda f: fund_date_at(core, f, end))]
    if g.empty:
        return None
    raw = core["etf_raw"]
    idxs = sorted(set(core["etf_map"].values()))
    names = sorted(raw["Company"].unique())
    return dict(funds=g["Fund"].nunique(), avg_via=g["via_etf"].mean(),
                indices=[i for i in idxs if company in set(
                    core["lt"][core["lt"]["is_index"] & (core["lt"]["Fund"] == i)]["Company"])],
                n_etfs=len(names))


# ─────────────────────────────────────────────────────────────────────────────
#  Skill matrix: conviction (active share) vs result (excess return)
# ─────────────────────────────────────────────────────────────────────────────
def skill_points(core, start, end, override, ashare):
    """One row per fund: active share at `end`, and its holdings-estimated
    excess return vs its benchmark over the window (₹100 gap, in pp).

    Excess is before fees and cash, and for an allocation fund it describes
    the equity sleeve only; the chart says so.
    """
    rows = []
    for f in active_funds(core, end):
        b = bench_of(core, f, override)
        v = value_of_100(core, f, b, start, end)
        v = v.dropna(subset=["Fund", "Benchmark"]) if len(v) else v
        if len(v) < 2 or not pd.notna(ashare.get(f)):
            continue
        rows.append(dict(Fund=f, FM=core["fund_fm"].get(f, ""), active_share=float(ashare[f]),
                         excess_pp=float(v["Fund"].iloc[-1] - v["Benchmark"].iloc[-1]),
                         fund_100=float(v["Fund"].iloc[-1]), bench_100=float(v["Benchmark"].iloc[-1]),
                         aum=fund_aum(f), bench=b, periods=len(v) - 1))
    return pd.DataFrame(rows, columns=["Fund", "FM", "active_share", "excess_pp", "fund_100", "bench_100", "aum", "bench", "periods"])


QUADRANTS = {
    # (high conviction?, positive result?) -> (name, what a sales call does about it)
    (True, True): ("Stars", "Feed the winners: bring ideas that fit the bets already working."),
    (False, True): ("Quiet Winners", "Beating the index while hugging it: pitch higher-conviction ideas."),
    (True, False): ("Stubborn", "Big bets, not paying: challenge the biggest losing positions."),
    (False, False): ("Passive & Lagging", "Close to the index and behind it: bring fresh ideas."),
}


def quadrant(active_share, excess_pp, split):
    return QUADRANTS[(active_share >= split, excess_pp >= 0)]


# ─────────────────────────────────────────────────────────────────────────────
#  Sector view
# ─────────────────────────────────────────────────────────────────────────────
def sector_lines(core, sector, start, end):
    """Rebased: the sector's own index (if the file has one), what the fund
    house's holdings in the sector did (average across funds), and NIFTY 50.
    Returns (DataFrame, sector index name or None)."""
    per = chain_in(core, start, end)
    if not per:
        return pd.DataFrame(), None
    lut, f = core["lut"], core["funds"]
    book = []
    for d0, d1 in per:
        g = f[(f["Date"] == d0) & (f["Sector"] == sector)]
        num = den = 0.0
        for c, w in zip(g["Company"], g["Weight"]):
            r = lut.get((c, d0, d1))
            if r is not None:
                num += w * r
                den += w
        book.append(num / den if den > 0 else np.nan)
    out = {"Date": [per[0][0]] + [p[1] for p in per],
           f"{PC.info()['name']} holdings": _compound(None, book)}
    idx = SECTOR_BENCH.get(sector)
    if idx and idx != DEFAULT_BENCH:
        sr = chain_bench_returns(core, idx)
        out[idx] = _compound(None, [sr.get(p, np.nan) for p in per])
    br = chain_bench_returns(core, DEFAULT_BENCH)
    out[DEFAULT_BENCH] = _compound(None, [br.get(p, np.nan) for p in per])
    return pd.DataFrame(out), idx


def sector_ownership(core, sector, end, override=MANDATE):
    """Per fund: weight in the sector, its benchmark's weight, and the gap."""
    rows = []
    for fd in active_funds(core, end):
        t = sector_tilts(core, fd, end, override)
        if t.empty:
            continue
        r = t[t["Sector"] == sector]
        fw = float(r["fund_wt"].sum()) if len(r) else 0.0
        bw = float(r["bench_wt"].sum()) if len(r) else 0.0
        if fw > 0 or bw > 0:
            rows.append(dict(Fund=fd, FM=core["fund_fm"].get(fd, ""), fund_wt=fw, bench_wt=bw,
                             active=fw - bw, stocks=int(r["stocks"].sum()), bench=bench_of(core, fd, override)))
    return pd.DataFrame(rows)


def sectors(core):
    return sorted(s for s in core["funds"]["Sector"].unique() if s and s != "Unclassified")


# ─────────────────────────────────────────────────────────────────────────────
#  Explorer: one table that links Manager -> Fund -> Sector -> Stock
# ─────────────────────────────────────────────────────────────────────────────
def stock_window_returns(core, start, end):
    """Each stock's compounded return (%) over the window's priced periods.
    A stock missing a period is n/a rather than assumed flat."""
    per = chain_in(core, start, end)
    lut = core["lut"]
    names = core["funds"]["Company"].unique()
    out = {}
    for c in names:
        v = 1.0
        for p in per:
            r = lut.get((c, *p))
            if r is None or pd.isna(r):
                v = np.nan
                break
            v *= 1 + r / 100
        out[c] = (v - 1) * 100 if pd.notna(v) else np.nan
    return pd.Series(out, dtype=float)


def link_table(core, ft, end, override, start):
    """One row per (fund, stock) at each fund's latest date <= end:
    FM, Fund, Sector, Company, weight, benchmark weight, gap, net trade in the
    flow window, the stock's window return."""
    rows = []
    for fd in active_funds(core, end):
        p = positions(core, fd, end, override)
        if p.empty:
            continue
        p = p[(p["fund_wt"] > 0) | (p["bench_wt"] > 0.25)].copy()
        p["Fund"], p["FM"] = fd, core["fund_fm"].get(fd, "")
        rows.append(p[["FM", "Fund", "Sector", "Company", "fund_wt", "bench_wt", "active_wt", "shares", "value"]])
    if not rows:
        return pd.DataFrame()
    t = pd.concat(rows, ignore_index=True)
    t["Sector"] = t["Sector"].fillna("Unclassified")
    tr = ft.groupby(["Fund", "Company"])["trade_pp"].sum()
    t["trade_pp"] = [tr.get((f, c), 0.0) for f, c in zip(t["Fund"], t["Company"])]
    ch = ft.groupby(["Fund", "Company"])["change"].sum(min_count=1)
    t["change"] = [ch.get((f, c), 0.0) for f, c in zip(t["Fund"], t["Company"])]
    t["ret"] = t["Company"].map(stock_window_returns(core, start, end))
    return t


# ─────────────────────────────────────────────────────────────────────────────
#  History: every fund, every month (never averaged across funds)
# ─────────────────────────────────────────────────────────────────────────────
@st.cache_data(show_spinner=False, max_entries=200)
def fund_history(_core, fund, override=MANDATE, key="v1"):
    """One row per (month, company) the fund or its benchmark holds: Date, Company, Sector,
    fund_wt, bench_wt (%), gap_bps. Each month uses that month's own disclosure."""
    rows = []
    for d in _core["fund_dates"].get(fund, []):
        p = positions(_core, fund, d, override)
        if len(p):
            rows.append(p[["Company", "Sector", "fund_wt", "bench_wt", "shares"]].assign(Date=d))
    if not rows:
        return pd.DataFrame(columns=["Date", "Company", "Sector", "fund_wt", "bench_wt", "shares", "gap_bps"])
    h = pd.concat(rows, ignore_index=True)
    h["gap_bps"] = (h["fund_wt"] - h["bench_wt"]) * 100
    return h


@st.cache_data(show_spinner=False, max_entries=200)
def fund_attribution(_core, fund, override=MANDATE, key="v1"):
    """Per month and stock: what the fund's bet added vs its benchmark, in bps.
    active contribution = (fund weight − index weight at the start of the month) × (stock return − index return).
    Columns: d0, d1, Company, Sector, gap_bps, ret, bench_ret, contrib_bps. Months with no price are left out."""
    lut, bench = _core["lut"], bench_of(_core, fund, override)
    br = chain_bench_returns(_core, bench)
    h = fund_history(_core, fund, override)
    if h.empty:
        return pd.DataFrame()
    by_d = {d: g for d, g in h.groupby("Date")}
    out = []
    for d0, d1 in _core["chain"]:
        if d0 not in by_d or (d0, d1) not in br:
            continue
        g = by_d[d0]
        r = g["Company"].map(lambda c: lut.get((c, d0, d1), np.nan))
        ok = r.notna()
        if not ok.any():
            continue
        Rb = br[(d0, d1)]
        c = (g["fund_wt"] - g["bench_wt"]) / 100 * (r - Rb) * 100      # bps of fund return
        out.append(pd.DataFrame({"d0": d0, "d1": d1, "Company": g["Company"], "Sector": g["Sector"],
                                 "gap_bps": g["gap_bps"], "ret": r, "bench_ret": Rb, "contrib_bps": c})[ok])
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


@st.cache_data(show_spinner=False, max_entries=200)
def fund_monthly(_core, fund, override=MANDATE, key="v1"):
    """Per chain period: fund return, benchmark return (%), excess (bps), active share at the start (%)."""
    bench = bench_of(_core, fund, override)
    fr = chain_fund_returns(_core)
    fr = fr[fr["Fund"] == fund].set_index(["d0", "d1"])["fund_ret"]
    br = chain_bench_returns(_core, bench)
    h = fund_history(_core, fund, override)
    ash = {}
    for d, g in h.groupby("Date"):
        fw, bw = g["fund_wt"], g["bench_wt"]
        if fw.sum() > 0 and bw.sum() > 0:
            ash[d] = 50 * (fw / fw.sum() * 100 - bw / bw.sum() * 100).abs().sum() / 100
    rows = [dict(d0=a, d1=b, fund_ret=fr[(a, b)], bench_ret=br[(a, b)], excess_bps=(fr[(a, b)] - br[(a, b)]) * 100,
                 active_share=ash.get(a, np.nan))
            for a, b in _core["chain"] if (a, b) in fr.index and (a, b) in br]
    return pd.DataFrame(rows, columns=["d0", "d1", "fund_ret", "bench_ret", "excess_bps", "active_share"])


def mandates(core):
    """{fund: mandate profile} for the house on screen."""
    return M.profiles(PC.current(), list(core["fund_bench"]), PC.info().get("kind", "AMC"))


def tag_of(core, company, bb=None):
    """Cap, sector, PSU and related-party tags of one stock, as the house on screen sees it."""
    return M.tag(company, all_bb_cached(core).get(company) or bb, core["sector_all"].get(company), PC.current())


UNIVERSE_INDEX = "S&P Bse 500"


@st.cache_data(show_spinner=False)
def all_bb_cached(_core):
    return company_bb(_core)


def universe(core, index=UNIVERSE_INDEX):
    """Every constituent of the BSE 500 at its latest snapshot: Company, Sector, BB code, index weight, Date."""
    lt = core["lt"]
    ix = lt[lt["Fund"] == index]
    if ix.empty:
        return pd.DataFrame(columns=["Company", "Sector", "BB code", "Weight", "Date"])
    last = ix[ix["Date"] == ix["Date"].max()]
    return last.groupby("Company", as_index=False).agg(Sector=("Sector", "first"), **{"BB code": ("BB code", "first")},
                                                       Weight=("Weight", "sum"), Date=("Date", "first"))


# ─────────────────────────────────────────────────────────────────────────────
#  Every listed company (assets/universe.csv, built by build_universe.py)
# ─────────────────────────────────────────────────────────────────────────────
def _norm_name(x):
    x = re.sub(r"[^a-z0-9 ]", " ", str(x).lower())
    x = re.sub(r"\b(limited|ltd|the|co|company|corporation|corp|india|inc)\b", " ", x)
    return re.sub(r"\s+", " ", x).strip()


@st.cache_data(show_spinner=False)
def market_universe(_core, key="v1"):
    """One row per NSE-listed company: symbol, name, house name (when the funds or indices know it),
    dashboard sector, industry, a few words (Yahoo profile), indices, source.

    Sector: the dashboard's own sector when the company is already known; otherwise NSE's industry
    (or Yahoo's) mapped to the dashboard sector most companies of that industry already sit in;
    otherwise NSE's / Yahoo's own label as it is."""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "universe.csv")
    if not os.path.exists(p):
        return pd.DataFrame()
    u = pd.read_csv(p, dtype=str, keep_default_na=False)
    sec_all = _core["sector_all"]
    syms = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "nse_symbols.csv")
    by_sym = {}
    if os.path.exists(syms):
        s = pd.read_csv(syms, dtype=str, keep_default_na=False)
        by_sym = {r.symbol.replace(".NS", "").upper(): r.company for r in s.itertuples() if r.company in sec_all}
    by_name = {}
    for c in sec_all:
        by_name.setdefault(_norm_name(c), c)
    u["house_co"] = [by_sym.get(sy.upper()) or by_name.get(_norm_name(n)) or ""
                     for sy, n in zip(u["symbol"], u["company"])]
    u["industry"] = np.where(u["nse_industry"] != "", u["nse_industry"], u["yahoo_industry"])
    known = u[u["house_co"] != ""].assign(sector=lambda d: d["house_co"].map(sec_all))

    def vote(col):
        k = known[known[col] != ""]
        return (k.groupby([col, "sector"]).size().reset_index(name="n").sort_values("n", ascending=False)
                .drop_duplicates(col).set_index(col)["sector"].to_dict()) if len(k) else {}
    v_nse, v_y = vote("nse_industry"), vote("yahoo_industry")
    sec = []
    for r in u.itertuples(index=False):
        sec.append(sec_all.get(r.house_co) if r.house_co else
                   v_nse.get(r.nse_industry) or v_y.get(r.yahoo_industry) or r.nse_industry or r.yahoo_sector
                   or "Unclassified")
    u["sector"] = sec
    return u


def all_sectors(_core):
    """Dashboard sectors plus every sector the listed universe adds."""
    u = market_universe(_core)
    extra = set(u["sector"]) if len(u) else set()
    return sorted(set(sectors(_core)) | extra)
