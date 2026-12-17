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
import functools
import threading
import inspect
import os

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
                gaps=os.path.join(HERE, "data", "sbi", "data_gaps.csv")),
}


_FORCED = contextvars.ContextVar("pl_provider", default=None)   # set by the start-up warm-up thread


def current() -> str:
    if _FORCED.get():
        return _FORCED.get()
    try:
        p = st.session_state.get("provider")
    except Exception:  # outside a script run (imports, plain unit tests)
        p = None
    return p if p in PROVIDERS else "icici"


def info(provider=None) -> dict:
    return PROVIDERS[provider or current()]


def label(provider=None) -> str:
    return info(provider)["short"]


# The real st.cache_data, kept on the streamlit module so a hot reload of this file never wraps the wrapper.
if not hasattr(st, "_pl_orig_cache_data"):
    st._pl_orig_cache_data = st.cache_data
_orig = st._pl_orig_cache_data


def _wrap(func, kw):
    def inner(provider_key, *a, **k):
        return func(*a, **k)

    sig = inspect.signature(func)
    inner.__signature__ = sig.replace(parameters=[
        inspect.Parameter("provider_key", inspect.Parameter.POSITIONAL_OR_KEYWORD), *sig.parameters.values()])
    inner.__module__, inner.__name__ = func.__module__, func.__name__
    inner.__qualname__ = func.__qualname__ + "[provider]"
    cached = _orig(**kw)(inner)

    @functools.wraps(func)
    def outer(*a, **k):
        return cached(current(), *a, **k)

    outer.clear = cached.clear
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


def warm(loaders):
    """Once per server process: fill the heavy caches for every house in a background thread, so the
    first broker to open either house does not wait for holdings, look-through and pricing to compute."""
    if getattr(st, "_pl_warm_started", False):
        return
    st._pl_warm_started = True

    def run():
        for key in PROVIDERS:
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
