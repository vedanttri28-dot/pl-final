"""Which fund house this session is looking at, and the per-house data paths.

The dashboard is one app for every life insurer: the same pages run on ICICI Pru Life's
holdings file or SBI Life's. Two things make that safe:

* install() replaces st.cache_data with a version that adds the provider to every cache key.
  Many cached functions take the holdings as `_core`, which Streamlit leaves out of the key,
  so without this an SBI session could be served an ICICI result.
* paths() gives each provider its own holdings file and factsheet files.

install() must run before data.py or any other cached module is imported.
"""
from __future__ import annotations

import contextvars
import ctypes
import functools
import gc
import inspect
import os
import sys
import threading
import time

import pandas as pd
import streamlit as st

HERE = os.path.dirname(os.path.abspath(__file__))

PROVIDERS = {
    "icici": dict(name="ICICI Pru Life", short="ICICI", house="ICICI Prudential Life Insurance",
                  data=os.path.join(HERE, "icici_data.csv"),
                  factsheet=os.path.join(HERE, "assets", "fund_factsheet.csv"),
                  top_sectors=os.path.join(HERE, "assets", "fund_top_sectors.csv"),
                  radar="ICICI Pru Radar", promoter=("ICICI",), gaps=None),
    "sbi": dict(name="SBI Life", short="SBI", house="SBI Life Insurance",
                data=os.path.join(HERE, "sbi_data.csv"),
                factsheet=os.path.join(HERE, "data", "sbi", "fund_factsheet.csv"),
                top_sectors=os.path.join(HERE, "data", "sbi", "fund_top_sectors.csv"),
                benchmarks=os.path.join(HERE, "data", "sbi", "fund_benchmark.json"),
                radar="SBI Life Radar", promoter=("SBI ", "STATE BANK OF INDIA"),
                gaps=os.path.join(HERE, "data", "sbi", "data_gaps.csv"),
                data_hybrid=os.path.join(HERE, "sbi_hybrid.csv")),
    "invesco": dict(name="Invesco MF", short="Invesco", house="Invesco Mutual Fund", kind="AMC", unit="scheme",
                    data=os.path.join(HERE, "invesco_data.csv"),
                    data_hybrid=os.path.join(HERE, "invesco_hybrid.csv"),
                    factsheet=os.path.join(HERE, "data", "invesco", "fund_factsheet.csv"),
                    top_sectors=os.path.join(HERE, "data", "invesco", "fund_top_sectors.csv"),
                    benchmarks=os.path.join(HERE, "data", "invesco", "fund_benchmark.json"),
                    radar="Invesco MF Radar", promoter=(), gaps=os.path.join(HERE, "data", "invesco", "data_gaps.csv")),
}
# AMCs onboarded through the standard adapter (providers/amc.py): on the dashboard once their holdings file exists
def register_amcs():
    """Add every registry AMC whose holdings file exists. Safe to call again: a house onboarded while the server runs
    is picked up on first use instead of being unknown to one module and known to another."""
    import importlib
    amcs = importlib.import_module("providers.amc_registry").AMCS
    for _id, _c in amcs.items():
        _f = os.path.join(HERE, f"{_id}_data.csv")
        if _id in PROVIDERS or not os.path.exists(_f):
            continue
        _d = os.path.join(HERE, "data", _id)
        PROVIDERS[_id] = dict(name=_c["name"], short=_c["short"], house=_c["house"], kind=_c.get("kind", "AMC"), unit="scheme", data=_f,
                              data_hybrid=os.path.join(HERE, f"{_id}_hybrid.csv"),
                              factsheet=os.path.join(_d, "fund_factsheet.csv"),
                              top_sectors=os.path.join(_d, "fund_top_sectors.csv"),
                              benchmarks=os.path.join(_d, "fund_benchmark.json"), radar=f"{_c['short']} Radar",
                              promoter=(), gaps=os.path.join(_d, "data_gaps.csv"))


register_amcs()

for _k, _v in PROVIDERS.items():          # life insurers unless stated: ICICI Pru Life and SBI Life are ULIP books
    _v.setdefault("kind", "Life insurer")
    _v.setdefault("unit", "fund")

HYBRID_KEY = "invesco_hybrid"             # Invesco's flag (kept for old links); every house has its own


