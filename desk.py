"""The broker's desk: things added by hand every week, kept in small files next to the app.

    assets/calls_log.csv        PL ratings (Buy / Accumulate / Hold / Reduce / Sell) added from the home screen
    assets/equity_reports.json  equity reports uploaded on the home screen, each with 5 points to pitch
    assets/update_log.csv       who-added-what: every month of holdings, call and report, with the time

Nothing here belongs to a fund house: calls and reports are PL's, so both houses read them. Holdings
months are logged with their house ('icici' / 'sbi') and never mixed.

Also here, as plain functions with no Streamlit:
    pitch_check()   is today a good day to pitch a PL rating? Fixed rules over live prices and macro headlines.
    fetch(house)    download a fetched house's months not yet on disk (SBI Life, Invesco MF) and rebuild its file.
"""
from __future__ import annotations

import hashlib
import io
import json
import functools
import os
import re
import threading
from datetime import datetime

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
CALLS = os.path.join(HERE, "assets", "calls_log.csv")
REPORTS = os.path.join(HERE, "assets", "equity_reports.json")
REPORT_DIR = os.path.join(HERE, "reports", "desk")
LOG = os.path.join(HERE, "assets", "update_log.csv")
CALL_COLS = ["date", "company", "bb", "rating", "tp", "cmp", "note", "added"]
PRIVATE_LOG = "assets/update_log_private.csv"
LOG_COLS = ["when", "house", "kind", "what", "detail"]
RATINGS = ["BUY", "ACCUMULATE", "HOLD", "REDUCE", "SELL"]


def now_ist():
    return pd.Timestamp.now(tz="Asia/Kolkata")


def _save(rel, text, msg):
    import datastore as DS   # lazy: datastore imports streamlit
    how = {"assets/update_log.csv": _join_lines, "assets/pl_rating_log.csv": _join_lines, "pl_coverage.csv": DS.last_wins}      # a new coverage sheet replaces the old one whole
    return DS.save_text(rel, text, msg, merge=how.get(rel))


def _alone(fn):
    """Reads a file, changes it and saves it: one person after the other, or the second wipes out what the first just added."""
    @functools.wraps(fn)
    def go(*a, **k):
        import datastore as DS
        with DS.ALONE:
            return fn(*a, **k)
    return go


# ── update log ──────────────────────────────────────────────────────────────
def _read_log(path):
    if not os.path.exists(path):
        return pd.DataFrame(columns=LOG_COLS)
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def _private_log():
    """Months of PMS and AIF houses: not in the public log."""
    return os.path.join(HERE, PRIVATE_LOG)


def load_log():
    a, b = _read_log(LOG), _read_log(_private_log())
    return pd.concat([a, b], ignore_index=True).sort_values("when", kind="stable") if len(b) else a


@_alone
def log_update(house, kind, what, detail=""):
    """house: 'icici', 'sbi' or 'pl'. kind: 'month', 'call', 'report'."""
    lg = pd.concat([_read_log(LOG), pd.DataFrame([dict(when=now_ist().strftime("%Y-%m-%d %H:%M"), house=house,
                                                   kind=kind, what=what, detail=detail)])], ignore_index=True)
    return _save("assets/update_log.csv", lg.tail(2000).to_csv(index=False), f"log: {house} {kind} {what}")


def fund_lines(path):
    """Each distinct (Fund, FM, Date) line of a holdings file, as text, with n = how many rows carry it. The home page's
    cards, months table and search all start from this, so a house's 4 MB file is read once per change, not three times."""
    return _fund_lines(path, os.path.getmtime(path)).copy()


@functools.lru_cache(maxsize=128)
def _fund_lines(path, _mtime):
    d = pd.read_csv(path, encoding="utf-8-sig", usecols=["Fund", "FM", "Date"], dtype=str)
    return d.groupby(["Fund", "FM", "Date"], sort=False, dropna=False).size().rename("n").reset_index()


def months_status(house, data_path):
    """Cached until the holdings file or the update log changes: the landing page asks for every house on every
    rerun, and reading each house's whole csv each time grows with every house added."""
    mt = lambda p: os.path.getmtime(p) if os.path.exists(p) else 0
    return _months_status(house, data_path, mt(data_path), (mt(LOG), mt(_private_log()))).copy()


@functools.lru_cache(maxsize=128)
def _months_status(house, data_path, _mtime, _log_mtime):
    """One row per month of holdings on file for a house: month, funds, rows, and when it was last added
    (from the update log; 'before the log' for months loaded earlier)."""
    try:
        df = fund_lines(data_path)
    except Exception:
        return pd.DataFrame(columns=["Month", "Funds", "Rows", "Last updated", "How"])
    df = df[(df["Date"] != "Date") & (df["Fund"].str.strip() != df["FM"].str.strip())]   # index rows: FM == Fund
    d = pd.to_datetime(df["Date"], format="mixed", dayfirst=True, errors="coerce")
    df = df.assign(M=d.dt.strftime("%b %Y"), _d=d).dropna(subset=["_d"])
    g = df.groupby("M").agg(Funds=("Fund", "nunique"), Rows=("n", "sum"), _d=("_d", "max")).reset_index()
    lg = load_log()
    lg = lg[(lg["house"] == house) & (lg["kind"] == "month")]
    last = {}
    for r in lg.itertuples(index=False):
        for m in str(r.what).split(", "):
            last[m] = (r.when, r.detail)
    g["Last updated"] = g["M"].map(lambda m: last.get(m, ("before the log", ""))[0])
    g["How"] = g["M"].map(lambda m: last.get(m, ("", ""))[1])
    return g.sort_values("_d", ascending=False).drop(columns="_d").rename(columns={"M": "Month"})


# ── calls ───────────────────────────────────────────────────────────────────
def load_calls():
    if not os.path.exists(CALLS):
        return pd.DataFrame(columns=CALL_COLS)
    c = pd.read_csv(CALLS, dtype=str, keep_default_na=False)
    for k in CALL_COLS:
        if k not in c.columns:
            c[k] = ""
    return c[CALL_COLS]


def _num(x):
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return None


