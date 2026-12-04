# =============================================================================
#  refdata.py  —  Published reference data
#
#  Everything in this file was taken from a public source and is quoted, not
#  derived. Each block names where it came from and when. When a figure here
#  disagrees with something the engine computes, this file wins: it is the
#  official record and the engine is an estimate.
#
#  TO UPDATE
#    The ULIP performance PDF is republished monthly at the URL below. Pull
#    the new table into OFFICIAL_PERF and change AS_AT. Valuation is a daily
#    file; refresh INDEX_VALUATION and VALUATION_AS_AT together.
# =============================================================================

# ── SOURCES ──────────────────────────────────────────────────────────────────
SOURCES = {
    "perf": dict(
        what="ULIP fund and benchmark returns, SFIN, inception dates",
        who="ICICI Prudential Life Insurance",
        url="https://www.icicilife.com/content/dam/icicipru/fund-performance/"
            "pdf/Fund_Performance_Details.pdf",
        detail="Fund Performance of ULIP funds at August 31, 2026. "
               "Returns beyond 1 year are annualised. Net of fund management "
               "charges.",
    ),
    "navaum": dict(
        what="NAV per unit and AUM",
        who="PolicyBazaar ULIP fund pages",
        url="https://www.policybazaar.com/life-insurance/ulip-plans/"
            "icici-prudential-life-insurance/",
        detail="Read Nov-Dec 2026. Indicative: the same fund is quoted at "
               "slightly different NAVs on different pages and dates.",
    ),
    "valuation": dict(
        what="Index P/E, P/B and dividend yield",
        who="NSE published figures, via downstox.com/nifty-pe",
        url="https://downstox.com/nifty-pe",
        detail="NSE close of 2 December 2026. Cross-checked against "
               "indexpe.in, which agreed exactly on Pharma, Realty and Energy.",
    ),
    "valuation_median": dict(
        what="5-year and 10-year median P/E per index",
        who="indexpe.in",
        url="https://indexpe.in/",
        detail="Read 2-3 December 2026. Gives each index's P/E against its "
               "own history, which is the comparison that matters.",
    ),
    "nifty_monthly": dict(
        what="NIFTY 50 monthly returns, the anchor for all derived returns",
        who="chartmine.ai",
        url="https://chartmine.ai/seasonality/nifty-50/",
        detail="Close-to-close monthly % change, 2025 and 2026.",
    ),
    "riskfree": dict(
        what="Risk-free rate",
        who="RBI treasury bill auction results",
        url="https://www.rbi.org.in/",
        detail="91-day cut-offs ran roughly 5.2%-5.9% across the window; "
               "5.5% used.",
    ),
}

AS_AT = "31 August 2026"
VALUATION_AS_AT = "2 December 2026"
NAV_AS_AT = "November-December 2026"

PERIODS = ["1M", "6M", "1Y", "2Y", "3Y", "4Y", "5Y", "SI"]
PERIOD_LABEL = {
    "1M": "1 month", "6M": "6 months", "1Y": "1 year", "2Y": "2 years",
    "3Y": "3 years", "4Y": "4 years", "5Y": "5 years", "SI": "since inception",
}


# ── OFFICIAL FUND AND BENCHMARK RETURNS ──────────────────────────────────────
# Source: SOURCES["perf"]. All figures %, annualised beyond 1 year.
# "bench" is the fund's OWN mandated benchmark, which differs by fund — this
# is the comparison the manager is actually judged on, and it is not the same
# index for everyone.
#
# fund name -> sfin, inception, benchmark name, fund returns, benchmark returns

def _r(si, m1, m6, y1, y2, y3, y4, y5):
    return {"SI": si, "1M": m1, "6M": m6, "1Y": y1,
            "2Y": y2, "3Y": y3, "4Y": y4, "5Y": y5}


