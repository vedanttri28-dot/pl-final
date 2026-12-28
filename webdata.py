"""Everything that touches the internet: logos, the NIFTY 50 quote, news.

Rules
  * Every network call has a short timeout and is wrapped in try/except.
    A failure returns None and the UI shows text or an "Offline" badge; it
    never raises into the page.
  * TLS is always verified. requests checks certificates against its own
    bundle (certifi); on some Windows machines that bundle lacks a root the
    OS trusts, so on an SSL error the call is retried with the operating
    system's certificate store. Verification is never switched off.
  * Nothing about the user or the data is sent anywhere: requests carry only
    a public domain, ticker or feed URL, under a generic User-Agent.
  * Fetched text (headlines) is untrusted: it is escaped before display and
    only http(s) links are kept.
"""
from __future__ import annotations

import base64
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from html import unescape
from urllib.parse import urljoin, urlparse

import pandas as pd
import requests
import streamlit as st

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
LOGO_DIR = os.path.join(ASSETS, "logos")
LOGO_DOMAINS = os.path.join(ASSETS, "logo_domains.csv")
FEEDS_FILE = os.path.join(ASSETS, "feeds.json")

UA = "Mozilla/5.0 (compatible; PLRadar/1.0)"
TIMEOUT = 8
MAX_BYTES = 2_000_000          # never read more than 2 MB from anyone
IST = timezone(timedelta(hours=5, minutes=30))
MISS_TTL = 7 * 24 * 3600       # retry a failed logo after a week


# ─────────────────────────────────────────────────────────────────────────────
#  HTTP
# ─────────────────────────────────────────────────────────────────────────────
def http_get(url, timeout=TIMEOUT):
    """GET a URL. Returns (status, bytes, content_type) or None on any failure."""
    if urlparse(url).scheme not in ("http", "https"):
        return None
    headers = {"User-Agent": UA, "Accept": "*/*"}
    try:
        r = requests.get(url, headers=headers, timeout=timeout, stream=True)
        body = r.raw.read(MAX_BYTES + 1, decode_content=True)
        return (r.status_code, body[:MAX_BYTES], r.headers.get("content-type", ""))
    except requests.exceptions.SSLError:
        pass                    # retry below with the OS certificate store
    except Exception:
        return None
    try:
        ctx = ssl.create_default_context()          # verified, OS trust store
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, context=ctx, timeout=timeout) as r:
            return (r.status, r.read(MAX_BYTES), r.headers.get("content-type", ""))
    except urllib.error.HTTPError as e:
        return (e.code, b"", "")
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────────
#  Live data never blocks a page: serve the last value, refresh behind it
# ─────────────────────────────────────────────────────────────────────────────
import threading

_STORE = {}            # key -> (fetched_at, value); one per server process, shared by every session
_JOBS = {}             # key -> threading.Event of the fetch running now
_LOCK = threading.Lock()


def _kick(key, thunk):
    """Start one background fetch for key (never two at once). Returns its Event."""
    with _LOCK:
        if key in _JOBS:
            return _JOBS[key]
        ev = _JOBS[key] = threading.Event()

    def run():
        try:
            _STORE[key] = (time.time(), thunk())
        except Exception:
            pass                                  # keep the last good value
        finally:
            with _LOCK:
                _JOBS.pop(key, None)
            ev.set()
    threading.Thread(target=run, daemon=True, name=f"live:{key[0]}").start()
    return ev


PAGE_WAITS = 1.5       # seconds one drawing of a page may wait for the internet, all its sources together


def _hold(ev, wait):
    """Wait for a first fetch, within what this drawing of the page has left. Ten slow quotes used to hold a page for 25 seconds.
    Outside a page (a background thread) the whole wait stands."""
    from streamlit.runtime.scriptrunner import get_script_run_ctx
    ctx = get_script_run_ctx(suppress_warning=True)
    if ctx is None:
        ev.wait(wait)
        return
    left = getattr(ctx, "_pl_waits", PAGE_WAITS)
    t = time.time()
    if left > 0:
        ev.wait(min(wait, left))
    ctx._pl_waits = left - (time.time() - t)


def live(ttl, wait=2.5, default=None):
    """Stale-while-revalidate. Fresh value: returned at once. Stale value: returned at once
    while a background thread refreshes it. No value yet: wait up to `wait` seconds for the
    first fetch, else return `default` (the next refresh of the panel fills it in).
    So a page never waits on the internet for more than `wait` seconds, and usually 0."""
    def deco(fn):
        def wrapper(*a, **k):
            key = (fn.__name__, a, tuple(sorted(k.items())))
            hit = _STORE.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
            ev = _kick(key, lambda: fn(*a, **k))
            if hit:
                return hit[1]
            _hold(ev, wait)
            hit = _STORE.get(key)
            return hit[1] if hit else default

        def clear():
            for k in [k for k in list(_STORE) if k[0] == fn.__name__]:
                _STORE.pop(k, None)
        wrapper.__wrapped__, wrapper.clear, wrapper.__name__ = fn, clear, fn.__name__
        wrapper.__doc__ = fn.__doc__
        return wrapper
    return deco


def ready(fn, *args):
    """True once fn(*args) has a stored value (fresh or stale)."""
    return (fn.__name__, args, ()) in _STORE


def seed(fn, args, value):
    """Put a value fetched in bulk into another live function's store (e.g. quotes -> stock_quote)."""
    _STORE[(fn.__name__, tuple(args), ())] = (time.time(), value)


# ─────────────────────────────────────────────────────────────────────────────
#  Logos
# ─────────────────────────────────────────────────────────────────────────────
@st.cache_data(show_spinner=False)
def _domains():
    try:
        d = pd.read_csv(LOGO_DOMAINS, dtype=str)
        return dict(zip(d["BB code"].str.strip().str.upper(), d["domain"].str.strip()))
    except Exception:
        return {}


def _safe(name):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")


def logo_path(bb_code):
    """Local path to the company's logo, fetching and caching it on first use.

    The domain comes from assets/logo_domains.csv (edit it to add names): a
    ticker alone does not say which website is the company's, and guessing
    from the name risks showing the wrong firm's logo. Sources, in order:
    Google's favicon service, then DuckDuckGo's. A definite miss (the services answered, without a logo) is remembered
    for a week; a failed connection is not, so logos return with the internet.
    """
    if not bb_code:
        return None
    domain = _domains().get(str(bb_code).strip().upper())
    if not domain:
        return None
    os.makedirs(LOGO_DIR, exist_ok=True)
    base = os.path.join(LOGO_DIR, _safe(bb_code))
    for ext in (".png", ".ico"):
        if os.path.exists(base + ext) and os.path.getsize(base + ext) > 0:
            return base + ext
    miss = base + ".miss"
    if os.path.exists(miss) and time.time() - os.path.getmtime(miss) < MISS_TTL:
        return None
    # Not on disk yet: download in the background; the monogram shows until it lands.
    _kick(("logo", bb_code), lambda: _fetch_logo(domain, base, miss))
    return None