@_alone
def add_call(row):
    """Add one PL rating. The same company, date, rating and target already on file is not added twice.
    A changed call for the same company on the same date replaces the old one (the newer entry wins).
    Returns (added: bool, message)."""
    calls = load_calls()
    row = {k: str(row.get(k, "") or "") for k in CALL_COLS}
    row["rating"] = row["rating"].upper()
    same = (calls["company"] == row["company"]) & (calls["date"] == row["date"])
    if same.any():
        old = calls[same].iloc[-1]
        if old["rating"] == row["rating"] and _num(old["tp"]) == _num(row["tp"]):
            return False, f"Already on file: {row['company']} {row['rating']} on {row['date']}. Not added twice."
        calls = calls[~same]
    calls = pd.concat([calls, pd.DataFrame([row])], ignore_index=True)
    _save("assets/calls_log.csv", calls.to_csv(index=False), f"calls: {row['company']} {row['rating']}")
    # the rest of the app reads PL ratings from research_notes.csv: write it there too, so every page uses it
    import research as RS
    notes = RS.load_notes()
    note = dict(company=row["company"], bb=row["bb"], date=row["date"], rating=row["rating"], tp=row["tp"],
                cmp=row["cmp"], headline=row["note"], source="weekly call (home screen)", added=row["added"])
    keep = ~((notes["company"] == row["company"]) & (notes["date"] == row["date"]) &
             (notes["source"] == "weekly call (home screen)"))
    _save("assets/research_notes.csv", RS.notes_csv(notes[keep], note), f"data: PL rating {row['company']}")
    log_update("pl", "call", f"{row['company']} → {row['rating']}", f"TP {row['tp'] or '—'} · call of {row['date']}")
    return True, f"Saved: {row['company']} → {row['rating']}"


@_alone
def delete_calls(keys):
    """Delete calls by (company, date). The copy written to research_notes.csv goes too. Returns how many went."""
    import editor
    editor.must()
    keys = {(str(c), str(d)) for c, d in keys}
    if not keys:
        return 0
    calls = load_calls()
    hit = [(c, d) in keys for c, d in zip(calls["company"], calls["date"])]
    n = sum(hit)
    if n:
        _save("assets/calls_log.csv", calls[[not h for h in hit]].to_csv(index=False), f"calls: delete {n}")
        import research as RS
        notes = RS.load_notes()
        drop = [(c, d) in keys and s == "weekly call (home screen)"
                for c, d, s in zip(notes["company"], notes["date"], notes["source"])]
        if any(drop):
            _save("assets/research_notes.csv", notes[[not x for x in drop]].to_csv(index=False), "data: delete PL ratings")
        log_update("pl", "call", f"deleted {n} call" + ("s" if n > 1 else ""),
                   "; ".join(f"{c} ({d})" for c, d in sorted(keys))[:300])
    return n


# ── equity reports ──────────────────────────────────────────────────────────
def load_reports():
    if not os.path.exists(REPORTS):
        return []
    try:
        return json.load(open(REPORTS, encoding="utf-8"))
    except Exception:
        return []


def _pdf_text(data, pages=6):
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages[:pages])


def _secret(name):
    v = os.environ.get(name)
    if v:
        return v
    try:
        import streamlit as st
        return st.secrets.get(name)
    except Exception:
        return None


def five_points_ai(text, company=""):
    """Five pitch points from the report text, by Claude, when ANTHROPIC_API_KEY is set (secrets or env).
    Returns a list of {point, detail, search} or None when there is no key or the call fails."""
    key = _secret("ANTHROPIC_API_KEY")
    if not key:
        return None
    import requests
    prompt = ("You are helping an institutional equity salesperson pitch a broker research report to fund managers.\n"
              "From the report below, pick the 5 most important points to pitch and speak about. Use only facts in "
              "the report; keep every number exactly as written.\n"
              'Reply with JSON only: a list of 5 objects {"point": one-line headline (max 15 words), '
              '"detail": 2-3 sentences to say on the call, "search": 3-6 word web search to read more about it}.\n\n'
              f"Company: {company}\n\nREPORT:\n{text[:60000]}")
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=90, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": _secret("ANTHROPIC_MODEL") or "claude-sonnet-5-6", "max_tokens": 1500,
                  "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
        out = "".join(b.get("text", "") for b in r.json().get("content", []))
        pts = json.loads(out[out.index("["): out.rindex("]") + 1])
        return [dict(point=str(p.get("point", "")).strip(), detail=str(p.get("detail", "")).strip(),
                     search=str(p.get("search", "")).strip()) for p in pts[:5] if p.get("point")]
    except Exception:
        return None


_SIGNAL = re.compile(r"(target|tp\b|upgrade|downgrade|rating|margin|ebitda|revenue|growth|guidance|order|"
                     r"pat\b|profit|eps|valuation|re-?rat|capex|demand|market share|outlook|risk|yoy|qoq|bps|%)", re.I)


def five_points_rules(text, company=""):
    """No AI: the five sentences that carry the most numbers and pitch words (target, margin, growth...).
    Kept word for word from the report."""
    flat = re.sub(r"\s+", " ", text)
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", flat) if 40 <= len(s.strip()) <= 320]
    scored = []
    for i, s in enumerate(sents):
        score = len(_SIGNAL.findall(s)) * 2 + len(re.findall(r"\d", s)) * .2 - i * .01
        if re.search(r"(disclaimer|analyst certification|sebi|registration no|www\.|@|prabhudas|research analyst)", s, re.I):
            continue
        scored.append((score, i, s))
    top = sorted(sorted(scored, reverse=True)[:5], key=lambda x: x[1])
    words = lambda s: " ".join(w for w in re.findall(r"[A-Za-z][A-Za-z&-]+", s) if len(w) > 3)[:60]
    return [dict(point=s[:110] + ("…" if len(s) > 110 else ""), detail=s, search=f"{company} {words(s)}".strip())
            for _, _, s in top]


def add_report(data, filename, company="", fields=None):
    """Save an uploaded equity report and its 5 points. The same file uploaded twice is kept once (by content).
    Returns (report dict, is_new)."""
    import editor
    editor.must()
    sha = hashlib.sha256(data).hexdigest()
    reps = load_reports()
    for r in reps:
        if r["sha"] == sha:
            return r, False
    import vault as V
    V.keep("reports", [(filename, data)])
    text = _pdf_text(data)
    pts, how = five_points_ai(text, company), "AI (Claude)"
    if not pts:
        pts, how = five_points_rules(text, company), "picked by rule: sentences with the most figures (no AI key set)"
    os.makedirs(REPORT_DIR, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)[-80:]
    with open(os.path.join(REPORT_DIR, f"{sha[:10]}_{safe}"), "wb") as fh:
        fh.write(data)
    rep = dict(sha=sha, file=filename, stored=f"{sha[:10]}_{safe}", company=company, added=now_ist().strftime("%Y-%m-%d %H:%M"),
               points=pts, how=how, **(fields or {}))
    import datastore as DS
    with DS.ALONE:                                    # reading the PDF took a while: start from the list as it is now
        reps = load_reports()
        if any(r["sha"] == sha for r in reps):
            return rep, False
        _save("assets/equity_reports.json", json.dumps([rep, *reps], indent=1, ensure_ascii=False), f"reports: {filename}")
    log_update("pl", "report", company or filename, f"{len(pts)} points · {how.split(':')[0]}")
    return rep, True


