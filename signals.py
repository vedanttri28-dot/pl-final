"""Who to call, why, and what to pitch.

Every function takes the already-windowed trades (data.flow_trades /
data.trades_view) so the global timeline and benchmark override flow
through everything. Every number in a pitch sentence is traceable to a
trade row or to PL's coverage file.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

import data as D
import mandates as M
import provider_ctx as PC
import shares as SH

POSITIVE = {"BUY", "ACCUMULATE"}
NEGATIVE = {"REDUCE", "SELL"}
W_FLOW, W_CONVICTION, W_PITCH = 0.45, 0.20, 0.35

_SUFFIX = re.compile(r"\s+(Ltd\.?|Limited|Ltd)$", re.I)


def short(name: str) -> str:
    """'HDFC Bank Ltd.' -> 'HDFC Bank'; 'Multi Commodity Exchange Of India
    Ltd.' keeps 'Of India' (stripping it left a dangling 'Of')."""
    s = _SUFFIX.sub("", str(name).strip())
    s = re.sub(r"\s*\(India\)$", "", s)
    # Never strip down to one word: "Coal India" and "Oil India" are the names, not "Coal", "Oil"
    if (s.endswith(" India") and not re.search(r"\b(of|in|for)\s+India$", s, re.I)
            and len(s[: -len(" India")].split()) >= 2):
        s = s[: -len(" India")]
    return s.strip()


# ─────────────────────────────────────────────────────────────────────────────
#  Flows
# ─────────────────────────────────────────────────────────────────────────────
def manager_stock_flows(ft):
    """Per manager per stock: trade summed across his funds and periods,
    divided by his fund count (equal-weighted; AUM is not disclosed for all)."""
    if ft.empty:
        return pd.DataFrame(columns=["FM", "Company", "Sector", "trade_pp", "avg_pp",
                                     "new", "exit", "change", "n_funds"])
    n_funds = ft.groupby("FM")["Fund"].nunique().rename("n_funds")
    g = (ft.groupby(["FM", "Company", "Sector"])
           .agg(trade_pp=("trade_pp", "sum"),
                new=("action", lambda a: (a == "New").sum()),
                exit=("action", lambda a: (a == "Exit").sum()),
                change=("change", SH.total))
           .reset_index().merge(n_funds, on="FM"))
    g["avg_pp"] = g["trade_pp"] / g["n_funds"]
    return g


def manager_flow_totals(ft):
    g = manager_stock_flows(ft)
    if g.empty:
        return pd.DataFrame(columns=["FM", "bought_pp", "sold_pp", "net_pp", "gross_pp",
                                     "new", "exit", "n_funds"])
    out = g.groupby("FM").agg(
        bought_pp=("avg_pp", lambda s: s[s > 0].sum()),
        sold_pp=("avg_pp", lambda s: s[s < 0].sum()),
        new=("new", "sum"), exit=("exit", "sum"),
        n_funds=("n_funds", "first")).reset_index()
    out["net_pp"] = out["bought_pp"] + out["sold_pp"]
    out["gross_pp"] = out["bought_pp"] - out["sold_pp"]
    return out


def complex_stock_signals(ft):
    """Per stock across the complex: summed trade, and funds on each side."""
    if ft.empty:
        return pd.DataFrame(columns=["Company", "Sector", "net_pp", "n_buy", "n_sell", "avg_pp"])
    per_fund = ft.groupby(["Company", "Sector", "Fund"])["trade_pp"].sum().reset_index()
    g = per_fund.groupby(["Company", "Sector"]).agg(
        net_pp=("trade_pp", "sum"),
        n_buy=("trade_pp", lambda s: int((s > 0).sum())),
        n_sell=("trade_pp", lambda s: int((s < 0).sum()))).reset_index()
    g["avg_pp"] = g["net_pp"] / max(1, ft["Fund"].nunique())
    return g.sort_values("net_pp")


def stock_flow_series(tview, company):
    """Net drift-adjusted trade in one stock, summed across funds, per date."""
    t = tview[tview["Company"] == company]
    if t.empty:
        return pd.Series(dtype=float)
    return t.groupby("d1")["trade_pp"].sum()


