"""Number checks, run on every load: does every figure agree with its source?

Each check returns dict(name, status, detail, table):
    status  "ok"    the numbers agree
            "fixed" a disparity was found and corrected automatically
            "flag"  a disparity a person should look at
            "info"  true in the data and worth knowing, not an error
Nothing here changes a number silently: every fix is listed.
"""
import numpy as np
import pandas as pd

import engine as E


def _chk(name, status, detail, table=None):
    return dict(name=name, status=status, detail=detail, table=table)


def run(core, val, model=None):
    out = []
    f = core["funds"]

    # 1. Bloomberg codes on the wrong company (fixed at load)
    fx = list(E.BB_FIXES)
    out.append(_chk("Bloomberg codes match their company",
                    "fixed" if fx else "ok",
                    f"{len(fx)} rows carried another company's code in the holdings file; the code was blanked "
                    "on those rows so they cannot pick up the wrong PL rating." if fx else
                    "Every code belongs to one company (renames listed in aliases.csv).",
                    pd.DataFrame(fx, columns=["Company in file", "Code it carried", "Code belongs to"]) if fx else None))

    # 2. Sector spellings
    secs = pd.Series(sorted(f["Sector"].dropna().unique()))
    key = secs.str.lower().str.replace(r"\s+", " ", regex=True)
    dup = secs[key.duplicated(keep=False)]
    out.append(_chk("One spelling per sector", "flag" if len(dup) else "ok",
                    f"{len(dup)} sector names differ only by case or spacing" if len(dup) else
                    f"{len(secs)} sectors, no duplicate spellings (e.g. OTHERS / Others merged at load).",
                    pd.DataFrame({"Sector": dup}) if len(dup) else None))

    # 3. Fund weights add up
    last = f[f["Date"] == f.groupby("Fund")["Date"].transform("max")]
    w = last.groupby("Fund")["Weight"].sum()
    low = w[(w < 95) | (w > 101)].round(1)
    out.append(_chk("Fund equity weights add to ~100%", "info" if len(low) else "ok",
                    f"{len(low)} funds are outside 95–101% in equity; the rest of their book is cash, debt or "
                    "unlisted, which the PL model comparison shows as 'Other'." if len(low) else
                    "Every fund's latest disclosure sums to 95–101%.",
                    low.rename("Equity weight %").reset_index() if len(low) else None))

    # 4. Disclosures up to date
    ld = f.groupby("Fund")["Date"].max()
    stale = ld[ld < ld.max()]
    out.append(_chk("Every fund on the latest disclosure", "flag" if len(stale) else "ok",
                    f"{len(stale)} fund(s) have not disclosed since an earlier month; their numbers are older "
                    f"than {ld.max():%b %Y}." if len(stale) else f"All funds disclosed {ld.max():%b %Y}.",
                    stale.dt.strftime("%b %Y").rename("Latest").reset_index() if len(stale) else None))

    # 4b. Months with no disclosure at all, and funds that skip a month
    ds = sorted(f["Date"].unique())
    months = pd.period_range(pd.Timestamp(ds[0]).to_period("M"), pd.Timestamp(ds[-1]).to_period("M"), freq="M")
    have = {pd.Timestamp(d).to_period("M") for d in ds}
    gone = [m for m in months if m not in have]
    out.append(_chk("No month missing from the holdings file", "info" if gone else "ok",
                    f"No ICICI disclosure is on file for {', '.join(m.strftime('%b %Y') for m in gone)}. Trades across "
                    "that gap are read over two months (e.g. Aug → Oct), so they cover both months' buying." if gone else
                    "Every month from the first to the last is on file."))
    fm = f.groupby("Fund")["Date"].apply(lambda s: [pd.Timestamp(d).strftime("%b %Y") for d in ds if d not in set(s)
                                                    and d >= s.min()])
    fm = fm[fm.str.len() > 0]
    out.append(_chk("Every fund in every month", "info" if len(fm) else "ok",
                    f"{len(fm)} fund(s) skip a month that other funds disclosed." if len(fm) else
                    "Every fund is on file for every month since it started.",
                    fm.str.join(", ").rename("Missing").reset_index() if len(fm) else None))

    # 4c. Benchmark snapshot older than the fund month it is compared with
    idx = core["lt"][core["lt"]["is_index"]] if "is_index" in core["lt"] else None
    if idx is not None and len(idx):
        lastb = idx.groupby("Fund")["Date"].max()
        used = sorted(set(core["fund_bench"].values()))
        old = [(b, lastb.get(b)) for b in used if b in lastb.index and lastb[b] < ds[-1]]
        out.append(_chk("Benchmark weights as of the latest month", "info" if old else "ok",
                        f"{len(old)} benchmark(s) have no {pd.Timestamp(ds[-1]):%b %Y} snapshot in the file, so the "
                        f"{pd.Timestamp(ds[-1]):%b %Y} active weights use each one's latest earlier snapshot. Add the "
                        "index weights for the month to the holdings file to bring them level." if old else
                        "Every benchmark in use has weights for the latest month.",
                        pd.DataFrame([(b, pd.Timestamp(d).strftime("%d %b %Y")) for b, d in old],
                                     columns=["Benchmark", "Weights as of"]) if old else None))

    # 4d. Price returns filled from Yahoo where no index snapshot implies one
    import os
    pr = os.path.join(os.path.dirname(__file__), "assets", "price_returns.csv")
    if os.path.exists(pr):
        px = pd.read_csv(pr)
        per = px.groupby(["d0", "d1"]).size().reset_index(name="Names priced")
        out.append(_chk("Stock returns for months without an index snapshot", "info",
                        "Buying and selling is price-adjusted: a weight change the stock's own return explains is "
                        "not a trade. Where the file has no index snapshot to imply returns, they come from Yahoo "
                        "adjusted closes (assets/price_returns.csv); names with no price drift with the book.",
                        per.rename(columns={"d0": "From", "d1": "To"})))

    # 5. Benchmarks add to 100%
    ix = core["lt"][core["lt"]["is_index"]]
    s = ix[ix["Date"] == ix.groupby("Fund")["Date"].transform("max")].groupby("Fund")["Weight"].sum()
    bad = s[(s - 100).abs() > 1].round(2)
    out.append(_chk("Benchmark weights add to 100%", "flag" if len(bad) else "ok",
                    f"{len(bad)} index file(s) do not sum to 100% ±1" if len(bad) else
                    f"All {len(s)} benchmarks sum to 100% ±1.",
                    bad.rename("Sum %").reset_index() if len(bad) else None))

    if not val.empty:
        # 6. PL upside = TP / CMP
        calc = (val["tp"] / val["cmp"] - 1) * 100
        mis = val[(calc - val["upside"]).abs() > 0.5]
        out.append(_chk("PL upside equals TP ÷ CMP", "flag" if len(mis) else "ok",
                        f"{len(mis)} rows where the sheet's upside disagrees with its own TP and CMP" if len(mis) else
                        f"All {val['upside'].notna().sum()} upsides recompute from TP and CMP within 50 bps.",
                        mis[["Company", "cmp", "tp", "upside"]] if len(mis) else None))
        # 7. Buy / Accumulate already through target
        thru = val[val["rating"].astype(str).str.upper().isin(["BUY", "ACCUMULATE"]) & (val["upside"] < 0)]
        out.append(_chk("Buy / Accumulate names priced above PL target", "info" if len(thru) else "ok",
                        f"{len(thru)} names: the price has run past the target in the sheet. The talking points say "
                        "'downside' for these; check for a target revision before pitching." if len(thru) else
                        "None.",
                        thru[["Company", "rating", "cmp", "tp", "upside"]].sort_values("upside") if len(thru) else None))
        # 7b. Estimated losses (true in the sheet; shown as 'loss', not n/a)
        loss = val[val["pe_current"] < 0] if "pe_current" in val else val.iloc[0:0]
        out.append(_chk("Names PL forecasts at a loss next year", "info" if len(loss) else "ok",
                        f"{len(loss)} names have a negative forward P/E: PL estimates a loss. Shown as 'loss', "
                        "and the talking points say so." if len(loss) else "None.",
                        loss[["Company", "pl_sector", "rating", "pe_trailing", "pe_current"]] if len(loss) else None))
        # 8. One row per code
        d = val[val["BB code"].duplicated(keep=False)]
        out.append(_chk("One PL row per company", "flag" if len(d) else "ok",
                        f"{len(d)} duplicate codes in the PL sheet" if len(d) else f"{len(val)} companies, no duplicates.",
                        d[["BB code", "Company"]] if len(d) else None))

    # 9. PL model adds up
    if model is not None and not model.empty:
        sec = model[model["kind"] == "sector"]
        stk = model[model["kind"] == "stock"]
        pl_sum, nf_sum = sec["pl_wt"].sum(), sec["nifty_wt"].sum()
        by = stk.groupby("sector")["pl_wt"].sum()
        gaps = (sec.set_index("sector")["pl_wt"] - by.reindex(sec["sector"]).values).abs()
        g = gaps[gaps > 0.15].round(2)
        ok = abs(pl_sum - 100) <= 0.5 and abs(nf_sum - 100) <= 0.5 and g.empty
        out.append(_chk("PL model portfolio adds up", "ok" if ok else "flag",
                        f"PL weights {pl_sum:.1f}% · NIFTY 50 sector weights {nf_sum:.1f}% · "
                        f"stocks add up to their sector in {len(sec) - len(g)} of {len(sec)} sectors.",
                        g.rename("Sector minus its stocks (bps)").reset_index() if len(g) else None))
        un = stk[stk["company"].isna()] if "company" in stk else pd.DataFrame()
        out.append(_chk("PL model names matched to holdings", "flag" if len(un) else "ok",
                        f"{len(un)} model names not matched" if len(un) else f"All {len(stk)} model names matched.",
                        un[["name", "sector"]] if len(un) else None))

    return out


def live_check(live):
    """live: {company: (live price, PL CMP)} for names quoted this session."""
    out = []
    if live:
        rows = [(c, p, q, (p / q - 1) * 100) for c, (p, q) in live.items() if p and q and np.isfinite(q) and q > 0]
        big = [r for r in rows if abs(r[3]) > 15]
        out.append(_chk("Live price vs PL sheet CMP", "flag" if big else "ok",
                        f"{len(big)} of {len(rows)} quoted names are more than 15% away from the sheet's CMP "
                        "(a split, bonus, or a stale CMP); upside is shown at both prices." if big else
                        f"All {len(rows)} live-quoted names are within 15% of the PL sheet's CMP.",
                        pd.DataFrame(big, columns=["Company", "Live ₹", "PL CMP ₹", "Gap %"]).round(1) if big else None))
    return out


def summary(checks):
    n = {k: sum(c["status"] == k for c in checks) for k in ("ok", "fixed", "flag", "info")}
    return n