def delete_report(sha):
    return delete_reports([sha])


@_alone
def delete_reports(shas):
    """Delete reports by file hash, with their stored PDFs. Returns how many went."""
    import editor
    editor.must()
    shas, reps = set(shas), load_reports()
    gone = [r for r in reps if r["sha"] in shas]
    if gone:
        _save("assets/equity_reports.json", json.dumps([r for r in reps if r["sha"] not in shas], indent=1,
                                                       ensure_ascii=False), f"reports: delete {len(gone)}")
        for r in gone:
            f = os.path.join(REPORT_DIR, r.get("stored") or "")
            if r.get("stored") and os.path.isfile(f):
                os.remove(f)
        log_update("pl", "report", f"deleted {len(gone)} report" + ("s" if len(gone) > 1 else ""),
                   "; ".join(r.get("company") or r.get("file", "") for r in gone)[:300])
    return len(gone)


# ── is today a good day to pitch it? ────────────────────────────────────────
POSITIVE, NEGATIVE = {"BUY", "ACCUMULATE"}, {"REDUCE", "SELL"}


def pitch_check(rating, stock_pct=None, sector_pct=None, sector_name="", nifty_pct=None, vix_pct=None,
                upside=None, macro=()):
    """('go' | 'caution' | 'wait', [reasons]). Fixed rules, not PL's view:

    For a Buy / Accumulate call:
      wait     a MAJOR macro headline in the last 24h names the stock or its sector; the stock is down 3%+
               today; NIFTY is down 1.5%+; or India VIX is up 8%+
      caution  any other macro headline in 24h on its sector; stock down 1.5-3%; its sector index down 1.5%+;
               NIFTY down 0.8-1.5%; or the live price is already past the target
    For a Reduce / Sell call the same tape reads the other way: a strong up-day in the stock is the caution.
    macro: dicts with 'title', 'major' (bool), 'macro' (themes), 'names' (True if it names the company).
    """
    r = str(rating or "").upper()
    wait, caution = [], []
    if r in POSITIVE:
        for it in macro:
            (wait if it.get("major") else caution).append(
                f"{'Major ' if it.get('major') else ''}{' / '.join(it.get('macro', [])[:2]) or 'macro'} headline "
                f"{'names the company' if it.get('names') else 'on its sector'}: “{it.get('title', '')[:110]}”")
        if stock_pct is not None:
            if stock_pct <= -3:
                wait.append(f"stock is down {stock_pct:.1f}% today: wait for it to settle")
            elif stock_pct <= -1.5:
                caution.append(f"stock is down {stock_pct:.1f}% today")
        if sector_pct is not None and sector_pct <= -1.5:
            caution.append(f"{sector_name or 'sector'} index is down {sector_pct:.1f}% today")
        if nifty_pct is not None:
            if nifty_pct <= -1.5:
                wait.append(f"NIFTY is down {nifty_pct:.1f}%: a risk-off day")
            elif nifty_pct <= -0.8:
                caution.append(f"NIFTY is down {nifty_pct:.1f}%")
        if vix_pct is not None and vix_pct >= 8:
            wait.append(f"India VIX is up {vix_pct:.0f}%: fear is rising")
        if upside is not None and upside < 0:
            caution.append(f"live price is {abs(upside) * 100:.1f}% past the target")
    elif r in NEGATIVE:
        if stock_pct is not None and stock_pct >= 3:
            caution.append(f"stock is up {stock_pct:.1f}% today: a sell call fights the tape")
        for it in macro:
            if it.get("major"):
                caution.append(f"Major {' / '.join(it.get('macro', [])[:2])} headline: “{it.get('title', '')[:110]}”")
    else:
        return "none", ["no Buy/Accumulate or Reduce/Sell call to time"]
    if wait:
        return "wait", wait + caution
    if caution:
        return "caution", caution
    return "go", ["no macro headline on its sector in 24h, and the stock, its sector and NIFTY are steady today"]


# Dashboard sector -> NSE sector index on the live tape (webdata.TAPE["Sectors"])
SECTOR_INDEX = {"Financials": ("BANK NIFTY", "^NSEBANK"), "Bank": ("BANK NIFTY", "^NSEBANK"),
                "Finance": ("NIFTY FIN SERVICES", "NIFTY_FIN_SERVICE.NS"), "IT": ("NIFTY IT", "^CNXIT"),
                "Automobile & Ancillaries": ("NIFTY AUTO", "^CNXAUTO"), "Healthcare": ("NIFTY PHARMA", "^CNXPHARMA"),
                "FMCG": ("NIFTY FMCG", "^CNXFMCG"), "Iron & Steel": ("NIFTY METAL", "^CNXMETAL"),
                "Non - Ferrous Metals": ("NIFTY METAL", "^CNXMETAL"), "Mining": ("NIFTY METAL", "^CNXMETAL"),
                "Realty": ("NIFTY REALTY", "^CNXREALTY"), "Crude Oil": ("NIFTY ENERGY", "^CNXENERGY"),
                "Power": ("NIFTY ENERGY", "^CNXENERGY"), "Gas Transmission": ("NIFTY ENERGY", "^CNXENERGY"),
                "Capital Goods": ("NIFTY INFRA", "^CNXINFRA"), "Infrastructure": ("NIFTY INFRA", "^CNXINFRA"),
                "Construction Materials": ("NIFTY INFRA", "^CNXINFRA"), "Telecom": ("NIFTY INFRA", "^CNXINFRA")}


def pitch_symbols(symbol, sector):
    """The prices one pitch check reads. A page with many checks asks for all of them in one go first."""
    idx = SECTOR_INDEX.get(sector)
    return tuple(["^NSEI", "^INDIAVIX"] + ([symbol] if symbol else []) + ([idx[1]] if idx else []))


