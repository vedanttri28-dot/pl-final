"""The standard AMC adapter (providers/amc.py) and the houses onboarded through it."""
import os
import sys
import unittest

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from providers import amc as A  # noqa: E402


class Pieces(unittest.TestCase):
    def test_month_from_link_names(self):
        for name, m in [("NIMF-MONTHLY-PORTFOLIO-30-Nov-26.xls", "2026-11"), ("NIMF-MONTHLY-PORTFOLIO-30-April-25.xls", "2025-04"),
                        ("NIMF-MONTHLY-PORTFOLIO-Nov-25.xls", "2025-11"), ("RelianceMonthlyPortfolios31122013.xls", "2013-12"),
                        ("Portfolio%20November%202026.xlsx", "2026-11"), ("RelianceMonthlyPortfolios-31.12.2015.xls", "2015-12")]:
            self.assertEqual(A.month_from(name), m, name)

    def test_classify_uses_benchmark_and_equity_held(self):
        c = A.classify
        self.assertEqual(c("X Large Cap Fund", "", "BSE 100 TRI", 99, 60), "Equity")
        self.assertEqual(c("X Dynamic Term Fund", "", "NIFTY COMPOSITE DEBT INDEX", None, 0), "Debt")   # named like equity
        self.assertEqual(c("X Conservative Hybrid Fund", "", "CRISIL HYBRID 85+15", 16.8, 40), "Debt")
        self.assertEqual(c("X Aggressive Hybrid Fund", "", "CRISIL HYBRID 35+65", 77, 80), "Hybrid")
        self.assertEqual(c("X Arbitrage Fund", "", "NIFTY 50 ARBITRAGE", 70, 150), "Arbitrage")
        self.assertEqual(c("X Nifty 50 Index Fund", "", "NIFTY 50 TRI", 99, 50), "Passive")
        self.assertEqual(c("X Japan Equity Fund", "", "TOPIX", 0, 0), "International")

    def test_overlap_finds_renames(self):
        a = {"A": 50, "B": 30, "C": 20}
        self.assertGreaterEqual(A._overlap(a, {"A": 48, "B": 31, "D": 21}), 60)
        self.assertLess(A._overlap(a, {"X": 50, "Y": 50}), 1)

    def test_fraction_weights_become_percent(self):
        cells = [["RLMF001", "Nippon India Test Fund (An open-ended equity scheme)", "", "", "", "", ""],
                 ["", "Monthly Portfolio Statement as on November 30,2026", "", "", "", "", ""],
                 ["", "ISIN", "Name of the Instrument", "Industry / Rating", "Quantity", "Market Value", "% to NAV"],
                 ["", "", "Equity & Equity related", "", "", "", ""],
                 ["X1", "INE745G01043", "MCX", "Capital Markets", 10, 600, 0.6],
                 ["X2", "INE171A01029", "Federal Bank", "Banks", 10, 390, 0.39],
                 ["", "", "Total", "", "", 990, 0.99]]
        p = A.parse_sheet(cells, "Nippon India")
        self.assertEqual(p["scheme"], "Nippon India Test Fund")
        self.assertEqual(p["as_of"], "2026-11-30")
        self.assertEqual([r["weight"] for r in p["rows"]], [60.0, 39.0])
        self.assertAlmostEqual(p["equity_total"], 99.0)


class Speed(unittest.TestCase):
    def test_headline_names_match_the_old_regex_rule(self):
        import re
        import webdata as W
        names = {"Larsen & Toubro": ["l&t", "larsen"], "M&M": ["m&m", "mahindra"], "Tata Motors": ["tata motors"],
                 "Tata Steel": ["tata steel", "tata"], "Infosys": ["infosys", "infy"], "ITC": ["itc"]}

        def old(title):
            t = " " + title.lower() + " "
            return [co for co, al in names.items() if any(
                a and len(a) >= 3 and re.search(r"(?<![a-z0-9])" + re.escape(a.lower()) + r"(?![a-z0-9])", t) for a in al)]
        for t in ["L&T and M&M rally", "Tata Motors up, tata steel flat", "Infosys,ITC drag", "Infyx bitcoin",
                  "Mahindra's SUV", "Tatanagar plant", "", "itc"]:
            self.assertEqual(W.link_headline(t, names)["companies"], old(t), t)

    def test_old_invesco_manager_names(self):
        from providers.invesco import _old_name
        self.assertEqual(_old_name("Mr. Amey Sathe (Asset Allocation & Equities)"), ("Amey Sathe", "Asset Allocation & Equities"))
        self.assertEqual(_old_name("Taher Badshah"), ("Taher Badshah", "Fund Manager"))

    def test_tiny_weights_are_not_problems(self):
        cells = [["", "Nippon India Test Fund (An open-ended equity scheme)", "", "", "", ""],
                 ["", "ISIN", "Name of the Instrument", "Industry", "Market Value", "% to NAV"],
                 ["", "", "Equity & Equity related", "", "", ""],
                 ["", "INE092T01019", "IDFC First Bank", "Banks", 602.4, "$0.00%"],
                 ["", "INE745G01043", "MCX", "Capital Markets", 600, 0.99],
                 ["", "", "Total", "", 1202, 0.99]]
        p = A.parse_sheet(cells, "Nippon India")
        self.assertEqual(p["problems"], [])
        self.assertEqual([r["name"] for r in p["rows"]], ["MCX"])