def _fetch_logo(domain, base, miss):
    answered = False
    for url, ext in [(f"https://www.google.com/s2/favicons?domain={domain}&sz=128", ".png"),
                     (f"https://icons.duckduckgo.com/ip3/{domain}.ico", ".ico")]:
        res = http_get(url)
        answered = answered or res is not None
        # Google answers 404 (with a generic globe) for a domain it has no
        # icon for, so a 200 with an image body is a real logo.
        if res and res[0] == 200 and res[1] and res[2].startswith("image"):
            try:
                with open(base + ext, "wb") as fh:
                    fh.write(res[1])
                return base + ext
            except OSError:
                return None
    if answered:                 # a real "no logo", not a dropped connection
        try:
            open(miss, "w").close()
        except OSError:
            pass
    return None


def logo_html(company, bb_code, size=44):
    """An <img> for the logo, or a gold monogram when there is none."""
    try:
        p = logo_path(bb_code)
    except Exception:
        p = None
    if p:
        try:
            with open(p, "rb") as fh:
                b64 = base64.b64encode(fh.read()).decode()
            mime = "image/png" if p.endswith(".png") else "image/x-icon"
            return (f'<span class="logo" style="width:{size}px;height:{size}px">'
                    f'<img src="data:{mime};base64,{b64}" alt=""/></span>')
        except Exception:
            pass
    words = [w for w in re.sub(r"[^A-Za-z ]", " ", str(company)).split() if w.lower() not in ("the", "of", "and")]
    initials = "".join(w[0] for w in words[:2]).upper() or "•"
    return (f'<span class="logo mono" style="width:{size}px;height:{size}px;'
            f'font-size:{int(size * .38)}px">{initials}</span>')


# ─────────────────────────────────────────────────────────────────────────────
#  Live NIFTY 50
# ─────────────────────────────────────────────────────────────────────────────
@live(55, wait=2.5)
def nifty_quote():
    """NIFTY 50 last price and day change, or None when offline.

    Yahoo Finance's public chart endpoint first (the same call the stock
    quotes use); yfinance, if installed, only as a backup. Either way the
    quote is Yahoo's and can lag the exchange by a few minutes.
    """
    q = stock_quote.__wrapped__("^NSEI")
    if q is not None:
        return dict(q, source="Yahoo Finance")
    try:
        import yfinance as yf          # optional backup
        fi = yf.Ticker("^NSEI").fast_info
        price, prev = float(fi["last_price"]), float(fi["previous_close"])
        return dict(price=price, prev=prev, chg=price - prev, pct=(price / prev - 1) * 100,
                    time=datetime.now(IST), source="Yahoo Finance via yfinance")
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────────
#  News feeds
# ─────────────────────────────────────────────────────────────────────────────
# Public feeds, checked Dec 2026 to be current. Moneycontrol's public RSS was
# left out: its newest items were from 2024. Edit on the Data tab.
DEFAULT_FEEDS = [
    "https://www.livemint.com/rss/markets",
    "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
    "https://www.business-standard.com/rss/markets-106.rss",
    "https://news.google.com/rss/search?q=Sensex+OR+Nifty+OR+RBI+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
    "https://news.google.com/rss/search?q=India+geopolitics+OR+tariff+OR+crude+OR+war+OR+Fed+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
]
MAX_FEEDS = 12


def load_feeds():
    """Feeds from assets/feeds.json; the defaults when the file is absent."""
    if not os.path.exists(FEEDS_FILE):
        return list(DEFAULT_FEEDS)
    try:
        with open(FEEDS_FILE, encoding="utf-8") as fh:
            v = json.load(fh)
        return [u for u in v if isinstance(u, str) and urlparse(u).scheme in ("http", "https")][:MAX_FEEDS]
    except Exception:
        return list(DEFAULT_FEEDS)


def feeds_json(urls):
    return json.dumps(list(dict.fromkeys(urls))[:MAX_FEEDS], indent=2)


def write_feeds(urls):
    os.makedirs(ASSETS, exist_ok=True)
    with open(FEEDS_FILE, "w", encoding="utf-8") as fh:
        fh.write(feeds_json(urls))


def _text(s):
    s = unescape(unescape(s or "")).replace("#39;", "'")      # some feeds escape twice
    s = re.sub(r"<[^>]+>", " ", s)
    return " ".join(s.split())


def _local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def _parse_xml(body, base):
    # Refuse entity declarations outright: a feed has no business defining
    # them, and they are the vehicle for XML expansion attacks.
    head = body[:4096].decode("utf-8", "ignore")
    if "<!ENTITY" in head.upper():
        return []
    root = ET.fromstring(body)
    items = []
    for el in root.iter():
        name = _local(el.tag)
        if name not in ("item", "entry"):
            continue
        title = link = date = ""
        for ch in el:
            n = _local(ch.tag)
            if n == "title":
                title = _text(ch.text)
            elif n == "link":
                link = ch.get("href") or (ch.text or "").strip()
            elif n in ("pubdate", "updated", "published", "date"):
                date = (ch.text or "").strip()
        if title:
            items.append(dict(title=title, link=urljoin(base, link) if link else base, date=date))
    return items


def _parse_html(body, base):
    html = body.decode("utf-8", "ignore")
    # 1. A page that advertises its feed: follow it
    m = re.search(r'<link[^>]+type=["\']application/(?:rss|atom)\+xml["\'][^>]*>', html, re.I)
    if m:
        h = re.search(r'href=["\']([^"\']+)["\']', m.group(0), re.I)
        if h:
            return ("feed", urljoin(base, unescape(h.group(1))))
    # 2. Otherwise the page's own headlines: linked h1-h3 text, in page order
    items = []
    for hm in re.finditer(r"<h[1-3][^>]*>(.*?)</h[1-3]>", html, re.I | re.S):
        inner = hm.group(1)
        title = _text(inner)
        if len(title) < 18 or len(title) > 220:
            continue
        a = re.search(r'href=["\']([^"\']+)["\']', inner, re.I)
        items.append(dict(title=title, link=urljoin(base, unescape(a.group(1))) if a else base, date=""))
    return ("items", items)


def _when(text):
    try:
        t = pd.to_datetime(text, utc=True)
        return None if pd.isna(t) else t.tz_convert(IST).to_pydatetime()
    except Exception:
        return None