def live_pitch(rating, symbol, sector, tp, company, items, hours=24):
    """pitch_check() fed from the live tape and the headlines (webdata), for one company."""
    import webdata as W
    idx = SECTOR_INDEX.get(sector)
    qs = W.quotes(pitch_symbols(symbol, sector)) or {}
    pct = lambda s: (qs.get(s) or {}).get("pct") if s else None
    sq = qs.get(symbol) if symbol else None
    macro = []
    for it in W.macro_alerts(items, hours=hours):
        names = company in it.get("companies", [])
        if names or (sector and sector in it.get("sectors", [])):
            macro.append(dict(title=W.clean_title(it), major=it["major"], macro=it["macro"], names=names))
    up = (tp / sq["price"] - 1) if (tp and sq and sq.get("price")) else None
    return pitch_check(rating, pct(symbol), pct(idx[1]) if idx else None, idx[0] if idx else "",
                       pct("^NSEI"), pct("^INDIAVIX"), up, macro[:4])


# ── fetched houses: one independent background job each ─────────────────────
from providers.amc_registry import AMCS as _AMCS  # noqa: E402
FETCHED = ("icici", "sbi", "invesco") + tuple(_AMCS)       # every house: fetch, or add the file by hand
_JOBS = {h: {"running": False, "log": [], "done": None} for h in FETCHED}


def job(house):
    j = _JOBS[house]
    return dict(j, log=list(j["log"][-40:]))


def fetch(house, **kw):
    """Start one house's fetch. A running or failing job never touches another house's job or files."""
    import editor
    if editor.barred():
        return False
    _JOBS[house]["by"] = editor.name()                # for the receipt
    if house in _AMCS:
        return amc_fetch(house, **kw)
    return {"icici": icici_fetch, "sbi": sbi_fetch, "invesco": invesco_fetch}[house](**kw)


def icici_fetch(start=None, end=None):
    """Asks ICICI Pru Life's site. It answers scripts with HTTP 403 today, and that is what gets reported, never worked around."""
    J = _JOBS["icici"]
    if J["running"]:
        return False
    J.update(running=True, log=["asking iciciprulife.com"], done=None)

    def run():
        from providers.amc import OWN
        from providers.sbi_life import http_get
        try:
            http_get(OWN["icici"]["page"], timeout=30)
            J["log"].append("iciciprulife.com opens now, but publishes no holdings workbook there: use Add Excel for the month's file")
        except Exception as e:
            J["log"].append(f"iciciprulife.com refuses automated downloads ({e}). Use Add Excel for the month's file")
        J.update(running=False, done="failed")

    threading.Thread(target=run, name="icici-fetch", daemon=True).start()
    return True


def amc_fetch(house, start=None, end=None):
    """Any AMC on the standard adapter: its disclosure page (from AMFI's list), the monthly portfolio workbooks not on
    disk, then <house>_data.csv. Its own job: a failure here never touches another house."""
    J = _JOBS[house]
    if J["running"]:
        return False
    J.update(running=True, log=[], done=None)

    def log(m):
        J["log"].append(f"{datetime.now():%H:%M:%S} {m}")

    def run():
        try:
            from providers import amc as A
            was = _bytes([*house_files(house), *_SHARED])
            if _AMCS[house].get("inbox_only"):
                _by_browser(house, log)
            done = A.refresh(house, start or (now_ist() - pd.DateOffset(months=3)).strftime("%Y-%m"), end, log=log)
            late = yardsticks(done, log)
            A.build(house, log=log)
            prices(log)
            if late:
                log(f"{', '.join(map(mon_name, late))} {NO_YARD}")
            what = ", ".join(map(mon_name, done)) or "checked, nothing new"
            if done:
                rate_now(house, log)
            _log_line(house, what, f"fetched from {A.page_url(house)}")
            publish(house, was, what, log)
            J["done"] = "ok"
        except Exception as e:
            log(f"FAILED {e!r}")
            J["done"] = "failed"
        finally:
            J["running"] = False

    threading.Thread(target=run, name=f"{house}-fetch", daemon=True).start()
    return True


_YARD = threading.Lock()


def yardsticks(months, log):
    """A month is shown only beside its indices' weights for that month, and those come out of the index funds in the same
    batch of files. Reads them in for any month not on file; returns the months that still have none."""
    import benchmarks as B
    lack = lambda: [m for m in months if m not in B.month_dates({})]
    if lack():
        log("reading the indices' weights for the new month")
        with _YARD:
            if lack():
                _script("index_weights.py", "--scan")
    return lack()


def _script(name, *args):
    import subprocess
    import sys
    return subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "scripts", name), *args], cwd=HERE, capture_output=True, timeout=1800).returncode


def prices(log):
    """Month-end closes for months or companies the price file lacks (returns are worked out from them)."""
    log("getting closing prices")
    with _YARD:
        if _script("month_prices.py"):
            log("closing prices could not be fetched now: returns for the new month stay blank until the next fetch")


NO_YARD = "is saved but not shown yet: no index fund has published that month's weights, so over and under cannot be worked out"
mon_name = lambda m: pd.Timestamp(m + "-01").strftime("%b %Y")


def _by_browser(house, log):
    """A house whose download page only works in a browser: a Chrome window opens on this computer and clicks through it."""
    import subprocess
    import sys
    sys.path.append(os.path.join(HERE, "scripts"))        # last: scripts/mandates.py must not hide mandates.py
    import collect_blocked as CB
    c = _AMCS[house]
    if house not in CB.COLLECTORS:
        raise RuntimeError(f"cannot be fetched: {c.get('why') or 'its site does not give its files to a script'}. Use Add Excel")
    log("a Chrome window is downloading the files")
    r = subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "scripts", "collect_blocked.py"), "--house", house, "--months", "3"],
                       cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
    if r.returncode:
        raise RuntimeError("the browser download needs the desktop copy of this dashboard. Use Add Excel here")


def _merge_own(house, before):
    """Put data/<house>/added/ into the house's own file: a month already on file is replaced only by different numbers, and
    data/<house>/added/kept*.csv remembers the rows, because the next fetch rebuilds the file."""
    import benchmarks as B
    import engine as E
    done = 0
    for kind in ("data", "hybrid"):
        path, new = os.path.join(HERE, f"{house}_{kind}.csv"), os.path.join(HERE, "data", house, "added", f"{kind}.csv")
        if not os.path.exists(path) or not os.path.exists(new):
            continue
        old, add = (pd.read_csv(p, encoding="utf-8-sig", dtype=str) for p in (path, new))
        old = old[old["Date"] != "Date"]
        add = add[add["Fund"] != add["FM"]]                                # the house's file already has its index rows
        name = {B.key(f): f for f in old["Fund"].dropna().unique()}
        fm = old.drop_duplicates("Fund", keep="last").set_index("Fund")["FM"]
        add["Fund"] = [name.get(B.key(f), f) for f in add["Fund"]]
        add["FM"] = [fm.get(f, m) if str(m).endswith("manager not parsed") else m for f, m in zip(add["Fund"], add["FM"])]
        done += _merge_rows(house, kind, old, add, before)
    return done


