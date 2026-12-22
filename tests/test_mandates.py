"""The mandate engine: what a scheme may own, and that nothing outside it becomes an ask. Run:
    py -m unittest tests.test_mandates -v
"""
import csv
import glob
import json
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import mandates as M  # noqa: E402
from engine import FUND_SPELLINGS  # noqa: E402


def stock(cap="Large", sector="IT", rank=None, psu=False, related=False, is_stock=True):
    rank = rank or {"Large": 10, "Mid": 150, "Small": 400}.get(cap)
    return dict(cap=cap, rank=rank, sector=sector, sectors=frozenset({sector}), psu=psu, related=related, stock=is_stock)


def fund(name, category=None, house="x", kind="AMC"):
    return M.profile(house, name, category=category, kind=kind)


def book(*rows):
    return [(w, t) for w, t in rows]


class Classify(unittest.TestCase):
    def test_categories(self):
        for name, cat, want in [("A Bluechip Fund", "Large Cap Fund", "Large Cap"), ("A Midcap Fund", "Mid Cap Fund", "Mid Cap"),
                                ("A Small Cap Fund", None, "Small Cap"), ("A Large & Mid Cap Fund", None, "Large & Mid Cap"),
                                ("A Multi Cap Fund", None, "Multi Cap"), ("A Flexi Cap Fund", None, "Flexi Cap"),
                                ("A ELSS Tax Saver Fund", None, "ELSS"), ("A Focused Fund", None, "Focused"),
                                ("A Contra Fund", None, "Contra"), ("A Dividend Yield Fund", None, "Dividend Yield"),
                                ("A Balanced Advantage Fund", None, "Hybrid"), ("A Nifty 50 Index Fund", None, "Index / Passive")]:
            self.assertEqual(fund(name, cat)["mandateType"], want, name)

    def test_profile_has_every_field(self):
        need = {"schemeId", "providerId", "sebiCategory", "mandateType", "capBandRules", "sectorThemeRules", "minMaxEquity",
                "stockCountLimit", "lockIn", "benchmark", "riskProfile", "styleTags", "psuFlag", "allowedUniverse", "sourceUrl", "confidence"}
        self.assertLessEqual(need, set(fund("A Midcap Fund")))

    def test_amfi_buckets(self):
        self.assertEqual([M.bucket(r) for r in (1, 100, 101, 250, 251)], ["Large", "Large", "Mid", "Mid", "Small"])

    def test_every_house_on_file_is_classified(self):
        for f in glob.glob(os.path.join(ROOT, "*_data.csv")):
            h = os.path.basename(f)[:-9]
            p = M.path(h)
            self.assertTrue(os.path.exists(p), f"{h}: run scripts/mandates.py")
            prof = json.load(open(p, encoding="utf-8"))
            with open(f, encoding="utf-8-sig", newline="") as fh:
                names = {r["Fund"].strip() for r in csv.DictReader(fh) if r["Fund"] != r["FM"]} - {"Fund"}     # a repeated header line
            self.assertEqual({FUND_SPELLINGS.get(n, n) for n in names} - set(prof), set(), h)
            self.assertEqual({x["providerId"] for x in prof.values()}, {h})


