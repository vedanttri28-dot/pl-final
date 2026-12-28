"""One question to Gemini and the check of what comes back. From the equity research project (dashboard/brain.py and rag.py), cut down to one request without look-ups.

The key is GEMINI_API_KEY (environment, Streamlit Secrets, or .env on this computer) or [gemini] key in the Secrets; the owner enters it. Without one, or when the day's share is used, ask()
raises Spent and the page keeps its own words. With a free key Google may read what is sent and use it to improve its products: the page says so."""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime, timedelta, timezone

import desk as DK

URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]      # best first; the next one is asked when one is refused
PER_MINUTE, A_DAY, TOTAL = 12, 300, 45         # questions from everybody together, so that a paid key cannot run up a bill; seconds for one answer
OUT, RECENT, TODAY, LOCK = {}, deque(maxlen=PER_MINUTE), ["", 0], threading.Lock()
SAY = {"spent": "Gemini is at its limit for now.", "day": "Gemini has had its share of questions for today.", "key": "Google did not accept the Gemini key.", "slow": "Gemini took too long.",
       "down": "Gemini could not be reached.", "empty": "Gemini gave no answer.", "busy": "Many questions at once. Try again in a minute."}


class Spent(Exception):
    pass


def key():
    k = DK._secret("GEMINI_API_KEY")
    if not k:
        try:
            k = dict(DK._secret("gemini") or {}).get("key")
        except (TypeError, ValueError):
            k = None
    if not k:                                      # this computer: set_ai_key.cmd writes it, and .env is never published
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), encoding="utf-8-sig") as f:
                m = re.search(r"^\s*GEMINI_API_KEY\s*=\s*[\"']?([A-Za-z0-9_.-]{20,400})", f.read(), re.M)
            k = m[1] if m else None
        except OSError:
            pass
    return str(k).strip() if k else None


def day_ends():
    """Free allowances start again at midnight in California."""
    try:
        from zoneinfo import ZoneInfo
        p = datetime.now(ZoneInfo("America/Los_Angeles"))
    except Exception:
        p = datetime.now(timezone(timedelta(hours=-8)))
    return time.time() + ((p + timedelta(days=1)).replace(hour=0, minute=2, second=0, microsecond=0) - p).total_seconds()


def rest(model, code, body):
    """Leave a model alone after a refusal. Returns why."""
    if code == 429:
        m = re.search(r'"retryDelay"\s*:\s*"([\d.]+)s"', body)
        OUT[model] = day_ends() if re.search(r"PerDay|quota_exceeded|per day", body, re.I) else time.time() + min(600, float(m[1]) + 1 if m else 60)
        return "spent"
    bad = code in (401, 403) or code == 400 and "API key" in body
    OUT[model] = time.time() + (0 if bad else 900 if code in (400, 404) else 300)      # a new key is tried at once
    return "key" if bad else "down"


def post(model, body, left):
    r = urllib.request.Request(URL.format(model), json.dumps(body, ensure_ascii=False).encode(), {"Content-Type": "application/json", "x-goog-api-key": key() or "", "User-Agent": "research-desk/1.0"})
    with urllib.request.urlopen(r, timeout=max(3, min(25, left))) as f:
        return json.loads(f.read(2_000_000))


def ask(system, text):
    """The answer of the best model that still has free questions. Raises Spent with a key of SAY."""
    if not key():
        raise Spent("key")
    now, day = time.time(), f"{datetime.now():%Y-%m-%d}"
    with LOCK:
        if TODAY[0] != day:
            TODAY[:] = [day, 0]
        if TODAY[1] >= A_DAY:
            raise Spent("day")
        if len(RECENT) == PER_MINUTE and now - RECENT[0] < 60:
            raise Spent("busy")
        RECENT.append(now)
        TODAY[1] += 1
    until, why = now + TOTAL, None
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {"maxOutputTokens": 6000, "thinkingConfig": {"thinkingLevel": "LOW"}}}
    for m in MODELS:
        if OUT.get(m, 0) > time.time():
            why = why or "spent"
            continue
        for _ in range(2):
            if time.time() > until - 3:
                raise Spent("slow")
            try:
                c = (post(m, body, until - time.time()).get("candidates") or [{}])[0].get("content") or {}
                got = "".join(p.get("text", "") for p in c.get("parts", []) if not p.get("thought")).strip()
                if got:
                    return got
                why = "empty"
                break
            except urllib.error.HTTPError as e:
                t = e.read().decode("utf-8", "replace")[:4000]
                if e.code == 400 and "thinking" in t.lower() and "thinkingConfig" in body["generationConfig"]:
                    del body["generationConfig"]["thinkingConfig"]
                    continue
                why = rest(m, e.code, t)
                break
            except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError):
                OUT[m], why = time.time() + 300, "down"
                break
        if why == "key":
            break
    raise Spent(why or "spent")