_BSE100 = _r(None, -0.93, -2.44, 0.95, -1.74, 9.28, 9.07, 8.22)
_NIFTY50 = _r(None, -1.24, -4.36, -1.41, -2.31, 7.73, 7.90, 7.04)
_NIFTY500 = _r(None, -0.04, 1.22, 4.37, -0.60, 11.47, 11.20, 10.00)
_BSE200 = _r(None, -0.78, -1.35, 2.54, -1.50, 10.35, 9.77, 8.93)
_NIFTY100 = _r(None, -0.99, -2.56, 0.92, -2.00, 9.52, 8.63, 7.75)
_MIDCAP100 = _r(None, 2.08, 8.64, 15.16, 4.08, 17.95, None, None)
_NEXT50 = _r(None, 0.15, 5.81, 12.12, -1.01, 18.40, 13.96, 12.14)
_N50_NN50 = _r(None, -0.78, -1.07, 2.94, -1.78, 11.28, 9.98, 8.82)
_N50_MIBEX = _r(None, -0.93, -2.59, 0.59, 0.19, 7.94, 7.97, 7.08)
_ESG100 = _r(None, -1.35, -0.24, 3.74, -0.56, 11.26, 9.49, None)

OFFICIAL_PERF = {
    "Maximiser Fund": dict(
        sfin="ULIF 001", inception="19 Nov 2001", bench_name="BSE 100",
        fund=_r(14.64, -1.29, -2.49, 1.66, -1.09, 8.72, 9.24, 8.35),
        bench=dict(_BSE100, SI=13.86)),
    "Maximiser Fund II": dict(
        sfin="ULIF 012", inception="20 May 2004", bench_name="BSE 100",
        fund=_r(14.14, -1.22, -2.07, 2.42, -0.34, 9.70, 10.25, 9.34),
        bench=dict(_BSE100, SI=13.48)),
    "Maximiser Fund V": dict(
        sfin="ULIF 114", inception="29 Aug 2011", bench_name="BSE 100",
        fund=_r(12.01, -1.20, -1.99, 2.57, -0.16, 9.88, 10.39, 9.46),
        bench=dict(_BSE100, SI=11.57)),
    "Bluechip Fund": dict(
        sfin="ULIF 087", inception="24 Nov 2009", bench_name="NIFTY 50",
        fund=_r(9.51, -0.92, -2.80, 1.59, -1.25, 8.24, 8.94, 7.70),
        bench=dict(_NIFTY50, SI=9.70)),
    "Mid Cap Fund": dict(
        sfin="ULIF 146", inception="23 Sep 2022", bench_name="Nifty Midcap 100",
        fund=_r(20.86, 2.73, 10.69, 16.10, 5.29, 19.00, None, None),
        bench=dict(_MIDCAP100, SI=20.23)),
    "Flexi Growth Fund": dict(
        sfin="ULIF 026", inception="20 Mar 2007", bench_name="NIFTY 500",
        fund=_r(9.89, 0.33, 2.48, 5.01, 0.16, 11.49, 11.49, 9.09),
        bench=dict(_NIFTY500, SI=11.03)),
    "Flexi Growth Fund II": dict(
        sfin="ULIF 027", inception="20 Mar 2007", bench_name="NIFTY 500",
        fund=_r(10.84, 0.49, 2.98, 6.29, 1.50, 12.91, 12.79, 10.36),
        bench=dict(_NIFTY500, SI=11.03)),
    "Flexi Growth Fund IV": dict(
        sfin="ULIF 038", inception="27 Aug 2007", bench_name="NIFTY 500",
        fund=_r(10.06, 0.36, 2.73, 5.71, 0.95, 12.46, 12.35, 9.96),
        bench=dict(_NIFTY500, SI=10.39)),
    "Focus 50 Fund": dict(
        sfin="ULIF 142", inception="20 Mar 2019", bench_name="NIFTY 50",
        fund=_r(9.43, -1.39, -4.75, -0.80, -2.46, 7.28, 7.54, 6.57),
        bench=dict(_NIFTY50, SI=10.39)),
    "India Growth Fund": dict(
        sfin="ULIF 141", inception="17 Jun 2019", bench_name="NIFTY 100",
        fund=_r(13.10, -0.28, 0.06, 4.29, 0.37, 11.06, 11.32, 9.67),
        bench=dict(_NIFTY100, SI=11.19)),
    "Life Growth Fund": dict(
        sfin="ULIF 134", inception="28 Feb 2014", bench_name="BSE 100",
        fund=_r(10.70, -0.19, -0.02, 3.64, -0.31, 10.02, 10.32, 8.82),
        bench=dict(_BSE100, SI=12.02)),
    "Maximise India Fund": dict(
        sfin="ULIF 136", inception="23 Feb 2015",
        bench_name="67% NIFTY 50 / 33% NIFTY NEXT 50",
        fund=_r(10.02, -0.03, 1.49, 5.01, 0.34, 12.65, 11.85, 9.42),
        bench=dict(_N50_NN50, SI=10.29)),
    "Multi Cap Growth Fund": dict(
        sfin="ULIF 085", inception="24 Nov 2009", bench_name="NIFTY 500",
        fund=_r(10.95, 0.12, 2.17, 4.72, 0.89, 12.60, 12.00, 9.80),
        bench=dict(_NIFTY500, SI=10.83)),
    "Opportunities Fund": dict(
        sfin="ULIF 086", inception="24 Nov 2009", bench_name="BSE 200",
        fund=_r(11.47, 0.21, 1.73, 6.14, 1.29, 12.53, 12.83, 10.98),
        bench=dict(_BSE200, SI=10.49)),
    "Pension Maximiser Fund": dict(
        sfin="ULIF 004", inception="31 May 2002", bench_name="BSE 100",
        fund=_r(15.37, -0.21, -0.06, 3.38, -0.71, 9.53, 9.83, 8.35),
        bench=dict(_BSE100, SI=14.22)),
    "Pension Maximiser Fund II": dict(
        sfin="ULIF 013", inception="20 May 2004", bench_name="BSE 100",
        fund=_r(14.74, -0.13, 0.35, 4.24, 0.14, 10.49, 10.79, 9.30),
        bench=dict(_BSE100, SI=14.22)),
    "Pension Flexi Growth Fund": dict(
        sfin="ULIF 029", inception="20 Mar 2007", bench_name="NIFTY 500",
        fund=_r(10.25, 0.35, 2.40, 4.80, 0.19, 11.63, 11.70, 9.24),
        bench=dict(_NIFTY500, SI=11.03)),
    "Pension Flexi Growth Fund II": dict(
        sfin="ULIF 030", inception="20 Mar 2007", bench_name="NIFTY 500",
        fund=_r(11.25, 0.41, 2.76, 5.71, 0.95, 12.52, 12.43, 10.05),
        bench=dict(_NIFTY500, SI=11.03)),
    "Pension Multi Cap Growth Fund": dict(
        sfin="ULIF 091", inception="11 Jan 2010", bench_name="NIFTY 500",
        fund=_r(10.62, 0.43, 2.82, 6.05, 1.36, 12.85, 12.64, 10.26),
        bench=dict(_NIFTY500, SI=10.83)),
    "Pension RICH Fund": dict(
        sfin="ULIF 052", inception="18 Mar 2008", bench_name="BSE 200",
        fund=_r(10.85, 0.12, 1.38, 5.36, 0.34, 11.51, 11.79, 9.91),
        bench=dict(_BSE200, SI=10.35)),
    "RICH Fund II": dict(
        sfin="ULIF 049", inception="17 Mar 2008", bench_name="BSE 200",
        fund=_r(10.97, 0.19, 1.80, 6.26, 1.18, 12.48, 12.75, 10.86),
        bench=dict(_BSE200, SI=10.35)),
    "Sustainable Equity Fund": dict(
        sfin="ULIF 145", inception="29 Oct 2021", bench_name="Nifty 100 ESG",
        fund=_r(8.03, -0.63, 0.12, 4.46, -0.08, 10.96, 10.91, None),
        bench=dict(_ESG100, SI=7.34)),
    "Value Enhancer Fund": dict(
        sfin="ULIF 139", inception="23 Jul 2018", bench_name="Nifty Next 50",
        fund=_r(12.15, 0.65, 6.69, 10.59, 0.14, 17.51, 16.04, 12.66),
        bench=dict(_NEXT50, SI=12.65)),
    "Dynamic P/E Fund": dict(
        sfin="ULIF 097", inception="11 Jan 2010",
        bench_name="75% NIFTY 50 / 25% MIBEX",
        fund=_r(7.97, -1.22, -2.06, 0.49, 1.27, 6.23, 7.04, 7.08),
        bench=dict(_N50_MIBEX, SI=9.46)),
}