class Rules(unittest.TestCase):
    def test_transport_fund_holding_it_and_banks(self):
        p = fund("A Transportation and Logistics Fund", "Sectoral/Thematic")
        truck, it, bank = stock("Large", "Logistics"), stock("Large", "IT"), stock("Large", "Financials")
        self.assertTrue(M.fit(p, truck)[0])
        for t in (it, bank):
            ok, why = M.fit(p, t)
            self.assertFalse(ok)
            self.assertIn("out of theme", why)
        a = M.assess(p, book((85, truck), (8, it), (5, bank)))
        self.assertEqual((a["status"], a["n_out"], round(a["in_pct"])), ("pass", 2, 85))
        self.assertEqual(M.assess(p, book((60, truck), (30, it), (10, bank)))["status"], "fail")

    def test_cap_bands(self):
        for name, ok_caps in [("A Midcap Fund", {"Mid"}), ("A Small Cap Fund", {"Small"}), ("A Large Cap Fund", {"Large"}),
                              ("A Large & Mid Cap Fund", {"Large", "Mid"}), ("A Multi Cap Fund", set(M.CAPS)), ("A Flexi Cap Fund", set(M.CAPS))]:
            p = fund(name)
            self.assertEqual({c for c in M.CAPS if M.fit(p, stock(c))[0]}, ok_caps, name)

    def test_cap_breach_flag_and_adjusted_weight(self):
        p = fund("A Midcap Fund")
        a = M.assess(p, book((70, stock("Mid")), (28, stock("Large"))))
        self.assertEqual((a["status"], a["n_out"], round(a["in_pct"]), round(a["out_pct"])), ("pass", 1, 70, 28))
        self.assertEqual(M.assess(p, book((40, stock("Mid")), (60, stock("Large"))))["status"], "fail")
        self.assertEqual(M.assess(fund("A Multi Cap Fund"), book((60, stock("Large")), (20, stock("Mid")), (20, stock("Small"))))["status"], "warning")
        self.assertEqual(M.assess(fund("A Large & Mid Cap Fund"), book((80, stock("Large")), (20, stock("Mid"))))["status"], "fail")

    def test_cash_is_not_a_breach(self):
        """60% midcap with 30% undisclosed (cash, futures) cannot be called a breach."""
        self.assertEqual(M.assess(fund("A Midcap Fund"), book((58, stock("Mid"))))["status"], "warning")

    def test_psu(self):
        p = fund("A PSU Equity Fund", "Sectoral/Thematic")
        self.assertTrue(M.fit(p, stock(psu=True))[0])
        self.assertIn("not government-owned", M.fit(p, stock(psu=False))[1])
        self.assertTrue(M.tag("NTPC Ltd.", "NTPC IN")["psu"])
        self.assertFalse(M.tag("HDFC Bank Ltd.", "HDFCB IN")["psu"])

    def test_elss_lock_in(self):
        self.assertEqual(fund("A ELSS Tax Saver Fund")["lockIn"], "3 years")
        self.assertIsNone(fund("A Flexi Cap Fund")["lockIn"])

    def test_focused_over_thirty(self):
        p = fund("A Focused Fund")
        n = lambda k: M.assess(p, book(*[(95 / k, stock())] * k))["status"]
        self.assertEqual(n(30), "pass")
        self.assertIn(n(31), ("warning", "fail"))

    def test_index_fund_gets_no_ask(self):
        self.assertFalse(M.fit(fund("A Nifty 50 Index Fund"), stock())[0])

    def test_insurer_own_group(self):
        t = M.tag("State Bank Of India", "SBIN IN", "Financials", "sbi")
        self.assertTrue(t["related"])
        ok, why = M.fit(fund("Equity Fund", house="sbi", kind="Life insurer"), t)
        self.assertFalse(ok)
        self.assertIn("related party", why)
        self.assertFalse(M.tag("ICICI Bank Ltd.", "ICICIBC IN", "Financials", "sbi")["related"])
        ok, why = M.fit(fund("Equity Fund", house="sbi", kind="Life insurer"), stock(is_stock=False))    # a group MF or debt unit
        self.assertFalse(ok)
        self.assertIn("information only", why)

    def test_pms_limited_disclosure(self):
        p = fund("A Opportunities Strategy", kind="PMS")
        self.assertEqual(M.assess(p, book((40, stock())))["status"], "n/a")
        self.assertTrue(M.fit(p, stock(), True)[0])
        self.assertIn("limited disclosure", M.fit(p, stock(), False)[1])

    def test_hybrid_is_its_own_sleeve(self):
        eq, rest = M.split_sleeves({"E": fund("E Flexi Cap Fund"), "H": fund("H Balanced Advantage Fund")})
        self.assertEqual(list(eq), ["E"])
        self.assertIn("H", rest)

    def test_order_does_not_matter(self):
        p = fund("A Midcap Fund")
        rows = book((30, stock("Mid")), (20, stock("Large")), (15, stock("Small")), (25, stock("Mid", rank=200)), (5, stock(M.UNLISTED)))
        want = M.assess(p, rows)
        for seed in range(5):
            r = rows[:]
            random.Random(seed).shuffle(r)
            got = M.assess(p, r)
            self.assertEqual(list(got["caps"]), [*M.CAPS, M.UNLISTED])
            self.assertEqual({k: round(v, 6) for k, v in got["caps"].items()}, {k: round(v, 6) for k, v in want["caps"].items()})
            self.assertEqual((got["status"], got["checks"]), (want["status"], want["checks"]))


class Yardstick(unittest.TestCase):
    def test_theme_fund_is_not_rated_against_the_whole_market(self):
        p = lambda n, b: M.profile("x", n, category="Sectoral/Thematic", benchmark=b, kind="AMC")
        self.assertTrue(M.stand_in(p("A Transportation and Logistics Fund", "Nifty Transportation &amp; Logistics Index"), "NIFTY 500"))
        self.assertFalse(M.stand_in(p("A Technology Fund", "BSE Teck Index"), "NIFTY IT"))
        self.assertFalse(M.stand_in(p("A Business Cycle Fund", "Nifty 500 TRI"), "NIFTY 500"))
        self.assertFalse(M.stand_in(fund("A Flexi Cap Fund"), "NIFTY 500"))