# ─────────────────────────────────────────────────────────────────────────────
#  PL research overlay
# ─────────────────────────────────────────────────────────────────────────────
def pitch_ideas(core, val, funds, end, override=D.MANDATE):
    """PL-rated names vs the average active weight across `funds`.

    PITCH: PL Buy/Accumulate and he is underweight.
    WARN : PL Reduce/Sell and he is overweight.
    Promoter-group names are excluded (an ICICI fund is not free to buy them).
    Priority = our upside x how far his weight sits from the index (capped).
    """
    if val.empty:
        return pd.DataFrame()
    PR = D.mandates(core)
    funds, _ = M.split_sleeves({f: PR[f] for f in funds})
    bb, rated = D.company_bb(core), set(val["BB code"])
    parts = []
    for f in funds:
        p = D.positions(core, f, end, override)
        if not p.empty:
            parts.append(p[["Company", "Sector", "fund_wt", "bench_wt", "active_wt"]].assign(Fund=f))
    if not parts:
        return pd.DataFrame()
    P = pd.concat(parts)
    P = P[P["Company"].map(bb).isin(rated)]
    here = P["Fund"].unique()
    # a name is averaged only over the funds whose mandate allows it: a midcap fund's gap never argues for a large cap
    tags = {c: D.tag_of(core, c) for c in P["Company"].unique()}
    P = P[[M.fit(PR[f], tags[c], True)[0] for f, c in zip(P["Fund"], P["Company"])]]
    if P.empty:
        return pd.DataFrame()
    agg = P.groupby(["Company", "Sector"])[["fund_wt", "bench_wt", "active_wt"]].sum().reset_index()
    n_fit = agg["Company"].map({c: sum(M.fit(PR[f], tags[c], False)[0] or ((P["Fund"] == f) & (P["Company"] == c)).any() for f in here)
                                for c in agg["Company"].unique()})
    agg[["fund_wt", "bench_wt", "active_wt"]] = agg[["fund_wt", "bench_wt", "active_wt"]].div(n_fit, axis=0)
    agg["BB code"] = agg["Company"].map(bb)
    j = agg.merge(val[["BB code", "rating", "upside", "pe_trailing", "tp", "cmp",
                       "roe_forward", "pl_sector", "note"]],
                  on="BB code", how="inner")
    j = j[~j["Company"].isin(D.promoter_names(core))]
    r = j["rating"].astype(str).str.upper()
    j["action"] = np.where(r.isin(POSITIVE) & (j["active_wt"] < -0.05), "PITCH",
                  np.where(r.isin(NEGATIVE) & (j["active_wt"] > 0.05), "WARN", ""))
    j = j[j["action"] != ""].copy()
    med = D.sector_median_pe(val)                # the reason line only for the names kept
    j["why"] = [D.why_line(r, med.get(r["pl_sector"]))[0] for _, r in j.iterrows()]
    j["priority"] = j["upside"].abs().fillna(0) * j["active_wt"].abs().clip(upper=3)
    return j.sort_values("priority", ascending=False)


# ─────────────────────────────────────────────────────────────────────────────
#  Call list
# ─────────────────────────────────────────────────────────────────────────────
def _pp(x):
    return f"{(x) * 100:+,.0f} bps"


def pitch_sentence(sf, ideas):
    parts = []
    sec = sf.groupby("Sector")["avg_pp"].sum().sort_values()
    buys = sf.sort_values("avg_pp", ascending=False)
    if not sec.empty and sec.iloc[0] < -0.1:
        parts.append(f"Trimming {sec.index[0]} ({_pp(sec.iloc[0])})")
    if not buys.empty and buys["avg_pp"].iloc[0] > 0.05:
        parts.append(f"loading up on {short(buys['Company'].iloc[0])} "
                     f"({_pp(buys['avg_pp'].iloc[0])})")
    s = ", ".join(parts)
    s = s[:1].upper() + s[1:]
    adds = ideas[ideas["action"] == "PITCH"] if not ideas.empty else ideas
    if not adds.empty:
        t = adds.iloc[0]
        tail = (f"light on PL {str(t['rating']).title()} {short(t['Company'])} "
                f"({_pp(t['active_wt'])} vs index, {t['upside']:+.0f}% upside)")
        s = f"{s}; {tail}" if s else tail[:1].upper() + tail[1:]
    return (s + ".") if s else "Quiet window: no material trades."