def _merge_rows(house, kind, old, add, before):
    import engine as E
    clean, _ = E.ingest_month(add, existing=old)
    if clean.empty:
        return 0
    rows, gone = E.to_csv_rows(clean), set(clean.attrs.get("replace", []))
    rows = rows.where(rows.notna(), "").astype(str).replace({"None": "", "nan": ""})
    month = pd.to_datetime(old["Date"], format="mixed", dayfirst=True, errors="coerce").dt.strftime("%Y-%m")
    keep = [(f, m) not in gone for f, m in zip(old["Fund"], month)]
    path, kept = os.path.join(HERE, f"{house}_{kind}.csv"), os.path.join(HERE, "data", house, "added", f"kept_{kind}.csv")
    before.setdefault(kept, open(kept, "rb").read() if os.path.exists(kept) else None)
    os.makedirs(os.path.dirname(kept), exist_ok=True)
    past = [pd.read_csv(kept, dtype=str)] if os.path.exists(kept) else []
    pd.concat([*past, rows]).drop_duplicates(["Fund", "Date", "Company"], keep="last").to_csv(kept, index=False)
    pd.concat([old[keep], rows], ignore_index=True).to_csv(path + ".tmp", index=False, encoding="utf-8-sig")
    os.replace(path + ".tmp", path)
    return len(rows)


def keep_added(house):
    """After a fetch rebuilt the house's file: hand-added fund-months the house has not published itself go back in."""
    for kind in ("data", "hybrid"):
        path, kept = os.path.join(HERE, f"{house}_{kind}.csv"), os.path.join(HERE, "data", house, "added", f"kept_{kind}.csv")
        if not os.path.exists(path) or not os.path.exists(kept):
            continue
        old, add = pd.read_csv(path, encoding="utf-8-sig", dtype=str), pd.read_csv(kept, dtype=str)
        at = lambda d: list(zip(d["Fund"], pd.to_datetime(d["Date"], format="mixed", dayfirst=True).dt.strftime("%Y-%m")))
        have = set(at(old))
        add = add[[k not in have for k in at(add)]]
        if len(add):
            pd.concat([old, add], ignore_index=True).to_csv(path, index=False, encoding="utf-8-sig")


PRIVATE = ("PMS", "AIF")                       # their holdings are not published: never sent to a repository anyone can read
# PL's own estimates, ratings and calls, and the log that quotes them: the live app keeps them in the private vault, a computer on its disk
PL_OWN = ("pl_coverage.csv", "assets/calls_log.csv", "assets/pl_rating_log.csv", "assets/research_notes.csv", "assets/update_log.csv")
_SHARED = ("assets/month_prices.csv", "assets/index_weights.csv")


def house_files(house):
    """Every file GitHub must have for a restarted server to show this house as it is now."""
    from providers.amc import OWN
    own = [f"{house}_data.csv", f"{house}_hybrid.csv", f"data/{house}/ratings_shares.csv.gz", f"data/{house}/ratings_rest.csv.gz"]
    if house in OWN:
        return own
    d = f"data/{house}/"
    return own + [d + f for f in ("fund_factsheet.csv", "fund_top_sectors.csv", "fund_benchmark.json", "fund_managers.csv", "portfolio_links.csv",
                                  "data_gaps.csv", "filed_benchmarks.json", "manager_ratings.csv", "mandates.json", "ratings.csv",
                                  "ratings_book.csv.gz", "ratings_trades.csv.gz", "ratings_stamp.txt")]


def _bytes(rels):
    out = {}
    for r in rels:
        p = os.path.join(HERE, r)
        if os.path.exists(p):
            with open(p, "rb") as f:
                out[r] = f.read() if r.endswith(".gz") else f.read().replace(b"\r\n", b"\n")      # as git stores it
    return out


def _join_lines(theirs, ours):
    """GitHub's lines, then the ones only we have: a log or price table two people added to."""
    a, b = (x.decode("utf-8-sig").replace("\r\n", "\n").splitlines() for x in (theirs, ours))
    have = set(a)
    return ("\n".join(a + [x for x in b if x not in have]) + "\n").encode("utf-8")


def _theirs(theirs, ours):
    return theirs                              # prices and index weights are worked out again from public files: GitHub's copy stands


def _ours(theirs, ours):
    return ours                                # worked out from the holdings, and those are checked


def _private(house):
    return _AMCS.get(house, {}).get("kind", "AMC") in PRIVATE


def _receipts(house, before, what):
    """Who brought these months in, in the list of saved changes. Only the holdings: the tables made from them follow."""
    import datastore as DS
    for r, b in _bytes([f"{house}_data.csv", f"{house}_hybrid.csv"]).items():
        if before.get(r) != b:
            was = before.get(r)
            DS._written(DS.receipt("months", r, f"{house} {what}", _JOBS.get(house, {}).get("by", "")), was and DS._clean(was), DS._clean(b), home=HERE, wait=True)


def publish(house, before, what, log, after=None):
    """Send a house's files to GitHub so an added month survives a restart and everyone sees it. before: _bytes() from before the change.
    Never raises: the month is in either way, and the card says where it was saved. after() runs once it is safe, also when that is later."""
    import datastore as DS
    try:
        if DS.LIVE and _private(house):
            import vault as V
            V.state([r for r in [*house_files(house), PRIVATE_LOG] if os.path.exists(os.path.join(HERE, r))], f"{house} {what}", after)
            _receipts(house, before, what)
            log("saved in the private vault")
            return True
        now = _bytes([*house_files(house), *_SHARED])
        files = {r: (before.get(r), b) for r, b in now.items() if before.get(r) != b}

        def go():
            sent = DS.commit_files(files, f"data: {house} {what}", private=_private(house),
                                   merge={**{r: _ours for r in files if r.startswith("data/")}, **dict.fromkeys(_SHARED, _theirs)})
            if after and sent is not None:
                after()
            if sent is not None:
                _receipts(house, before, what)
            return sent
        done = DS.send(f"{house} {what}", go) if files else False
        if not files and after:
            after()
        if DS.LIVE:
            import vault as V
            try:
                V.state([PL_OWN[-1]], f"log: {house} {what}")
            except Exception as e:  # noqa: BLE001
                log(f"its line in the update log is not stored yet: {e}")
        if done:
            log("saved to GitHub")
        return done
    except DS.PublicRepo:
        log("NOT saved for good: this house's holdings are private and the GitHub repository is public. It is gone when the app restarts, so keep the file")
    except Exception as e:
        log(f"NOT saved for good yet: {e} The app keeps trying. Keep the file, and do not reboot until the red message at the top is gone")
    return None


