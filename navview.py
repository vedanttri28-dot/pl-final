"""The NAVs tab: how each manager's fund has gone up and down beside the managers who run the same type of fund elsewhere.

NAVs are AMFI's official month-end ones (scripts/navs.py): regular plan, growth option, after fees. Managers are the ones named in each
house's own disclosures, or in AMFI's scheme summary for a house whose holdings are not on file. Only full months are compared."""
from __future__ import annotations

import os
import re

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import provider_ctx as PC

import who as H
from ui import theme as T

HERE = os.path.dirname(os.path.abspath(__file__))
PQ, NAMES = os.path.join(HERE, "assets", "nav.pq"), os.path.join(HERE, "assets", "nav_schemes.csv")
SPANS = {"6M": 6, "1Y": 12, "3Y": 36, "5Y": 60, "10Y": 120, "Since start": None}
RIVALS = T.SERIES[1:6]                                                         # five at most: a sixth colour could be mistaken for another
FEW = 4                                                                        # fewer funds than this is not a race
TYPES = (("large & mid", "Large & Mid Cap"), ("elss", "ELSS"), ("balanced advantage", "Balanced Advantage"), ("dynamic asset", "Balanced Advantage"), ("multi asset", "Multi Asset"),
         ("child", "Children's"), ("retirement", "Retirement"), ("sectoral", "Thematic"), ("thematic", "Thematic"))


def key(s):
    """A fund's name with the spelling differences between AMFI's NAV file and the houses' own sheets taken out."""
    s = re.sub(r"\((?:former|erstwhile|previous|earlier|30 stocks)[^)]*\)?", " ", str(s), flags=re.I).lower().replace("&", " and ").replace("heathcare", "healthcare")
    s = re.sub(r"\bbalance advantage", "balanced advantage", s)
    s = re.sub(r"\badvt\b", "advantage", re.sub(r"\balloc\b", "allocation", s))
    s = re.sub(r"\b(fund|scheme|plan|the|jm|trustmf|and)\b", " ", s)
    return re.sub(r"[^a-z0-9]", "", s)


def kind(t):
    t = str(t).strip()
    return next((v for k, v in TYPES if k in t.lower()), t)


def tidy(w):
    """NAVs by month (rows) and scheme (columns). A unit split is not a fall: where a fund drops 28 points more than the middle fund in a month, its line starts after it."""
    ch = w.pct_change(fill_method=None)
    odd = ch.sub(ch.median(axis=1), axis=0) < -.28
    for c in odd.columns[odd.any()]:
        w.loc[w.index < odd.index[odd[c]][-1], c] = np.nan
    return w


@PC.shared(show_spinner="Reading every fund's NAV…", max_entries=1)
def _load(stamp):
    n = pd.read_parquet(PQ)
    last = n.groupby("month")["date"].max()
    full = [m for m, d in last.items() if (pd.Period(m).end_time.normalize() - pd.Timestamp(d)).days <= 5 and d < str(pd.Timestamp.now().date())]
    w = tidy(n[n["month"].isin(full)].pivot(index="month", columns="code", values="nav").sort_index().astype("float64"))
    s = pd.read_csv(NAMES).dropna(subset=["house"])
    s["k"], s["type"] = [key(f) for f in s["fund"]], [kind(t) for t in s["type"]]
    p = H.perf()
    p = p.assign(k=[key(f) for f in p["Fund"]]).drop_duplicates(["house", "k"])[["house", "k", "Fund", "FM", "Mandate", "aum_cr"]]
    d = s.merge(p, on=["house", "k"], how="left")
    import benchmarks as B
    a = B.performance().dropna(subset=["house"])
    d["aum_cr"] = d["aum_cr"].fillna(pd.Series(a.assign(k=[key(f) for f in a["fund"]]).drop_duplicates(["house", "k"]).set_index(["house", "k"])["aum_cr"].reindex(
        pd.MultiIndex.from_frame(d[["house", "k"]])).values, index=d.index))
    ros = {}
    for h in d["house"].unique():
        f = os.path.join(HERE, "data", h, "amfi_roster.csv")
        if os.path.exists(f):
            r = pd.read_csv(f, encoding="utf-8-sig")
            from providers.amc_registry import AMCS
            pre = (AMCS.get(h, {}).get("prefix") or "").split("|")[0].lower()
            ros.update({(h, key(re.sub(rf"^{re.escape(pre)}\s*", "", x.lower()))): m for x, m in zip(r["Fund"], r["Managers"].fillna(""))})
    d["FM"] = [m if isinstance(m, str) and m not in ("nan", "manager not read", "") else ros.get((h, k)) or "" for h, k, m in zip(d["house"], d["k"], d["FM"])]
    import mandates as M
    theme = [" + ".join(M.theme_of(x)[0]) for x in d["scheme"]]
    d["type"] = [(m if isinstance(m, str) and m.startswith("Thematic") else f"Thematic · {t}" if t else "Thematic · Theme not identified") if k == "Thematic" else k
                 for k, m, t in zip(d["type"], d["Mandate"], theme)]
    from providers.amc_registry import AMCS
    import provider_ctx as PC
    d["House"] = [(PC.PROVIDERS.get(h) or {}).get("short") or (AMCS.get(h) or {}).get("short") or h for h in d["house"]]
    d["Fund"] = d["Fund"].fillna(d["fund"].str.replace(r"\s*\((?:former|erstwhile)[^)]*\)?", "", case=False, regex=True).str.strip(" -."))
    d["held"] = d["Mandate"].notna()
    d["who"] = [f"{m or 'Manager not named'} · {h}" for m, h in zip(d["FM"], d["House"])]
    d = d[d["code"].isin(w.columns)].drop_duplicates("code").set_index("code")
    return d, w[d.index]


