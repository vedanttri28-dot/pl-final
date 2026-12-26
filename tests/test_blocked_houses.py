"""Houses whose files need a browser or come as a PDF: NPS sheets, insurer factsheets, and what may be collected at all."""
import io
import os
import sys
import unittest
from unittest import mock

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "scripts"))

import collect_blocked as C  # noqa: E402
import mandates as M  # noqa: E402
from providers import amc as A  # noqa: E402
from providers import insurer_pdf as P  # noqa: E402
from providers.amc_registry import AMCS  # noqa: E402

ICICI, HDFC = "INE090A01021", "INE040A01034"


class Nps(unittest.TestCase):
    def test_sbi_heading_stands_over_the_header_row(self):
        p = A.parse_sheet([["Pension Fund Manager Name : SBI Pension Funds Pvt Ltd"], ["Statement as on 30 November 2026"],
                           ["Name Of Scheme : NPS TRUST- A/C SBI PENSION FUND SCHEME E - TIER I"], ["Equities and Related Investments"],
                           ["Particulars", "ISIN No.", "Industry", "Quantity", "Market Value", "% of Portfolio"],
                           ["ICICI Bank Ltd", ICICI, "Banks", 10, 6e9, 60.0], ["HDFC Bank Ltd", HDFC, "Banks", 10, 3.9e9, 39.0], ["Total", None, None, None, 9.9e9, 99.0]])
        self.assertEqual((p["scheme"], p["equity_total"], len(p["rows"]), p["problems"]), ("Scheme E - Tier I", 99.0, 2, []))

    def test_lic_heading_under_the_header_row_and_fractions(self):
        p = A.parse_sheet([["Name of the scheme :NPS TRUST A/C LIC PENSION FUND SCHEME E TIER I"], ["PARTICULARS", "ISIN No.", "Industry", "Quantity", "Market Value", "% of Portfolio"],
                           ["Equity"], ["ICICI Bank Ltd", ICICI, "Banks", 10, 6e9, .6], ["HDFC Bank Ltd", HDFC, "Banks", 10, 3.9e9, .39], ["Sub Total", None, None, None, 9.9e9, .99]])
        self.assertEqual((p["scheme"], round(sum(r["weight"] for r in p["rows"]), 2)), ("Scheme E Tier I", 99.0))

    def test_lic_bonds_heading_right_above_equity(self):
        p = A.parse_sheet([["Name of the scheme :LIC PFL NPS\xa0GROWTH\xa0PLUS"], ["PARTICULARS", "ISIN NO.", "INDUSTRY", "QUANTITY", "TOTAL MARKET VALUE", "% OF PORTFOLIO"],
                           ["Government Securities and Related Investments"], ["Equity"], ["ICICI BANK LTD.", ICICI, "Banks", 10, 6e9, .6], ["HDFC BANK LTD.", HDFC, "Banks", 10, 3.9e9, .39],
                           ["Sub Total", None, None, None, 9.9e9, .99]])
        self.assertEqual((p["scheme"], len(p["rows"])), ("NPS Growth Plus", 2))

    def test_kotak_indents_the_company_name(self):
        p = A.parse_sheet([[None, None, "Portfolio of Kotak Flexi Cap Fund as on 30-Nov-2026"], ["Name of Instrument", None, None, "ISIN Code", "Industry", "Yield", "Quantity", "Market Value", "% to Net Assets"],
                           ["Equity & Equity related"], [None, "Listed/Awaiting listing on Stock Exchange"], [None, " ", "ICICI BANK LTD.", ICICI, "Banks", None, 10, 60, 60.0],
                           [None, " ", "HDFC BANK LTD.", HDFC, "Banks", None, 10, 39, 39.0], [None, None, None, None, "Total", None, None, 99, 99.0]], "Kotak")
        self.assertEqual((p["scheme"], p["as_of"], p["equity_total"], [r["name"] for r in p["rows"]], p["problems"]),
                         ("Kotak Flexi Cap Fund", "2026-11-30", 99.0, ["ICICI BANK LTD.", "HDFC BANK LTD."], []))

    def test_uti_numbers_its_rows_and_prints_an_industry_code_first(self):
        p = A.parse_sheet([["Name of the Scheme : NPS TRUST- A/C UTI PENSION FUND SCHEME E - TIER I"],
                           ["Name of the Instrument", "ISIN No.", "Industry Code", "Industry Name", "Quantity", "Mkt Value", "% of Portfolio"],
                           ["Equity Instruments -"], ["Shares"], ["1. ICICI BANK EQUITY", ICICI, "64191", "BANKING", 10, 6e9, 60.0]])
        self.assertEqual((p["rows"][0]["name"], p["rows"][0]["industry"]), ("ICICI BANK EQUITY", "BANKING"))

    def test_golden_is_not_gold(self):
        self.assertNotEqual(A.classify("NPS Jeevan Swarna - Lifes Golden Plan", "", None, 90, 80), "Passive")
        self.assertEqual(A.classify("X Gold ETF FOF", "", None, 97, 1), "Passive")