def rate_now(house, log):
    """The mandates and ratings the call lists read. Without them a new month shows inside the house but not in Who to call."""
    log("rating the funds")
    if _script("mandates.py", house):
        log("ratings could not be worked out now: they are when the house is opened")


def _log_line(house, what, detail):
    """One line in the update log, on disk only: publish() sends it along with the data it speaks of."""
    path = _private_log() if _private(house) else LOG
    pd.concat([_read_log(path), pd.DataFrame([dict(when=now_ist().strftime("%Y-%m-%d %H:%M"), house=house, kind="month", what=what,
                                                   detail=detail)])]).to_csv(path, index=False, lineterminator="\n")


def add_sheets(house, files):
    """Import holdings files a person picked: [(name, bytes)]. All are checked first; if one is refused, or the import
    fails, nothing is kept. Runs in the background as the house's own job."""
    J = _JOBS[house]
    if J["running"]:
        return False
    import editor
    if editor.barred():
        return False
    J.update(running=True, log=["checking the file"], done=None, by=editor.name())
    out = [os.path.join(HERE, f"{house}_{k}.csv") for k in ("data", "hybrid")]

    def run():
        import datastore as DS
        import vault as V
        from providers import amc as A
        from providers import upload as U
        held, safe = [], False
        undo, before = [], {p: open(p, "rb").read() if os.path.exists(p) else None for p in out}
        was = _bytes([*house_files(house), *_SHARED])
        try:
            if DS.LIVE and not _private(house) and DS.github_config() is None:
                raise U.Refused("Not added: the app has no GitHub key, so it would be lost at the next restart. Keep the file.")
            try:
                held = V.keep(house, files, need=_private(house), wait=True)            # before anything reads it
            except V.NotKept as e:
                raise U.Refused(str(e)) from None
            months, own = {}, house in A.OWN
            for name, data in files:
                flat = _flat_book(data, name) if own else None
                if flat is not None:                       # the house's own holdings workbook, with its index rows
                    old = pd.read_csv(out[0], encoding="utf-8-sig", dtype=str)
                    if not _merge_rows(house, "data", old[old["Date"] != "Date"], flat, before):
                        raise U.Refused("Every month in it is already on file with the same numbers.")
                    if os.path.exists(out[1]):
                        old = pd.read_csv(out[1], encoding="utf-8-sig", dtype=str)
                        _merge_rows(house, "hybrid", old[old["Date"] != "Date"], flat, before)
                    for d, g in flat.groupby(pd.to_datetime(flat["Date"], format="mixed", dayfirst=True, errors="coerce").dt.strftime("%Y-%m")):
                        months.setdefault(d, set()).update(g["Fund"].dropna().astype(str).str.strip().unique())
                    continue
                got, back = U.add(house, name, data)
                undo.append(back)
                for m, s in got.items():
                    months.setdefault(m, set()).update(s)
            J["log"].append("importing")
            root, note = A.Source(house).ROOT, []
            todo = [m for m in months if undo and m in A.inbox(house)]
            for m in todo:
                p = os.path.join(root, m, "normalized.json")
                before[p] = open(p, "rb").read() if os.path.exists(p) else None
                A.process_month(house, m, A.inbox(house)[m], log=lambda t: None)
            late = yardsticks(todo, J["log"].append)
            if late and len(late) == len(months):
                raise U.Refused(f"{', '.join(map(mon_name, late))} cannot be used yet: no index fund has published that month's weights, so "
                                "over and under cannot be worked out. Add it again once they are out (about the 10th).")
            if todo:
                A.build(house, log=note.append)
                if own and not _merge_own(house, before):
                    raise U.Refused("Every month in it is already on file with the same numbers.")
            path = os.path.join(HERE, f"{house}_data.csv")
            if not os.path.exists(path):
                raise U.Refused("No equity scheme was found in it (debt and hybrid funds alone do not open a house).")
            prices(J["log"].append)
            when = ", ".join(mon_name(m) for m in sorted(months) if m not in late)
            if not own:
                rate_now(house, J["log"].append)
            _log_line(house, when, "added by hand on the home page")
            tail = []
            safe = True                                    # from here on it is imported: resume it after a restart unless GitHub has it
            saved = publish(house, was, when, tail.append, after=lambda: V.release(held))
            J["log"].append(f"{len(set().union(*months.values()))} schemes for {when} added" + (f". {', '.join(map(mon_name, late))} {NO_YARD}" if late else "")
                            + (f" and {tail[-1]}" if saved else f". {tail[-1]}" if tail else ""))
            J["done"] = "ok"
        except Exception as e:
            for back in reversed(undo):
                back()
            for p, b in before.items():                    # exactly as it was
                if b is not None:
                    with open(p, "wb") as f:
                        f.write(b)
                elif os.path.exists(p):
                    os.remove(p)
            J["log"].append(str(e) if isinstance(e, U.Refused) else f"import failed: {e!r}")
            J["done"] = "failed"
            if not safe:
                V.release(held)
        finally:
            J["running"] = False

    threading.Thread(target=run, name=f"{house}-upload", daemon=True).start()
    return True


def _flat_book(data, name):
    """The holdings workbook a house's desk keeps (fund, company, sector, Bloomberg code, date, weight), or None if it is another kind."""
    import engine as E
    try:
        d, _ = E.read_monthly_file(data, name)
    except Exception:
        return None
    return d if d is not None and d["BB code"].notna().any() else None


def data_stamp(path):
    """Fingerprint of a holdings file, the same whatever line endings git gave it."""
    import hashlib
    with open(path, "rb") as f:
        return hashlib.md5(f.read().replace(b"\r", b"")).hexdigest()


_RATED = {}                                    # {house: file mtime already checked}, so a page view costs one stat