@live(240, wait=3, default={"ok": False, "items": [], "source": "", "loading": True})
def fetch_headlines(url, n=3):
    """Latest n headlines from an RSS/Atom feed or a web page.

    Returns {"ok": bool, "items": [...], "source": domain}. Never raises.
    """
    src = urlparse(url).netloc
    try:
        res = http_get(url)
        if not res or res[0] != 200 or not res[1]:
            return dict(ok=False, items=[], source=src)
        body, ctype = res[1], res[2].lower()
        items = []
        looks_xml = "xml" in ctype or body.lstrip()[:5] in (b"<?xml", b"<rss ", b"<feed")
        if looks_xml:
            items = _parse_xml(body, url)
        else:
            kind, val = _parse_html(body, url)
            if kind == "feed":
                r2 = http_get(val)
                if r2 and r2[0] == 200:
                    items = _parse_xml(r2[1], val)
            else:
                items = val
        clean = []
        for it in items:
            link = it["link"] if urlparse(it["link"]).scheme in ("http", "https") else url
            ts = _when(it["date"])
            if ts is not None and (datetime.now(IST) - ts).days >= 3:
                continue                       # stale: a feed that stopped updating
            clean.append(dict(title=it["title"][:220], link=link, date=it["date"][:40], source=src, ts=ts))
            if len(clean) >= n:
                break
        return dict(ok=bool(clean), items=clean, source=src)
    except Exception:
        return dict(ok=False, items=[], source=src)


# ─────────────────────────────────────────────────────────────────────────────
#  Live stock quotes (NSE, via Yahoo Finance)
# ─────────────────────────────────────────────────────────────────────────────
SYMBOLS_FILE = os.path.join(ASSETS, "nse_symbols.csv")
_STOP = {"ltd", "limited", "the", "and", "of", "co", "company", "corporation", "corp", "india", "inc", "plc"}


def _tokens(name):
    s = re.sub(r"[^a-z0-9 ]", " ", str(name).lower().replace("&", " and "))
    return [t for t in s.split() if t not in _STOP]


