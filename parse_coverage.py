"""Turn the PL valuation workbook into one flat coverage file.

Run it whenever a new valuation sheet lands:

    python3 parse_coverage.py "PL_Valuation_Sheet11Dec2026.xlsx"

It writes pl_coverage.csv next to the app. The dashboard reads that, not
the workbook, because the workbook is 122 columns of merged headers and
six-year blocks and nothing good comes of parsing it at page load.
"""
import re
import sys

import numpy as np
import pandas as pd
import openpyxl

# Column blocks in the main sheet. Each is six years wide, 2024 to 2029,
# except the ones noted. Read off the header rows rather than guessed.
BLOCKS = {
    "revenue": 9, "pat": 15, "ebitda": 21, "eps": 27,
    "eps_growth": 33,            # four years only, 2026 to 2029
    "bv": 37, "roe": 43, "roce": 49, "pe": 55, "pbv": 61,
    "ev_ebitda": 67, "ev_sales": 73, "ev": 80, "mcap": 87,
}
YEARS = [2024, 2025, 2026, 2027, 2028, 2029]
GROWTH_YEARS = [2026, 2027, 2028, 2029]

# FY2026 ended March 2026 and is the last set of actuals in this sheet.
# FY2027 is the year in progress. Anything beyond is an estimate.
LAST_ACTUAL = 2026
RATING_ORDER = ["BUY", "ACCUMULATE", "HOLD", "REDUCE", "SELL", "UNDER REVIEW",
                "NOT RATED"]


def _num(v):
    """Excel's many ways of saying nothing, turned into one."""
    if v is None:
        return np.nan
    if isinstance(v, str):
        s = v.strip()
        if not s or s.startswith("#") or s.upper() in {"NA", "N/A", "-"}:
            return np.nan
        s = s.replace(",", "").replace("%", "")
        try:
            return float(s)
        except ValueError:
            return np.nan
    try:
        f = float(v)
    except (TypeError, ValueError):
        return np.nan
    return np.nan if not np.isfinite(f) else f


def _clean_rating(v):
    if not isinstance(v, str):
        return "Not rated"
    s = re.sub(r"\s+", " ", v).strip().upper()
    return s.title() if s else "Not rated"


def parse(path):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb["PLValuation"]

    rows, sector = [], ""
    for raw in ws.iter_rows(min_row=7, max_col=122, values_only=True):
        tick = raw[0]
        name = raw[1]
        # A sector heading is a row with a name and no ticker.
        if (tick is None or not str(tick).strip()) and name \
                and str(name).strip():
            sector = str(name).strip()
            continue
        if tick is None or not str(tick).strip():
            continue

        r = {
            "ticker": re.sub(r"\s+", " ", str(tick)).strip().upper(),
            "company": re.sub(r"\s+", " ", str(name or "")).strip(),
            "pl_sector": sector,
            "rating": _clean_rating(raw[2]),
            "cmp": _num(raw[3]),
            "tp": _num(raw[4]),
            "upside": _num(raw[5]),
            "mcap_bn": _num(raw[6]),
            "shares_os": _num(raw[7]),
        }
        for metric, col0 in BLOCKS.items():
            yrs = GROWTH_YEARS if metric == "eps_growth" else YEARS
            for k, y in enumerate(yrs):
                r[f"{metric}_{y}"] = _num(raw[col0 - 1 + k])
        rows.append(r)

    df = pd.DataFrame(rows)

    # Upside and growth arrive as fractions in some vintages and percentages
    # in others. The sum test used on weights does not apply here, so judge
    # by the median magnitude, which is unambiguous across 248 rows.
    for c in ["upside"] + [f"eps_growth_{y}" for y in GROWTH_YEARS] \
            + [f"roe_{y}" for y in YEARS] + [f"roce_{y}" for y in YEARS]:
        if c in df.columns:
            med = df[c].abs().median()
            if pd.notna(med) and med < 1.5:
                df[c] = df[c] * 100.0

    # ── Price performance, from the second sheet ────────────────────────
    try:
        w2 = wb["PLValuation (2)"]
        perf = []
        for raw in w2.iter_rows(min_row=7, max_col=14, values_only=True):
            t = raw[0]
            if t is None or not str(t).strip():
                continue
            perf.append({
                "ticker": re.sub(r"\s+", " ", str(t)).strip().upper(),
                "abs_1m": _num(raw[6]), "abs_3m": _num(raw[7]),
                "abs_6m": _num(raw[8]), "abs_12m": _num(raw[9]),
                "rel_1m": _num(raw[10]), "rel_3m": _num(raw[11]),
                "rel_6m": _num(raw[12]), "rel_12m": _num(raw[13])})
        if perf:
            df = df.merge(pd.DataFrame(perf).drop_duplicates("ticker"),
                          on="ticker", how="left")
    except KeyError:
        pass

    # ── The three numbers a broker actually quotes ──────────────────────
    # Named by what they are rather than by year, so a page does not have
    # to know which fiscal year is current. The year itself travels with
    # them for the tooltip.
    df["pe_trailing"] = df[f"pe_{LAST_ACTUAL}"]
    df["pe_current"] = df[f"pe_{LAST_ACTUAL + 1}"]
    df["pe_forward"] = df[f"pe_{LAST_ACTUAL + 2}"]
    df["roe_forward"] = df[f"roe_{LAST_ACTUAL + 1}"]
    df["evebitda_forward"] = df[f"ev_ebitda_{LAST_ACTUAL + 1}"]
    df["eps_cagr"] = df[f"eps_growth_{LAST_ACTUAL + 1}"]

    # A P/E on a loss-making year is arithmetic, not information.
    for c in ["pe_trailing", "pe_current", "pe_forward"]:
        df.loc[(df[c] <= 0) | (df[c] > 500), c] = np.nan

    df["rating_rank"] = df["rating"].str.upper().map(
        {r: i for i, r in enumerate(RATING_ORDER)}).fillna(99).astype(int)
    df["is_positive"] = df["rating"].str.upper().isin(["BUY", "ACCUMULATE"])
    return df.drop_duplicates("ticker").reset_index(drop=True)


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else \
        "/mnt/user-data/uploads/5bb63da5-PL_Valuation_Sheet11Dec2026.xlsx"
    out = parse(src)
    out.to_csv("pl_coverage.csv", index=False)
    print(f"{len(out)} covered stocks -> pl_coverage.csv")
    print(out["rating"].value_counts().to_string())
