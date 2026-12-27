"""Every month of every fund, years back. data/<house>/ratings_history.pq: one row per fund, month and share (weight, shares, value).

The house pages load whole houses at once and keep to the months since April 2025. This file holds those and everything older that the
house still publishes, and is read a fund or a stock at a time, so fourteen years cost no more memory than one month.

    write(house, old)   put it together: `old` (scripts/history.py) or the months already in it, then the house's current files over them
    fund(house, name)   one fund, every month          stock(company)   one share, every fund of every house

Weights are as filed. Nothing is compared with an index and no manager is named: neither is on file for the old months.
(The ratings_ name keeps the private houses' file out of git, like their others.)"""
from __future__ import annotations

import functools
import glob
import os
import re

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
COLS = ["Month", "Fund", "Company", "ISIN", "Industry", "Weight", "Shares", "Value_cr"]


def path(house):
    return os.path.join(HERE, "data", house, "ratings_history.pq")


def houses():
    """{house: file time} for the houses that have the file."""
    return {os.path.basename(os.path.dirname(p)): os.path.getmtime(p) for p in sorted(glob.glob(os.path.join(HERE, "data", "*", "ratings_history.pq")))}


def current(house):
    """The months in the house's own files, in COLS."""
    src = next((p for p in (os.path.join(HERE, f"{house}_{k}.csv") for k in ("hybrid", "data")) if os.path.exists(p)), None)
    if not src:
        return pd.DataFrame(columns=COLS)
    if house == "icici":                                     # its workbook needs the app's repairs: two books filed under one name, among others
        import engine as E
        d = E.load_holdings(src)
        d = d[~d["is_index"]]
        return d.assign(Month=d["Date"].dt.strftime("%Y-%m"), Weight=d["Weight"] * (1 if d["Weight"].max() > 1.5 else 100)).reindex(columns=COLS)
    d = pd.read_csv(src, encoding="utf-8-sig", dtype=str, usecols=["Fund", "FM", "Company", "Sector", "Date", "Weight"])
    d = d[(d["Fund"].str.strip() != d["FM"].str.strip()) & (d["Date"] != "Date")]                # an index's rows carry its name twice
    day = pd.to_datetime(d["Date"], format="mixed", dayfirst=True, errors="coerce")
    d = d.assign(Month=day.dt.strftime("%Y-%m"), Weight=pd.to_numeric(d["Weight"].str.rstrip("%"), errors="coerce")).dropna(subset=["Month", "Weight"])
    p = os.path.join(HERE, "data", house, "ratings_shares.csv.gz")
    if os.path.exists(p):
        s = pd.read_csv(p)
        s["Month"] = pd.to_datetime(s["Date"], format="%d-%m-%Y").dt.strftime("%Y-%m")
        d = d.merge(s.drop(columns="Date").drop_duplicates(["Month", "Fund", "Company"]), on=["Month", "Fund", "Company"], how="left")
    return d.reindex(columns=COLS)


def _join_names(d, first):
    """A fund renamed just as the house's own files begin (first): its older months take today's name. Same test as
    providers.amc.Source.renames, which sees only the months whose sheets are on this computer: 60% of the weight in common."""
    before = d.loc[d["Month"] < first, "Month"].max()
    if pd.isna(before):
        return d
    book = lambda m: {f: g.groupby("Company")["Weight"].sum() for f, g in d[d["Month"] == m].groupby("Fund")}
    a, b = book(before), book(first)
    pairs = []
    for g in set(a) - set(b):
        for n in set(b) - set(a):
            x, y = a[g].sum(), b[n].sum()
            common = a[g].combine(b[n], min, fill_value=0).sum()
            if min(x, y) >= .5 * max(x, y) and common >= .6 * min(x, y):
                pairs.append((-common, g, n))
    done = set()
    for _, g, n in sorted(pairs):
        old = (d["Month"] < first) & (d["Fund"] == g)
        if {g, n} & done or set(d.loc[old, "Month"]) & set(d.loc[d["Fund"] == n, "Month"]):       # both names in one month: two funds
            continue
        done |= {g, n}
        d.loc[old, "Fund"] = n
    return d


