"""The home page's "News impact": a headline, which way it moves each rated stock, and the funds that hold it.

newsrules.py says what a headline is about and which way. assets/news_links.csv (scripts/export_research.py) says which stocks feel it, why, and what
that rests on: a filed figure, a reading of the company's filings, or a rule of thumb for its sector. Only stocks with a house rating are listed, and the
rating and target are the house's: nothing here changes them or adds a view."""
from __future__ import annotations

import os

import pandas as pd
import streamlit as st

import provider_ctx as PC

import newsrules as R
import season as S
import webdata as W
import who as H
from signals import short

LINKS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "news_links.csv")


@PC.shared(show_spinner=False, max_entries=1)
def _links(mtime):
    return pd.read_csv(LINKS, keep_default_na=False)


def links():
    return _links(os.path.getmtime(LINKS)) if os.path.exists(LINKS) else pd.DataFrame(columns=["symbol", "subject", "side", "why", "rests", "url", "page"])


def subjects(items, known):
    """{subject: [(headline, way)]} newest first, for the subjects in known. One headline can be about more than one."""
    out = {}
    for it in items:
        t = W.clean_title(it)
        if R.HIDE.search(it.get("title", "")):
            continue
        for k, m in R.about(t):
            if k in known and all(t.lower() != h["title"].lower() for h, _ in out.get(k, ())):
                out.setdefault(k, []).append(({**it, "title": t, "pub": W.publisher(it)}, R.way(k, t, m)))
    return out


def stocks(k, side, d, c, sym, ln):
    """Rated stocks that feel subject k, best helped first when it moves to side (+1 or -1), with who holds them."""
    name = {S.norm(s): n for n, s in sym.items()}
    x = ln[ln["subject"] == k].assign(Company=lambda t: t["symbol"].map(lambda s: name.get(S.norm(s)))).dropna(subset=["Company"])
    held = d[d["w"] > 0].groupby("Company").agg(BB=("BB", "first"), funds=("Fund", "size"), houses=("house", "nunique"), cr=("held_cr", "sum"))
    x = x.join(held, on="Company")
    x = x[x["BB"].isin(c.index)].drop_duplicates("Company")
    x["effect"] = ["Helped" if v * side > 0 else "Hurt" for v in x["side"]]
    x["rating"], x["tp"], x["upside"] = (x["BB"].map(c[q]) for q in ("rating", "tp", "upside"))
    x["who"] = x["Company"].map(S.holders(d, x["Company"]))
    return x.sort_values(["effect", "cr"], ascending=[True, False]).reset_index(drop=True)


def page():
    d, c, ln = H.books(), H.calls(), links()
    H.head("What the news moves", "today's macro headlines, the rated stocks each one touches, and the funds holding them")
    if d.empty or c.empty or ln.empty:
        H.html('<p class="mu">This page needs the house ratings, and none are loaded here.</p>')
        return
    items, _ = W.all_headlines(tuple(W.load_feeds()))
    by, sym = subjects(items or [], set(ln["subject"])), S.symbols()
    by = {k: v for k, v in by.items() if len(stocks(k, 1, d, c, sym, ln))}
    if not by:
        H.html('<p class="mu">' + ("No headline of the last three days is about anything these stocks are tied to." if items else "Headlines are still loading. Open this again in a few seconds.") + "</p>")
        return
    ks = sorted(by, key=lambda k: -len(by[k]))
    k = st.pills("Subject", ks, default=ks[0], key="im_k", format_func=lambda k: f"{R.S[k][1]} ({len(by.get(k, ()))})", label_visibility="collapsed") or ks[0]
    said = next((w for _, w in by[k] if w), 0)
    H.html('<div class="nw">' + "".join(
        f'<a href="{H._esc(it.get("link", "#"))}" target="_blank" rel="noopener"><span class="tg">{H._esc(R.S[k][7 if w > 0 else 8]) if w else "no clear direction"}</span>{H._esc(it["title"])}'
        f'<span class="w">{H._esc(it["pub"])}{f" · {it["ts"]:%d %b, %H:%M}" if it.get("ts") else ""}</span></a>' for it, w in by[k][:5]) + "</div>")
    up, down = (f"If {R.S[k][i]}" if R.S[k][i] else f"If {R.S[k][1]} {w}" for i, w in ((7, "improves"), (8, "worsens")))
    pick = st.segmented_control("Direction", [up, down], default=down if said < 0 else up, key=f"im_way_{k}_{said}", label_visibility="collapsed") or (down if said < 0 else up)
    t = stocks(k, 1 if pick == up else -1, d, c, sym, ln)
    n = (t["effect"] == "Helped").sum()
    H.head(f"{pick}: {n} rated {'stock' if n == 1 else 'stocks'} helped, {len(t) - n} hurt", ("the newest headline with a direction says so" if said else "no headline settles the direction, so choose one") + " · click a stock for every fund's position")
    r = S._pick(t.assign(Stock=t["Company"].map(short)), f"im_t_{k}_{pick}",
                {"Stock": "Stock", "effect": "Effect", "rating": "House rating", "tp": "House target", "upside": "Upside", "why": "Why", "rests": "Rests on", "funds": "Funds holding", "cr": "Held", "who": "Biggest holders", "url": "Filing"},
                {"House target": H.num(format="₹%,.0f"), "Upside": H.num(format="%+.0f%%"), "Held": H.CR, "Why": st.column_config.Column(width=280), "Biggest holders": st.column_config.Column(width=300),
                 "Filing": st.column_config.LinkColumn(display_text="Open")})
    H.html('<p class="mu wh-n">The effect is the usual direction, not a forecast, and says nothing about size. "Filed figure" comes from the company\'s own report; "Rule of thumb" is how its sector normally reacts and has not been tested. '
           "A headline is sorted by fixed words. Ratings and targets are the house's own and do not change with the news.</p>")
    if r is not None:
        H.head(f"{short(r['Company'])}, every fund's position")
        H.one_stock(d, c, r["Company"], by="House")