def call_list(core, ft, val, end, override=D.MANDATE):
    flows = manager_stock_flows(ft)
    tot = manager_flow_totals(ft)
    if tot.empty:
        return pd.DataFrame()
    rows = []
    for r in tot.itertuples(index=False):
        funds = sorted(f for f, m in core["fund_fm"].items()
                       if m == r.FM and D.fund_date_at(core, f, end) is not None)
        sf = flows[flows["FM"] == r.FM]
        ideas = pitch_ideas(core, val, funds, end, override)
        tb = sf.sort_values("avg_pp", ascending=False).head(1)
        ts = sf.sort_values("avg_pp").head(1)
        # The fund doing most of the trading is the one to name on the card
        lead = (ft[ft["FM"] == r.FM].assign(a=lambda x: x["trade_pp"].abs())
                  .groupby("Fund")["a"].sum().idxmax())
        aum = [D.fund_aum(f) for f in funds]
        rows.append({
            "FM": r.FM, "funds": funds, "n_funds": len(funds), "lead_fund": lead,
            "aum_cr": sum(a for a in aum if a) or None,
            "gross_pp": r.gross_pp, "net_pp": r.net_pp, "conviction": r.new + r.exit,
            "pitch_score": float(ideas["priority"].head(5).sum()) if not ideas.empty else 0.0,
            "top_buy": (tb["Company"].iloc[0], tb["avg_pp"].iloc[0], tb["change"].iloc[0])
                       if not tb.empty and tb["avg_pp"].iloc[0] > 0 else None,
            "top_sell": (ts["Company"].iloc[0], ts["avg_pp"].iloc[0], ts["change"].iloc[0])
                        if not ts.empty and ts["avg_pp"].iloc[0] < 0 else None,
            "top_idea": ideas.iloc[0].to_dict() if not ideas.empty else None,
            "sentence": pitch_sentence(sf, ideas),
        })
    out = pd.DataFrame(rows)
    rk = (lambda s: s.rank(pct=True)) if len(out) > 1 else (lambda s: s * 0 + 1)
    out["call_score"] = 100 * (W_FLOW * rk(out["gross_pp"]) + W_CONVICTION * rk(out["conviction"])
                               + W_PITCH * rk(out["pitch_score"]))
    return out.sort_values("call_score", ascending=False).reset_index(drop=True)


# ─────────────────────────────────────────────────────────────────────────────
#  Composition and scorecards
# ─────────────────────────────────────────────────────────────────────────────
def composition(core, ft, end, funds=None):
    """Average weight across funds (all, or just `funds`) at their latest
    date <= end, with the net buying in them."""
    f = core["funds"]
    last = {fd: D.fund_date_at(core, fd, end) for fd in core["fund_bench"]}
    cur = f[f["Date"] == f["Fund"].map(last)]
    if funds is not None:
        cur = cur[cur["Fund"].isin(list(funds))]
        ft = ft[ft["Fund"].isin(list(funds))]
    n = cur["Fund"].nunique()
    cur = SH.with_shares(cur, PC.current())
    g = cur.groupby(["Sector", "Company"]).agg(Weight=("Weight", "sum"), shares=("shares", SH.total)).reset_index()
    g["Weight"] /= max(n, 1)
    sig = complex_stock_signals(ft)
    g = g.merge(sig[["Company", "avg_pp", "n_buy", "n_sell"]], on="Company", how="left")
    g[["avg_pp", "n_buy", "n_sell"]] = g[["avg_pp", "n_buy", "n_sell"]].fillna(0)
    return g[g["Weight"] > 0.01], n


def hit_rate(tv, fund=None):
    t = tv if fund is None else tv[tv["Fund"] == fund]
    t = t[t["verdict"].isin(["Hit", "Miss"])]
    if t.empty:
        return None
    w = t["trade_pp"].abs()
    return dict(rate=100 * (t["verdict"] == "Hit").mean(),
                w_rate=100 * w[t["verdict"] == "Hit"].sum() / w.sum() if w.sum() else np.nan,
                pnl_bps=t["pnl_bps"].sum(), n=len(t), start=t["d0"].min(), end=t["d1"].max())