def hybrid_key(provider=None) -> str:
    """Session flag for one house's 'Include hybrid funds' toggle. Per house, so SBI's switch never moves Invesco's."""
    return f"{provider or current()}_hybrid"


_FORCED = contextvars.ContextVar("pl_provider", default=None)   # set by the start-up warm-up thread


def current() -> str:
    if _FORCED.get():
        return _FORCED.get()
    try:
        p = st.session_state.get("provider")
    except Exception:  # outside a script run (imports, plain unit tests)
        p = None
    if p is None:
        return "icici"                      # no house chosen (imports, plain unit tests): the original book
    if p not in PROVIDERS:
        register_amcs()
    if p not in PROVIDERS:
        # never fall back to another house's data: that put ICICI Pru Life's managers under Mirae's name
        raise KeyError(f"fund house {p!r} is not registered; refusing to show another house's data in its place")
    return p


def hybrid_on(provider=None) -> bool:
    p = provider or current()
    if "data_hybrid" not in PROVIDERS[p]:
        return False
    try:
        return bool(st.session_state.get(hybrid_key(p))) and os.path.exists(PROVIDERS[p]["data_hybrid"])
    except Exception:
        return False


def scope() -> str:
    """The cache key: the house, plus '+hybrid' when its hybrid toggle is on, so the two views never share a result."""
    return current() + ("+hybrid" if hybrid_on() else "")


def stamp() -> tuple:
    """When the house's holdings and the shared index weights last changed. Part of every cache key, so a month that arrives from
    GitHub while the app is running is shown without a restart. Read from the disk once a second at most: a page asks hundreds of times."""
    p = os.path.join(HERE, info()["data"])
    hit = _STAMPS.get(p)
    if hit is None or time.monotonic() - hit[0] > 1:
        hit = _STAMPS[p] = (time.monotonic(), tuple(os.path.getmtime(x) if os.path.exists(x) else 0 for x in (p, os.path.join(HERE, "assets", "index_weights.csv"))))
    return hit[1]


_STAMPS = {}


def info(provider=None) -> dict:
    d = PROVIDERS[provider or current()]
    return dict(d, data=d["data_hybrid"]) if hybrid_on(provider) else d


def label(provider=None) -> str:
    return info(provider)["short"]


# The real st.cache_data, kept on the streamlit module so a hot reload of this file never wraps the wrapper.
if not hasattr(st, "_pl_orig_cache_data"):
    st._pl_orig_cache_data = st.cache_data
_orig = st._pl_orig_cache_data


# A house's results are 60 to 130 MB and a free Streamlit server stops an app at about 2.7 GB, so only the houses opened last stay in
# memory once it is getting full. Kept on the streamlit module, like the original cache, so a hot reload does not lose track of them.
KEEP_HOUSES, HIGH_MB, FULL_MB = 5, 1700, 2200
if not hasattr(st, "_pl_houses"):
    st._pl_houses = {"lock": threading.RLock(), "order": [], "caches": {}, "relief": 0.0}


def _touch(house):
    """Mark a house as just used, and let go of the ones not opened for longest."""
    h = st._pl_houses
    with h["lock"]:
        if h["order"] and h["order"][-1] == house:
            return
        h["order"] = [x for x in h["order"] if x != house] + [house]
        if 0 < used_mb() < HIGH_MB:                                    # room to spare: every house opened so far stays quick
            return
        old, h["order"] = h["order"][:-KEEP_HOUSES], h["order"][-KEEP_HOUSES:]
        gone = [c for x in old for c in h["caches"].pop(x, {}).values()]
    for c in gone:
        c.clear()
    if gone:
        _give_back()


def _give_back():
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)                       # freed memory goes back to the server
    except (OSError, AttributeError):
        pass


def used_mb():
    """The server's memory in MB; 0 where it cannot be read (Windows)."""
    try:
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 2 ** 20
    except (OSError, ValueError, AttributeError):
        return 0


_SHARED = []


def _lend(v):
    """What a shared cache hands out: new frames and containers over the same data, so a page that adds a column does not change everybody's."""
    if isinstance(v, (pd.DataFrame, pd.Series)):
        return v.copy(deep=pd.__version__ < "3")
    if isinstance(v, dict):
        return {k: _lend(x) if isinstance(x, (pd.DataFrame, pd.Series, dict, list)) else x for k, x in v.items()}
    return type(v)(_lend(x) if isinstance(x, (pd.DataFrame, pd.Series, dict, list)) else x for x in v) if type(v) in (list, tuple) else v