def names_match(a, b):
    """Strict enough to refuse a different company: first meaningful word must
    agree, and most of the words must overlap."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    if ta[0][:5] != tb[0][:5]:
        return False
    sa, sb = set(ta), set(tb)
    return len(sa & sb) / min(len(sa), len(sb)) >= 0.5


@st.cache_data(show_spinner=False)
def _symbols():
    try:
        d = pd.read_csv(SYMBOLS_FILE, dtype=str, keep_default_na=False)
        return dict(zip(d["BB code"].str.strip().str.upper(), d["symbol"].str.strip()))
    except Exception:
        return {}


def search_symbol(company):
    """Find the NSE symbol for a company name. Returns (symbol, yahoo_name) or None."""
    from urllib.parse import urlencode
    q = re.sub(r"\b(Ltd|Limited)\.?$", "", str(company)).strip()
    res = http_get("https://query2.finance.yahoo.com/v1/finance/search?"
                   + urlencode({"q": q, "quotesCount": 8, "newsCount": 0}))
    if not res or res[0] != 200:
        return None
    try:
        for x in json.loads(res[1]).get("quotes", []):
            sym, ex = x.get("symbol", ""), x.get("exchange", "")
            nm = x.get("longname") or x.get("shortname") or ""
            if ex == "NSI" and sym.endswith(".NS") and names_match(company, nm):
                return sym, nm
    except Exception:
        return None
    return None


def symbol_for(bb_code):
    """NSE symbol for a BB code, from assets/nse_symbols.csv (blank = no confident match)."""
    if not bb_code:
        return None
    return _symbols().get(str(bb_code).strip().upper()) or None


@live(55, wait=2.5)
def stock_quote(symbol):
    """Last price and day change for an NSE symbol, or None when offline."""
    if not symbol:
        return None
    from urllib.parse import quote as _q
    res = http_get(f"https://query1.finance.yahoo.com/v8/finance/chart/{_q(symbol)}?range=1d&interval=5m")
    try:
        if not res or res[0] != 200:
            return None
        meta = json.loads(res[1])["chart"]["result"][0]["meta"]
        price = float(meta["regularMarketPrice"])
        prev = float(meta.get("chartPreviousClose") or meta.get("previousClose"))
        t = datetime.fromtimestamp(int(meta.get("regularMarketTime", time.time())), IST)
        f = lambda k: float(meta[k]) if meta.get(k) is not None else None
        return dict(price=price, prev=prev, chg=price - prev, pct=(price / prev - 1) * 100, time=t,
                    symbol=symbol, hi52=f("fiftyTwoWeekHigh"), lo52=f("fiftyTwoWeekLow"),
                    day_hi=f("regularMarketDayHigh"), day_lo=f("regularMarketDayLow"),
                    tz=meta.get("exchangeTimezoneName") or "",
                    fresh=(time.time() - t.timestamp()) < 20 * 60)
    except Exception:
        return None


@live(6 * 3600, wait=2.5, default=[])
def corp_events(symbol, years=3):
    """Dividends and splits/bonus for an NSE symbol over the last `years`, newest first, from
    the exchange data Yahoo republishes. [] when offline or none. Each: dict(date, kind, text)."""
    if not symbol:
        return []
    from urllib.parse import quote as _q
    res = http_get(f"https://query1.finance.yahoo.com/v8/finance/chart/{_q(symbol)}"
                   f"?range={int(years)}y&interval=1mo&events=div%7Csplit")
    try:
        if not res or res[0] != 200:
            return []
        ev = json.loads(res[1])["chart"]["result"][0].get("events") or {}
        out = []
        for d in (ev.get("dividends") or {}).values():
            out.append(dict(date=datetime.fromtimestamp(int(d["date"]), IST), kind="Dividend",
                            text=f"₹{float(d['amount']):,.2f} a share"))
        for d in (ev.get("splits") or {}).values():
            num, den = d.get("numerator"), d.get("denominator")
            ratio = d.get("splitRatio") or f"{num:g}:{den:g}"
            out.append(dict(date=datetime.fromtimestamp(int(d["date"]), IST), kind="Split / bonus",
                            text=f"{ratio} (new : old shares)"))
        return sorted(out, key=lambda e: e["date"], reverse=True)
    except Exception:
        return []


# ─────────────────────────────────────────────────────────────────────────────
#  NSE: board meetings (results), corporate actions, IPOs
# ─────────────────────────────────────────────────────────────────────────────
NSE = "https://www.nseindia.com"
_NSE_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
           "Chrome/126 Safari/537.36")       # NSE refuses non-browser clients; generic, nothing personal


def nse_json(path, most=None):
    """GET an NSE JSON feed (verified TLS, OS trust store). None when NSE refuses or is offline. most: bytes to read, for a feed known to be long."""
    import http.cookiejar
    try:
        op = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()),
                                         urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        req = urllib.request.Request(NSE + path, headers={"User-Agent": _NSE_UA, "Referer": NSE + "/",
                                                          "Accept": "application/json, text/plain, */*",
                                                          "Accept-Language": "en-US,en;q=0.9"})
        with op.open(req, timeout=TIMEOUT) as r:
            return json.loads(r.read(most or MAX_BYTES)) if r.status == 200 else None
    except Exception:
        return None


def _nse_date(x):
    try:
        return datetime.strptime(str(x).strip()[:11], "%d-%b-%Y")
    except Exception:
        return None


@live(3 * 3600, wait=2.5, default=[])
def nse_results():
    """Upcoming board meetings that consider financial results: [dict(symbol, company, date, purpose)].
    [] when NSE is unreachable."""
    j = nse_json("/api/event-calendar")
    out = []
    for e in j if isinstance(j, list) else []:
        text = f"{e.get('purpose', '')} {e.get('bm_desc', '')}"
        d = _nse_date(e.get("date"))
        if d and re.search(r"financial results|quarterly results|audited results|unaudited", text, re.I):
            out.append(dict(symbol=str(e.get("symbol", "")).strip(), company=e.get("company", ""), date=d,
                            purpose=str(e.get("purpose", "")).strip()))
    return out


@live(3 * 3600, wait=2.5, default={})
def nse_corp_actions():
    """Announced corporate actions (dividend, split, bonus, buyback, rights...), by symbol:
    {symbol: [dict(subject, ex, record)]}. {} when NSE is unreachable."""
    j = nse_json("/api/corporates-corporateActions?index=equities")
    out = {}
    for e in j if isinstance(j, list) else []:
        sym = str(e.get("symbol", "")).strip().upper()
        if sym:
            out.setdefault(sym, []).append(dict(subject=str(e.get("subject", "")).strip(),
                                                ex=_nse_date(e.get("exDate")), record=_nse_date(e.get("recDate"))))
    return out


@live(3 * 3600, wait=2.5, default=[])
def nse_ipos():
    """IPOs open now and coming up: [dict(name, symbol, status, start, end, price, kind, board)]."""
    out, seen = [], set()
    for path in ("/api/ipo-current-issue", "/api/all-upcoming-issues?category=ipo"):
        j = nse_json(path)
        for e in j if isinstance(j, list) else []:
            k = (e.get("symbol"), e.get("issueStartDate"))
            if k in seen:
                continue
            seen.add(k)
            out.append(dict(name=e.get("companyName", ""), symbol=e.get("symbol", ""), status=e.get("status", ""),
                            start=_nse_date(e.get("issueStartDate")), end=_nse_date(e.get("issueEndDate")),
                            price=str(e.get("issuePrice") or "").replace("Rs.", "₹"), kind=e.get("issueType", ""),
                            board="SME" if str(e.get("series", "")).upper() == "SME" else "Main board"))
    return sorted(out, key=lambda x: x["start"] or datetime.max)


# ─────────────────────────────────────────────────────────────────────────────
#  The 9:15 board: many quotes at once, news from all feeds, links to the book
# ─────────────────────────────────────────────────────────────────────────────
TAPE = {
    "India": [("NIFTY 50", "^NSEI"), ("BANK NIFTY", "^NSEBANK"), ("SENSEX", "^BSESN"),
              ("MIDCAP 100", "NIFTY_MIDCAP_100.NS"), ("INDIA VIX", "^INDIAVIX")],
    "Overnight": [("S&P 500", "^GSPC"), ("NASDAQ", "^IXIC"), ("DOW", "^DJI"), ("FTSE 100", "^FTSE"),
                  ("NIKKEI", "^N225"), ("HANG SENG", "^HSI"), ("SHANGHAI", "000001.SS")],
    "Macro": [("USD/INR", "INR=X"), ("US 10Y", "^TNX"), ("DOLLAR INDEX", "DX-Y.NYB"), ("BRENT", "BZ=F"),
              ("GOLD", "GC=F"), ("SILVER", "SI=F")],
    "Sectors": [("BANK", "^NSEBANK"), ("FIN SERVICES", "NIFTY_FIN_SERVICE.NS"), ("IT", "^CNXIT"),
                ("AUTO", "^CNXAUTO"), ("PHARMA", "^CNXPHARMA"), ("FMCG", "^CNXFMCG"), ("METAL", "^CNXMETAL"),
                ("REALTY", "^CNXREALTY"), ("ENERGY", "^CNXENERGY"), ("PSU BANK", "^CNXPSUBANK"),
                ("INFRA", "^CNXINFRA")],
}


@live(55, wait=3, default={})
def quotes(symbols):
    """{symbol: quote or None} for many symbols, fetched in parallel. Raises only when every symbol failed,
    which the live() wrapper turns into "keep the last good value"; callers of quotes() never see it."""
    from concurrent.futures import ThreadPoolExecutor
    syms = [s for s in dict.fromkeys(symbols) if s]
    if not syms:
        return {}
    def one(sym):                       # a price another call fetched in the last 30 s is not asked for again
        at, q = _STORE.get(("stock_quote", (sym,), ()), (0, None))
        return q if q is not None and time.time() - at < 30 else stock_quote.__wrapped__(sym)
    try:
        with ThreadPoolExecutor(max_workers=min(16, len(syms))) as ex:
            got = list(ex.map(one, syms))
    except Exception:
        got = [None] * len(syms)
    if not any(got):
        # nothing came back (throttled or offline): raise so the live store keeps the last good prices
        # and the next call fetches again, instead of caching "all offline" for a minute
        raise RuntimeError("no quotes")
    for sym, q in zip(syms, got):
        if q is not None:
            seed(stock_quote, (sym,), q)
    return dict(zip(syms, got))


@live(240, wait=4, default=([], []))
def all_headlines(feeds, n_each=12):
    """Every feed's latest headlines, de-duplicated, newest first.
    Returns (items, offline_sources)."""
    from concurrent.futures import ThreadPoolExecutor
    items, offline, seen = [], [], set()
    try:
        with ThreadPoolExecutor(max_workers=max(1, min(8, len(feeds)))) as ex:
            res = list(ex.map(lambda u: fetch_headlines.__wrapped__(u, n_each), feeds))
    except Exception:
        return [], [urlparse(u).netloc for u in feeds]
    for r in res:
        if not r["ok"]:
            offline.append(r["source"])
        for it in r["items"]:
            k = re.sub(r"[^a-z0-9]", "", it["title"].lower())[:60]
            if k not in seen:
                seen.add(k)
                items.append(it)
    far = datetime(1970, 1, 1, tzinfo=IST)
    items.sort(key=lambda it: it.get("ts") or far, reverse=True)
    return items, offline


def last_close_ist(now=None):
    """The last NSE close (15:30 IST) before now, skipping weekends."""
    now = now or datetime.now(IST)
    t = now.replace(hour=15, minute=30, second=0, microsecond=0)
    if now < t:
        t -= timedelta(days=1)
    while t.weekday() >= 5:
        t -= timedelta(days=1)
    return t


# Macro words -> the pooled sectors they bear on. Plain keyword matches: a
# tag only says the headline mentions the word, not what it means.
THEMES = [
    (r"\b(crude|brent|opec|oil price)", "Crude & oil", ["Crude Oil", "Gas Transmission", "Aviation", "Chemicals"]),
    (r"\b(rbi|repo rate|rate cut|rate hike|monetary policy|liquidity|deposit)", "RBI & rates", ["Financials", "Realty"]),
    (r"\b(fed\b|us fed|fomc|powell|us yields?|treasur)", "Fed & US rates", ["IT", "Financials"]),
    (r"\b(defen[cs]e|missile|army|navy)", "Defence", ["Capital Goods", "Ship Building"]),
    (r"\b(war\b|wars\b|geopolit|sanction|iran|israel|russia|ukraine|china border|pakistan|border tension|ceasefire|missile strike|strait of hormuz|red sea)",
     "Geopolitics", ["Crude Oil", "Aviation", "Capital Goods", "Ship Building", "Logistics"]),
    (r"\b(inflation|cpi|wpi|gdp|iip|pmi|recession|slowdown|growth forecast|fiscal deficit)", "Inflation & growth",
     ["Financials", "FMCG", "Consumer Durables", "Automobile & Ancillaries", "Realty"]),
    (r"\b(tariff|trade deal|trade war|export curb|cepa|fta\b)", "Trade & tariffs", ["IT", "Textile", "Healthcare"]),
    (r"\b(rupee|usd/inr|forex)", "Rupee", ["IT", "Healthcare"]),
    (r"\b(gold price|gold rate|bullion)", "Gold", ["Diamond & Jewellery", "Financials"]),
    (r"\b(steel|copper|aluminium|metal prices|iron ore)", "Metals", ["Iron & Steel", "Non - Ferrous Metals", "Mining"]),
    (r"\b(usfda|pharma|drug)", "Pharma", ["Healthcare"]),
    (r"\b(monsoon|rural demand|kharif|rabi)", "Monsoon & rural", ["FMCG", "Automobile & Ancillaries", "Agri"]),
    (r"\b(auto sales|ev\b|electric vehicle|car sales|two-wheeler)", "Autos", ["Automobile & Ancillaries"]),
    (r"\b(telecom|spectrum|5g|arpu)", "Telecom", ["Telecom"]),
    (r"\b(cement)", "Cement", ["Construction Materials"]),
    (r"\b(sebi|irdai|budget|gst|fii|fpi|dii|tax cut|tax hike|windfall tax|export duty|import duty)", "Policy & flows", ["Financials"]),
    (r"\b(ipo|listing|drhp|anchor investors?|grey market|gmp)\b", "IPOs", []),
    (r"\b(merger|amalgamat|acqui(re|res|red|sition)|takeover|open offer|stake sale|stake buy|block deal)", "M&A & stakes", []),
    (r"\b(demerg|spin[- ]?off|hive[- ]?off|scheme of arrangement)", "Demergers", []),
    (r"\b(dividend|buy-?back|bonus issue|bonus shares|stock split|share split|record date|rights issue)", "Payouts & buybacks", []),
    (r"\b(q[1-4] results?|quarterly results?|earnings|net profit|board meeting)", "Results", []),
]


MACRO_THEMES = ("RBI & rates", "Fed & US rates", "Crude & oil", "Geopolitics", "Trade & tariffs", "Rupee",
                "Inflation & growth", "Policy & flows", "Metals", "Gold", "Monsoon & rural")
MAJOR = re.compile(r"\b(hike[sd]?|cuts?|slash|surge[sd]?|soar[s]?|jump[s]?|plunge[sd]?|crash(es|ed)?|tumble[sd]?|"
                   r"slump[s]?|record|highest|lowest|war|attack|strike[s]?|sanction[s]?|ban[s]?|emergency|default|"
                   r"downgrade[sd]?|upgrade[sd]?|shock|tariffs? on|escalat\w*|ceasefire|recession|unexpected|surprise)\b", re.I)


def publisher(it):
    """The real publisher: Google News puts it after the last ' - ' in the title."""
    t, src = it.get("title", ""), it.get("source", "")
    if "news.google" in src and " - " in t:
        return t.rsplit(" - ", 1)[1].strip()
    return src.replace("www.", "")


def clean_title(it):
    t = it.get("title", "")
    return t.rsplit(" - ", 1)[0].strip() if "news.google" in it.get("source", "") and " - " in t else t


def macro_alerts(items, hours=18):
    """Macro headlines from the last `hours`, newest first, de-duplicated by theme + first words.
    Each item gets 'macro' (its macro themes) and 'major' (a strong-move word in the headline).
    Fixed keyword rules only: nothing is judged good or bad."""
    now = datetime.now(IST)
    out, seen = [], set()
    for it in items:
        ts = it.get("ts")
        if ts is None or (now - ts).total_seconds() > hours * 3600:
            continue
        mt = [t for t in it.get("themes", []) if t in MACRO_THEMES]
        if not mt:
            continue
        k = (mt[0], re.sub(r"[^a-z]", "", clean_title(it).lower())[:40])
        if k in seen:
            continue
        seen.add(k)
        out.append({**it, "macro": mt, "major": bool(MAJOR.search(it.get("title", "")))})
    return out


_NAME_IDX = {}


def _name_index(names):
    """{alias: companies}, the alias lengths, and each company's order, built once per name book. Matching a
    headline was one regex per alias per company (thousands, beyond re's cache, so recompiled every headline):
    it grew with every house added and cost ~0.4 s a headline."""
    key = hash(tuple((co, tuple(al)) for co, al in names.items()))
    idx = _NAME_IDX.get(key)
    if idx is None:
        by, order = {}, {}
        for i, (co, al) in enumerate(names.items()):
            order[co] = i
            for a in al:
                if a and len(a) >= 3:
                    by.setdefault(a.lower(), []).append(co)
        idx = (by, sorted({len(a) for a in by}), order)
        if len(_NAME_IDX) > 8:
            _NAME_IDX.clear()
        _NAME_IDX[key] = idx
    return idx


def _alnum(c):
    return ("a" <= c <= "z") or ("0" <= c <= "9")


def _companies_in(t, names):
    """Companies whose alias stands alone in t (no letter or digit either side): the same rule as before."""
    by, lens, order = _name_index(names)
    found = set()
    for i in range(1, len(t)):
        if _alnum(t[i - 1]):
            continue
        for n in lens:
            j = i + n
            if j > len(t):
                break
            cos = by.get(t[i:j])
            if cos and (j == len(t) or not _alnum(t[j])):
                found.update(cos)
    return sorted(found, key=order.get)


def link_headline(title, names, sectors=()):
    """What a headline touches. names: {company: [names to look for]}.
    Returns dict(companies=[...], themes=[...], sectors=[...])."""
    t = " " + title.lower() + " "
    cos = _companies_in(t, names) if names else []
    themes, secs = [], []
    for pat, name, ss in THEMES:
        if re.search(pat, t):
            themes.append(name)
            secs += [x for x in ss if not sectors or x in sectors]
    for sname in sectors:
        if len(sname) > 3 and sname.lower() not in ("others", "trading", "diversified", "ratings") and \
                re.search(r"(?<![a-z])" + re.escape(sname.lower()) + r"(?![a-z])", t):
            secs.append(sname)
    return dict(companies=cos, themes=themes, sectors=list(dict.fromkeys(secs)))


TAPE_SYMS = tuple(dict.fromkeys(sym for g in TAPE.values() for _, sym in g))


def prewarm(feeds, book_syms=()):
    """Start every live fetch in the background at once (no waiting), so the first page
    a broker opens already has prices, news and NSE data, or gets them within seconds."""
    jobs = [(all_headlines, (tuple(feeds),)), (quotes, (TAPE_SYMS,)), (nse_results, ()),
            (nse_corp_actions, ()), (nse_ipos, ())]
    if book_syms:
        jobs.append((quotes, (tuple(book_syms),)))
    for f, a in jobs:
        key = (f.__name__, a, ())
        if key not in _STORE:
            _kick(key, lambda f=f, a=a: f.__wrapped__(*a))


# ─────────────────────────────────────────────────────────────────────────────
#  News history for one company (Google News search, month by month)
# ─────────────────────────────────────────────────────────────────────────────
def _gnews_month(query, start, end):
    from urllib.parse import quote_plus
    url = (f"https://news.google.com/rss/search?q={quote_plus(query)}+after:{start:%Y-%m-%d}+before:{end:%Y-%m-%d}"
           "&hl=en-IN&gl=IN&ceid=IN:en")
    res = http_get(url)
    if not res or res[0] != 200 or not res[1]:
        return []
    out = []
    for it in _parse_xml(res[1], url):
        ts = _when(it["date"])
        if ts is None:
            continue
        out.append(dict(title=it["title"][:220], link=it["link"], date=it["date"][:40],
                        source="news.google.com", ts=ts))
    return out


@live(6 * 3600, wait=6, default=[])
def news_history(name, months=6):
    """Headlines naming `name` over the last `months`, oldest first, de-duplicated by title.
    One Google News search per calendar month (each returns up to ~100). [] when offline."""
    from concurrent.futures import ThreadPoolExecutor
    now = datetime.now(IST).replace(tzinfo=None)
    edges = [(now.replace(day=1) - pd_offset(i)) for i in range(months, -1, -1)]
    spans = [(edges[i], edges[i + 1] if i + 1 < len(edges) else now) for i in range(len(edges))]
    spans[-1] = (edges[-1], now + timedelta(days=1))
    q = name if name.startswith('"') else f'"{name}"'
    with ThreadPoolExecutor(max_workers=6) as ex:
        got = list(ex.map(lambda se: _gnews_month(q, *se), spans))
    seen, out = set(), []
    for it in sorted((x for g in got for x in g), key=lambda x: x["ts"]):
        k = re.sub(r"[^a-z0-9]", "", clean_title(it).lower())[:70]
        if k in seen:
            continue
        seen.add(k)
        out.append(it)
    return out


def pd_offset(months_back):
    """A timedelta-like step back by whole calendar months from the 1st (no pandas needed here)."""
    class _M:
        def __init__(self, n): self.n = n
        def __rsub__(self, d):
            y, m = d.year, d.month - self.n
            while m <= 0:
                m += 12; y -= 1
            return d.replace(year=y, month=m, day=1)
    return _M(months_back)


# ─────────────────────────────────────────────────────────────────────────────
#  BSE: forthcoming results (preferred over NSE), and last year's result dates
MEET_RX = re.compile(r"analyst|con\.? ?call|conference call|earnings call|investors?'? (meet|call|conference)", re.I)
PAST_RX = re.compile(r"\b(transcripts?|recordings?|audio|outcome|(?<!be )held on|concluded|presentation|newspaper)\b", re.I)
_MON = "january february march april may june july august september october november december".split()
_DAY_RX = re.compile(r"\b(?:(\d{1,2})(?:st|nd|rd|th)?[ -]+(?:of )?([A-Za-z]{3,9})|([A-Za-z]{3,9}) (\d{1,2})(?:st|nd|rd|th)?),?[ -]+(20\d\d)\b")


def call_date(text, filed):
    """The day of the call when the notice's own words give one on or after the day it was filed; None when it is only inside the attached letter.
    The end of a quarter ("quarter ended December 31, 2026") is not a call."""
    for m in _DAY_RX.finditer(text):
        mon = next((i for i, n in enumerate(_MON, 1) if len(m[2] or m[3]) >= 3 and n.startswith((m[2] or m[3]).lower())), None)
        if not mon or re.search(r"\b(end(ed|ing)|dated|regulations?,?)\s*(on )?$", text[:m.start()], re.I):
            continue
        try:
            d = datetime(int(m[5]), mon, int(m[1] or m[4]))
        except ValueError:
            continue
        if d.date() >= filed.date():
            return d
    return None


def call_notices(rows):
    """Notices of a coming analyst or investor call among NSE announcements: [dict(symbol, company, filed, date or None, text, link)], one per company and day."""
    out, seen = [], set()
    for e in rows:
        text = re.sub(r"\s+", " ", str(e.get("attchmntText") or "")).strip()
        filed = _nse_date(e.get("an_dt"))
        if not filed or not MEET_RX.search(f"{e.get('desc', '')} {text}") or PAST_RX.search(text):
            continue
        d, sym = call_date(text, filed), str(e.get("symbol", "")).strip()
        if (sym, d or filed) in seen:
            continue
        seen.add((sym, d or filed))
        link = str(e.get("attchmntFile") or "")
        out.append(dict(symbol=sym, company=e.get("sm_name", ""), filed=filed, date=d, text=text[:240], link=link if link.startswith("https://") else ""))
    return out


@live(3 * 3600, wait=1, default=None)
def coming_calls(days=14):
    """Call notices filed with NSE in the last days, asked for one day at a time: a busy day alone is over 1 MB. None while it is loading or when NSE does not answer."""
    from concurrent.futures import ThreadPoolExecutor
    now = datetime.now(IST)

    def day(n):
        d = f"{now - timedelta(days=n):%d-%m-%Y}"
        j = nse_json(f"/api/corporate-announcements?index=equities&from_date={d}&to_date={d}", 8_000_000)
        if not isinstance(j, list):
            raise TimeoutError("NSE did not answer")            # half a list is never stored as the whole one
        return call_notices(j)
    with ThreadPoolExecutor(3) as ex:                           # three days at a time: each is let go of before the next is read
        return [e for rows in ex.map(day, range(days)) for e in rows]


# ─────────────────────────────────────────────────────────────────────────────
BSE_API = "https://api.bseindia.com/BseIndiaAPI/api"


def bse_json(path):
    """GET a BSE India API feed (verified TLS, OS trust store). None when BSE refuses or is offline."""
    try:
        req = urllib.request.Request(BSE_API + path, headers={
            "User-Agent": _NSE_UA, "Referer": "https://www.bseindia.com/", "Origin": "https://www.bseindia.com",
            "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9"})
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=ssl.create_default_context()) as r:
            return json.loads(r.read(MAX_BYTES)) if r.status == 200 else None
    except Exception:
        return None


def _any_date(x):
    s = str(x or "").strip()
    for fmt in ("%d %b %Y", "%d-%b-%Y", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%d %B %Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s[:len(datetime(2026, 12, 15).strftime(fmt))] if "T" not in fmt else s[:19], fmt)
        except Exception:
            continue
    return None


def _pick(d, *names):
    low = {str(k).lower(): v for k, v in d.items()}
    for n in names:
        v = low.get(n.lower())
        if v not in (None, ""):
            return v
    return None


@live(3 * 3600, wait=2.5, default=[])
def bse_results():
    """BSE's forthcoming results list: [dict(symbol, company, date, purpose, scrip)]. [] when BSE is unreachable."""
    j = bse_json("/Corpforthresults/w")
    rows = j if isinstance(j, list) else (j.get("Table") or j.get("Table1") or []) if isinstance(j, dict) else []
    out = []
    for e in rows:
        if not isinstance(e, dict):
            continue
        d = _any_date(_pick(e, "meeting_date", "MeetingDate", "Date", "BM_DT", "result_date"))
        sym = _pick(e, "short_name", "scrip_id", "SCRIP_ID", "symbol", "ShortName")
        if d and sym:
            out.append(dict(symbol=str(sym).strip(), company=str(_pick(e, "Long_Name", "LONG_NAME", "scrip_name",
                                                                       "company") or sym).strip(),
                            date=d, purpose="Results (BSE)", scrip=str(_pick(e, "scrip_Code", "SCRIP_CD") or "")))
    return out


_RES_RX = re.compile(r"financial results|quarterly results|audited results|unaudited|results? of the company", re.I)


def _nse_board_meetings(start, end):
    """NSE corporate board-meeting intimations (filed by the company) whose text mentions results."""
    from urllib.parse import quote
    j = nse_json(f"/api/corporate-board-meetings?index=equities&from_date={quote(start)}&to_date={quote(end)}")
    out = []
    for e in j if isinstance(j, list) else []:
        d = _nse_date(e.get("bm_date"))
        if d and _RES_RX.search(f"{e.get('bm_purpose', '')} {e.get('bm_desc', '')}"):
            out.append(dict(symbol=str(e.get("bm_symbol", "")).strip(), company=e.get("sm_name", ""), date=d,
                            purpose="Board meeting: results", src="NSE board meeting", link=e.get("ixbrl") or ""))
    return out


@live(3 * 3600, wait=3, default=[])
def nse_board_results(start, end):
    return _nse_board_meetings(start, end)


def _nse_deals(kind, start, end):
    """NSE's block or bulk deals as its site's own CSV download: the JSON feed stops at 70 rows. None when NSE does not answer."""
    import csv
    import http.cookiejar
    import io
    op = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    req = urllib.request.Request(f"{NSE}/api/historicalOR/bulk-block-short-deals?optionType={kind}_deals&from={start}&to={end}&csv=true",
                                 headers={"User-Agent": _NSE_UA, "Referer": NSE + "/", "Accept": "*/*"})
    try:
        with op.open(req, timeout=20) as r:
            t = r.read(8_000_000).decode("utf-8-sig", "replace")
    except Exception:
        return None
    rows = list(csv.reader(io.StringIO(t)))
    if not rows or [c.strip() for c in rows[0][:5]] != ["Date", "Symbol", "Security Name", "Client Name", "Buy / Sell"]:
        return None                                       # an error page, or a new layout: say nothing rather than misread it
    n = lambda x: float(str(x).replace(",", ""))
    out = []
    for r in rows[1:]:
        try:
            out.append(dict(date=_nse_date(r[0]).strftime("%Y-%m-%d"), symbol=r[1].strip(), name=r[2].strip(), client=r[3].strip(), side=r[4].strip().upper(),
                            qty=n(r[5]), price=n(r[6]), kind=kind))
        except (ValueError, IndexError, AttributeError):
            continue
    return out


@live(30 * 60, wait=6, default=[])
def big_deals(start, end):
    """Every NSE block and bulk deal from start to end ('01-12-2026'): [dict(date, symbol, name, client, side, qty, price, kind)]."""
    a, b = _nse_deals("block", start, end), _nse_deals("bulk", start, end)
    if a is None or b is None:
        raise TimeoutError("NSE did not answer")         # not stored: half a list would read as "no deals"
    return a + b


def _yahoo_opener():
    import http.cookiejar
    op = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()),
                                     urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    try:
        op.open(urllib.request.Request("https://fc.yahoo.com", headers={"User-Agent": _NSE_UA}), timeout=TIMEOUT)
    except Exception:
        pass                                   # a 404 here still sets the cookie
    crumb = op.open(urllib.request.Request("https://query1.finance.yahoo.com/v1/test/getcrumb",
                                           headers={"User-Agent": _NSE_UA}), timeout=TIMEOUT).read().decode().strip()
    return op, crumb


