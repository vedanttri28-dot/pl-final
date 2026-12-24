"""My calls: who was called, about what, what they said, and what their funds then did with the stock.

The log names clients' managers, so it is private: assets/call_log.csv is gitignored, datastore.save_private never sends it to a
repository anyone can read, and on the web the page stays shut until the app has a DESK_PASSWORD secret.

The result is read from each house's own month-end portfolios (data/<house>/ratings_trades.csv.gz, written by scripts/mandates.py): trades net
of price moves, in the funds that manager runs. A month-end book cannot say on which day a trade was done, so a trade in the month
of the call may have come before it, and none of this proves the call caused it."""
from __future__ import annotations

import os
import threading

import pandas as pd
import streamlit as st

import datastore as DS
import mandates as M
import provider_ctx as PC
import who as H
from signals import short

HERE = os.path.dirname(os.path.abspath(__file__))
REL = "assets/call_log.csv"
COLS = ["id", "date", "house", "manager", "company", "bb", "ask", "said", "note"]
ASKS = {"Buy more": 1, "Cut": -1}
SAID = ["Will act", "Interested", "Wants more", "Not now", "No", "No answer"]
_LOCK = threading.Lock()     # two people saving at once: one after the other
MONTHS = 3                   # a call is followed for the first three month-ends after it
LIVE = HERE.replace(os.sep, "/").startswith("/mount/")          # Streamlit's servers, where anyone with the link can open the app


# ── the log ──────────────────────────────────────────────────────────────────
def load():
    p = os.path.join(HERE, REL)
    d = pd.read_csv(p, dtype=str, keep_default_na=False) if os.path.exists(p) else pd.DataFrame(columns=COLS)
    return d.reindex(columns=COLS, fill_value="")


def _write(d, what):
    return DS.save_private(REL, d.to_csv(index=False), f"call log: {what}")            # no names in the commit message


def add(row):
    with _LOCK:
        return _add(row)


def _add(row):
    d = load()
    row = {k: str(row.get(k) or "").strip() for k in COLS}
    row["id"] = pd.Timestamp.now(tz="Asia/Kolkata").strftime("%Y%m%d%H%M%S%f")
    same = (d[["date", "house", "manager", "company", "ask"]] == pd.Series(row)[["date", "house", "manager", "company", "ask"]]).all(axis=1)
    return _write(pd.concat([d[~same], pd.DataFrame([row])], ignore_index=True), "one call")   # the same call typed again corrects it


def delete(ids):
    with _LOCK:
        d = load()
        return _write(d[~d["id"].isin(set(ids))], "deleted")


# ── what they did ────────────────────────────────────────────────────────────
@st.cache_data(show_spinner=False, max_entries=2)
def _trades(stamp):
    d = pd.concat([pd.read_csv(M.path(h, "ratings_trades.csv.gz")).assign(house=h) for h, _ in stamp], ignore_index=True)
    return d.assign(d1=pd.to_datetime(d["d1"]))


def trades():
    s = H._stamp("ratings_trades.csv.gz")
    return _trades(s) if s else pd.DataFrame(columns=["Fund", "d1", "Company", "trade_pp", "house"])


def names(fm):
    return [n.strip() for n in str(fm).split(" & ")]


def month_ends(tr):
    """{house: its month-ends on file}. Every trade counts, not only those in the stock called about: a month without a trade is still read."""
    return {h: sorted(g.unique()) for h, g in tr.groupby("house")["d1"]}


def outcome(call, books, tr, ends=None):
    """(status, net ₹ cr, month-ends read) for one logged call. status: waiting | did | against | nothing."""
    ends = [d for d in (month_ends(tr) if ends is None else ends).get(call["house"], []) if d >= pd.Timestamp(call["date"])][:MONTHS]
    if not ends:
        return "waiting", 0.0, []
    b = books[books["house"] == call["house"]]
    mine = b[b["FM"].map(lambda f: call["manager"] in names(f)).astype(bool)].drop_duplicates("Fund").set_index("Fund")["aum"]
    t = tr[(tr["Company"] == call["company"]) & (tr["house"] == call["house"]) & tr["Fund"].isin(mine.index) & tr["d1"].isin(ends)]
    net = float((t["trade_pp"].astype(float) * t["Fund"].map(mine).astype(float)).sum() / 100)
    way = (net or float(t["trade_pp"].sum())) * ASKS.get(call["ask"], 0)              # a fund whose size is unknown still bought or sold
    return ("did" if way > 0 else "against" if way < 0 else "nothing"), net, ends


def results(log, books, tr):
    ends, books, tr = month_ends(tr), books.drop_duplicates(["house", "Fund"]), tr[tr["Company"].isin(set(log["company"]))]
    r = [outcome(c, books, tr, ends) for c in log.to_dict("records")]
    return log.assign(status=[x[0] for x in r], net=[x[1] for x in r], ends=[x[2] for x in r])