def write(house, old=None, gone=()):
    """Rows for months the house's current files carry come from those files; every other month is kept. Returns the frame written."""
    if os.path.exists(path(house)):                          # a computer without the old files must not lose the old months
        kept = pd.read_parquet(path(house))
        kept = kept[~kept["Month"].isin(set(gone))]          # months found to hold another month's sheets
        old = kept if old is None else pd.concat([x for x in (kept[~kept["Month"].isin(set(old["Month"]))], old) if len(x)] or [old], ignore_index=True)
    elif old is None:
        old = pd.DataFrame(columns=COLS)
    now = current(house)
    d = pd.concat([x for x in (old[~old["Month"].isin(set(now["Month"]))], now) if len(x)] or [now], ignore_index=True)
    if d.empty:
        return d
    import engine as E
    names = E.company_names()
    d["Company"] = [names.get(c, (c,))[0] for c in d["Company"]]
    for c in ("Weight", "Shares", "Value_cr"):
        d[c] = pd.to_numeric(d[c], errors="coerce").astype("float64")
    if len(now):
        d = _join_names(d, now["Month"].min())
    d = (d.groupby(["Month", "Fund", "Company"], as_index=False, sort=False)
          .agg(ISIN=("ISIN", "first"), Industry=("Industry", "first"), Weight=("Weight", "sum"), Shares=("Shares", lambda x: x.sum(min_count=len(x))),
               Value_cr=("Value_cr", lambda x: x.sum(min_count=len(x)))))
    d = d[COLS].sort_values(["Company", "Fund", "Month"]).reset_index(drop=True)       # a share's rows sit together: a search reads one block
    for c in ("ISIN", "Industry"):
        d[c] = d[c].astype("string")
    os.makedirs(os.path.dirname(path(house)), exist_ok=True)
    d.to_parquet(path(house) + ".tmp", index=False, compression="zstd", row_group_size=20000)
    os.replace(path(house) + ".tmp", path(house))
    return d


def _read(house, **eq):
    return pd.read_parquet(path(house), filters=[(k, "==", v) for k, v in eq.items()])


@functools.lru_cache(maxsize=64)
def _spans(house, _stamp):
    d = pd.read_parquet(path(house), columns=["Month", "Fund"]).drop_duplicates()
    return d.groupby("Fund")["Month"].agg(["min", "max", "nunique"]).rename(columns={"min": "first", "max": "last", "nunique": "months"})


def spans(house):
    """Per fund: first month, last month and how many are on file."""
    return _spans(house, houses().get(house))


def fund(house, name):
    return _read(house, Fund=name)


def stock(company, only=None):
    """Every position in one share, any house, any month."""
    got = [_read(h, Company=company).assign(house=h) for h in houses() if only is None or h in only]
    got = [g for g in got if len(g)]
    return pd.concat(got, ignore_index=True) if got else pd.DataFrame(columns=COLS + ["house"])


@functools.lru_cache(maxsize=1)
def _companies(_stamp):
    out = set()
    for h in houses():
        out |= set(pd.read_parquet(path(h), columns=["Company"])["Company"].unique())
    return sorted(out, key=str.lower)


def companies():
    return _companies(tuple(houses().items()))


def moves(d, month, before):
    """What one fund bought and sold between two months, by share count where both are printed, else by weight."""
    a, b = (d[d["Month"] == m].set_index("Company") for m in (before, month))
    x = b[["Weight", "Shares"]].join(a[["Weight", "Shares"]], how="outer", suffixes=("_now", "_then"))
    x["What"] = "Held"
    x.loc[x["Weight_then"].isna(), "What"] = "New"
    x.loc[x["Weight_now"].isna(), "What"] = "Exited"
    return x.fillna({"Weight_now": 0, "Weight_then": 0}).reset_index()