# ─────────────────────────────────────────────────────────────────────────────
#  Call sheet: every PL-rated name next to what the fund / manager holds
# ─────────────────────────────────────────────────────────────────────────────
PL_POS = {"BUY", "ACCUMULATE"}
PL_NEG = {"REDUCE", "SELL"}
ASK_ORDER = {"BUY": 0, "ACCUMULATE": 1, "SELL": 2, "REDUCE": 3, "HOLD": 4, "AVOID": 5, "": 6, "DRIFT": 7, "MANDATE": 8, "RESTRICTED": 9}
BLOCKED = {"DRIFT", "MANDATE", "RESTRICTED"}      # never a recommendation: outside every mandate in scope, or a related party


def ask_for(rating, fw, bw):
    """What to ask him to do, from PL's rating and his position. Fixed rules:

    PL Buy/Accumulate  · not held, or under the index  -> ask PL's word (BUY / ACCUMULATE)
                       · already at or over the index  -> HOLD
    PL Reduce/Sell     · he holds it                    -> ask PL's word (REDUCE / SELL)
                       · he does not                    -> AVOID (he already agrees)
    PL Hold                                             -> HOLD
    Returns (ask, position-in-words).
    """
    r = str(rating or "").strip().upper()
    fw = 0.0 if pd.isna(fw) else float(fw)
    bw = 0.0 if pd.isna(bw) else float(bw)
    gap = fw - bw
    if r in PL_POS:
        if fw <= 0.005:
            return r, "not held" + (f" · index has {bw:.1f}%" if bw >= 0.05 else "")
        if gap < -0.1:
            return r, f"{(gap) * 100:+,.0f} bps under index"
        return "HOLD", f"already {(gap) * 100:+,.0f} bps vs index"
    if r in PL_NEG:
        if fw > 0.005:
            return r, f"holds {fw:.1f}% · {(gap) * 100:+,.0f} bps vs index"
        return "AVOID", "not held · already agrees with PL"
    if r == "HOLD":
        return "HOLD", f"holds {fw:.1f}%" if fw > 0.005 else "not held"
    return "", "not in PL coverage"


def fitting(core, co, pos, bb=None):
    """pos: {fund: (fund weight, benchmark weight)}. -> (funds whose mandate allows this stock, why the others do not)."""
    PR = D.mandates(core)
    funds, _ = M.split_sleeves({f: PR[f] for f in pos})
    t = D.tag_of(core, co, bb)
    res = {f: M.fit(PR[f], t, sum(pos[f]) > 0) for f in funds}
    why = [r for ok, r in res.values() if not ok]
    return [f for f, (ok, _) in res.items() if ok], max(dict.fromkeys(why), key=why.count, default="")


def ask_in(core, co, rating, pos, bb=None):
    """ask_for(), but only over the funds whose mandate allows the stock.
    -> dict(ask, pos, fw, bw, fits, why). With no such fund: DRIFT if they hold it, MANDATE if not, RESTRICTED if related."""
    fits, why = fitting(core, co, pos, bb)
    use = fits or list(pos)
    n = max(1, len(use))
    fw, bw = sum(pos[f][0] for f in use) / n, sum(pos[f][1] for f in use) / n
    if fits:
        ask, words = ask_for(rating, fw, bw)
        PR = D.mandates(core)
        room = [f for f in fits if M.limit(PR[f]) is None or pos[f][0] < M.limit(PR[f]) - .25]
        if ask in PL_POS and not room:
            ask, words = "HOLD", f"holds {fw:.1f}%, at the {M.MAX_STOCK:.0f}% limit for one stock"
        elif ask in PL_POS and bw > M.MAX_STOCK and all(M.limit(PR[f]) for f in fits):
            words += f" · may go up to {M.MAX_STOCK:.0f}%"
    else:
        ask = "RESTRICTED" if why.startswith("related party") else "DRIFT" if fw > 0.005 else "MANDATE"
        words = why
    return dict(ask=ask, pos=words, fw=fw, bw=bw, fits=fits, why=why)


