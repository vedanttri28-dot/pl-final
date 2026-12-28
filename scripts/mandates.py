"""Mandate profiles and monthly rating snapshots for every house. Run:  py scripts/mandates.py [house ...]

Writes, per house: data/<id>/mandates.json (one profile per scheme), ratings.csv (one row per scheme per month) and
manager_ratings.csv (one row per manager per mandate, never blended across mandates) and ratings_book.csv.gz (every fund's latest
weights against its own benchmark, and what it traded: the home page's search across houses). Rebuilds from the holdings files each
time, so running it twice gives the same files. Each house runs in its own process: one failing does not stop the others."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import time
import warnings
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import pandas as pd  # noqa: E402

import mandates as M  # noqa: E402

RATINGS = ["Month", "Fund", "FM", "Mandate", "Compliance", "Compliance_why", "In_pct", "Out_pct", "Out_names", "Stocks",
           "Large_pct", "Mid_pct", "Small_pct", "Unlisted_pct", "Equity_pct", "Conviction_pp", "Conviction_method",
           "Active_share", "Top10_pct", "Sector_tilt", "Excess_1m_bps", "Excess_12m_bps", "Months", "Track", "Measured_vs"]
TRACK_BPS = 100          # 12-month gap to the benchmark that counts as ahead or behind


def _filed(house, cfg, funds, log):
    """{fund: scheme summary document fields + url} from AMFI, for the houses that file there."""
    from providers import amc as A, amfi_ssd as S
    if house == "invesco":
        from providers import invesco as I
        teams = S.Teams("Invesco Asset Management (India) Private Limited", I.short_name, log=log)
    elif cfg and cfg.get("amfi"):
        teams = S.Teams(cfg["amfi"], A.Source(house).short_name, log=log)
    else:
        return {}

    def one(f):
        err = None
        for sid in teams.index.get(S._key(f)) or []:
            try:
                return f, dict(S.ssd(sid), url=S.SSD.format(sid))
            except Exception as e:
                err = e
        if err:
            log(f"{house} {f}: scheme document unreadable ({err!r})")
        return f, None
    with ThreadPoolExecutor(6) as ex:
        return {f: d for f, d in ex.map(one, funds) if d}


def _bands(house):
    """{SFIN: (min, max) equity %} as SBI Life prints them on its factsheet."""
    db = os.path.join(HERE, "data", house, "timeseries.sqlite")
    if not os.path.exists(db):
        return {}
    import sqlite3
    with contextlib.closing(sqlite3.connect(db)) as con:
        q = "select sfin, min, max from asset_mix where lower(asset) like 'equity%' and min is not null and max is not null order by month"
        return {s: (a, b) for s, a, b in con.execute(q)}


def build(house, log=print):
    import provider_ctx as PC
    PC.install()
    PC._FORCED.set(house)
    import data as D
    info = PC.PROVIDERS[house]
    if info.get("data_hybrid") and os.path.exists(info["data_hybrid"]):
        info["data"] = info["data_hybrid"]                       # this process only: hybrid schemes get a profile too
    from providers.amc_registry import AMCS
    raw = D.E.load_holdings()
    funds = sorted(raw[~raw["is_index"]]["Fund"].unique())
    filed = _filed(house, AMCS.get(house), funds, log)
    if any(d.get("benchmark") for d in filed.values()):          # before the core: it decides each fund's benchmark
        os.makedirs(os.path.dirname(M.path(house)), exist_ok=True)
        with open(M.path(house, "filed_benchmarks.json"), "w", encoding="utf-8") as fh:
            json.dump({f: d["benchmark"] for f, d in sorted(filed.items()) if d.get("benchmark")}, fh, indent=1, ensure_ascii=False)
    core = D.load_core()
    fs = D.factsheet()
    fs = fs.assign(_m=pd.to_datetime(fs["Month"], format="%b %Y", errors="coerce")).sort_values("_m").drop_duplicates("Fund", keep="last").set_index("Fund")
    bands = _bands(house)
    cols = lambda f, c: (fs.at[f, c] if f in fs.index and c in fs and pd.notna(fs.at[f, c]) else None)
    profs = {}
    for f in funds:
        d = filed.get(f) or {}
        hyb = str(cols(f, "Classification") or "") == "Hybrid" and M._kind(d.get("category"), themes=False) is None
        p = M.profile(house, f, category=d.get("category") or ("Hybrid (by its equity share)" if hyb else None),
                      benchmark=core["bench"][f]["name"], description=d.get("objective"), risk=d.get("risk"),
                      url=d.get("url") or info.get("source"), equity=bands.get(cols(f, "SFIN")), kind=info["kind"])
        profs[f] = p
    out = M.path(house)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(profs, fh, indent=1, ensure_ascii=False)
    os.replace(out + ".tmp", out)
    R = ratings(D, core, profs, house)
    R.to_csv(M.path(house, "ratings.csv"), index=False)
    manager_ratings(R).to_csv(M.path(house, "manager_ratings.csv"), index=False)
    book(D, core, profs, house).to_csv(M.path(house, "ratings_book.csv.gz"), index=False, compression={"method": "gzip", "mtime": 0})
    recent_trades(D.trades(core)).to_csv(M.path(house, "ratings_trades.csv.gz"), index=False, compression={"method": "gzip", "mtime": 0})
    import desk
    with open(M.path(house, "ratings_stamp.txt"), "w") as fh:
        fh.write(desk.data_stamp(info["data"]))
    return profs, R


def recent_trades(T, months=4):
    """The real trades of the last few month-ends: what a manager did after a call (calllog.py) is read from these. A name of the form
    ratings_* keeps the hand-added private houses' file out of git, like their other ratings."""
    t = T[T["d1"].isin(sorted(T["d1"].unique())[-months:])]
    return t[["Fund", "d1", "Company", "trade_pp", "action"]].assign(trade_pp=t["trade_pp"].astype(float).round(3), d1=pd.to_datetime(t["d1"]).dt.strftime("%Y-%m-%d"))      # a house with one month on file has no trades yet: an empty file, not a crash


