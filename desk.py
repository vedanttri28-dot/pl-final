"""The broker's desk: things added by hand every week, kept in small files next to the app.

    assets/calls_log.csv        PL calls (Buy / Accumulate / Hold / Reduce / Sell) added from the home screen
    assets/equity_reports.json  equity reports uploaded on the home screen, each with 5 points to pitch
    assets/update_log.csv       who-added-what: every month of holdings, call and report, with the time

Nothing here belongs to a fund house: calls and reports are PL's, so both houses read them. Holdings
months are logged with their house ('icici' / 'sbi') and never mixed.

Also here, as plain functions with no Streamlit:
    pitch_check()   is today a good day to pitch a PL call? Fixed rules over live prices and macro headlines.
    sbi_fetch()     download the SBI Life months not yet on disk and rebuild sbi_data.csv.
"""
from __future__ import annotations

import hashlib
import io
import json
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
LOG_COLS = ["when", "house", "kind", "what", "detail"]
RATINGS = ["BUY", "ACCUMULATE", "HOLD", "REDUCE", "SELL"]


def now_ist():
    return pd.Timestamp.now(tz="Asia/Kolkata")


def _save(rel, text, msg):
    import datastore as DS   # lazy: datastore imports streamlit
    return DS.save_text(rel, text, msg)


# ── update log ──────────────────────────────────────────────────────────────
def load_log():
    if not os.path.exists(LOG):
        return pd.DataFrame(columns=LOG_COLS)
    return pd.read_csv(LOG, dtype=str, keep_default_na=False)


def log_update(house, kind, what, detail=""):
    """house: 'icici', 'sbi' or 'pl'. kind: 'month', 'call', 'report'."""
    lg = pd.concat([load_log(), pd.DataFrame([dict(when=now_ist().strftime("%Y-%m-%d %H:%M"), house=house,
                                                   kind=kind, what=what, detail=detail)])], ignore_index=True)
    return _save("assets/update_log.csv", lg.tail(2000).to_csv(index=False), f"log: {house} {kind} {what}")


def months_status(house, data_path):
    """One row per month of holdings on file for a house: month, funds, rows, and when it was last added
    (from the update log; 'before the log' for months loaded earlier)."""
    try:
        df = pd.read_csv(data_path, encoding="utf-8-sig", usecols=["Fund", "FM", "Date"], dtype=str)
    except Exception:
        return pd.DataFrame(columns=["Month", "Funds", "Rows", "Last updated", "How"])
    df = df[(df["Date"] != "Date") & (df["Fund"].str.strip() != df["FM"].str.strip())]   # index rows: FM == Fund
    d = pd.to_datetime(df["Date"], format="mixed", dayfirst=True, errors="coerce")
    df = df.assign(M=d.dt.strftime("%b %Y"), _d=d).dropna(subset=["_d"])
    g = df.groupby("M").agg(Funds=("Fund", "nunique"), Rows=("Fund", "size"), _d=("_d", "max")).reset_index()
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


def add_call(row):
    """Add one PL call. The same company, date, rating and target already on file is not added twice.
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
    # the rest of the app reads PL calls from research_notes.csv: write it there too, so every page uses it
    import research as RS
    notes = RS.load_notes()
    note = dict(company=row["company"], bb=row["bb"], date=row["date"], rating=row["rating"], tp=row["tp"],
                cmp=row["cmp"], headline=row["note"], source="weekly call (home screen)", added=row["added"])
    keep = ~((notes["company"] == row["company"]) & (notes["date"] == row["date"]) &
             (notes["source"] == "weekly call (home screen)"))
    _save("assets/research_notes.csv", RS.notes_csv(notes[keep], note), f"data: PL call {row['company']}")
    log_update("pl", "call", f"{row['company']} → {row['rating']}", f"TP {row['tp'] or '—'} · call of {row['date']}")
    return True, f"Saved: {row['company']} → {row['rating']}"


def delete_call(idx):
    calls = load_calls()
    if 0 <= idx < len(calls):
        calls = calls.drop(index=calls.index[idx])
        _save("assets/calls_log.csv", calls.to_csv(index=False), "calls: delete one")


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
    sha = hashlib.sha256(data).hexdigest()
    reps = load_reports()
    for r in reps:
        if r["sha"] == sha:
            return r, False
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
    reps.insert(0, rep)
    _save("assets/equity_reports.json", json.dumps(reps, indent=1, ensure_ascii=False), f"reports: {filename}")
    log_update("pl", "report", company or filename, f"{len(pts)} points · {how.split(':')[0]}")
    return rep, True


def delete_report(sha):
    reps = [r for r in load_reports() if r["sha"] != sha]
    _save("assets/equity_reports.json", json.dumps(reps, indent=1, ensure_ascii=False), "reports: delete one")


# ── is today a good day to pitch it? ────────────────────────────────────────
POSITIVE, NEGATIVE = {"BUY", "ACCUMULATE"}, {"REDUCE", "SELL"}


def pitch_check(rating, stock_pct=None, sector_pct=None, sector_name="", nifty_pct=None, vix_pct=None,
                upside=None, macro=()):
    """('go' | 'caution' | 'wait', [reasons]). Fixed rules, not PL's view:

    For a Buy / Accumulate call:
      wait     a MAJOR macro headline in the last 24h names the stock or its sector; the stock is down 3%+
               today; NIFTY is down 1.5%+; or India VIX is up 8%+
      caution  any other macro headline in 24h on its sector; stock down 1.5-3%; its sector index down 1.5%+;
               NIFTY down 0.8-1.5%; or the live price is already past PL's target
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
            caution.append(f"live price is {abs(upside) * 100:.1f}% past PL's target")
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


def live_pitch(rating, symbol, sector, tp, company, items, hours=24):
    """pitch_check() fed from the live tape and the headlines (webdata), for one company."""
    import webdata as W
    idx = SECTOR_INDEX.get(sector)
    syms = ["^NSEI", "^INDIAVIX"] + ([symbol] if symbol else []) + ([idx[1]] if idx else [])
    qs = W.quotes(tuple(syms)) or {}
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


# ── SBI Life: fetch the months not yet on disk ──────────────────────────────
_JOB = {"running": False, "log": [], "done": None}


def sbi_job():
    return dict(_JOB, log=list(_JOB["log"][-40:]))


def sbi_fetch(start=None, end=None):
    """In a background thread: SBI's latest ULIP newsletter (managers, AUM, benchmark), every per-fund
    portfolio PDF in the listing that is not on disk yet, then rebuild sbi_data.csv. A month already on
    disk is skipped; a month fetched again replaces the old rows (the builder keeps one snapshot per fund
    and month). ICICI's files are never touched."""
    if _JOB["running"]:
        return False
    _JOB.update(running=True, log=[], done=None)

    def log(m):
        _JOB["log"].append(f"{datetime.now():%H:%M:%S} {m}")

    def run():
        try:
            import sys
            sys.path.insert(0, os.path.join(HERE, "scripts"))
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
            added = sorted(mon() - before, key=lambda m: pd.Timestamp("01 " + m))
            log(f"sbi_data.csv rebuilt: {len(out):,} rows" + (f", new months: {', '.join(added)}" if added else ""))
            if n["ok"] or added:
                # keep GitHub in step (when a token is configured), so a Cloud copy shows the same months
                for rel in ("sbi_data.csv", "data/sbi/fund_factsheet.csv", "data/sbi/fund_top_sectors.csv",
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
