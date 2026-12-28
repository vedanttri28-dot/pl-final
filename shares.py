"""What the houses' month-end portfolio sheets print beside the weight: number of shares, market value, ISIN and industry. Kept in
data/<house>/ratings_shares.csv.gz, written by providers/invesco_holdings.build. ICICI Pru Life and SBI Life publish weights only, so they have no file
and the app says "not disclosed". (The ratings_ name keeps the hand-added private houses' file out of git, like their other ratings.)

A change in shares is net of bonus issues and splits: the price printed in the filing is set beside the adjusted one in
assets/month_prices.csv, and where the two part by a plain ratio (2 for a 1:1 bonus) and the house's own counts jumped with it (they do
not in a demerger), last month's count is scaled by it."""
from __future__ import annotations

import functools
import os

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
COLS = ["Fund", "Date", "Company", "shares", "value", "price", "isin", "industry", "change"]
REST = ["Date", "Fund", "Section", "Name", "ISIN", "Rating", "Quantity", "Value_cr", "Weight", "Yield", "Maturity", "Coupon"]
RATIOS = np.array([1.0, 1.2, 1.25, 4 / 3, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 15, 20, 25, 50, 100])


def path(house):
    return os.path.join(HERE, "data", house, "ratings_shares.csv.gz")


def _mtime(p):
    return os.path.getmtime(p) if os.path.exists(p) else 0


def held(house):
    """COLS: every position with a printed count. value in Rs crore, price = value / shares; change = shares bought or sold since the
    fund's month before, blank when that cannot be said."""
    import data as D
    return _held(house, _mtime(path(house)), _mtime(D.PRICES))


def latest(house):
    """held() for each fund's newest month only: the home page reads every house at once."""
    import data as D
    return _held(house, _mtime(path(house)), _mtime(D.PRICES), 2)


def latest_all(houses):
    """latest() of many houses in one pass, with a house column."""
    import engine as E
    names, out = E.company_names(), []
    for h in houses:
        if not os.path.exists(path(h)):
            continue
        d = pd.read_csv(path(h), usecols=["Fund", "Date", "Company", "Shares", "Value_cr", "ISIN", "Industry"]).rename(columns={"Shares": "shares", "Value_cr": "value", "ISIN": "isin", "Industry": "industry"})
        days = d[["Fund", "Date"]].drop_duplicates()
        days["day"] = pd.to_datetime(days["Date"], format="%d-%m-%Y")
        days = days[days.groupby("Fund")["day"].rank(ascending=False) <= 2]
        d = d.merge(days, on=["Fund", "Date"])
        out.append(d.drop(columns="Date").rename(columns={"day": "Date"}).assign(house=h, Fund=h + "\t" + d["Fund"].astype(str)))
    if not out:
        return pd.DataFrame(columns=[*COLS, "house"])
    d = pd.concat([x for x in out if len(x)] or out[:1], ignore_index=True)
    d[["shares", "value"]] = d[["shares", "value"]].astype(float)
    d["Company"] = [names.get(c, (c,))[0] for c in d["Company"]]
    d = d.groupby(["Fund", "Date", "Company"], as_index=False).agg(shares=("shares", "sum"), value=("value", "sum"), isin=("isin", "first"), industry=("industry", "first"))
    d["price"] = d["value"] * 1e7 / d["shares"]
    d = d.merge(_changes(d), on=["Fund", "Date", "Company"], how="outer")
    d[["house", "Fund"]] = d["Fund"].str.split("\t", n=1, expand=True).to_numpy()
    return d[d["Date"] == d.groupby("house")["Date"].transform("max")]


@functools.lru_cache(maxsize=1)
def _month_prices(p, _mtime):
    px = pd.read_csv(p, index_col="Company")
    return px.T.groupby(pd.to_datetime(px.columns).strftime("%Y-%m")).last().T.stack()


@functools.lru_cache(maxsize=8)
def _held(house, stamp, _prices, months=None):
    if not stamp:
        return pd.DataFrame(columns=COLS)
    import engine as E
    d = pd.read_csv(path(house)).rename(columns={"Shares": "shares", "Value_cr": "value", "ISIN": "isin", "Industry": "industry"})
    d["Date"] = pd.to_datetime(d["Date"], format="%d-%m-%Y")
    if months:
        days = d[["Fund", "Date"]].drop_duplicates()                    # per fund: a house can skip a month for some of its funds only
        d = d.merge(days[days.groupby("Fund")["Date"].rank(ascending=False) <= months], on=["Fund", "Date"])
    names = E.company_names()
    d["Company"] = [names.get(c, (c,))[0] for c in d["Company"]]
    d = d.groupby(["Fund", "Date", "Company"], as_index=False).agg(shares=("shares", "sum"), value=("value", "sum"), isin=("isin", "first"), industry=("industry", "first"))
    d["price"] = d["value"] * 1e7 / d["shares"]
    d = d.merge(_changes(d), on=["Fund", "Date", "Company"], how="outer")
    return d[d["Date"] == d["Date"].max()] if months else d