def rate_if_stale(house, path):
    """Rework this house's mandates and ratings in the background if its holdings changed since they were written."""
    import subprocess
    import sys
    import mandates as M
    full = os.path.join(HERE, f"{house}_hybrid.csv")
    path = full if os.path.exists(full) else path
    try:
        mt = os.path.getmtime(path)
        if _RATED.get(house) == mt:
            return False
        _RATED[house] = mt
        p = M.path(house, "ratings_stamp.txt")
        if os.path.exists(p) and open(p).read().strip() == data_stamp(path):
            return False
    except OSError:
        return False
    threading.Thread(target=lambda: subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "scripts", "mandates.py"), house],
                                                   cwd=HERE, capture_output=True, timeout=900), name=f"{house}-rate", daemon=True).start()
    return True


def sbi_job():
    return job("sbi")


def _commit(rels, msg, log):
    """Keep GitHub in step (when a token is configured), so a Cloud copy shows the same months."""
    for rel in rels:
        full = os.path.join(HERE, rel)
        if os.path.exists(full):
            for _, m in _save(rel, open(full, encoding="utf-8-sig").read(), msg):
                log(m)


def invesco_fetch(start=None, end=None):
    """In a background thread: Invesco's latest month (factsheet + every equity/hybrid scheme's full monthly
    portfolio), then rebuild invesco_data.csv. Files already on disk are skipped; re-published files replace."""
    J = _JOBS["invesco"]
    if J["running"]:
        return False
    J.update(running=True, log=[], done=None)

    def log(m):
        J["log"].append(f"{datetime.now():%H:%M:%S} {m}")

    def run():
        try:
            from providers import invesco as I, invesco_holdings as H
            before = set(months_status("invesco", H.OUT_CSV)["Month"]) if os.path.exists(H.OUT_CSV) else set()
            done = I.refresh(start, end, log=log)
            late = yardsticks(done, log)
            H.build(log=log)
            keep_added("invesco")
            prices(log)
            if late:
                log(f"{', '.join(map(mon_name, late))} {NO_YARD}")
            added = sorted(set(months_status("invesco", H.OUT_CSV)["Month"]) - before, key=lambda m: pd.Timestamp("01 " + m))
            _commit(["invesco_data.csv", "invesco_hybrid.csv", "data/invesco/fund_factsheet.csv",
                     "data/invesco/fund_top_sectors.csv", "data/invesco/fund_benchmark.json",
                     "data/invesco/fund_managers.csv", "data/invesco/portfolio_links.csv",
                     "data/invesco/data_gaps.csv"], "data: invesco fetch", log)
            log_update("invesco", "month", ", ".join(added) or ", ".join(done) or "checked, nothing new",
                       "fetched from invescomutualfund.com")
            J["done"] = "ok"
        except Exception as e:
            log(f"FAILED {e!r}")
            J["done"] = "failed"
        finally:
            J["running"] = False

    threading.Thread(target=run, name="invesco-fetch", daemon=True).start()
    return True


def sbi_fetch(start=None, end=None):
    """In a background thread: SBI's latest ULIP newsletter (managers, AUM, benchmark), every per-fund
    portfolio PDF in the listing that is not on disk yet, then rebuild sbi_data.csv. A month already on
    disk is skipped; a month fetched again replaces the old rows (the builder keeps one snapshot per fund
    and month). ICICI's files are never touched."""
    _JOB = _JOBS["sbi"]
    if _JOB["running"]:
        return False
    _JOB.update(running=True, log=[], done=None)

    def log(m):
        _JOB["log"].append(f"{datetime.now():%H:%M:%S} {m}")

    def run():
        try:
            import sys
            sys.path.append(os.path.join(HERE, "scripts"))        # last: scripts/mandates.py must not hide mandates.py
            from providers import sbi_life as S, sbi_holdings as H
            import sbi_portfolios as SP
            mon = lambda: set(months_status("sbi", H.OUT_CSV)["Month"])
            before = mon()
            try:
                found = S.discover(log=log, years=1)
                per = S.pick_per_month(found or [])
                for m in sorted(per)[-2:]:
                    S.process_month(m, per[m]["url"], log=log)
            except Exception as e:  # newsletter is optional for holdings: carry on
                log(f"newsletter: {e!r}")
            rows = SP.index_rows()
            last = max((k[0] for k in rows), default=None)
            todo = sorted((k, v) for k, v in rows.items() if (start or "0000") <= k[0] <= (end or "9999"))
            n = {"ok": 0, "skip": 0, "problem": 0}
            for item in todo:
                r = SP.fetch(item)
                n[r if r in n else "problem"] += 1
                if r not in ("ok", "skip"):
                    log(r)
            log(f"portfolio PDFs: {n['ok']} new, {n['skip']} already on disk, {n['problem']} problems "
                f"(listing goes up to {last or 'nothing'})")
            out = H.build(log=log)
            keep_added("sbi")
            prices(log)
            added = sorted(mon() - before, key=lambda m: pd.Timestamp("01 " + m))
            log(f"sbi_data.csv rebuilt: {len(out):,} rows" + (f", new months: {', '.join(added)}" if added else ""))
            if n["ok"] or added:
                # keep GitHub in step (when a token is configured), so a Cloud copy shows the same months
                for rel in ("sbi_data.csv", "sbi_hybrid.csv", "data/sbi/fund_factsheet.csv", "data/sbi/fund_top_sectors.csv",
                            "data/sbi/data_gaps.csv"):
                    full = os.path.join(HERE, rel)
                    if os.path.exists(full):
                        for lvl, m in _save(rel, open(full, encoding="utf-8-sig").read(), f"data: sbi fetch {rel}"):
                            log(m)
                log_update("sbi", "month", ", ".join(added) or "portfolio files", f"fetched from sbilife.co.in · "
                                                                                   f"{n['ok']} new PDFs")
            _JOB["done"] = "ok"
        except Exception as e:
            log(f"FAILED {e!r}")
            _JOB["done"] = "failed"
        finally:
            _JOB["running"] = False

    threading.Thread(target=run, name="sbi-fetch", daemon=True).start()
    return True


def result_season(today=None):
    """Quarterly results months for listed life insurers: Jan, Apr, Jul, Oct (results of the quarter just ended)."""
    t = pd.Timestamp(today or now_ist())
    return t.month in (1, 4, 7, 10)


# ── PL ratings: one workbook upload every few weeks, not one call at a time ───
COVERAGE = os.path.join(HERE, "pl_coverage.csv")
RATING_LOG = os.path.join(HERE, "assets", "pl_rating_log.csv")
RATING_LOG_COLS = ["uploaded", "file", "as_of", "ticker", "company", "change", "old_rating", "new_rating", "old_tp", "new_tp",
                   "cmp"]