def load():
    if not (os.path.exists(PQ) and os.path.exists(NAMES)):
        return pd.DataFrame(), pd.DataFrame()
    return _load((os.path.getmtime(PQ), H._stamp("ratings.csv")))


def returns(w, months):
    """% over the last `months` full months, a year where it is longer than one; blank for a fund that is younger."""
    if len(w) <= months:
        return pd.Series(np.nan, index=w.columns)
    g = w.iloc[-1] / w.iloc[-1 - months]
    return (g ** (12 / months if months > 12 else 1) - 1) * 100


def day(m):
    return pd.Period(m).end_time.normalize()


def label(d, c):
    return f"{d.at[c, 'FM'] or 'Manager not named'} ({d.at[c, 'House']})"


def short_name(d, c):
    m = (d.at[c, "FM"] or "").split(" & ")
    return f"{m[0]}{f' +{len(m) - 1}' if len(m) > 1 else ''}, {d.at[c, 'House']}" if m[0] else d.at[c, "House"]


def race(d, w, me, rivals, months):
    """What Rs 100 in each fund became: every line starts at 100 on the same day, so a fund younger than that has none."""
    x = w.iloc[-1 - months:] if months else w[w[me].first_valid_index():]
    ok = [c for c in x.columns if pd.notna(x[c].iloc[0])]
    g = x[ok] / x[ok].iloc[0] * 100
    t = [day(m) for m in g.index]
    fig = go.Figure()
    rest = [c for c in ok if c != me and c not in rivals]
    if rest:                                                                   # everybody else, one faint trace
        xs, ys = [], []
        for c in rest:
            xs += [*t, None]
            ys += [*g[c], None]
        fig.add_scatter(x=xs, y=ys, mode="lines", line=dict(color="rgba(31,27,22,.13)", width=1), hoverinfo="skip", name=f"{len(rest)} other funds of this type")
    fig.add_scatter(x=t, y=g.median(axis=1), mode="lines", name="The middle fund", line=dict(color=T.DIM, width=2, dash="dot"), hovertemplate="The middle fund  ₹%{y:,.0f}<extra></extra>")
    for c in [r for r in rivals if r in ok] + [me]:
        mine = c == me
        fig.add_scatter(x=t, y=g[c], mode="lines", name=label(d, c), line=dict(color=T.NAVY if mine else RIVALS[rivals.index(c)], width=3.6 if mine else 2),
                        hovertemplate=f"{H._esc(short_name(d, c))}  ₹%{{y:,.0f}}<extra></extra>")
    T.polish(fig, height=470)
    fig.update_layout(hovermode="x unified", margin=dict(r=12, t=20), legend=dict(y=-.12, yanchor="top", x=0))
    fig.update_yaxes(title="₹100 became", tickprefix="₹")
    end = g[me].iloc[-1]
    fig.add_annotation(x=t[-1], y=end, text=f"<b>₹{end:,.0f}</b>", showarrow=False, xanchor="right", yshift=14, font=dict(color=T.INK, size=13))
    return fig