def by_manager(r):
    """Per manager: calls made, calls old enough to judge, and how many of those they acted on."""
    g = r.assign(judged=r["status"] != "waiting", did=r["status"] == "did").groupby(["house", "manager"], as_index=False)
    return g.agg(calls=("id", "size"), judged=("judged", "sum"), did=("did", "sum"), last=("date", "max")).sort_values(["did", "calls"], ascending=False)


def early(r, big):
    """A block or bulk deal by that house in that stock since the call, before the holdings are out: '' or what it was."""
    b = [x for x in big if x["house"] == r["house"] and x["Company"] == r["company"] and x["date"] >= pd.Timestamp(r["date"])]
    net = sum(x["cr"] for x in b)
    return f"{'bought' if net > 0 else 'sold'} ₹{abs(net):,.0f} cr in a block on {max(x['date'] for x in b):%d %b}; " if abs(net) >= .5 else ""


def tell(r):
    """The result of one call in plain words."""
    if r["status"] == "waiting":
        return f"waiting for {pd.Timestamp(r['date']):%B}'s holdings"
    when = " and ".join(f"{d:%b}" for d in r["ends"][-2:]) if len(r["ends"]) < 3 else "three months"
    if r["status"] == "nothing":
        return f"no trade in {when}"
    bought = (r["status"] == "did") == (r["ask"] == "Buy more")
    size = f"₹{abs(r['net']):,.0f} cr" if abs(r["net"]) >= .5 else "a little"
    return f"{'bought' if bought else 'sold'} {size} in {when}"


# ── page ─────────────────────────────────────────────────────────────────────
def gate():
    """True when the log may be shown. On this computer always; on the web only with the password."""
    if not LIVE:
        return True
    pw = DS._secret("DESK_PASSWORD")
    if not pw:
        H.head("My calls", "closed on the web")
        st.info("This page holds client names, so it does not open on the web app yet. It works on your own computer. To use it here: set up the private "
                "vault (vault.py), then add DESK_PASSWORD to the app's secrets in Streamlit.")
        return False
    import vault as V
    if V.why_not():
        H.head("My calls", "closed for now")
        st.error(f"Calls cannot be stored safely right now, so this page is shut rather than lose one: {V.why_not()}.")
        return False
    if st.session_state.get("desk_open"):
        return True
    H.head("My calls", "private")
    got = st.text_input("Password", type="password", key="cl_pw")
    if got:
        import editor
        say = editor.enter(got)
        if st.session_state.get("desk_open"):
            st.rerun()
        st.error(say or "This page needs the owner's password, not an editor's code.")
    return False


def _save():
    s = st.session_state
    out = add(dict(date=s["cl_date"], house=s["cl_house"], manager=s["cl_fm"], company=s["cl_co"], bb=s.get("_cl_bb"), ask=s["cl_ask"],
                   said=s["cl_said"], note=s.get("cl_note")))
    s["_cl_msg"] = out
    s["cl_co"], s["cl_note"] = None, ""


def form(d, c):
    H.head("Log a call", "the dashboard then watches what their funds do")
    st.session_state.setdefault("cl_ask", "Buy more")
    st.session_state.setdefault("cl_said", "Interested")
    a = st.columns([1, 1.3, 1.3], vertical_alignment="bottom")
    sizes = d.drop_duplicates(["house", "Fund"]).groupby("house")["aum"].sum().sort_values(ascending=False)
    house = a[0].selectbox("Fund house", list(sizes.index), index=None, key="cl_house", format_func=lambda h: PC.PROVIDERS[h]["name"], placeholder="Which house?")
    g = d[d["house"] == house]
    who = sorted({n for f in g["FM"].unique() for n in names(f)} - {"manager not read"})
    fm = a[1].selectbox("Who you spoke to", who, index=None, key="cl_fm", placeholder="Fund manager", disabled=not house)
    mine = g[g["FM"].map(lambda f: fm in names(f)).astype(bool)] if fm else g.iloc[:0]
    best = H.best_calls(mine, c)["Company"].drop_duplicates().head(12).tolist() if len(mine) else []
    rest = [x for x in d.groupby("Company")["held_cr"].sum().sort_values(ascending=False).index if x not in set(best)]
    code = d.dropna(subset=["BB"]).drop_duplicates("Company").set_index("Company")["BB"]
    co = a[2].selectbox("Stock", best + rest, index=None, key="cl_co", placeholder="PL's best calls for them come first", disabled=not fm,
                        format_func=lambda x: short(x) + (f" · PL {c['rating'][code[x]]}" if code.get(x) in c.index else ""))
    if co:
        bb, x = code.get(co), mine[mine["Company"] == co]
        st.session_state["_cl_bb"] = bb
        pl = f"PL says <b>{c['rating'][bb]}</b>, target ₹{c['tp'][bb]:,.0f} ({c['upside'][bb]:+.0f}%). " if bb in c.index else "PL does not cover it. "
        has = f"Their funds hold ₹{x['held_cr'].sum():,.0f} cr; matching their benchmarks would be ₹{(x['b'] * x['aum'] / 100).sum():,.0f} cr." if len(x) else "None of their funds holds it and it is in none of their benchmarks."
        H.html(f'<p class="mu wh-n">{pl}{has}</p>')
    b = st.columns([1, 2.4, 1], vertical_alignment="bottom")
    b[0].segmented_control("You asked them to", list(ASKS), key="cl_ask", required=True)
    b[1].segmented_control("They said", SAID, key="cl_said", required=True)
    b[2].date_input("Date", value="today", max_value="today", key="cl_date", format="DD/MM/YYYY")
    e = st.columns([3.4, 1], vertical_alignment="bottom")
    e[0].text_input("Note (optional)", key="cl_note", placeholder="What they want next, or why not")
    e[1].button("Save call", type="primary", width="stretch", on_click=_save, disabled=not (house and fm and co), key="cl_save")
    for lvl, t in st.session_state.pop("_cl_msg", []):
        {"ok": st.success, "err": st.error}.get(lvl, st.warning)(t)