_YAHOO = {}            # symbol -> (asked_at, (date, is_estimate) or None): one answer per company, whichever page asked


def yahoo_known(symbols):
    """What Yahoo has already said about these symbols: {symbol: (date, is_estimate)}."""
    return {s: _YAHOO[s][1] for s in symbols if _YAHOO.get(s, (0, None))[1]}


@live(1800, wait=6, default={})
def yahoo_earnings(symbols):
    """{symbol: (date, is_estimate)} for NSE symbols (tuple, without .NS) from Yahoo's calendarEvents. An answer is kept for 12 hours;
    a refusal or a time-out is not an answer, so that company is asked about again at the next refresh."""
    from concurrent.futures import ThreadPoolExecutor
    todo = [s for s in symbols if time.time() - _YAHOO.get(s, (0,))[0] > 12 * 3600]
    if not todo:
        return yahoo_known(symbols)
    try:
        op, crumb = _yahoo_opener()
    except Exception:
        return yahoo_known(symbols)

    def one(sym):
        try:
            u = (f"https://query1.finance.yahoo.com/v10/finance/quoteSummary/{urllib.parse.quote(sym)}.NS"
                 f"?modules=calendarEvents&crumb={crumb}")
            j = json.loads(op.open(urllib.request.Request(u, headers={"User-Agent": _NSE_UA}), timeout=TIMEOUT).read())
        except urllib.error.HTTPError as e:
            if e.code != 404:
                return                         # 429, 5xx: refused, not answered
            j = {}
        except Exception:
            return
        try:
            ev = j["quoteSummary"]["result"][0]["calendarEvents"]["earnings"]
            got = datetime.fromtimestamp(int(ev["earningsDate"][0]["raw"]), IST).replace(tzinfo=None), bool(ev.get("isEarningsDateEstimate"))
        except (KeyError, IndexError, TypeError, ValueError):
            got = None                         # it answered: no date for this company
        _YAHOO[sym] = (time.time(), got)
    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(one, todo))
    return yahoo_known(symbols)