class Managers(unittest.TestCase):
    def test_three_mandates_three_groups(self):
        P = {f: fund(f) for f in ("A Midcap Fund", "A Transportation and Logistics Fund", "A Flexi Cap Fund")}
        g = M.groups(P)
        self.assertEqual(sorted(map(tuple, g.values())), sorted((f,) for f in P))

    def test_track_records_are_not_pooled(self):
        import pandas as pd
        from scripts import mandates as B
        R = pd.read_csv(M.path("hdfc", "ratings.csv"))
        MR = pd.read_csv(M.path("hdfc", "manager_ratings.csv"))
        self.assertFalse(MR.duplicated(["Manager", "Mandate"]).any())
        of = R.drop_duplicates("Fund").set_index("Fund")["Mandate"]
        for lab, fs in zip(MR["Mandate"], MR["Funds"]):
            for f in str(fs).split("; "):
                self.assertEqual(of[f], lab)
        self.assertTrue(callable(B.summary))


class Asks(unittest.TestCase):
    """The same rules through signals.py, on a made-up house."""
    def setUp(self):
        import signals as S
        self.S, self.D = S, S.D
        self.P = {"Mid": fund("A Midcap Fund"), "Flexi": fund("A Flexi Cap Fund"), "Move": fund("A Transportation and Logistics Fund")}
        self.keep = self.D.mandates, self.D.tag_of
        self.D.mandates = lambda core: self.P
        self.t = stock("Large", "IT")
        self.D.tag_of = lambda core, co, bb=None: self.t

    def tearDown(self):
        self.D.mandates, self.D.tag_of = self.keep

    def test_large_it_name_goes_to_the_flexicap_only(self):
        x = self.S.ask_in({}, "X", "BUY", {"Mid": (4.0, 0.0), "Flexi": (1.0, 3.0), "Move": (2.0, 0.0)})
        self.assertEqual(x["fits"], ["Flexi"])
        self.assertEqual((x["fw"], x["bw"]), (1.0, 3.0))               # the midcap fund's 4% never enters the average

    def test_no_fund_may_own_it(self):
        self.assertEqual(self.S.ask_in({}, "X", "BUY", {"Mid": (0.0, 0.0)})["ask"], "MANDATE")
        self.assertEqual(self.S.ask_in({}, "X", "SELL", {"Mid": (3.0, 0.0)})["ask"], "DRIFT")

    def test_own_group_never_an_ask(self):
        self.P = {"U": fund("Equity Fund", house="sbi", kind="Life insurer")}
        self.t = stock(related=True)
        self.assertEqual(self.S.ask_in({}, "X", "BUY", {"U": (3.0, 5.0)})["ask"], "RESTRICTED")
        self.assertLessEqual({"DRIFT", "MANDATE", "RESTRICTED"}, self.S.BLOCKED)


class Contacts(unittest.TestCase):
    def c(self, **k):
        return dict(dict(name="Asha Rao", house="x", category="Fund Manager", distribution="Yes", type="Domestic Institution", status="Active"), **k)

    def test_permutations(self):
        p = fund("A Midcap Fund")
        lvl = lambda c, m=("Asha Rao",): M.contact_fit(c, p, m)[0]
        self.assertEqual(lvl(self.c()), "ok")
        self.assertEqual(lvl(self.c(), ("Someone Else",)), "no")                 # manages another scheme
        self.assertEqual(lvl(self.c(house="y")), "no")
        self.assertEqual(lvl(self.c(distribution="No")), "no")
        self.assertEqual(lvl(self.c(status="Left")), "no")
        self.assertEqual(lvl(self.c(type="Foreign Institution")), "no")
        self.assertEqual(lvl(self.c(type="")), "review")
        self.assertEqual(lvl(self.c(category="Analyst")), "ok")
        self.assertEqual(lvl(self.c(category="Dealer")), "review")

    @unittest.skipUnless(os.path.exists(M.CONTACTS), "private contact file is not on this machine")
    def test_against_the_real_sheet(self):
        rows = M.contacts()
        self.assertGreater(len(rows), 300)
        self.assertEqual(set(rows[0]) & {"email", "phone"}, set())
        for c in rows:
            lvl, why = M.contact_fit(c)
            self.assertTrue(why)
            if c["distribution"] == "No":
                self.assertEqual(lvl, "no")
            if c["house"]:
                self.assertEqual(M.contact_fit(c, fund("A Midcap Fund", house="another"))[0], "no")


if __name__ == "__main__":
    unittest.main()