class Factsheets(unittest.TestCase):
    COLUMN = ["Company/Issuer Exposure (%)", "Equity 95.00%", "ICICI Bank Ltd 9.00%", "HDFC Bank Ltd 6.00%", "Others 80.00%", "Money Market 5.00%", "Total 100.00%"]

    def test_named_shares_others_and_total(self):
        self.assertEqual(P._holdings(self.COLUMN), ([("ICICI Bank Ltd", 9.0), ("HDFC Bank Ltd", 6.0)], 95.0, 80.0, True))

    def test_a_list_cut_by_the_page_is_not_ended(self):
        self.assertFalse(P._holdings(self.COLUMN[:4])[3])
        self.assertEqual(P._holdings(["Axis Bank Ltd 2.00%", "Others 78.00%", "Money Market 5.00%"], on=True)[0], [("Axis Bank Ltd", 2.0)])

    def test_the_gap_stays_visible_and_unfilled(self):
        fund = dict(fund="X Equity Fund", sfin="ULIF00100/00/00XEQUITYFND101", manager="First Last", benchmark="Nifty 50", as_of=pd.Timestamp("2026-11-30"), total=95.0,
                    rows=[("ICICI Bank Ltd", ICICI, 9.0), ("HDFC Bank Ltd", HDFC, 6.0)])
        (_, cells), = A._books(P.workbook([fund]), "x.xlsx")
        p = A.parse_sheet(cells, "")
        self.assertEqual((p["scheme"], p["as_of"], p["equity_total"], [r["weight"] for r in p["rows"]]), ("X Equity Fund", "2026-11-30", 95.0, [9.0, 6.0]))
        self.assertTrue(any("add to 15.00%" in q for q in p["problems"]))

    def test_partial_books_are_never_judged_as_whole_ones(self):
        self.assertTrue(M.profile("axismaxlife", "High Growth Fund", kind="Life insurer")["limited"])
        self.assertFalse(M.profile("sbipension", "Scheme E - Tier I", kind="Pension fund (NPS)")["limited"])
        with mock.patch("os.path.isdir", return_value=True), mock.patch("os.listdir", return_value=["2026-10", "2026-11"]), mock.patch("os.path.exists", return_value=True):
            self.assertEqual(A.Source("axismaxlife").months_on_disk(), ["2026-11"])       # one month: no false exits
            self.assertEqual(A.Source("trust").months_on_disk(), ["2026-10", "2026-11"])


    def test_alchemy_top_ten(self):
        text = "Fund Manager: Alok Agarwal | Co-Fund Manager: Deven Ved\n* All data as on November 30, 2026\nTop10 Stocks by Weight % Weight\n" + "ICICI Bank Ltd 9.0%\n" * 1 + \
               "HDFC Bank Ltd 6.0%\nInfosys Ltd 5.0%\nITC Ltd 4.0%\nNo Such Company Ltd 3.0%\nParameter\n"
        f, left = P.alchemy(text, pd.Timestamp("2026-11-30"))
        self.assertEqual((f["manager"], f["total"], len(f["rows"]), left), ("Alok Agarwal & Deven Ved", None, 4, ["No Such Company Ltd 3.0%: no ISIN"]))
        self.assertIsNone(P.alchemy(text, pd.Timestamp("2026-10-31"))[0])            # not that month's sheet


class Managers(unittest.TestCase):
    def test_every_fund_on_file_here_names_its_manager(self):
        for h in ("kotak", "edelweiss", "trust", "jm", "navi", "bajajlife", "hdfclife", "axismaxlife", "pnbmetlife", "kotaklife", "sbipension", "hdfcpension", "utipension", "licpension"):
            f = pd.read_csv(os.path.join(HERE, "data", h, "fund_managers.csv"))
            fs = pd.read_csv(os.path.join(HERE, "data", h, "fund_factsheet.csv"))
            self.assertFalse(fs["FM"].str.contains("not parsed").any(), h)
            self.assertTrue(f["Source"].notna().all(), h)


class Rules(unittest.TestCase):
    def test_forbidden_and_captcha_houses_are_never_run_unattended(self):
        self.assertFalse(set(C.COLLECTORS) & (set(C.ASSISTED) | set(C.MANUAL)))
        self.assertTrue({"mahindra", "bandhanlife", "tataaia"} <= set(C.MANUAL))
        self.assertTrue((set(C.COLLECTORS) | set(C.ASSISTED) | set(C.MANUAL)) <= set(AMCS))

    def test_a_captcha_stops_the_collector(self):
        page = mock.Mock(url="https://validate.perfdrive.com/x")
        page.title.return_value = "Radware Captcha Page"
        with self.assertRaises(C.Captcha):
            C.kotak(page, [(2026, 11)])

    def test_a_refusal_page_is_not_saved_as_a_workbook(self):
        page = mock.Mock()
        page.request.get.return_value = mock.Mock(ok=True, status=200, body=lambda: b"<html>Access denied")
        with mock.patch.object(C, "pause"), mock.patch.object(C, "log"), mock.patch("builtins.open") as op:
            self.assertFalse(C.save_url(page, "https://x/a.xlsx", "no-such-file.xlsx", "trust", "https://x"))
            op.assert_not_called()


if __name__ == "__main__":
    unittest.main()