BOOK_MIN = 0.05          # a benchmark stock under 0.05% that the fund does not hold is not a gap anyone calls about


def book(D, core, profs, house):
    """Each fund's latest month: every stock held, or in its benchmark at BOOK_MIN and up, with the real trade since the month before."""
    bb, T, rows = D.company_bb(core), D.trades(core), []
    etf = core["funds"][core["funds"]["via_etf"] > 0]
    etf = etf.groupby(["Fund", "Date", "Company"])["via_etf"].sum()
    for f, p in profs.items():
        h = D.fund_history(core, f)
        d = h["Date"].max()
        blind = (f, d.strftime("%Y-%m")) in D.cut_off()                            # list cut off: a stock not on it may still be held
        g = h[(h["Date"] == d) & ((h["fund_wt"] > 0) | (h["bench_wt"] >= BOOK_MIN) & (not blind))]
        t = T[(T["Fund"] == f) & (T["d1"] == d)].set_index("Company")
        b = core["bench"][f]
        x = pd.DataFrame(dict(Company=g["Company"], Sector=g["Sector"], w=g["fund_wt"], b=g["bench_wt"]))
        gone = t[(t["w1"] == 0) & ~t.index.isin(x["Company"])]                    # sold out, and not in its benchmark
        x = pd.concat([x, pd.DataFrame(dict(Company=gone.index, Sector=gone["Sector"].values, w=0.0, b=0.0))], ignore_index=True)
        x["w0"], x["trade"] = x["Company"].map(t["w0"]), x["Company"].map(t["trade_pp"])
        x["action"], x["BB"] = x["Company"].map(t["action"]), x["Company"].map(bb)
        if len(etf):                                                              # a house with no ETF split into its stocks has no such column
            x["via"] = [etf.get((f, d, c), 0.0) for c in x["Company"]]
        x["fits"] = [int(M.fit(p, M.tag(c, bb.get(c), s, house, d.strftime("%Y-%m")), w > 0 or v > 0)[0])
                     for c, s, w, v in zip(x["Company"], x["Sector"], x["w"], x["b"])]
        rows.append(x.assign(Month=d.strftime("%Y-%m"), Since=t["d0"].iloc[0].strftime("%Y-%m") if len(t) else None, Fund=f, FM=core["fund_fm"].get(f), Mandate=M.label(p), sleeve=p["sleeve"], cap=M.limit(p),
                             Benchmark=b["name"], vs=b["index"], kind=b["kind"], aum=D.fund_aum(f)))
    cols = ["Month", "Since", "Fund", "FM", "Mandate", "sleeve", "cap", "aum", "Benchmark", "vs", "kind", "Company", "BB", "Sector", "w", "b", "w0", "trade", "action", "fits"] + (["via"] if len(etf) else [])
    return pd.concat(rows, ignore_index=True)[cols].round(3)