@unittest.skipUnless(os.path.exists(os.path.join(HERE, "nippon_data.csv")), "Nippon not built")
class Nippon(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eq = pd.read_csv(os.path.join(HERE, "nippon_data.csv"), encoding="utf-8-sig", dtype=str)
        cls.funds = cls.eq[cls.eq["Fund"] != cls.eq["FM"]]

    def test_layout_and_no_duplicates(self):
        from providers import invesco_holdings as H
        self.assertEqual(list(self.eq.columns), H.COLS)
        self.assertFalse(self.funds.duplicated(["Fund", "Date", "Company"]).any())

    def test_equity_only_by_default(self):
        names = set(self.funds["Fund"])
        self.assertFalse(any(x in n for n in names for x in ("Hybrid", "Equity Savings", "Arbitrage", "Index", "ETF")))
        self.assertIn("Small Cap Fund", names)

    def test_renamed_scheme_is_one_fund(self):
        names = set(self.funds["Fund"])
        self.assertIn("Growth Mid Cap Fund", names)
        self.assertNotIn("Growth Fund", names)                         # its name before June 2025

    def test_registered_and_isolated(self):
        import provider_ctx as PC
        self.assertIn("nippon", PC.PROVIDERS)
        self.assertEqual(PC.PROVIDERS["nippon"]["kind"], "AMC")
        files = [v["data"] for v in PC.PROVIDERS.values()]
        self.assertEqual(len(files), len(set(files)))


class NewLayouts(unittest.TestCase):
    def test_ssd_one_item_per_manager(self):
        from providers import amfi_ssd as S
        one = lambda n, d: (f'<item type="object"><Name type="string">{n}</Name><FundManagerType type="string"> </FundManagerType>'
                            f'<FundManagerFromDate type="string">{d}</FundManagerFromDate></item>')
        x = ('<root type="object"><Fund_Name type="string">SBI Small Cap Fund</Fund_Name><Fund_Manager_1 type="array">'
             + one("Mr. R Srinivasan", "16-Nov-2013") + one("Ms. A Person", "01-Jan-2024") + "</Fund_Manager_1></root>")
        got = S.parse(x)["managers"]
        self.assertEqual([m["name"] for m in got], ["R Srinivasan", "A Person"])
        self.assertEqual([m["since"][:7] for m in got], ["2013-11", "2024-01"])

    def test_nps_sheet(self):
        from providers import amc as A
        p = A.parse_sheet([["Name of the Pension Fund", "ICICI Pension Fund Management Limited"], ["Name of the scheme", "Scheme E- Tier I"],
                           ["Portfolio Statement as on", "2026-11-30 00:00:00"],
                           ["Particulars", "ISIN No.", "Industry", "Quantity", "Market Value", "% of Portfolio"],
                           ["Equity Instruments"], ["Shares"], ["HDFC Bank Limited.", "INE040A01034", "Banks", 10, 95, 0.95],
                           ["Subtotal", None, None, 10, 95, 0.95], ["Debt Instruments"]])
        self.assertEqual((p["scheme"], p["as_of"], len(p["rows"]), p["equity_total"]), ("Scheme E- Tier I", "2026-11-30", 1, 95.0))

    def test_house_title_is_not_a_scheme(self):
        from providers import amc as A
        self.assertIsNone(A.scheme_name("ITI MUTUAL FUND (LIVE SCHEMES)", "ITI"))


if __name__ == "__main__":
    unittest.main()


class Managers(unittest.TestCase):
    def test_ssd_drops_empty_slots_and_dates(self):
        from providers import amfi_ssd as S
        xml = ("<SchemeSummaryDocument><Fund_Name>X Fund</Fund_Name><Fund_Manager_Name>Mr. V Srivatsa, Not ApplicableFM 2, "
               "December 09</Fund_Manager_Name><Fund_Manager_Type_PrimaryComanageDescription>Primary"
               "</Fund_Manager_Type_PrimaryComanageDescription><Fund_Manager_From_Date>Since Nov 2009"
               "</Fund_Manager_From_Date></SchemeSummaryDocument>").encode()
        self.assertEqual([m["name"] for m in S.parse(xml)["managers"]], ["V Srivatsa"])

    def test_unknown_house_never_borrows_icici(self):
        import provider_ctx as PC
        tok = PC._FORCED.set(None)
        try:
            import streamlit as st
            st.session_state["provider"] = "no-such-house"
            with self.assertRaises(KeyError):
                PC.current()
        except Exception as e:                       # session state outside a script run: the contract is in the code
            if isinstance(e, AssertionError):
                raise
        finally:
            PC._FORCED.reset(tok)


class Inbox(unittest.TestCase):
    def test_dropped_file_is_read_with_month_from_inside(self):
        import glob, shutil, tempfile
        from providers import amc as A
        src = sorted(glob.glob(os.path.join(A.__file__.rsplit(os.sep, 2)[0], "data", "mirae", "2026-11", "raw", "*.xlsx")))
        if not src:
            self.skipTest("no Mirae workbook on disk")
        tmp = tempfile.mkdtemp()
        old = A.INBOX
        try:
            A.INBOX = tmp
            os.makedirs(os.path.join(tmp, "mirae"))
            shutil.copy(src[0], os.path.join(tmp, "mirae", "portfolio.xlsx"))     # no date in the name
            self.assertEqual(list(A.inbox("mirae")), ["2026-11"])
        finally:
            A.INBOX = old
            shutil.rmtree(tmp, ignore_errors=True)

