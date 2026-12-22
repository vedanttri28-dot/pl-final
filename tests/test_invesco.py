"""Invesco Mutual Fund, the third house. Golden checks run on the November 2026 files under data/invesco/
(skipped if they were never fetched); the rest use small synthetic inputs."""
import json
import os
import random
import sys
import tempfile
import unittest
from unittest import mock

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from providers import invesco as I  # noqa: E402

NOV = os.path.join(I.ROOT, "2026-11", "normalized.json")


@unittest.skipUnless(os.path.exists(NOV), "Invesco Nov 2026 not fetched")
class GoldenNovember(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = I.load_month("2026-11")
        cls.s = cls.doc["schemes"]

    def eq(self):
        return {k: v for k, v in self.s.items() if v["classification"] == "Equity"}

    def test_dynamic_discovery_equity_and_hybrid_only(self):
        self.assertGreaterEqual(len(self.eq()), 18)
        self.assertEqual({v["classification"] for v in self.s.values()}, {"Equity", "Hybrid"})
        self.assertNotIn("Invesco India Arbitrage Fund", self.s)        # hedged: never in either view
        self.assertTrue(any("Equity Savings" in k for k in self.s))     # hybrid toggle only
        self.assertFalse(any(I.classify(k) != "Equity" for k in self.eq()))

    def test_three_portfolio_links_every_equity_scheme(self):
        for k, v in self.eq().items():
            labels = [l["label"] for l in v["portfolio_links"]]
            self.assertEqual(len(labels), 3, k)
            self.assertIn("Detailed Investment in Securities", labels)
            self.assertTrue(all(l["url"] for l in v["portfolio_links"]), k)

    def test_all_joint_managers(self):
        fx = self.s["Invesco India Flexi Cap Fund"]["managers"]
        self.assertEqual([m["name"] for m in fx], ["Taher Badshah", "Fatema Pacha", "Deepak Gupta"])
        self.assertTrue(all(m["since"] and m["since"][:2] == "20" for m in fx))
        for k, v in self.s.items():
            self.assertTrue(v["managers"], k)
            self.assertFalse(any(m["name"].endswith("Since") for m in v["managers"]), k)

    def test_full_holdings_merged_with_factsheet(self):
        f = self.s["Invesco India Flexi Cap Fund"]
        self.assertGreater(len(f["holdings"]), 40)                      # full portfolio, not a top 10
        self.assertAlmostEqual(sum(h["weight"] for h in f["holdings"]), f["equity_total"], delta=0.6)
        self.assertEqual(f["benchmark"], "BSE 500 TRI")
        self.assertAlmostEqual(f["aum_cr"], 6256.89, places=2)
        isins = [h["isin"] for h in f["holdings"]]
        self.assertEqual(len(isins), len(set(isins)))                   # unique per scheme per month
        sm = self.s["Invesco India Smallcap Fund"]                       # 'Small Cap' in the factsheet
        self.assertTrue(sm["managers"] and sm["aum_cr"])


class Pieces(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(I.classify("Invesco India Mid Cap Fund"), "Equity")
        self.assertEqual(I.classify("Invesco India Aggressive Hybrid Fund"), "Hybrid")
        self.assertEqual(I.classify("Invesco India Arbitrage Fund"), "Arbitrage")
        self.assertEqual(I.classify("Invesco India Liquid Fund"), "Debt")
        self.assertEqual(I.classify("Invesco India Nifty 50 Exchange Traded Fund"), "Passive")

    def test_download_is_idempotent_and_republish_replaces(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(I, "ROOT", d):
            p, man = os.path.join(d, "2026-11", "raw", "x.xlsx"), {}
            with mock.patch.object(I, "http_get", return_value=b"one") as g:
                self.assertEqual(I.download("u1", p, man), "ok")
                self.assertEqual(I.download("u1", p, man), "skip")
                self.assertEqual(g.call_count, 1)
            with mock.patch.object(I, "http_get", return_value=b"two"):
                self.assertEqual(I.download("u2", p, man), "ok")         # a new link for the same month wins
            self.assertEqual(open(p, "rb").read(), b"two")


class Build(unittest.TestCase):
    """The holdings file the app reads."""

    @classmethod
    def setUpClass(cls):
        from providers import invesco_holdings as H
        cls.H = H
        if not os.path.exists(H.OUT_CSV):
            raise unittest.SkipTest("invesco_data.csv not built")
        cls.eq = pd.read_csv(H.OUT_CSV, encoding="utf-8-sig")
        cls.hy = pd.read_csv(H.OUT_HYBRID, encoding="utf-8-sig")

    def test_same_layout_as_icici(self):
        self.assertEqual(list(self.eq.columns), self.H.COLS)
        self.assertTrue((self.eq["Fund"] == self.eq["FM"]).any(), "index rows are needed for pricing")

    def test_equity_default_hybrid_toggle(self):
        f = lambda d: set(d[d["Fund"] != d["FM"]]["Fund"])
        self.assertFalse(any("Hybrid" in x or "Equity Savings" in x for x in f(self.eq)))
        self.assertTrue(f(self.eq) < f(self.hy))
        self.assertFalse(any("Arbitrage" in x for x in f(self.hy)))

    def test_no_duplicate_positions(self):
        funds = self.eq[self.eq["Fund"] != self.eq["FM"]]
        self.assertFalse(funds.duplicated(["Fund", "Date", "Company"]).any())

    def test_pre_launch_months_are_not_gaps(self):
        g = pd.read_csv(self.H.GAPS)
        funds = self.eq[self.eq["Fund"] != self.eq["FM"]]
        first = pd.to_datetime(funds["Date"], dayfirst=True).groupby(funds["Fund"]).min().dt.strftime("%Y-%m")
        for _, r in g.iterrows():
            self.assertGreaterEqual(r["Month"], first.get(r["Fund"], "0000"))

    def test_cap_curve_fixed_order_on_invesco_data(self):
        import data as D
        funds = self.eq[self.eq["Fund"] != self.eq["FM"]].copy()
        funds["w"] = pd.to_numeric(funds["Weight"].str.rstrip("%"))
        rows = list(funds.groupby("Sector")["w"].sum().head(3).items())
        caps = dict(zip(["Large", "Mid", "Small"], [v for _, v in rows]))
        outs = set()
        for seed in range(10):
            it = list(caps.items())
            random.Random(seed).shuffle(it)
            outs.add(tuple(D.cap_curve(pd.Series(dict(it))).round(6).items()))
        self.assertEqual(len(outs), 1)


class Isolation(unittest.TestCase):
    def test_three_houses_never_share_files_or_cache(self):
        import provider_ctx as PC
        self.assertLessEqual({"icici", "sbi", "invesco"}, set(PC.PROVIDERS))   # more AMCs join through the adapter
        for field in ("data", "factsheet", "top_sectors", "gaps"):
            vals = [v.get(field) for v in PC.PROVIDERS.values() if v.get(field)]
            self.assertEqual(len(vals), len(set(vals)), field)
        self.assertEqual(PC.PROVIDERS["invesco"]["kind"], "AMC")
        self.assertEqual(PC.PROVIDERS["sbi"]["kind"], "Life insurer")

    def test_hybrid_toggle_changes_file_and_cache_key(self):
        import streamlit as st
        import provider_ctx as PC
        st.session_state["provider"] = "invesco"
        st.session_state[PC.hybrid_key()] = False
        a, ka = PC.info()["data"], PC.scope()
        st.session_state[PC.hybrid_key()] = True
        b, kb = PC.info()["data"], PC.scope()
        self.assertNotEqual(a, b)
        self.assertNotEqual(ka, kb)
        st.session_state["provider"] = "sbi"                         # the flag never leaks into another house
        self.assertEqual(PC.scope(), "sbi")
        self.assertTrue(PC.info()["data"].endswith("sbi_data.csv"))
        st.session_state["sbi_hybrid"] = True                     # SBI's own switch
        self.assertEqual(PC.scope(), "sbi+hybrid")
        self.assertTrue(PC.info()["data"].endswith("sbi_hybrid.csv"))
        st.session_state["provider"] = "icici"                    # no hybrid file: stays equity
        self.assertEqual(PC.scope(), "icici")
        for k in ("provider", "invesco_hybrid", "sbi_hybrid"):
            st.session_state.pop(k, None)

    def test_jobs_independent(self):
        import desk as DK
        with mock.patch("threading.Thread"):
            self.assertTrue(DK.fetch("invesco"))
            self.assertTrue(DK.job("invesco")["running"])
            self.assertFalse(DK.job("sbi")["running"])               # SBI's job untouched by Invesco's
        DK._JOBS["invesco"].update(running=False, log=[], done=None)


if __name__ == "__main__":
    unittest.main()