def split_ratio(p0, p1, adjusted):
    """New shares per old one between two months: 1 when nothing happened, blank when the prices do not say. adjusted = the adjusted
    price's own p1 / p0."""
    p0, p1 = (np.where(np.asarray(p, dtype=float) > 0, p, np.nan) for p in (p0, p1))
    k = np.asarray(p0 / p1 * adjusted, dtype=float)
    near = RATIOS[np.abs(np.log(np.where(np.isfinite(k) & (k > 0), k, 1)[:, None] / RATIOS)).argmin(axis=1)]
    k = np.where(np.isfinite(k) & (np.abs(k / near - 1) < .04), near, np.nan)
    raw = np.asarray(p1 / p0, dtype=float)
    return np.where(np.isnan(k) & (raw > .8) & (raw < 1.25), 1.0, k)          # no adjusted price: an ordinary month's move is no split


def _changes(d):
    import data as D
    try:
        px = _month_prices(D.PRICES, _mtime(D.PRICES))
    except OSError:
        px = pd.Series(dtype=float)
    months = d[["Fund", "Date"]].drop_duplicates().sort_values(["Fund", "Date"])
    months["d1"] = months.groupby("Fund")["Date"].shift(-1)
    was = d.merge(months.dropna(), on=["Fund", "Date"]).rename(columns={"Date": "d0", "d1": "Date"})
    m = was.merge(d.merge(months[["Fund", "d1"]].dropna().rename(columns={"d1": "Date"}), on=["Fund", "Date"]),
                  on=["Fund", "Date", "Company"], how="outer", suffixes=("0", "1"), indicator=True)
    at = lambda day: pd.MultiIndex.from_arrays([m["Company"], pd.to_datetime(m[day]).dt.strftime("%Y-%m")])
    adj = px.reindex(at("Date")).to_numpy() / px.reindex(at("d0")).to_numpy()
    k = split_ratio(m["price0"].to_numpy(), m["price1"].to_numpy(), adj)
    jump = np.log(m["shares1"] / m["shares0"]).groupby([m["Fund"].map(lambda f: f.partition("\t")[0] if "\t" in f else ""), m["Company"], m["Date"]]).transform("median")      # each house by itself
    k = np.where((k > 1) & (jump < np.log(np.where(k > 1, k, 1)) / 2), 1.0, k)
    both = m["shares1"] - (m["shares0"] * k).round()
    m["change"] = np.select([m["_merge"] == "left_only", m["_merge"] == "right_only", m["shares0"] == m["shares1"]], [-m["shares0"], m["shares1"], 0.0], both)
    return m[["Fund", "Date", "Company", "change"]]


def with_shares(df, house, date="Date"):
    """df (Fund, Company, <date>) with everything held() knows of the position on that date."""
    h = held(house).rename(columns={"Date": date})
    return df.merge(h, on=["Fund", date, "Company"], how="left")


def total(s):
    """Sum of a column of counts; blank, not 0, when none of them is known."""
    return s.sum(min_count=1)


def text(n, sign=False):
    """1,25,00,000: digits grouped the Indian way."""
    if n is None or pd.isna(n):
        return "not disclosed"
    n = int(round(n))
    s = str(abs(n))
    head, tail = s[:-3], s[-3:]
    while len(head) > 2:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    s = f"{head},{tail}" if head else tail
    return ("−" if n < 0 else "+" if sign and n else "") + s


def words(n, weight=0.0, via_etf=0.0):
    """How a position's count is written: a stock held only through an ETF has no shares of its own."""
    if (n is None or pd.isna(n)) and weight > 0 and via_etf >= weight - .005:
        return "held via ETF"
    return text(n) if n is None or pd.isna(n) else f"{text(n)} shares"


def rest(house):
    """The rows of each fund's newest sheet that are not Indian shares: bonds, cash, futures, foreign shares, REITs, as printed."""
    p = os.path.join(HERE, "data", house, "ratings_rest.csv.gz")
    return pd.read_csv(p) if os.path.exists(p) else pd.DataFrame(columns=REST)