ANNOUNCED = ("BSE", "NSE event calendar", "NSE board meeting")      # the company's own date; every other source is an expectation


def last_year(now=None):
    """The same weeks one year back (364 days: the same weekday), as past_results() wants them: from 20 days before today to 76 after."""
    d = (now or datetime.now(IST)) - timedelta(days=364)
    return f"{d - timedelta(days=20):%d-%m-%Y}", f"{d + timedelta(days=76):%d-%m-%Y}"


def recent(now=None):
    """This calendar quarter so far: who has already reported."""
    now = now or datetime.now(IST)
    return f"{now.replace(month=_quarter(now)[1] * 3 + 1, day=1):%d-%m-%Y}", f"{now:%d-%m-%Y}"


def _quarter(d):
    return d.year, (d.month - 1) // 3


def _in_season(d):
    """A date on which a company can be reporting the quarter just ended: not in its first days, nor past the deadline (45 days; 60 after March).
    A company that listed in December files its September quarter around New Year; that says nothing about the next one."""
    n = (d - datetime(d.year, _quarter(d)[1] * 3 + 1, 1)).days
    return 4 <= n <= (61 if _quarter(d)[1] == 1 else 46)


def _plain(s):
    return re.sub(r"[^A-Z0-9]", "", str(s).upper())