def ratings(D, core, profs, house):
    bb = D.company_bb(core)
    via_etf = {k: dict(zip(g["Company"], g["via_etf"])) for k, g in core["funds"].groupby(["Fund", "Date"])}
    rows = []
    for f, p in profs.items():
        h, prev = D.fund_history(core, f), {}
        mon = D.fund_monthly(core, f)
        ex = {d1.strftime("%Y-%m"): x for d1, x in zip(mon["d1"], mon["excess_bps"])} if len(mon) else {}
        index = D.bench_of(core, f)
        alien = core["bench"][f]["kind"] == "stand-in"            # its own index is not on file: no verdict on the manager
        for d, g in sorted(h.groupby("Date"), key=lambda kv: kv[0]):
            m = d.strftime("%Y-%m")
            tags = {c: M.tag(c, bb.get(c), s, house, m) for c, s in zip(g["Company"], g["Sector"])}
            fw, bw = dict(zip(g["Company"], g["fund_wt"])), dict(zip(g["Company"], g["bench_wt"]))
            held = {c: w for c, w in fw.items() if w > 0}
            via = via_etf.get((f, d), {})
            a = M.assess(p, [(w, tags[c], via.get(c, 0)) for c, w in held.items()])
            inn = {c for c in fw if M.fit(p, tags[c], fw[c] > 0 or bw[c] > 0)[0]}
            outs = sorted((c for c in held if c not in inn and tags[c]["stock"]), key=lambda c: -held[c])
            passive, has_bench = p["sleeve"] == "passive", sum(bw.values()) > 5 and not alien
            if passive:
                conv, method = None, "index fund: no conviction rating"
            elif p["limited"]:
                conv, method = None, "limited disclosure: not rated"
            elif has_bench:
                conv, method = sum(max(fw[c] - bw[c], 0) for c in inn), "overweight vs benchmark, in-mandate names"
            elif prev:
                conv, method = sum(max(held.get(c, 0) - prev.get(c, 0), 0) for c in inn), "weight added since last month (its own index is not on file)" if alien else "weight added since last month (no benchmark weights)"
            else:
                conv, method = None, "no benchmark weights and no earlier month"
            tf, tb = sum(fw[c] for c in inn), sum(bw[c] for c in inn)
            ash = 50 * sum(abs(fw[c] / tf - bw[c] / tb) for c in inn) if has_bench and tf > 0 and tb > 0 else None
            sec = Counter()
            for c, s in zip(g["Company"], g["Sector"]):
                if c in inn or passive:
                    sec[s] += fw[c] - bw[c]
            tilt = max(sec.items(), key=lambda kv: abs(kv[1])) if has_bench and sec else None
            past = [ex[k] for k in sorted(ex) if k <= m][-12:]
            tot = sum(past) if past and not alien else None
            rows.append(dict(
                Month=m, Fund=f, FM=core["fund_fm"].get(f), Mandate=M.label(p), Compliance=a["status"],
                Compliance_why="; ".join(f"{x}: {d}" for x, s, d in a["checks"] if s != "pass"), In_pct=a["in_pct"], Out_pct=a["out_pct"],
                Out_names="; ".join(outs[:10]), Stocks=a["n"], Large_pct=a["caps"]["Large"], Mid_pct=a["caps"]["Mid"],
                Small_pct=a["caps"]["Small"], Unlisted_pct=a["caps"][M.UNLISTED], Equity_pct=a["equity"], Conviction_pp=conv,
                Conviction_method=method, Active_share=ash, Top10_pct=sum(sorted(held.values(), reverse=True)[:10]),
                Sector_tilt=f"{tilt[0]} {tilt[1] * 100:+,.0f} bps" if tilt else None, Excess_1m_bps=None if alien else ex.get(m), Excess_12m_bps=tot,
                Months=len(past), Track=NO_INDEX if alien else track(tot, len(past), passive), Measured_vs=None if alien else index))
            prev = held
    return pd.DataFrame(rows, columns=RATINGS).round(2).sort_values(["Month", "Mandate", "Fund"]).reset_index(drop=True)