VAL_DIR = os.path.join(HERE, "assets", "pl_valuation")
_ORDER = {"BUY": 5, "ACCUMULATE": 4, "HOLD": 3, "REDUCE": 2, "SELL": 1}


def load_rating_log():
    if not os.path.exists(RATING_LOG):
        return pd.DataFrame(columns=RATING_LOG_COLS)
    return pd.read_csv(RATING_LOG, dtype=str, keep_default_na=False)


def _as_of(name):
    """'PL_Valuation_Sheet11Dec2026.xlsx' -> '2026-12-11'; today when the name carries no date."""
    m = re.search(r"(\d{1,2})[\s_-]*([A-Za-z]{3})[a-z]*[\s_-]*(\d{4})", name)
    d = pd.to_datetime(f"{m[1]} {m[2]} {m[3]}", errors="coerce") if m else None
    return (d if d is not None and pd.notna(d) else now_ist()).strftime("%Y-%m-%d")


def rating_changes(old, new):
    """Rows of what changed between two coverage tables (by ticker): upgrade, downgrade, TP raised / cut,
    newly covered, dropped. A TP move under 0.5% is rounding, not a change."""
    o = old.set_index("ticker") if len(old) else pd.DataFrame(columns=["company", "rating", "tp", "cmp"])
    n = new.set_index("ticker")
    out = []
    for t, r in n.iterrows():
        if t not in o.index:
            out.append(dict(ticker=t, company=r["company"], change="newly covered", old_rating="", new_rating=r["rating"],
                            old_tp="", new_tp=r["tp"], cmp=r["cmp"]))
            continue
        p = o.loc[t]
        ro, rn = str(p["rating"]).upper(), str(r["rating"]).upper()
        to, tn = _num(p["tp"]), _num(r["tp"])
        kinds = []
        if ro != rn:
            kinds.append("upgrade" if _ORDER.get(rn, 0) > _ORDER.get(ro, 0) else "downgrade" if _ORDER.get(rn, 0) < _ORDER.get(ro, 0)
                         else "rating changed")
        if to and tn and abs(tn / to - 1) >= 0.005:
            kinds.append("TP raised" if tn > to else "TP cut")
        if kinds:
            out.append(dict(ticker=t, company=r["company"], change=" + ".join(kinds), old_rating=p["rating"],
                            new_rating=r["rating"], old_tp=p["tp"], new_tp=r["tp"], cmp=r["cmp"]))
    for t in o.index.difference(n.index):
        p = o.loc[t]
        out.append(dict(ticker=t, company=p["company"], change="dropped from coverage", old_rating=p["rating"],
                        new_rating="", old_tp=p["tp"], new_tp="", cmp=p.get("cmp", "")))
    return pd.DataFrame(out, columns=["ticker", "company", "change", "old_rating", "new_rating", "old_tp", "new_tp", "cmp"])


def import_valuation(data, name):
    """The PL ratings workbook (sheet 'PLValuation', as parse_coverage.py reads it): every rating, TP and estimate
    replaced at once in pl_coverage.csv; what changed goes to the rating logbook and, as this upload's calls, to
    the calls list. The same workbook twice changes nothing. Returns (ok, message, changes DataFrame)."""
    import editor
    editor.must()
    import parse_coverage as PCV
    sha = hashlib.sha1(data).hexdigest()[:12]
    log = load_rating_log()
    if (log["file"].str.endswith(f"[{sha}]")).any():
        return False, f"{name} was uploaded before ({sha}): nothing to change.", pd.DataFrame()
    import vault as V
    V.keep("ratings", [(name, data)])
    os.makedirs(VAL_DIR, exist_ok=True)
    path = os.path.join(VAL_DIR, f"{now_ist():%Y%m%d_%H%M}_{re.sub(r'[^A-Za-z0-9._-]', '_', name)}")
    with open(path, "wb") as fh:
        fh.write(data)
    try:
        new = PCV.parse(path)
    except Exception as e:
        os.remove(path)
        return False, f"Not a PL ratings workbook this app can read ({e}). Expected the 'PLValuation' sheet.", pd.DataFrame()
    if len(new) < 20 or not {"ticker", "company", "rating", "tp", "cmp"} <= set(new.columns):
        os.remove(path)
        return False, f"Only {len(new)} stocks read from {name}: not replacing the coverage file.", pd.DataFrame()
    old = pd.read_csv(COVERAGE, dtype=str) if os.path.exists(COVERAGE) else pd.DataFrame()
    ch = rating_changes(old, new.astype(str).replace({"nan": ""}))
    as_of, when = _as_of(name), now_ist().strftime("%Y-%m-%d %H:%M")
    _save("pl_coverage.csv", new.to_csv(index=False), f"data: PL ratings {name}")
    rows = ch.assign(uploaded=when, file=f"{name} [{sha}]", as_of=as_of)
    if rows.empty:                                    # still logged: the upload happened and confirmed no change
        rows = pd.DataFrame([dict(uploaded=when, file=f"{name} [{sha}]", as_of=as_of, change="no rating or TP change")])
    log = pd.concat([log, rows.reindex(columns=RATING_LOG_COLS).fillna("")], ignore_index=True)
    _save("assets/pl_rating_log.csv", log.to_csv(index=False), f"log: PL ratings {name}")
    for r in ch[~ch["change"].str.startswith("dropped")].itertuples(index=False):   # this upload's calls
        add_call(dict(date=as_of, company=r.company, bb=r.ticker, rating=r.new_rating, tp=_fmt_tp(r.new_tp),
                      cmp=_fmt_tp(r.cmp), note=_call_note(r), added=when))
    log_update("pl", "ratings", f"{len(new)} stocks from {name}",
               f"{len(ch)} changes: " + ", ".join(f"{k} {v}" for k, v in ch["change"].value_counts().items()) if len(ch) else "no change")
    return True, f"{len(new)} PL ratings updated from {name}; {len(ch)} changes logged.", ch


def _fmt_tp(v):
    x = _num(v)
    return f"{x:,.0f}".replace(",", "") if x else ""


def _call_note(r):
    if r.change == "newly covered":
        return "Initiated in this PL ratings sheet"
    bits = []
    if r.old_rating and r.old_rating != r.new_rating:
        bits.append(f"{str(r.change).split(' + ')[0].capitalize()} from {r.old_rating}")
    if "TP" in r.change and _num(r.old_tp):
        bits.append(f"TP ₹{_fmt_tp(r.old_tp)} → ₹{_fmt_tp(r.new_tp)}")
    return "; ".join(bits)
