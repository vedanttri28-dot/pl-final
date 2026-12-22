"""Provider tests. Run:  py -m unittest discover -s tests -v

Golden fixture: SBI Life ULIP newsletter, November 2026, Equity Fund (page 5 of the PDF). Values typed from
the PDF by hand. The PDF itself is not in git (public repo, *.pdf ignored): tests that need it skip when
data/sbi/2026-11/raw/ulip_newsletter.pdf is absent, and fall back to the committed normalized.json.
"""
import json
import os
import random
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pandas as pd  # noqa: E402

from providers import sbi_life as S  # noqa: E402

PDF = os.path.join(S.ROOT, "2026-11", "raw", "ulip_newsletter.pdf")
NORM = os.path.join(S.ROOT, "2026-11", "normalized.json")

GOLDEN = dict(
    sfin="ULIF001100105EQUITY-FND111", aum_cr=88542.41, nav=212.3738, launch_date="2005-01-10",
    benchmark="Nifty 50", risk_profile="High", modified_duration=0.0,
    asset_mix=[("Equity", 80, 100, 98.05, 86812.86), ("Debt", 0, 20, 0.23, 203.19),
               ("Money Market", 0, 20, 1.72, 1526.36)],
    managers=[("Mr. Gopikrishna Shenoy", 3, 0, 0), ("Mr. Dharmesh Gandhi", 2, 0, 0)],
    equity=[("ICICI Bank", 9.78), ("HDFC Bank", 9.47), ("Reliance", 7.24), ("Bharti Airtel", 5.65),
            ("Infosys", 3.55), ("Larsen", 3.46), ("Axis Bank", 3.01), ("Eternal", 2.85),
            ("Mahindra & Mahindra", 2.63), ("Kotak", 2.52)],
    equity_others=47.89, equity_total=98.05,
    debt=[("Axis Liquid Fund", 0.11), ("SBI Liquid Fund", 0.11)], debt_total=0.23, money_market=1.72, grand_total=100,
    sectors=[("Financial & insurance", 30.83), ("Coke & Refined Petroleum", 7.24), ("Computer Program", 6.34),
             ("Telecommunications", 5.76), ("Motor Vehicles", 4.44), ("Pharm", 4.16), ("Civil Engineering", 3.96),
             ("Basic Metals", 3.20), ("Other Transport", 3.07), ("Information Service", 2.96), ("Others", 28.04)],
    fund_ret=dict(**{"1m": 12.76, "6m": 12.50, "1y": 0.92, "2y": 2.19, "3y": 9.62, "si": 14.97, "4y": 9.61, "5y": 9.37}),
    bench_ret=dict(**{"1m": 13.44, "6m": 11.05, "1y": -0.20, "2y": 4.10, "3y": 9.11, "si": 12.50, "4y": 8.66, "5y": 9.02}),
)


def _doc():
    if os.path.exists(PDF):
        w = []
        return S.parse_newsletter(PDF, month="2026-11", warn=w.append), w
    if os.path.exists(NORM):
        return json.load(open(NORM, encoding="utf-8")), open(os.path.join(S.ROOT, "warnings", "2026-11.log"),
                                                               encoding="utf-8").read().splitlines()
    raise unittest.SkipTest("no Nov 2026 SBI newsletter or normalized file on disk")