# ── the check ────────────────────────────────────────────────────────────────
ORDERS = re.compile(r"\b(guarantee[ds]?|risk[- ]free|sure[- ]shot|multi[- ]?bagger|can(no|')t (lose|go wrong)|will (definitely|certainly|surely)|strong (buy|sell)|"
                    r"i (recommend|suggest|advise)|we (recommend|advise)|buy it now|sell it now)\b", re.I)
OTHER = re.compile(r"\bDCF\b|discounted cash|\bimplied\b|\bimplies\b|intrinsic|fair value|(growth|expectations?) (the|that the) price|priced[- ]in|https?://", re.I)     # valuations that are not the house's rating and target
RATED = re.compile(r"\b(?:rat(?:ed|es|ing)(?: (?:is|of|it|at|a|an|as|stands at))*:?|house) ['\"“]?(buy|accumulate|hold|neutral|reduce|sell)\b", re.I)
PLAIN = set("january february march april may june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec monday tuesday wednesday thursday friday saturday sunday "
            "india indian nse bse sebi rbi nifty sensex crore rs aum bps buy sell accumulate reduce hold neutral house".split())


def figures(s):
    """The figures of a sentence that need proof: [as written, value, decimals]. Years, days of a month and small counts are left out."""
    out = []
    for m in re.finditer(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(?![\d-]*-(?:day|week|month|year)|\d)(\s?%)?(\s?(?:bps|pp|lakh crore))?", s):
        t = m[1].rstrip(",").replace(",", "")
        v, d = float(t), len(t.partition(".")[2])
        if not d and not m[2] and not m[3] and "₹" not in s[max(0, m.start() - 2):m.start()] and (v <= 31 or 1990 <= v <= 2040):
            continue
        lakh = "lakh" in (m[3] or "")
        out.append((m[0].strip(), v * (1e5 if lakh else 1), d - (5 if lakh else 0)))
    return out


def numbers(x):
    return {abs(float(n.replace(",", ""))) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)) if n.strip(",")}


def stands(v, d, known):
    return any(abs(x - v) <= .5 * 10 ** -d + 1e-9 for x in known)


def guard(text, facts, hide):
    """(the text without the sentences that fail, [why each one went]). facts["stocks"] is {name: its facts}: a sentence that names stocks may use their
    figures and the general ones only, so one stock's target is never put on another. hide: words that must not appear."""
    general = numbers({k: v for k, v in facts.items() if k != "stocks"})
    per = {n: numbers(v) for n, v in facts["stocks"].items()}
    blob = set(re.findall(r"[a-z0-9]+", json.dumps(facts, ensure_ascii=False).lower()))
    bad, out = [], []

    def wrong(s):
        if hide.search(s):
            return "names a broker"
        if ORDERS.search(s):
            return "an order or a promise"
        if OTHER.search(s):
            return "a valuation that is not the house's"
        named = [n for n in per if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", s, re.I)]
        known = general.union(*(per[n] for n in named or per))
        for shown, v, d in figures(s):
            if not stands(v, d, known):
                return f"{shown} is not in the facts"
        said = {m[1].upper() for m in RATED.finditer(s)}
        if said - {str(facts["stocks"][n].get("house rating", "")).upper() for n in named or per}:
            return "a rating the house does not have"
        for n in re.finditer(r"(?<=[a-z,;0-9%] )[A-Z][A-Za-z&'’-]{2,}", re.sub(r"[*_#]", " ", s)):
            w = [x for x in re.findall(r"[a-z0-9]+", re.sub(r"['’]s$", "", n[0]).lower()) if len(x) > 1]
            if any(x not in blob and x not in PLAIN and x.rstrip("s") not in blob for x in w):
                return f"{n[0]} is not in the facts"
        return None
    for line in text.split("\n"):
        if line.startswith("#"):
            out.append(line)
            continue
        keep = []
        for s in re.split(r"(?<=[.!?])\s+(?=[A-Z₹*\"“])", line):
            why = wrong(s) if s.strip() else None
            bad += [why] if why else []
            keep += [] if why else [s]
        got = " ".join(keep).strip()
        if re.sub(r"[-*•\s]", "", got) or not line.strip():
            out.append(got)
    out = [x for i, x in enumerate(out) if not x.startswith("#") or any(y.strip() and not y.startswith("#") for y in out[i + 1:next((j for j in range(i + 1, len(out)) if out[j].startswith("#")), len(out))])]
    return "\n".join(out).strip(), bad