# ── NAV AND AUM ──────────────────────────────────────────────────────────────
# Source: SOURCES["navaum"]. Indicative — different pages quote slightly
# different NAVs for the same fund on nearby dates, so these are shown with
# the caveat rather than to the last paisa.
NAV_AUM = {
    "Maximiser Fund V":        {"nav": 57.90, "aum": 39894},
    "Maximiser Fund":          {"nav": 308.05, "aum": 3703},
    "Bluechip Fund":           {"nav": 48.71, "aum": 3626},
    "Value Enhancer Fund":     {"nav": 25.49, "aum": 7878},
    "Mid Cap Fund":            {"nav": 20.41, "aum": 8863},
    "Pension Maximiser Fund":  {"nav": 334.68, "aum": 413},
    "Maximiser Fund II":       {"nav": 198.09, "aum": 916},
    "Pension Maximiser Fund II": {"nav": 207.92, "aum": 692},
    "Pension Flexi Growth Fund II": {"nav": 76.48, "aum": 446},
    "Flexi Growth Fund II":    {"nav": 65.71, "aum": None},
    "Flexi Growth Fund IV":    {"nav": 54.97, "aum": None},
    "Pension Flexi Growth Fund": {"nav": 59.56, "aum": None},
    "India Growth Fund":       {"nav": 22.08, "aum": None},
    "Opportunities Fund":      {"nav": 61.00, "aum": None},
    "Maximise India Fund":     {"nav": 26.27, "aum": None},
}