def shared(max_entries=2, show_spinner=False):
    """A cache for what is built from every house together: one copy for the whole server. Under st.cache_data each opened house kept its own,
    built again, 15 seconds each. The function must take everything it depends on as arguments."""
    def wrap(func):
        got = st.cache_resource(max_entries=max_entries, show_spinner=show_spinner)(func)
        _SHARED.append(got)

        @functools.wraps(func)
        def outer(*a, **k):
            return _lend(got(*a, **k))
        outer.clear = got.clear
        return outer
    return wrap


def relief():
    """Empty every cache before the server is full: the next page takes a few seconds longer, instead of the app going down."""
    h = st._pl_houses
    if used_mb() < FULL_MB or time.time() - h["relief"] < 120:
        return False
    h["relief"] = time.time()
    with h["lock"]:
        h["order"], h["caches"] = [], {}
    _orig.clear()
    for f in _SHARED:
        f.clear()
    _give_back()
    return True


def _wrap(func, kw):
    sig = inspect.signature(func)
    kw.setdefault("max_entries", 128)
    name = f"{func.__module__}.{func.__qualname__}"

    def cache_of(house):
        """This function's own cache for one house, so a house can be dropped whole."""
        h = st._pl_houses
        with h["lock"]:
            mine = h["caches"].setdefault(house, {})
            got = mine.get(name)
            if got is None or got._pl_func is not func:                # a hot reload made the function anew
                def inner(provider_key, *a, **k):
                    return func(*a, **k)

                inner.__signature__ = sig.replace(parameters=[
                    inspect.Parameter("provider_key", inspect.Parameter.POSITIONAL_OR_KEYWORD), *sig.parameters.values()])
                inner.__module__, inner.__name__ = func.__module__, func.__name__
                inner.__qualname__ = f"{func.__qualname__}[{house}]"
                got = mine[name] = _orig(**kw)(inner)
                got._pl_func = func
            return got

    def clear():
        with st._pl_houses["lock"]:
            for mine in st._pl_houses["caches"].values():
                if name in mine:
                    mine[name].clear()

    @functools.wraps(func)
    def outer(*a, **k):
        # the live module's scope(), never the one bound when this function was decorated: after a hot reload the old
        # copy did not know newly added houses and keyed them all as 'icici', so houses read each other's cache
        live = sys.modules[__name__]
        house = live.scope()
        _touch(house)
        return cache_of(house)((house, live.stamp()), *a, **k)

    outer.clear = clear
    return outer


class _ProviderCache:
    """Drop-in for st.cache_data: @cache, @cache(), @cache(show_spinner=..., ttl=...)."""
    _pl_provider_cache = True

    def __call__(self, func=None, **kw):
        if callable(func):
            return _wrap(func, kw)
        return lambda f: _wrap(f, kw)

    def clear(self):
        _orig.clear()

    def __getattr__(self, name):
        return getattr(_orig, name)


WARM = ("icici", "sbi", "invesco")


def warm(loaders, first=None):
    """Once per server process: fill the heavy caches for every house in a background thread, so the
    first broker to open either house does not wait for holdings, look-through and pricing to compute."""
    if getattr(st, "_pl_warm_started", False):
        return
    st._pl_warm_started = True

    def run():
        try:
            first and first()                              # what every page needs. The visitor who started the server waits for this same copy, not for a second one
        except Exception:
            pass
        time.sleep(20)                                     # their page comes before the houses nobody has opened yet
        # the established houses only: warming every AMC on the adapter would keep the CPU busy for minutes after
        # each start, slowing the pages people open meanwhile; those compute on first open instead
        for key in [k for k in PROVIDERS if k in WARM]:
            tok = _FORCED.set(key)
            try:
                for fn in loaders:
                    fn()
            except Exception:  # a warm-up failure only means the first visit computes it instead
                pass
            finally:
                _FORCED.reset(tok)

    threading.Thread(target=run, name="pl-warm", daemon=True).start()


def install():
    if st.cache_data is _orig or not getattr(st.cache_data, "_pl_provider_cache", False):
        st.cache_data = _ProviderCache()