class GoldenEquityFund(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc, cls.warns = _doc()
        cls.f = next(f for f in cls.doc["funds"] if f["sfin"] == GOLDEN["sfin"])

    def test_facts(self):
        f = self.f
        for k in ("aum_cr", "nav", "launch_date", "benchmark", "risk_profile", "modified_duration"):
            self.assertEqual(f[k], GOLDEN[k], k)
        self.assertEqual(f["fund_name"], "Equity Fund")
        self.assertEqual(f["as_of"], "2026-11-30")

    def test_asset_mix(self):
        got = [(a["asset"], a["min"], a["max"], a["actual"], a["aum_cr"]) for a in self.f["asset_mix"]]
        self.assertEqual(got, GOLDEN["asset_mix"])

    def test_managers(self):
        got = [(m["name"], m["equity_funds"], m["debt_funds"], m["balanced_funds"]) for m in self.f["managers"]]
        self.assertEqual(got, GOLDEN["managers"])
        self.assertTrue(all(m["attribution"] == "co-managed; split not disclosed" for m in self.f["managers"]))

    def test_holdings_and_totals(self):
        eq = [h for h in self.f["holdings"] if h["section"] == "equity"]
        named = [h for h in eq if h["rank"]]
        self.assertEqual([h["rank"] for h in named], list(range(1, 11)))
        for h, (name, w) in zip(named, GOLDEN["equity"]):
            self.assertIn(name.lower(), h["name"].lower())
            self.assertAlmostEqual(h["weight"], w)
        others = next(h["weight"] for h in eq if h["name"] == "Others")
        total = next(h["weight"] for h in eq if h["name"] == "Total")
        self.assertAlmostEqual(others, GOLDEN["equity_others"])
        self.assertAlmostEqual(total, GOLDEN["equity_total"])
        self.assertAlmostEqual(sum(h["weight"] for h in named) + others, total, places=2)
        debt = [h for h in self.f["holdings"] if h["section"] == "corporate_debt"]
        for h, (name, w) in zip([h for h in debt if h["rank"]], GOLDEN["debt"]):
            self.assertIn(name.lower(), h["name"].lower())
            self.assertAlmostEqual(h["weight"], w)
        self.assertAlmostEqual(next(h["weight"] for h in debt if h["name"] == "Total"), GOLDEN["debt_total"])
        self.assertAlmostEqual(self.f["money_market_pct"], GOLDEN["money_market"])
        self.assertEqual(self.f["grand_total_pct"], GOLDEN["grand_total"])
        self.assertAlmostEqual(total + GOLDEN["debt_total"] + GOLDEN["money_market"], 100, places=1)

    def test_sectors(self):
        got = sorted(self.f["sectors"], key=lambda s: -s["weight"] if s["sector"] != "Others" else 1)
        for s, (name, w) in zip(got, GOLDEN["sectors"]):
            self.assertIn(name.lower(), s["sector"].lower())
            self.assertAlmostEqual(s["weight"], w)
        self.assertAlmostEqual(sum(s["weight"] for s in self.f["sectors"]), 100.0, places=1)

    def test_returns_including_snapshot_4y_5y(self):
        for k, v in GOLDEN["fund_ret"].items():
            self.assertAlmostEqual(self.f["returns"]["fund"][k], v, msg=k)
        for k, v in GOLDEN["bench_ret"].items():
            self.assertAlmostEqual(self.f["returns"]["benchmark"][k], v, msg=k)

    def test_sbi_group_flags(self):
        flags = {x["name"]: x["kind"] for x in self.f["flags"]}
        self.assertEqual(flags, {"SBI Liquid Fund - Direct Plan - Growth": "sbi_group_mf_or_debt"})
        self.assertFalse(any(h.get("exclude_from_calcs") for h in self.f["holdings"]))

    def test_classification_and_status(self):
        self.assertEqual(self.f["classification"], "Pure Equity")
        self.assertEqual(self.f["status"], "Open to new business")


class WholeIssue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc, cls.warns = _doc()

    def test_all_funds_found_and_sfin_unique(self):
        sfins = [f["sfin"] for f in self.doc["funds"]]
        self.assertEqual(len(sfins), 32)
        self.assertEqual(len(sfins), len(set(sfins)))
        self.assertTrue(all(s.startswith("ULIF") for s in sfins))

    def test_product_matrix(self):
        p = {x["uin"]: x for x in self.doc["products"]}
        self.assertEqual(len(p), 7)
        self.assertIn("Retire Smart Plus", p["111L135V02"]["product"])
        self.assertEqual(len(p["111L135V02"]["sfins"]), 7)           # pension funds only
        self.assertEqual(len(p["111L153V01"]["sfins"]), 14)          # Smart Invest Builder incl. Flexicap, Large Cap
        names = {f["sfin"]: f["fund_name"] for f in self.doc["funds"]}
        self.assertIn("Equity Elite II Fund", [names[s] for s in p["111L146V01"]["sfins"]])

    def test_active_closed(self):
        st = {f["fund_name"]: f["status"] for f in self.doc["funds"]}
        for n in ("Equity Pension Fund II", "Bond Pension Fund II", "Money Market Pension Fund II", "Index Fund"):
            self.assertTrue(st[n].startswith("Closed"), n)
        for n in ("Equity Fund", "Midcap Fund", "Flexicap Fund", "Equity Pension Fund"):
            self.assertEqual(st[n], "Open to new business", n)

    def test_classification(self):
        c = {f["fund_name"]: f["classification"] for f in self.doc["funds"]}
        self.assertEqual(c["Balanced Fund"], "Hybrid")
        self.assertEqual(c["P/E Managed Fund"], "Hybrid")
        self.assertEqual(c["Bond Fund"], "Debt")
        self.assertEqual(c["Money Market Fund"], "Money Market")
        self.assertEqual(c["Discontinued Policy Fund"], "Other")
        self.assertEqual(c["Midcap Fund"], "Pure Equity")

    def test_multi_manager(self):
        mid = next(f for f in self.doc["funds"] if f["fund_name"] == "Midcap Fund")
        self.assertEqual([m["name"] for m in mid["managers"]], ["Mr. Tarang Hora", "Mr. Vishal Modi"])
        bond = next(f for f in self.doc["funds"] if f["fund_name"] == "Bond Fund")
        self.assertEqual(bond["managers"][0]["attribution"], "sole manager")

    def test_na_becomes_null_with_warning(self):
        lc = next(f for f in self.doc["funds"] if f["fund_name"] == "Large Cap Fund")
        self.assertIsNone(lc["returns"]["fund"]["1y"])
        self.assertTrue(any("Large Cap Fund: fund return 1y is NA" in w for w in self.warns))

    def test_unreadable_weight_is_null_not_guessed(self):
        bp = next(f for f in self.doc["funds"] if f["fund_name"] == "Bond Pension Fund")
        h = [h for h in bp["holdings"] if "Cholamandalam" in h["name"]]
        self.assertEqual(len(h), 1)
        self.assertIsNone(h[0]["weight"])


class Pieces(unittest.TestCase):
    def test_classify_rules(self):
        mk = lambda name, *mix: dict(fund_name=name, asset_mix=[dict(asset=a, min=lo, max=hi) for a, lo, hi in mix])
        self.assertEqual(S.classify(mk("X", ("Equity", 80, 100), ("Debt", 0, 20))), "Pure Equity")
        self.assertEqual(S.classify(mk("X", ("Equity", 40, 60), ("Debt", 40, 60))), "Hybrid")
        self.assertEqual(S.classify(mk("X", ("Equity", 0, 10), ("Debt & Money Market", 90, 100))), "Debt")
        self.assertEqual(S.classify(mk("Money Market Fund", ("Money Market", 100, 100))), "Money Market")
        self.assertEqual(S.classify(mk("Discontinued Policy Fund", ("Money Market", 0, 40))), "Other")
        self.assertEqual(S.classify(mk("New Fund")), "Unclassified")

    def test_related_party_equity_is_flagged_and_excluded(self):
        rec = dict(month="2026-11", fund_name="T", holdings=[
            dict(section="equity", rank=1, name="State Bank Of India", weight=3.0),
            dict(section="equity", rank=2, name="SBI Cards & Payment Services Ltd", weight=1.0),
            dict(section="equity", rank=3, name="HDFC Bank Ltd.", weight=2.0),
            dict(section="corporate_debt", rank=1, name="SBI Liquid Fund - Direct Plan - Growth", weight=0.1)])
        w = []
        fl = S._flags(rec, w.append)
        self.assertEqual([x["kind"] for x in fl], ["sbi_related_party_equity", "sbi_related_party_equity", "sbi_group_mf_or_debt"])
        self.assertTrue(rec["holdings"][0]["exclude_from_calcs"])
        self.assertNotIn("exclude_from_calcs", rec["holdings"][2])
        self.assertEqual(len(w), 2)          # each related-party exclusion is logged

    def test_month_from_file_names(self):
        cases = {"SBI+LIFE+ULIP+NEWS+LETTER+NOV+2026.pdf": "2026-11",
                 "SBI%2BLife%2BULIP%2BNews%2BLetter%2BDecember%2B2023_revised.pdf": "2023-12",
                 "SBI_Life_ULIP_News_Letter_March17_16june2017.pdf": "2017-03",
                 "SBI_Life_Ind_ULIP_Newsletter-Feb11.pdf": "2011-02", "sbilife_ulip_newsletter_may_10.pdf": "2010-05",
                 "SBI_Life_ULIP_News_Letter_Nov_15.pdf": "2015-11"}
        for name, m in cases.items():
            self.assertEqual(S.month_from_name(name), m, name)
        # no year in the name: the financial-year folder decides; 'Market' must not read as March
        for name, fy, m in [("SBI_Life_ULIP_News_Letter_August.pdf", "FY 2012-13", "2012-08"),
                            ("SBI_Life_ULIP_News_Letter_January.pdf", "FY 2012-13", "2013-01"),
                            ("Market_Review_and_Future_outlook_August.pdf", "FY 2012-13", "2012-08"),
                            ("SBILIFENAV27082018.pdf", "FY 2018-19", None)]:
            self.assertEqual(S.month_from_name(name, fy), m, name)

    def test_revised_upload_wins(self):
        found = [dict(kind="ulip", month="2023-12", file="X December 2023.pdf", url="a"),
                 dict(kind="ulip", month="2023-12", file="X December 2023_revised.pdf", url="b")]
        self.assertEqual(S.pick_per_month(found)["2023-12"]["url"], "b")

    def test_backfill_storage_is_idempotent(self):
        doc, _ = _doc()
        with tempfile.TemporaryDirectory() as tmp:
            con = sqlite3.connect(os.path.join(tmp, "t.sqlite"))
            con.executescript(S.SCHEMA)
            S.write_month_sql(con, doc)
            n1 = [con.execute(f"select count(*) from {t}").fetchone()[0] for t in ("fund_month", "holdings", "products")]
            S.write_month_sql(con, doc)
            n2 = [con.execute(f"select count(*) from {t}").fetchone()[0] for t in ("fund_month", "holdings", "products")]
            con.close()
        self.assertEqual(n1, n2)
        self.assertEqual(n1[0], 32)


class LegacyIssue(unittest.TestCase):
    """Feb 2010: two funds per page, mandate printed as '80% 100%' with no actual mix, one fund without its
    own 'INVESTMENT STYLE' heading, and 'Assets of IndexFund' missing a space."""

    def test_feb_2010(self):
        pdf = os.path.join(S.ROOT, "2010-02", "raw", "ulip_newsletter.pdf")
        if not os.path.exists(pdf):
            self.skipTest("no Feb 2010 newsletter on disk")
        funds = {f["fund_name"]: f for f in S.parse_newsletter(pdf, month="2010-02", warn=lambda w: None)["funds"]}
        self.assertEqual(len(funds), 20)
        for name in ("Money Market Pension Fund", "Growth Pension Fund", "Index Fund", "Equity Elite Fund II"):
            self.assertIn(name, funds)
        eq = funds["Equity Fund"]
        self.assertEqual([(a["min"], a["max"], a["actual"]) for a in eq["asset_mix"]], [(80, 100, None), (0, 20, None)])
        self.assertEqual(eq["classification"], "Pure Equity")
        self.assertEqual(len(funds["Money Market Pension Fund"]["asset_mix"]), 2)  # no rows from the next fund
        self.assertEqual(funds["Bond Fund"]["risk_profile"], "Low to Medium")


class CapCurve(unittest.TestCase):
    """Regression for the X-Ray cap curve (both providers): order is fixed, missing buckets are 0."""

    def test_shuffled_input_gives_fixed_order(self):
        import data as D
        base = {"Large": 50.0, "Mid": 30.0, "Small": 15.0, "Unlisted / Other": 5.0}
        for seed in range(20):
            items = list(base.items())
            random.Random(seed).shuffle(items)
            out = D.cap_curve(pd.Series(dict(items)))
            self.assertEqual(list(out.index), D.CAP_ORDER)
            self.assertEqual(list(out.values), [50.0, 30.0, 15.0, 5.0])

    def test_missing_and_fewer_than_three_buckets(self):
        import data as D
        out = D.cap_curve({"Small": 1.0, "Large": 3.0})
        self.assertEqual(list(out.index), D.CAP_ORDER)
        self.assertEqual(list(out.values), [75.0, 0.0, 25.0, 0.0])
        self.assertEqual(list(D.cap_curve({}).values), [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(list(D.cap_curve({"Mid": 2.0, "Weird": 2.0}).values), [0.0, 50.0, 0.0, 50.0])


if __name__ == "__main__":
    unittest.main()


class SameAppBothHouses(unittest.TestCase):
    """SBI runs the ICICI pages, so its file must look exactly like ICICI's and caches must not mix."""

    def test_cache_keyed_on_provider(self):
        import streamlit as st
        import provider_ctx as PC
        PC.install()
        calls = []

        @st.cache_data
        def f(_big, x):
            calls.append((PC.current(), x))
            return PC.current()

        st.session_state["provider"] = "icici"
        self.assertEqual(f(object(), 1), "icici")
        st.session_state["provider"] = "sbi"
        self.assertEqual(f(object(), 1), "sbi")      # `_big` is unhashed, yet SBI does not get ICICI's result
        self.assertEqual(f(object(), 1), "sbi")
        self.assertEqual(len(calls), 2)
        st.session_state.pop("provider", None)

    def test_sbi_file_schema(self):
        import os
        import pandas as pd
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sbi_data.csv")
        if not os.path.exists(p):
            self.skipTest("sbi_data.csv not built")
        d = pd.read_csv(p, encoding="utf-8-sig")
        self.assertEqual(list(d.columns), ["Fund", "FM", "Company_icici format", "Company", "Sector", "BB code", "Date", "Weight"])
        funds = d[d["Fund"] != d["FM"]]
        self.assertGreaterEqual(funds["Fund"].nunique(), 14)
        self.assertTrue((d["Fund"] == d["FM"]).any(), "index rows (FM == Fund) are needed for pricing")
        w = pd.to_numeric(funds["Weight"].str.rstrip("%"))
        tot = w.groupby([funds["Fund"], funds["Date"]]).sum()
        self.assertLess(tot.max(), 102.5)  # SBI prints e.g. Index Fund Mar 2026 at equity 101.8%, cash -1.8%
        self.assertFalse(funds["Sector"].isna().any())


class UrlKeepsProvider(unittest.TestCase):
    def test_url_builders_use_current_provider(self):
        """Every click rewrites the URL; a hard-coded house there sent SBI users back to ICICI."""
        import re
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py"),
                   encoding="utf-8").read()
        self.assertEqual(re.findall(r'"provider":\s*"(?:icici|sbi)"', src), [])


class CapDonut(unittest.TestCase):
    """The shared cap donut: same order, colours and geometry whatever order or gaps the data arrives with."""

    def _pie(self, mix):
        from ui import theme as T
        return T.cap_donut(mix).data[0]

    def test_shuffled_input_draws_identically(self):
        a = self._pie({"Large": 60, "Mid": 25, "Small": 10, "Unlisted / Other": 5})
        b = self._pie({"Small": 10, "Unlisted / Other": 5, "Mid": 25, "Large": 60})
        for p in (a, b):
            self.assertEqual(list(p.labels), ["Large", "Mid", "Small", "Unlisted / Other"])
            self.assertEqual((p.rotation, p.direction, p.sort), (0, "clockwise", False))
        self.assertEqual(list(a.values), list(b.values))
        self.assertEqual(list(a.marker.colors), list(b.marker.colors))

    def test_missing_bucket_is_zero_and_keeps_its_place(self):
        from ui import theme as T
        p = self._pie({"Mid": 30, "Large": 70})
        self.assertEqual(list(p.labels), ["Large", "Mid", "Small", "Unlisted / Other"])
        self.assertEqual(list(p.values), [70.0, 30.0, 0.0, 0.0])
        self.assertEqual(list(p.marker.colors), [T.CAP_COLORS[c] for c in T.CAP_BUCKETS])

    def test_extra_buckets_go_last_in_fixed_order(self):
        p = self._pie({"Debt": 2, "Cash": 3, "Large": 95})
        self.assertEqual(list(p.labels), ["Large", "Mid", "Small", "Unlisted / Other", "Cash", "Debt"])

    def test_no_transition_between_renders(self):
        from ui import theme as T
        f = T.cap_donut({"Large": 1})
        self.assertEqual(f.layout.transition.duration, 0)
        self.assertEqual(f.layout.uirevision, "cap-donut")