def expected(symbols, yahoo, last, done, today):
    """{symbol: (date, source)} for companies that have announced nothing: Yahoo's date, else the weekday they reported on a year ago.
    Yahoo has no date for about half of them. Against dates NSE had announced (Dec 2026) both were a median of 1 to 2 days out.
    A company that has already reported in the same calendar quarter is done with it: no date for it."""
    ly, was = {}, {}
    for e in last:
        ly.setdefault(_plain(e["symbol"]), []).append(e["date"].replace(hour=0, minute=0) + timedelta(days=364))
    for e in filter(lambda e: _in_season(e["date"]), done):
        was.setdefault(_plain(e["symbol"]), []).append(e["date"])
    out = {}
    for s in symbols:
        k = _plain(s)
        old = sorted(o for o in ly.get(k, []) if _in_season(o))
        ahead = next((d for d in old if d >= today), None)
        y, guess = yahoo.get(s, (None, None))
        if y is not None and y.replace(hour=0, minute=0, second=0) >= today:
            d, src = y.replace(hour=0, minute=0, second=0), "Yahoo Finance (estimate)" if guess else "Yahoo Finance"
            near = min(old, key=lambda o: abs(o - d), default=None)
            if guess and near and abs((near - d).days) > 10:
                src = f"Yahoo Finance (estimate; last year it was {near - timedelta(days=364):%d %b})"
        elif ahead:
            d, src = ahead, "expected: last year's date"
        else:
            continue
        before = was.get(k, []) + ([o for o in old if o < today] if d == ahead else [])
        if _quarter(d) not in map(_quarter, before):
            out[s] = (d, src)
    return out


