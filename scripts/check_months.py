"""Do the shares held for a month carry that month's prices? Value divided by shares gives each share's price; it is compared with the median
of all houses for the same month and for the months around it. A house-month that fits another month better was filed wrongly by the house or
by a collector (Jio's January 2026 files under November 2025).

    py scripts/check_months.py          lists them; exit code 1 when there is one"""
import glob
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def check():
    parts = []
    for p in glob.glob(os.path.join(HERE, "data", "*", "ratings_history.pq")):
        x = pd.read_parquet(p, columns=["Month", "ISIN", "Shares", "Value_cr"]).set_axis(["m", "i", "q", "v"], axis=1)
        parts.append(x.assign(h=os.path.basename(os.path.dirname(p))))
    d = pd.concat(parts)
    d = d[(d["q"] > 0) & (d["v"] > 0) & d["i"].notna()].astype({"m": str, "i": str})
    d = d.assign(p=d["v"] / d["q"]).groupby(["h", "m", "i"])["p"].median().reset_index()
    ref = d.groupby(["m", "i"])["p"].median().rename("r").reset_index()

    def score(k):
        r = ref.assign(m=(pd.PeriodIndex(ref["m"], freq="M") - k).astype(str))              # month m against the prices of month m + k
        j = d.merge(r, on=["m", "i"])
        e = np.log10(j["p"] / j["r"])
        unit = e.groupby([j["h"], j["m"]]).transform("median").round()                      # houses print lakhs, crores or rupees
        j["ok"] = (10 ** (e - unit) - 1).abs() < .002
        return j.groupby(["h", "m"])["ok"].agg(["mean", "size"])
    other = {k: score(k)["mean"] for k in (-12, -2, -1, 1, 2, 12)}
    o = score(0).rename(columns={"mean": "own", "size": "shares"}).join(pd.DataFrame(other).fillna(0))
    o["best"], o["months away"] = o[list(other)].max(axis=1), o[list(other)].idxmax(axis=1)
    return len(o), o.loc[(o["shares"] >= 5) & (o["best"] > o["own"] + .2), ["own", "shares", "best", "months away"]]


if __name__ == "__main__":
    n, bad = check()
    print(f"{n} house-months checked, {len(bad)} fit another month's prices better")
    if len(bad):
        print(bad.round(2).to_string())
    sys.exit(bool(len(bad)))