def page():
    if not gate():
        return
    d, c = H.books(), H.calls()
    if d.empty:
        return
    form(d, c)
    log = load()
    if log.empty:
        H.html('<p class="mu wh-n">Nothing logged yet. Once a month\'s holdings are in, each call shows whether that manager\'s funds bought, sold or did nothing.</p>')
        return
    r = results(log, d, trades()).sort_values(["date", "id"], ascending=False).reset_index(drop=True)
    import deals
    g = deals.read(d)[0]
    big = g[g["house"].notna() & g["Company"].notna()][["house", "Company", "date", "cr"]].to_dict("records")
    n = r["status"].value_counts()
    judged = len(r) - n.get("waiting", 0)
    H.head("What happened next", f"their funds' trades in the first {MONTHS} month-ends after the call, price moves taken out")
    H.stat([("Calls", len(r), H.many(r["manager"].nunique(), "manager"), ""), ("Waiting", n.get("waiting", 0), "holdings not out yet", ""),
            ("They did it", n.get("did", 0), f"of {judged} with holdings in", "up"), ("Did the opposite", n.get("against", 0), "worth asking why", "dn"),
            ("No trade", n.get("nothing", 0), "call again?", "")])
    t = r.assign(Date=pd.to_datetime(r["date"]), House=r["house"].map(lambda h: PC.PROVIDERS.get(h, {}).get("short") or PC.PROVIDERS.get(h, {}).get("name", h)),
                 Stock=r["company"].map(short), Result=[early(x, big) * (x["status"] == "waiting") + tell(x) for x in r.to_dict("records")], mark=r["status"].map({"did": "✔", "against": "✖", "nothing": "–", "waiting": "…"}))
    ev = st.dataframe(t[["mark", "Date", "House", "manager", "Stock", "ask", "said", "Result", "note"]]
                      .rename(columns={"mark": " ", "manager": "Manager", "ask": "You asked", "said": "They said", "Result": "Since then", "note": "Note"}),
                      hide_index=True, width="stretch", key="cl_table", on_select="rerun", selection_mode="multi-row", height=min(560, 38 + 35 * len(t)),
                      column_config={"Date": st.column_config.DateColumn(format="D MMM"), "Since then": st.column_config.Column(width=230)})
    x = st.columns([1, 1, 3])
    x[0].download_button("Download the log", log.to_csv(index=False).encode("utf-8-sig"), "my_calls.csv", key="cl_dl", width="stretch")
    sel = [r["id"][i] for i in ev["selection"]["rows"] if i < len(r)]
    if sel:
        x[1].button(f"Delete {H.many(len(sel), 'call')}", key="cl_del", width="stretch", on_click=delete, args=(sel,))
    H.html('<p class="mu wh-n">Portfolios are month-end pictures: a trade in the month of your call may have come before it, and a fund can buy for its own reasons. '
           'Read this over many calls, not one.</p>')
    m = by_manager(r)
    if (m["judged"] > 0).any():
        H.head("Who acts on your calls", "only calls old enough to have holdings after them")
        m = m[m["judged"] > 0]
        st.dataframe(m.assign(House=m["house"].map(lambda h: PC.PROVIDERS.get(h, {}).get("short") or h), rate=(100 * m["did"] / m["judged"]).where(m["judged"] >= 5), last=pd.to_datetime(m["last"]))
                     [["manager", "House", "calls", "judged", "did", "rate", "last"]]
                     .rename(columns={"manager": "Manager", "calls": "Calls", "judged": "Can be judged", "did": "Acted on", "rate": "Hit rate", "last": "Last call"}),
                     hide_index=True, width="stretch", key="cl_mgr",
                     column_config={"Hit rate": H.num(format="%.0f%%", help="Shown from five calls up: fewer says nothing"), "Last call": st.column_config.DateColumn(format="D MMM")})