# ── INDEX VALUATION ──────────────────────────────────────────────────────────
# pe / pb / dy  : SOURCES["valuation"], NSE close 2 Dec 2026
# med5 / med10  : SOURCES["valuation_median"], indexpe.in
# A figure of None means that source does not publish it for this index.
INDEX_VALUATION = {
    "NIFTY 50":      {"pe": 20.91, "pb": 3.15, "dy": 1.33, "med5": 21.87, "med10": None},
    "NIFTY 100":     {"pe": 20.28, "pb": 3.21, "dy": 1.33, "med5": 22.11, "med10": None},
    "NIFTY 500":     {"pe": 22.47, "pb": 3.37, "dy": 1.18, "med5": 23.51, "med10": None},
    "NIFTY NEXT 50": {"pe": 17.80, "pb": 3.53, "dy": 1.34, "med5": None,  "med10": None},
    "NIFTY BANK":    {"pe": 14.10, "pb": 1.92, "dy": 0.98, "med5": 15.70, "med10": 22.01},
    "NIFTY IT":      {"pe": 19.86, "pb": 5.68, "dy": 3.53, "med5": 26.87, "med10": 25.13},
    "NIFTY PHARMA":  {"pe": 47.63, "pb": 5.58, "dy": 0.51, "med5": 33.64, "med10": 35.11},
    "NIFTY FMCG":    {"pe": 34.34, "pb": 8.12, "dy": 2.36, "med5": 41.81, "med10": 41.95},
    "NIFTY AUTO":    {"pe": 30.79, "pb": 4.41, "dy": 1.04, "med5": 29.37, "med10": 31.16},
    "NIFTY METAL":   {"pe": 14.07, "pb": 2.53, "dy": 1.53, "med5": 19.06, "med10": 15.77},
    "NIFTY REALTY":  {"pe": 40.27, "pb": 4.19, "dy": 0.43, "med5": 45.60, "med10": 49.06},
    "NIFTY ENERGY":  {"pe": 13.33, "pb": 2.03, "dy": 2.43, "med5": 14.12, "med10": 14.12},
    "NIFTY INFRA":   {"pe": 21.82, "pb": 2.81, "dy": 1.19, "med5": 21.39, "med10": 22.99},
    "NIFTY MEDIA":   {"pe": 38.90, "pb": 1.82, "dy": 0.84, "med5": 58.34, "med10": 42.88},
    "Nifty Financial Services": {"pe": 16.85, "pb": 2.64, "dy": 0.88, "med5": 17.52, "med10": 21.04},
    "NIFTY MIDCAP 50":  {"pe": 30.43, "pb": 3.90, "dy": 0.84, "med5": None, "med10": None},
    "Nifty Midcap 100": {"pe": 27.88, "pb": 3.95, "dy": 0.87, "med5": None, "med10": None},
    "Nifty Midcap 150": {"pe": 28.21, "pb": None, "dy": None, "med5": 29.16, "med10": 33.33},
    "NIFTY SMALLCAP 50":  {"pe": 33.67, "pb": 4.01, "dy": 0.64, "med5": None, "med10": None},
    "Nifty Smallcap 250": {"pe": 32.65, "pb": None, "dy": None, "med5": 28.33, "med10": 32.15},
    "NIFTY PSU BANK":     {"pe": 8.21,  "pb": 1.33, "dy": 2.17, "med5": None, "med10": None},
    "NIFTY PRIVATE BANK": {"pe": 18.07, "pb": 2.26, "dy": 0.57, "med5": None, "med10": None},
    "NIFTY CONSUMPTION":  {"pe": 39.53, "pb": 7.34, "dy": 1.16, "med5": None, "med10": None},
    "NIFTY COMMODITIES":  {"pe": 13.60, "pb": 1.93, "dy": 2.00, "med5": None, "med10": None},
    "NIFTY CPSE":         {"pe": 11.12, "pb": 1.81, "dy": 3.36, "med5": None, "med10": None},
    "NIFTY 200":          {"pe": 21.38, "pb": 3.33, "dy": 1.24, "med5": None, "med10": None},
    "NIFTY OIL & GAS":    {"pe": 9.89,  "pb": None, "dy": None, "med5": 10.89, "med10": None},
}