def call_sheet(core, val, funds, end, override=D.MANDATE, sector_med=None):
    """One row per PL-covered stock: average weight across `funds`, their
    benchmarks' weight, PL rating/target, the ask, and the factual one-liner.
    Weights are averaged over the funds whose mandate allows the stock (`fits`); one no fund may own is never an ask.
    Also returns sector totals (his weight vs index)."""
    sector_med = sector_med or {}
    parts = []
    for f in funds:
        p = D.positions(core, f, end, override)
        if p.empty:
            continue
        parts.append(p[["Company", "fund_wt", "bench_wt", "Sector", "shares", "value"]].assign(Fund=f))
    n = len(parts)
    if n == 0:
        return pd.DataFrame(), pd.DataFrame()
    P = pd.concat(parts, ignore_index=True)
    agg = P.groupby("Company").agg(fund_wt=("fund_wt", "sum"), bench_wt=("bench_wt", "sum"),
                                   n_hold=("fund_wt", lambda s: int((s > 0).sum())), Sector=("Sector", "first"),
                                   shares=("shares", SH.total), value=("value", SH.total))
    agg[["fund_wt", "bench_wt"]] /= n
    secs = P.groupby("Sector")[["fund_wt", "bench_wt"]].sum() / n
    secs["gap"] = secs["fund_wt"] - secs["bench_wt"]
    secs["stocks"] = P[P["fund_wt"] > 0].groupby("Sector")["Company"].nunique().reindex(secs.index).fillna(0).astype(int)

    held = {}
    for f, c, a, b in zip(P["Fund"], P["Company"], P["fund_wt"], P["bench_wt"]):
        held.setdefault(c, {})[f] = (a, b)
    here = [p["Fund"].iloc[0] for p in parts]
    house_of = {b: c for c, b in D.company_bb(core).items()}
    rows = []
    for _, v in val.iterrows():
        co = house_of.get(v["BB code"], v["Company"])
        a = agg.loc[co] if co in agg.index else None
        sector = (a["Sector"] if a is not None and pd.notna(a["Sector"]) else
                  core["sector_all"].get(co) or v["pl_sector"] or "Other")
        x = ask_in(core, co, v["rating"], {f: held.get(co, {}).get(f, (0.0, 0.0)) for f in here}, v["BB code"])
        ask, pos, fw, bw = x["ask"], x["pos"], x["fw"], x["bw"]
        why, kind = D.why_line(v, sector_med.get(v["pl_sector"]))
        rows.append(dict(Company=co, bb=v["BB code"], Sector=sector, fund_wt=fw, bench_wt=bw, gap=fw - bw,
                         n_hold=int(a["n_hold"]) if a is not None else 0,
                         shares=a["shares"] if a is not None else 0.0, value=a["value"] if a is not None else 0.0,
                         in_book=a is not None, rating=str(v["rating"]).upper() if pd.notna(v["rating"]) else "",
                         upside=v["upside"], cmp=v["cmp"], tp=v["tp"], ask=ask, pos=pos, why=why, why_kind=kind,
                         fits=tuple(x["fits"]), n_fit=len(x["fits"]), n_funds=n))
    cs = pd.DataFrame(rows, columns=["Company", "bb", "Sector", "fund_wt", "bench_wt", "gap", "n_hold", "shares", "value", "in_book", "rating", "upside", "cmp", "tp", "ask", "pos",
                                     "why", "why_kind", "fits", "n_fit", "n_funds"])          # no PL sheet: no rows, but every page finds its columns
    cs["order"] = cs["ask"].map(ASK_ORDER).fillna(9)
    return cs, secs


# ─────────────────────────────────────────────────────────────────────────────
#  The five talking points: fixed f-strings over PL coverage + positions
# ─────────────────────────────────────────────────────────────────────────────
TP_LABELS = ["Rating & Target", "Valuation", "Quality", "Momentum", "Positioning & PL Model", "Latest PL report"]


def _num(v, key):
    try:
        x = v.get(key) if v is not None else None
        return float(x) if x is not None and pd.notna(x) else None
    except (TypeError, ValueError):
        return None


def positioning_point(pos):
    """pos: dict(who, plural, fw, bw, bench). The house, a manager or a fund."""
    if not pos:
        return "No position data for this name."
    who, bench = pos["who"], pos["bench"]
    are = "are" if pos.get("plural") else "is"
    fw, bw = float(pos.get("fw") or 0.0), float(pos.get("bw") or 0.0)
    gap = fw - bw
    if fw <= 0.005 and bw <= 0.005:
        return f"{who} {are} not holding it, and it is not in {bench}."
    if abs(gap) <= 0.1:
        return f"{who} {are} in line with {bench} on this name ({(gap) * 100:+,.0f} bps)."
    side = "Overweight" if gap > 0 else "Underweight"
    tail = " (not held)" if fw <= 0.005 else ""
    return f"{who} {are} {side} this name by {(abs(gap)) * 100:,.0f} bps vs {bench}{tail}."