def updown(w, me, peers, months):
    """Each month's move beside the middle fund's: a bar for the manager, a marker for the middle."""
    n = min(months or 60, 60)
    ch = w.pct_change(fill_method=None).iloc[-n:] * 100
    ch = ch[ch[me].notna()]
    mid = ch[peers].median(axis=1)
    t = [day(m) for m in ch.index]
    fig = go.Figure(go.Bar(x=t, y=ch[me], name="This fund", marker=dict(color=[T.GREEN if v >= 0 else T.RED for v in ch[me]], cornerradius=3),
                           customdata=np.c_[mid, ch[me] - mid], hovertemplate="%{x|%b %Y}<br>this fund %{y:+.1f}%<br>the middle fund %{customdata[0]:+.1f}%<br>gap %{customdata[1]:+.1f} pp<extra></extra>"))
    fig.add_scatter(x=t, y=mid, mode="markers", name="The middle fund of its type", marker=dict(symbol="line-ew", size=max(7, min(22, 520 // max(len(t), 1))), line=dict(color=T.INK, width=2)), hoverinfo="skip")
    T.zero_line(T.polish(fig, height=300), "y")
    fig.update_yaxes(ticksuffix="%")
    fig.update_layout(showlegend=False, bargap=.25)
    return fig, int((ch[me] > mid).sum()), len(ch)


def ladder(d, r, me, key_):
    """Every manager of the type, best first."""
    r = r.sort_values(ascending=False)
    mid = r.median()
    fig = go.Figure(go.Bar(y=[f"{short_name(d, c)}  ·  {d.at[c, 'Fund'][:34]}" for c in r.index], x=r.values, orientation="h", customdata=list(r.index),
                           marker=dict(color=[T.NAVY if c == me else "#C9C1B4" for c in r.index], cornerradius=3), text=[f"{v:+.1f}%" for v in r], textposition="outside", cliponaxis=False,
                           textfont=dict(size=11, color=T.INK), hovertext=[f"<b>{H._esc(d.at[c, 'FM'] or 'Manager not named')}</b><br>{H._esc(d.at[c, 'scheme'])}<br>{v:+.1f}%" for c, v in r.items()], hoverinfo="text"))
    lo, hi = min(r.min(), 0), max(r.max(), 0)
    T.polish(fig, height=60 + 24 * len(r), legend=False)
    fig.update_xaxes(showticklabels=False, showgrid=False, range=[lo - (hi - lo) * .12 if lo < 0 else 0, hi + (hi - lo) * .14])
    fig.update_yaxes(autorange="reversed", showgrid=False, tickfont=dict(size=11, color=T.INK))
    fig.add_vline(x=mid, line=dict(color=T.DIM, width=1.5, dash="dot"), annotation_text=f"middle {mid:+.1f}%", annotation_position="top", annotation_font=dict(size=11, color=T.MUTED))
    st.plotly_chart(fig, width="stretch", key=key_, config=T.PLOT_CONFIG)


def page():
    d, w = load()
    if d.empty:
        st.info("The NAV file is not here yet: run scripts/navs.py once.")
        return
    upto = day(w.index[-1])
    H.head("Every manager's NAV beside the managers they compete with", f"official NAVs from AMFI, after fees, to {upto:%d %b %Y} · regular plan, growth option")
    people = sorted({m for x in d["FM"] for m in x.split(" & ") if m})
    a, b, c = st.columns([2.2, 2.6, 2.2], vertical_alignment="bottom")
    man = a.selectbox("Fund manager", people, index=None, key="nv_man", placeholder=f"Any of {len(people)} managers…")
    pool = d[[man in x.split(" & ") for x in d["FM"]]] if man else d
    pool = pool.sort_values("aum_cr", ascending=False)
    me = b.selectbox("Fund", list(pool.index), key=f"nv_fund_{man}", format_func=lambda i: f"{d.at[i, 'Fund']} · {d.at[i, 'House']}")
    span = c.segmented_control("Over", list(SPANS), default="1Y", key="nv_span") or "1Y"
    months = SPANS[span]
    t = d.at[me, "type"]
    peers = [i for i in d.index[d["type"] == t]]
    age = int(w[me].notna().sum()) - 1
    if age < 2:
        st.info("This fund is too new: it needs at least two full months of NAVs.")
        return
    if months and age < months:
        H.html(f'<p class="mu">This fund has only {age} full months of NAVs, so they are all shown.</p>')
        months = age
    n = months or age
    r = returns(w[peers], n).dropna()
    big = [i for i in d.loc[r.index].sort_values("aum_cr", ascending=False).index if i != me]
    rivals = st.multiselect(f"Competing managers: {t} funds of other houses", big, default=big[:4], max_selections=len(RIVALS), key=f"nv_riv_{me}_{n}", format_func=lambda i: f"{label(d, i)} · {d.at[i, 'Fund']}",
                            help="The biggest four to begin with. Pick up to five.")
    rank = int(r.rank(ascending=False, method="min")[me])
    ayear = " a year" if n > 12 else ""
    fig, won, seen = updown(w, me, list(r.index), n)
    H.stat([(short_name(d, me), f"{r[me]:+.1f}%", f"{d.at[me, 'Fund']}{',' if ayear else ''}{ayear}", "up" if r[me] > 0 else "dn"),
            ("The middle fund", f"{r.median():+.1f}%", f"of {len(r)} {t} funds{ayear}", ""),
            ("Place", f"{rank} of {len(r)}", "best first", "up" if rank <= len(r) / 2 else "dn"),
            ("Months ahead", f"{won} of {seen}", "beat the middle fund that month", "up" if won > seen / 2 else "dn")])
    if len(r) < FEW:
        H.html(f'<p class="mu">Only {len(r)} funds of this type have been running that long, so the place says little.</p>')
    if t.endswith("Theme not identified"):
        H.html('<p class="mu">This fund\'s theme can\'t be read from its name, so the funds beside it may invest in something quite different.</p>')
    H.head("What ₹100 became", f"{day(w.index[-1 - n]):%d %b %Y} to {upto:%d %b %Y} · navy is the chosen fund, faint lines are the rest of its type")
    st.plotly_chart(race(d, w[peers], me, rivals, n), width="stretch", key="nv_race", config=T.PLOT_CONFIG)
    H.head("Up and down, month by month", "bars are this fund, the black dash is the middle fund of its type" + (" · the last five years" if n > 60 else ""))
    st.plotly_chart(fig, width="stretch", key="nv_updown", config=T.PLOT_CONFIG)
    H.head(f"All {len(r)} managers of {t} funds", f"{span if n == SPANS.get(span) else f'{n} months'}{', a year' if ayear else ''}, best first")
    with st.container(height=min(620, 90 + 24 * len(r)), border=False):
        ladder(d, r, me, "nv_ladder")
    every(d, w)


def every(d, w):
    H.head("Every manager and fund", "sort by any heading · place is among funds of the same type over a year · blank means the fund is younger")
    x = d.copy()
    for lab, m in (("1M", 1), ("3M", 3), ("6M", 6), ("1Y", 12), ("3Y", 36), ("5Y", 60), ("10Y", 120)):
        x[lab] = returns(w, m).reindex(x.index).round(1)
    x["place"] = x.groupby("type")["1Y"].rank(ascending=False, method="min")
    x["of"] = x.groupby("type")["1Y"].transform("count")
    x["pl"] = [f"{int(p)} of {int(o)}" if p == p else "" for p, o in zip(x["place"], x["of"])]
    x["nav"] = w.ffill(limit=1).iloc[-1].reindex(x.index)
    two = w.iloc[-25:]
    x["line"] = [[round(float(v), 1) for v in (s / s.iloc[0] * 100)] if len(s) else [] for s in (two[c].dropna() for c in x.index)]
    q = st.columns([2, 3])
    ty = q[0].selectbox("Type of fund", ["Every type", *sorted(x["type"].unique())], key="nv_type")
    find = q[1].text_input("Find a manager, house or fund", key="nv_find", placeholder="Type part of a name…").strip().lower()
    x = x[(x["type"] == ty) | (ty == "Every type")]
    x = x[(x["FM"] + " " + x["House"] + " " + x["Fund"]).str.lower().str.contains(find, regex=False)] if find else x
    x = x.sort_values("aum_cr", ascending=False)
    pct = st.column_config.NumberColumn(format="%+.1f%%")
    st.dataframe(x[["FM", "House", "Fund", "type", "line", "1M", "3M", "6M", "1Y", "pl", "3Y", "5Y", "10Y", "nav", "aum_cr"]].rename(
        columns={"FM": "Manager", "type": "Type", "line": "Last 2 years", "pl": "Place, 1Y", "nav": "NAV", "aum_cr": "AUM"}), hide_index=True, width="stretch", height=520, key="nv_all",
        column_config={**{k: pct for k in ("1M", "3M", "6M", "1Y", "3Y", "5Y", "10Y")}, "Last 2 years": st.column_config.LineChartColumn(), "NAV": st.column_config.NumberColumn(format="₹%.2f"),
                       "AUM": H.CR})
    H.html('<p class="mu">Managers are the ones running each fund now; an older NAV may be the work of whoever ran it before. 3Y, 5Y and 10Y are per year. Insurance and pension funds are not here: AMFI covers mutual funds only.</p>')