# Metrics NSE simply does not publish at index level. Shown as n/a rather than
# estimated, per the brief.
MISSING_AT_INDEX_LEVEL = ["EV/EBITDA", "Price/Sales"]

# The indices the valuation matrix should show, in reading order: broad market
# first, then sectors, then size buckets.
VALUATION_MATRIX_ORDER = [
    "NIFTY 50", "NIFTY 100", "NIFTY 200", "NIFTY 500", "NIFTY NEXT 50",
    "NIFTY BANK", "NIFTY PRIVATE BANK", "NIFTY PSU BANK",
    "Nifty Financial Services", "NIFTY IT", "NIFTY PHARMA", "NIFTY FMCG",
    "NIFTY AUTO", "NIFTY METAL", "NIFTY ENERGY", "NIFTY OIL & GAS",
    "NIFTY REALTY", "NIFTY INFRA", "NIFTY MEDIA", "NIFTY CONSUMPTION",
    "NIFTY COMMODITIES", "NIFTY CPSE",
    "NIFTY MIDCAP 50", "Nifty Midcap 100", "Nifty Midcap 150",
    "NIFTY SMALLCAP 50", "NIFTY SMALLCAP 100", "Nifty Smallcap 250",
]

# Each fund's mandated benchmark, as named in the disclosure, mapped to the
# index series that actually exists in the holdings file. A fund whose
# benchmark is a blend has no single series, so it falls back to the default.
MANDATE_TO_FILE = {
    "BSE 100": "S&P Bse 100",
    "BSE 200": "S&P Bse 200",
    "NIFTY 50": "NIFTY 50",
    "NIFTY 100": "NIFTY 100",
    "NIFTY 500": "NIFTY 500",
    "Nifty Midcap 100": "Nifty Midcap 100",
    "Nifty Next 50": "NIFTY NEXT 50",
    "Nifty 100 ESG": "NIFTY100 ESG",
}


def mandate_map(available_indices):
    """{fund: index name in the holdings file} for every fund we can match."""
    avail = {str(b).strip().lower(): b for b in available_indices}
    out = {}
    for fund, p in OFFICIAL_PERF.items():
        target = MANDATE_TO_FILE.get(p["bench_name"])
        if not target:
            continue
        hit = avail.get(target.strip().lower())
        if hit:
            out[fund] = hit
    return out