FIN_SUBSECTORS = {"Banks", "Insurance", "Asset Management Companies", "NBFC", "NBFCs", "Housing Finance",
                  "Capital Markets", "Financial Services", "Financial Service", "Microfinance", "Exchanges", "Diversified Financials"}


def model_point(m):
    """The PL Model Portfolio half of Point 5. m: dict from the app, or None
    when no model has been parsed."""
    if m is None:
        return ""
    if not m.get("in_model"):
        return "Not in PL Model Portfolio (large-cap NIFTY 50 model)."
    pl, nf = m.get("pl_wt"), m.get("nifty_wt")
    if pl is None or pd.isna(pl):
        return "In the PL Model Portfolio; weight not shown in the PDF."
    nft = f"{nf:.1f}%" if nf is not None and pd.notna(nf) else "not in NIFTY 50"
    stance = m.get("stance") or ("Overweight" if nf is not None and pd.notna(nf) and pl > nf + .05 else
                                 "Underweight" if nf is not None and pd.notna(nf) and pl < nf - .05 else "Equal weight")
    return f"PL Model Portfolio {pl:.1f}% vs NIFTY 50 {nft} ({stance})."


def talking_points(v, sector_med=None, pos=None, report=None, yrs=None, model=None, asof=None):
    """'5 Things to Say on the Call', strictly from the PL sheet (v), the
    holdings (pos) and the PL model (model). Fixed f-strings only.

    yrs:    {column: 'FY26A' / 'FY27E'} detected from the sheet
    report: the newest saved PL report note (or None). When given, Point 1
            uses its rating and target, labelled with its date, and a sixth
            line quotes its headline verbatim.
    asof:   the PL sheet date (Timestamp)
    Returns [(label, text, has_data)]. A missing number says so."""
    sector_med, yrs = sector_med or {}, yrs or {}
    y = lambda c, d: yrs.get(c, d)
    out = []
    rating = str(v.get("rating")).strip().upper() if v is not None and pd.notna(v.get("rating")) else ""
    tp, up, cmp_ = _num(v, "tp"), _num(v, "upside"), _num(v, "cmp")
    r_rating = str((report or {}).get("rating") or "").strip().upper()
    r_tp, r_cmp = _num(report, "tp") if report else None, _num(report, "cmp") if report else None
    r_date = pd.to_datetime((report or {}).get("date"), errors="coerce")
    when = f"PL report of {r_date:%d %b %Y}" if pd.notna(r_date) else "latest PL report"
    if report and r_rating and r_tp is not None:
        base = r_cmp or cmp_
        bits = [f"PL {r_rating}", f"TP ₹{r_tp:,.0f}"]
        if base:
            bits.append(f"{(r_tp / base - 1) * 100:+.1f}% {'upside' if r_tp >= base else 'downside'}")
            bits.append(f"CMP ₹{base:,.0f}")
        out.append((" · ".join(bits) + f" (per the {when}).", True))
    elif rating and tp is not None:
        bits = [f"PL {rating}", f"TP ₹{tp:,.0f}"]
        if up is not None:
            bits.append(f"{up:+.1f}% {'upside' if up >= 0 else 'downside'}")
        bits.append(f"CMP ₹{cmp_:,.0f}" if cmp_ else "CMP not in PL coverage")
        out.append((" · ".join(bits) + ".", True))
    elif rating:
        out.append((f"PL {rating} · target price not in PL coverage.", True))
    else:
        out.append(("Not in PL coverage: no rating or target.", False))

    pe, pef = _num(v, "pe_trailing"), _num(v, "pe_current")
    sub = v.get("pl_sector") if v is not None else None
    med = sector_med.get(sub) if sub else None
    parts = []
    if pe is not None and pe > 0:
        m = (f" vs {sub} median {float(med):.1f}x" if med is not None and pd.notna(med) else
             " (no sub-sector median in PL coverage)")
        parts.append(f"Trailing P/E {pe:.1f}x ({y('pe_trailing', 'FY26A')}){m}")
    if pef is not None and pef > 0:
        parts.append(f"Forward P/E {pef:.1f}x ({y('pe_current', 'FY27E')})")
    elif pef is not None and pef < 0:
        parts.append(f"PL estimates a loss in {y('pe_current', 'FY27E')}, so no forward P/E")
    out.append((" · ".join(parts) + "." if parts else "P/E not in PL coverage.", bool(parts)))

    roe, roce, eps = _num(v, "roe_forward"), _num(v, "roce_forward"), _num(v, "eps_cagr")
    parts = []
    if roe is not None:
        parts.append(f"ROE {roe:.1f}% ({y('roe_forward', 'FY27E')})")
    # ROCE is not a measure for lenders, insurers or AMCs (the sheet carries
    # ~0-2% for them, which reads as an error beside their ROE): left out.
    if roce is not None and str(sub) not in FIN_SUBSECTORS:
        parts.append(f"ROCE {roce:.1f}% ({y('roce_forward', 'FY27E')})")
    if eps is not None:
        parts.append(f"EPS growth {eps:+.1f}% ({y('eps_cagr', 'FY27E')})")
    out.append((" · ".join(parts) + "." if parts else "ROE not in PL coverage.", bool(parts)))

    a1, r1 = _num(v, "abs_1m"), _num(v, "rel_1m")
    when_sheet = f"as of PL sheet of {asof:%d %b %Y}" if asof is not None else "per the PL sheet"
    if a1 is not None:
        rel = f" ({r1:+.1f}% vs market)" if r1 is not None else ""
        out.append((f"1M return {a1:+.1f}%{rel}, {when_sheet}.", True))
    else:
        out.append(("1-month return not in PL coverage.", False))

    mp = model_point(model)
    out.append(((positioning_point(pos) + (" " + mp if mp else "")).strip(), bool(pos)))
    head = str((report or {}).get("headline") or "").strip()
    if head:
        src = str(report.get("source") or "").strip()
        out.append((f"“{head}” ({when}{', ' + src if src else ''}).", True))
    return [(lab, t, ok) for lab, (t, ok) in zip(TP_LABELS, out)]


