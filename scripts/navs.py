"""assets/nav.pq and assets/nav_schemes.csv: the official month-end NAV of every equity and hybrid fund, from AMFI.

AMFI gives out every scheme's NAV for any past date in one file (portal.amfiindia.com, NAV history). One file a month-end is read:
the last day of the month on which funds were priced. Regular plan, growth option: what an investor earned after fees.
nav_schemes.csv ties each AMFI scheme code to the house and fund names the holdings use.
Run:  py scripts/navs.py            the months not on file yet, and the latest day
      py scripts/navs.py 2006-04    from that month on"""
from __future__ import annotations

import datetime as dt
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "scripts")]
import pandas as pd  # noqa: E402

URL = "https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx?frmdt={0}&todt={0}"
PQ, NAMES = os.path.join(HERE, "assets", "nav.pq"), os.path.join(HERE, "assets", "nav_schemes.csv")
FIRST = "2006-04"                                                              # AMFI's file is empty before
KINDS = re.compile(r"equity|hybrid|solution|children|retirement|growth|elss|balanced", re.I)


def fetch(day):
    q = urllib.request.Request(URL.format(day.strftime("%d-%b-%Y")), headers={"User-Agent": "Mozilla/5.0"})
    for wait in (3, 10, 0):
        try:
            with urllib.request.urlopen(q, timeout=90) as r:
                return r.read().decode("utf-8", "replace")
        except OSError:
            if not wait:
                raise
            time.sleep(wait)


def parse(text):
    """[code, name, plan, option, nav, date, category, amc]: columns are found by their headings, which AMFI has moved over the years."""
    out, cat, amc, cols = [], "", "", {}
    for line in text.splitlines():
        t = line.strip()
        p = [x.strip() for x in t.split(";")]
        if p[0] == "Scheme Code":
            cols = {h: i for i, h in enumerate(p)}
        elif len(p) < 5:
            m = re.match(r"(?:Open|Close|Interval).*?\((.+)\)$", t)
            if m:
                cat = m[1].strip()
            elif t:
                amc = t
        elif p[0].isdigit():
            g = lambda h: p[cols[h]] if h in cols and cols[h] < len(p) else ""
            try:
                nav = float(g("Net Asset Value").replace(",", ""))
            except ValueError:
                continue
            if nav > 0:
                out.append((int(p[0]), g("Scheme Name"), g("Plan"), g("Option"), nav, g("Date"), cat, amc))
    return pd.DataFrame(out, columns=["code", "name", "plan", "option", "nav", "date", "category", "amc"])


def month_end(m, today=None):
    """The NAVs of the last day of month m on which funds were priced: a holiday has a handful of them, or none."""
    last = min((pd.Period(m).end_time.date()), (today or dt.date.today()) - dt.timedelta(days=1))
    for back in range(8):
        day = last - dt.timedelta(days=back)
        if day.weekday() < 5 and f"{day:%Y-%m}" == m:
            d = parse(fetch(day))
            if len(d[d["category"].str.contains("equity|growth|elss", case=False)]) > 200:
                return d
    return d.iloc[:0]


def printed(day):
    """{(scheme name, regular growth NAV)} on AMFI's performance page: it tells the plans apart where the NAV file leaves the plan blank."""
    from amfi_performance import CATS, fetch as rows
    with ThreadPoolExecutor(4) as ex:
        got = ex.map(lambda x: rows(*x, day), [(c, s) for c, subs in CATS.items() for s in subs])
        return {(r["schemeName"].strip().lower(), round(float(r["navRegular"]), 2)) for g in got for r in g if r.get("navRegular") and r["navDate"] == day.strftime("%d-%b-%Y")}


def schemes(d, known=()):
    """The regular growth plan of every equity and hybrid fund, under the names the holdings files use. known: printed() for d's day."""
    from amfi_performance import house_of
    d = d.assign(name=d["name"].str.replace(r"\s*\([^)]*segregated[^)]*\)?", "", case=False, regex=True).str.replace("MahindraManulife", "Mahindra Manulife"))
    d = d[d["category"].str.contains(KINDS) & ~d["category"].str.contains("Debt|Liquid|Income", case=False)]
    d = d[~d["name"].str.contains(r"\bindex\b|\betf\b|exchange traded|\bnifty\b|\bbse\b|sensex", case=False) & ~d["category"].str.contains(r"index|etf|fund of funds|\bfof\b", case=False)]
    whole = d["name"].str.replace("dividend yield", "", case=False) + " " + d["plan"] + " " + d["option"]
    blank = (d["plan"] == "") & (d["option"] == "") & pd.Series([(n.lower(), round(v, 2)) in known for n, v in zip(d["name"], d["nav"])], index=d.index, dtype=bool)
    d = d[blank | ~whole.str.contains(r"direct|idcw|dividend|bonus|payout|reinvest|segregated|institutional|unclaimed", case=False) & whole.str.contains("growth|cumulative", case=False)].copy()
    d["scheme"] = d["name"].str.replace(r"\s*[-–(]\s*(regular|growth|cumulative)\b.*$", "", case=False, regex=True).str.strip(" -–(")
    at = [house_of(s) for s in d["scheme"]]
    d["house"], d["fund"] = [h for h, _ in at], [f for _, f in at]
    d["type"] = d["category"].str.replace(r"^.*?-\s*", "", regex=True).str.replace(r"\s+Fund$", "", regex=True).str.strip()
    return d.sort_values("code").drop_duplicates(["amc", "scheme"])[["code", "house", "fund", "scheme", "type", "amc"]]


def build(start=None, log=print):
    old = pd.read_parquet(PQ) if os.path.exists(PQ) else pd.DataFrame(columns=["code", "month", "nav", "date"])
    now = pd.Period(dt.date.today() - dt.timedelta(days=1), "M")
    have = set(old["month"])
    todo = [str(p) for p in pd.period_range(start or FIRST, now, freq="M") if str(p) not in have or p >= now - 1]
    full = month_end(str(now - 1))                                                   # the last full month: a fund with foreign shares is a day late on the newest day
    names = schemes(full, printed(pd.to_datetime(full["date"], format="mixed").max().date()))
    with ThreadPoolExecutor(4) as ex:
        got = dict(zip(todo, ex.map(month_end, todo)))
    new = pd.concat([d.assign(month=m) for m, d in got.items() if len(d)], ignore_index=True)
    new = new[new["code"].isin(set(names["code"]) | set(old["code"]))]
    new["date"] = pd.to_datetime(new["date"], format="mixed").dt.strftime("%Y-%m-%d")
    out = pd.concat([old[~old["month"].isin(set(new["month"]))], new[["code", "month", "nav", "date"]]], ignore_index=True)
    out = out.drop_duplicates(["code", "month"], keep="last").sort_values(["code", "month"]).astype({"code": "int32", "nav": "float32"})
    out.to_parquet(PQ, index=False, compression="zstd")
    names.to_csv(NAMES, index=False)
    log(f"nav.pq: {out['code'].nunique()} funds, {out['month'].min()} to {out['date'].max()}, {len(out)} month-ends; months with none: {[m for m, d in got.items() if not len(d)]}")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else None)