# Holdings sectors mapped to the index whose valuation best represents them.
# A sector with no sensible listed proxy is left out rather than forced.
SECTOR_VALUATION_INDEX = {
    "Bank": "NIFTY BANK",
    "Finance": "Nifty Financial Services",
    "Insurance": "Nifty Financial Services",
    "IT": "NIFTY IT",
    "Healthcare": "NIFTY PHARMA",
    "Automobile & Ancillaries": "NIFTY AUTO",
    "FMCG": "NIFTY FMCG",
    "Retailing": "NIFTY CONSUMPTION",
    "Consumer Durables": "NIFTY CONSUMPTION",
    "Realty": "NIFTY REALTY",
    "Media & Entertainment": "NIFTY MEDIA",
    "Iron & Steel": "NIFTY METAL",
    "Non - Ferrous Metals": "NIFTY METAL",
    "Mining": "NIFTY METAL",
    "Power": "NIFTY ENERGY",
    "Crude Oil": "NIFTY ENERGY",
    "Gas Transmission": "NIFTY ENERGY",
    "Infrastructure": "NIFTY INFRA",
    "Construction Materials": "NIFTY INFRA",
    "Logistics": "NIFTY INFRA",
    "Capital Goods": "NIFTY INFRA",
    "Chemicals": "NIFTY COMMODITIES",
    "Agri": "NIFTY COMMODITIES",
}

# Not published at index level anywhere public, so the dashboard says so
# rather than inventing a number.
UNAVAILABLE_METRICS = {
    "EV/EBITDA": "NSE does not publish EV/EBITDA at index level, and there is "
                 "no free per-stock feed covering all 540 names in this file. "
                 "It would need a paid terminal.",
    "Price/Sales": "Same: NSE publishes P/E, P/B and dividend yield for its "
                   "indices, but not Price/Sales.",
}


# ── ACCESSORS ────────────────────────────────────────────────────────────────
def perf(fund):
    """Official record for a fund, or None if it is not in the disclosure."""
    return OFFICIAL_PERF.get(fund)


def official_return(fund, period="1Y"):
    p = OFFICIAL_PERF.get(fund)
    return p["fund"].get(period) if p else None


def official_bench_return(fund, period="1Y"):
    p = OFFICIAL_PERF.get(fund)
    return p["bench"].get(period) if p else None


def official_alpha(fund, period="1Y"):
    """Fund return minus its OWN mandated benchmark, in percentage points.

    This is the number the manager is judged on internally, and the one worth
    quoting back to him.
    """
    f = official_return(fund, period)
    b = official_bench_return(fund, period)
    return None if f is None or b is None else f - b


def nav(fund):
    return NAV_AUM.get(fund, {}).get("nav")


def aum(fund):
    return NAV_AUM.get(fund, {}).get("aum")


def valuation(index_name):
    """Valuation block for an index, matched case-insensitively."""
    if index_name in INDEX_VALUATION:
        return INDEX_VALUATION[index_name]
    low = index_name.strip().lower()
    for k, v in INDEX_VALUATION.items():
        if k.lower() == low:
            return v
    return None


def sector_valuation(sector):
    idx = SECTOR_VALUATION_INDEX.get(sector)
    return (idx, valuation(idx)) if idx else (None, None)


def pe_vs_median(index_name):
    """Percent the index P/E sits above or below its own 5-year median."""
    v = valuation(index_name)
    if not v or v.get("pe") is None or v.get("med5") in (None, 0):
        return None
    return 100 * (v["pe"] / v["med5"] - 1)


def valuation_label(index_name):
    """Plain wording for where an index sits against its own history."""
    d = pe_vs_median(index_name)
    if d is None:
        return None
    if d <= -20:
        return "Significantly cheap vs own history"
    if d <= -8:
        return "Cheap vs own history"
    if d < 8:
        return "In line with own history"
    if d < 20:
        return "Expensive vs own history"
    return "Significantly expensive vs own history"
