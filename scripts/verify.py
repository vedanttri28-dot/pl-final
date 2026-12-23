"""Check the app's numbers against sources it does not use to make them. Run:  py scripts/verify.py [house ...]

  indices   our one-year return for each benchmark (index weights x closing prices) against AMFI's official figure
  funds     our one-year holdings return for each fund against its official return (regular plan plus expenses, so near, not equal)
  books     every fund's weights add up; every fund has a benchmark whose weights add up to its share; no company is in a book twice
Exits 1 when a check that must hold fails. Writes assets/verification.csv, which the Data tab shows."""
from __future__ import annotations

import contextlib
import io
import os
import sys
import warnings

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import pandas as pd  # noqa: E402

INDEX_TOL = 2.5          # points a year: a benchmark further out than this is not good enough to judge a manager by


def one_year(dates, last):
    """The month-end a year before `last`, or None."""
    want = (last - pd.DateOffset(years=1)).strftime("%Y-%m")
    return next((d for d in dates if d.strftime("%Y-%m") == want), None)


def check(house, me):
    import provider_ctx as PC
    PC._FORCED.set(house)
    import benchmarks as B
    import data as D
    core, rows, bad = D.load_core(), [], []
    last = pd.Timestamp(pd.to_datetime(me["as_of"], format="%d-%b-%Y").max())
    end = next((d for d in core["dates"] if d.strftime("%Y-%m") == last.strftime("%Y-%m")), None)
    start = end and one_year(core["dates"], end)
    f = core["funds"]
    assert not f.duplicated(["Fund", "Date", "Company"]).any(), f"{house}: a company twice in one book"
    tot = f.groupby(["Fund", "Date"])["Weight"].sum()
    first = tot.reset_index().groupby("Fund")["Date"].min()             # a new fund's first month may be nearly all cash
    bad += [f"{house} {k[0]} {k[1]:%b %Y}: weights add to {v:.1f}%" for k, v in tot[(tot > 102) | (tot < 5)].items() if v > 102 or k[1] != first[k[0]]]
    ix = core["lt"][core["lt"]["is_index"]].groupby(["Fund", "Date"])["Weight"].sum()
    for fund, b in core["bench"].items():
        share, w = sum(s for _, s in b["legs"]) * 100, ix[b["index"]] if b["index"] in ix else pd.Series(dtype=float)
        if not len(w) or (w - share).abs().max() > 3:
            bad.append(f"{house} {fund}: benchmark {b['index']} adds to {w.min() if len(w) else 0:.1f}-{w.max() if len(w) else 0:.1f}%, not {share:.0f}%")
    if start is None:
        return rows, bad
    per = D.chain_in(core, start, end)
    grow = lambda s: (pd.Series([1 + s[p] / 100 for p in per]).prod() - 1) * 100 if all(p in s for p in per) else None
    fr = D.chain_fund_returns(core)
    off = {B.key(r["fund"]): r for r in me[me["house"] == house].to_dict("records")}
    for fund, b in core["bench"].items():
        o, g = off.get(B.key(fund)), fr[fr["Fund"] == fund].set_index(["d0", "d1"])
        if not o:
            continue
        rows.append(dict(House=house, Fund=fund, Benchmark=b["name"], Measured_vs=b["index"], Kind=b["kind"], From=start.date(), To=end.date(),
                         Index_ours=grow(D.chain_bench_returns(core, b["index"])), Index_AMFI=o["bench_1y"],
                         Fund_ours=grow(g["fund_ret"].to_dict()), Fund_AMFI=o["ret_1y"], Equity_pct=tot.get((fund, end)),
                         Coverage=g["coverage"].min() if len(g) else None))
    return rows, bad


def main(houses):
    warnings.filterwarnings("ignore")
    with contextlib.redirect_stderr(io.StringIO()):
        import provider_ctx as PC
        PC.install()
        me = pd.read_csv(os.path.join(HERE, "assets", "amfi_month_end.csv"))
        rows, bad = [], []
        for h in houses or PC.PROVIDERS:
            r, b = check(h, me)
            rows, bad = rows + r, bad + b
            print(f"{h}: {len(r)} funds compared, {len(b)} problems", flush=True)
    d = pd.DataFrame(rows).round(2)
    d.to_csv(os.path.join(HERE, "assets", "verification.csv"), index=False)
    x = d[d["Kind"].isin(["exact", "near"])].dropna(subset=["Index_ours", "Index_AMFI"]).drop_duplicates("Benchmark")
    gap = (x["Index_ours"] - x["Index_AMFI"]).abs()
    print(f"\nIndices: {len(x)} checked, median gap {gap.median():.2f} points a year, worst {gap.max():.2f} ({x.loc[gap.idxmax(), 'Benchmark']})")
    e = d[(d["Equity_pct"] > 85) & d["Fund_ours"].notna() & d["Fund_AMFI"].notna()]
    fg = e["Fund_ours"] - e["Fund_AMFI"]
    print(f"Funds over 85% in stocks: {len(e)} checked, ours is above the official after-fee return by a median {fg.median():.2f}; "
          f"{(fg.abs() > 6).sum()} further than 6 apart")
    print(e.assign(gap=fg).loc[fg.abs() > 6, ["House", "Fund", "Fund_ours", "Fund_AMFI", "Coverage", "gap"]].to_string())
    out = x[gap > INDEX_TOL]
    print("Outside tolerance:", out[["Benchmark", "Index_ours", "Index_AMFI"]].to_string() if len(out) else "none")
    print("\n".join(bad[:60]) or "Books: every one adds up")
    return 1 if len(out) or bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