@live(60, wait=0, default=[])     # built in the background from the sources below, which can take 20 s on a fresh server
def results_calendar(symbols=(), more=()):
    """Upcoming result dates from every source that answers, in this order of trust:
    BSE forthcoming results -> NSE event calendar -> NSE board-meeting intimations -> Yahoo Finance -> last year's date.
    One row per (symbol, date); each row keeps the source it came from in 'src' (ANNOUNCED = the company's own date).
    symbols: also ask Yahoo and last year about these; more: last year only (Yahoo is one request per name)."""
    now = datetime.now(IST)
    start, end = f"{now:%d-%m-%Y}", f"{now + timedelta(days=75):%d-%m-%Y}"
    seen_sym_date, have_sym, out = set(), set(), []

    def add(e, src):
        sym = _plain(e["symbol"])
        k = (sym, e["date"].date())
        if k in seen_sym_date:
            return
        seen_sym_date.add(k)
        have_sym.add(sym)
        out.append({**e, "src": src})
    for e in bse_results() or []:
        add(e, "BSE")
    for e in nse_results() or []:
        add(e, "NSE event calendar")
    for e in nse_board_results(start, end) or []:
        add(e, "NSE board meeting")
    asked = [(bse_results,), (nse_results,), (nse_board_results, start, end)]
    if symbols or more:
        # Yahoo is asked with the whole list, never "the ones still missing": that list changes when an exchange answers late, and Yahoo was then asked twice
        _, last, done = yahoo_earnings(tuple(symbols)), past_results(*last_year(now)), past_results(*recent(now))
        asked += [(yahoo_earnings, tuple(symbols)), (past_results, *last_year(now)), (past_results, *recent(now))]
        today = now.replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)
        rest = [s for s in dict.fromkeys((*symbols, *more)) if _plain(s) not in have_sym]
        for sym, (d, src) in expected(rest, yahoo_known(rest), last, done, today).items():
            add(dict(symbol=sym, company=sym, date=d, purpose=""), src)
    if not all(ready(*a) for a in asked):
        raise TimeoutError("a source is still answering")      # half a calendar is never stored as the whole one: the next ask gets it all
    return out


@live(24 * 3600, wait=4, default=[])
def past_results(start, end):
    """Result board meetings between two dates (strings dd-mm-YYYY), from NSE's event calendar,
    e.g. last year's season. [] when NSE is unreachable."""
    from urllib.parse import quote
    j = nse_json(f"/api/event-calendar?index=equities&from_date={quote(start)}&to_date={quote(end)}")
    out = []
    for e in j if isinstance(j, list) else []:
        text = f"{e.get('purpose', '')} {e.get('bm_desc', '')}"
        d = _nse_date(e.get("date"))
        if d and re.search(r"financial results|quarterly results|audited results|unaudited", text, re.I):
            out.append(dict(symbol=str(e.get("symbol", "")).strip(), company=e.get("company", ""), date=d,
                            purpose=str(e.get("purpose", "")).strip(), src="NSE event calendar"))
    seen = {(o["symbol"], o["date"].date()) for o in out}
    for e in _nse_board_meetings(start, end):
        if (e["symbol"], e["date"].date()) not in seen:
            out.append(e)
    return out


@live(3 * 3600, wait=5, default=[])
def topic_news(query, days=120, n=6):
    """The newest Google News headlines for a free-text query (an equity report's pitch point). [] when offline."""
    now = datetime.now(IST).replace(tzinfo=None)
    items = _gnews_month(query, now - timedelta(days=days), now + timedelta(days=1))
    items.sort(key=lambda it: it["ts"], reverse=True)
    return items[:n]