NO_INDEX = "No matching index"


def track(bps, n, passive=False):
    if n < 6 or bps is None:
        return "Too short to rate"
    if passive:
        return "Tracks closely" if abs(bps) < TRACK_BPS else "Tracking gap"
    return "Ahead" if bps >= TRACK_BPS else "Behind" if bps <= -TRACK_BPS else "In line"


def manager_ratings(R):
    """One row per manager per mandate, from the latest snapshot of each fund. A co-managed fund counts for each of them."""
    last = R.sort_values("Month").drop_duplicates("Fund", keep="last")
    last = last[~last["FM"].astype(str).str.contains("not parsed|nan|None")]
    rows = []
    x = last.assign(Manager=last["FM"].astype(str).str.split(r"\s+&\s+")).explode("Manager")
    for (m, md), g in x.groupby(["Manager", "Mandate"]):
        ok = g[(g["Months"] >= 6) & g["Excess_12m_bps"].notna()]
        avg = ok["Excess_12m_bps"].mean() if len(ok) else None
        rows.append(dict(Manager=m, Mandate=md, Funds="; ".join(sorted(g["Fund"])), n=len(g), Excess_12m_bps=avg,
                         Months=int(ok["Months"].min()) if len(ok) else 0,
                         Track=NO_INDEX if g["Track"].eq(NO_INDEX).all() else track(avg, 6 if len(ok) else 0, md.startswith("Index")), Conviction_pp=g["Conviction_pp"].mean(),
                         Worst_compliance=max(g["Compliance"], key=lambda s: M.ORDER.get(s, -1))))
    cols = ["Manager", "Mandate", "Funds", "n", "Excess_12m_bps", "Months", "Track", "Conviction_pp", "Worst_compliance"]
    return pd.DataFrame(rows, columns=cols).round(2).sort_values(["Manager", "Mandate"]).reset_index(drop=True)


def summary(houses):
    P, R = [], []
    for h in houses:
        try:
            P += list(json.load(open(M.path(h), encoding="utf-8")).values())
            R.append(pd.read_csv(M.path(h, "ratings.csv")).assign(house=h))
        except (OSError, ValueError):
            print(f"  {h}: no ratings")
    R = pd.concat(R, ignore_index=True)
    last = R.sort_values("Month").drop_duplicates(["house", "Fund"], keep="last")
    n = len(P)
    print(f"\nMandates: {n} schemes in {R.house.nunique()} houses; confidence {dict(Counter(p['confidence'] for p in P))}")
    print("  " + ", ".join(f"{k} {v}" for k, v in Counter(p["mandateType"] for p in P).most_common()))
    print(f"Ratings: {len(R)} scheme-months, {R.Month.min()} to {R.Month.max()}")
    print(f"Latest compliance: {last.Compliance.fillna('n/a').value_counts().to_dict()}")
    print(f"Drift: {int((last.Out_pct > 0).sum())} schemes hold {int(last.Out_names.fillna('').str.split('; ').map(lambda x: len([i for i in x if i])).sum())}+ "
          f"names outside their mandate band")


def main(houses):
    import provider_ctx as PC
    known = list(PC.PROVIDERS)
    if len(houses) == 1:
        h = houses[0]
        if h not in known:
            raise SystemExit(f"{h}: not a house with holdings")
        t = time.time()
        warnings.filterwarnings("ignore")
        with contextlib.redirect_stderr(io.StringIO()):
            profs, R = build(h)
        print(f"{h}: {len(profs)} schemes, {len(R)} scheme-months, {time.time() - t:.0f}s")
        return
    houses, failed = houses or known, []

    def one(h):
        r = subprocess.run([sys.executable, "-W", "ignore", os.path.abspath(__file__), h], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=dict(os.environ, PYTHONIOENCODING="utf-8"), cwd=HERE)
        failed.extend([h] * (r.returncode != 0))
        print((r.stdout.strip().splitlines() or ["?"])[-1] if r.returncode == 0 else f"{h}: FAILED {r.stderr.strip()[-300:]}", flush=True)
    with ThreadPoolExecutor(5) as ex:
        list(ex.map(one, houses))
    summary(houses)
    if failed:
        raise SystemExit("not rated: " + ", ".join(failed))


if __name__ == "__main__":
    main(sys.argv[1:])