def the_ask(first, stock, v, fw, bw, bench):
    """THE ASK: one fixed sentence per case of ask_for(). Returns (ask, text).
    first = the manager's first name; bench = the benchmark in words."""
    rating = str(v.get("rating")).strip().upper() if v is not None and pd.notna(v.get("rating")) else ""
    up, tp = _num(v, "upside"), _num(v, "tp")
    fw = 0.0 if fw is None or pd.isna(fw) else float(fw)
    bw = 0.0 if bw is None or pd.isna(bw) else float(bw)
    gap = fw - bw
    if not rating:
        return "", f"No PL call on {stock}, so there's no ask."
    ask, _ = ask_for(rating, fw, bw)
    target = (f"given the {up:.1f}% upside to PL's ₹{tp:,.0f} target" if up is not None and tp is not None and up >= 0
              else f"given PL's {rating} call")
    if ask in PL_POS:
        if fw <= 0.005:
            return ask, (f"Ask {first} to build a position in {stock} {target}. "
                         f"{first} does not hold it; {bench} has {bw:.1f}%.")
        return ask, (f"Ask {first} to increase allocation in {stock} {target}. "
                     f"{first} is {(abs(gap)) * 100:,.0f} bps under {bench}.")
    if ask == "HOLD" and rating in PL_POS:
        return "HOLD", (f"{first} is already {(gap) * 100:+,.0f} bps vs {bench} on {stock}, and PL's {rating} backs that. "
                        "No ask: reinforce.")
    if ask in PL_NEG:
        move = (f"with {abs(up):.1f}% downside" if up is not None and up < 0
                else f"({up:+.1f}% to target)" if up is not None else "")
        return ask, f"Ask {first} to cut {stock}: PL rates it {rating} {move}, and {first} holds {fw:.1f}%.".replace("  ", " ")
    if ask == "AVOID":
        return "AVOID", f"{first} doesn't own {stock}, in line with PL's {rating}. No ask."
    return "HOLD", f"PL rates {stock} HOLD, so there's no ask."
