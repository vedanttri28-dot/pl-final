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

    def test_axis_pension_date_and_etf_subtotal(self):
        p = A.parse_sheet([["Portfolio Statement as on", "Nov 30,2026", "AXIS-E-T-I"], ["Name of the scheme", "Scheme E - Tier I"], ["Particulars", "ISIN No", "Industry", "Quantity", "Market Value", "% of Portfolio"],
                           ["Equity Instruments"], ["Shares"], ["ICICI Bank Ltd", ICICI, "Banks", 10, 6e9, .6], ["Subtotal", None, None, None, 6e9, .6], ["Equity Exchange Traded Funds"],
                           ["An ETF", "INF740KA1CL0", "Funds", 10, 3e9, .3], ["Subtotal", None, None, None, 3e9, .3], ["Real Estate Investment Trusts"], ["Subtotal", None, None, None, 5e8, .05],
                           ["Money Market Instruments"], ["Subtotal", None, None, None, 5e8, .05]])
        self.assertEqual((p["as_of"], p["equity_total"], len(p["rows"]), p["problems"]), ("2026-11-30", 90.0, 2, []))

    def test_absl_pension_has_no_equity_heading(self):
        p = A.parse_sheet([["NAME OF PENSION FUND", "ABSL"], ["TAX SAVER2", "SCHEME NAME", "Scheme Tax Saver Tier II"], ["MONTH", "2026-11-30 00:00:00"],
                           ["ISIN No.", "Name of the Instrument", "Industry", "Quantity", "Market Value", "% of Portfolio"], ["IN0020250117", "07.43% GOVT.STOCK 2076", "CGS", 10, 5e9, .5],
                           [ICICI, "ICICI BANK", "Banks", 10, 3e9, .3], ["INE090A08UG0", "ICICI BANK 8% BOND", "Banks", 10, 1e9, .1]])
        self.assertEqual((p["scheme"], p["as_of"], [(r["name"], r["weight"]) for r in p["rows"]]), ("Scheme Tax Saver - Tier II", "2026-11-30", [("ICICI BANK", 30.0)]))

    def test_tata_pension_gold_and_reits_are_not_shares(self):
        p = A.parse_sheet([["Name of the Scheme : NPS TRUST - A/C TATA PENSION FUND MANAGEMENT PRIVATE LIMITED SCHEME E - TIER I"],
                           ["Name of the Instrument", "ISIN No.", "Industry Code", "Industry Name", "Quantity", "Mkt Value", "% of Portfolio"], ["Equity Instruments -"], ["Shares"],
                           ["ICICI BANK", ICICI, "64191", "Banks", 10, 6e9, 96.0], ["Gold and Silver ETF"], ["TATA GOLD ETF", "INF277KA1976", "66301", "Funds", 10, 1e8, 1.0],
                           ["GRAND TOTAL", None, None, None, None, 6e9, 100], ["Equity", None, None, None, None, 6e9, 96.0], ["Gold and Silver ETF", None, None, None, None, 1e8, 1.0]])
        self.assertEqual((p["scheme"], [r["name"] for r in p["rows"]], p["problems"]), ("Scheme E - Tier I", ["ICICI BANK"], []))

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

    def test_canara_names_only_those_who_run_equity(self):
        t = "ASHA RAO Number of Funds Managed\nEquity- 13 Debt- 0 Hybrid- 5\nRUHI SHAH Number of Funds Managed\nEquity- 0 Debt- 6 Hybrid- 5\n"
        self.assertEqual(P._canara(t), "Asha Rao")
        self.assertIsNone(P._canara(t + "Equity- 2 Debt- 0"))            # counts and names that do not pair up are not guessed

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

    def test_abakkus_top_ten(self):
        text = "Abakkus Fund\n(Category III AIF Scheme)\nDetails as of September 30, 2026\nAbakkus All Cap Approach\n(PMS Strategy)\nDetails as of November 30, 2026\n" \
               "Strategy Manager Mr. Aman Chowhan\nBenchmark BSE 500 TRI\nLARGE CAP\n50.00%\nMID CAP,\n30.00%\nSMALL\nCAP,\n10.00%\nCASH & CASH\nEQUIVALENT\n10.00%\n" \
               "Securities Holding\nHDFC Bank Limited 6.04%\nInfosys Limited 5.60%\nITC Limited 5.44%\nAxis Bank Limited 5.30%\nState Bank Of India 4.65%\n"
        f, left = P.abakkus(text)
        self.assertEqual((f["fund"], str(f["as_of"].date()), f["manager"], f["benchmark"], f["total"], len(f["rows"]), left),
                         ("Abakkus All Cap Approach", "2026-11-30", "Aman Chowhan", "BSE 500 TRI", 90.0, 5, []))
        self.assertIsNone(P.abakkus(text.replace("30.00%", "20.00%"))[0]["total"])   # split and cash must make 100
        self.assertIsNone(P.abakkus("Abakkus Diversified Alpha Fund")[0])

    def test_itus_top_ten(self):
        text = "FACTSHEET - NOVEMBER 2026\nPortfolio Manager: Naveen Chandramohan\nNifty 50 TRI\nTop 10 Holdings\nStock Name Exposure\nICICI Bank 6.1%\nEternal 6.0%\nHDFC Bank 3.0%\nTVS Motor 2.9%\nNavin Fluorine 4.2%\nFees 1\n"
        f, left = P.itus(text)
        self.assertEqual((f["manager"], str(f["as_of"].date()), f["total"], len(f["rows"]), left), ("Naveen Chandramohan", "2026-11-30", None, 5, []))

    def test_svan_top_five(self):
        text = "Others\n5.0%\ncash\n5.0%\nS&P BSE 500 TRI\nName of the Stock % of Net Assets\nIndo Count Industries Ltd 5.73%\nNITIN SPINNERS LIMITED 4.26%\nVarroc Engineering Limited 3.63%\n" \
               "SG Mart Limited 3.45%\nCeat Ltd 3.30%\nRealty\n2.1%\n*Data as of 30/11/2026\n"
        f, left = P.svan(text)
        self.assertEqual((f["manager"], str(f["as_of"].date()), f["total"], len(f["rows"]), left), ("Jigar Shah", "2026-11-30", 95.0, 5, []))

    def test_quest_whole_portfolio(self):
        cover = "Fund Manager\nMr. RAKESH VYAS\nBenchmark\nIndex: NSE 500\n"
        page = "Holdings as on 30th September 2026\nCompany Name Weightage (%)\nSEQUENT SCIENTIFIC LTD 40.00%\nICICI Bank Ltd Financial Inclusion 30.5\n" \
               "TVS HOLDINGS LIMITED NCRPS 0.50%\nCASH AND EQUIVALENT 29.00%\nQUEST AIF SASR-II NEWSLETTER\n"
        f, left = P.quest([cover, page])
        self.assertEqual((f["fund"], f["manager"], f["benchmark"], f["total"]), ("Quest Smart Alpha Sector Rotation II", "Rakesh Vyas", "NSE 500", 70.5))
        self.assertEqual([i for _, i, _ in f["rows"]], ["INE807F01027", "INE090A01021"])   # an old name, and a theme printed after the name
        self.assertEqual(left, ["TVS HOLDINGS LIMITED NCRPS 0.5%: not equity"])
        self.assertIsNone(P.quest([cover, page.replace("40.00", "30.00")])[0])       # does not add up to 100
        for t, want in (("SARL", "Rising Leaders"), ("AIF-Sector-Rotation-1_September2025", "Sector Rotation"), ("SASR", "Sector Rotation")):
            self.assertEqual(P.quest([cover, page.replace("SASR-II", "")], t)[0]["fund"], "Quest Smart Alpha " + want)

    def test_private_holdings_never_reach_the_public_repo(self):
        import subprocess
        for h, c in A.AMCS.items():
            if c.get("kind") in ("PMS", "AIF"):
                files = [f"{h}_data.csv", f"{h}_hybrid.csv", f"data/{h}/2026-11/x.csv", f"data/{h}/fund_managers.csv", f"data/{h}/mandates.json", f"data/{h}/ratings.csv"]
                out = subprocess.run(["git", "check-ignore", "--no-index", *files], capture_output=True, text=True, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))).stdout.split()
                self.assertEqual(sorted(out), sorted(files), h)


class BandhanLife(unittest.TestCase):
    @staticmethod
    def words(rows, dy=0.0):
        """Names on the left, weights on the right set dy points lower."""
        return [w for i, (n, x) in enumerate(rows) for w in ([dict(text=n, x0=10, top=100 + 8 * i)] if n else []) + ([dict(text=x, x0=200, top=100 + 8 * i + dy)] if x else [])]

    def test_weights_set_off_their_line_go_to_their_own_names(self):
        rows = [("AAA", "3.00"), ("BBB", "2.00"), ("CCC", "1.00"), ("INDUSTRY", None), ("BANKS", "9.00")]
        for dy in (0.0, 3.0):
            self.assertEqual(P._pairs(self.words(rows, dy), 90), [("AAA", 3.0), ("BBB", 2.0), ("CCC", 1.0)])

    def test_a_missing_weight_never_shifts_the_rest(self):
        self.assertEqual(P._pairs(self.words([("AAA", "3.00"), ("BBB", None), ("CCC", "1.00")]), 90), [("AAA", 3.0), ("CCC", 1.0)])

    def test_the_benchmark_survives_the_workbook(self):
        f = dict(fund="Some Equity Fund", sfin="ULIF1", manager="A B", benchmark="Nifty 50", as_of=pd.Timestamp("2026-11-30"), total=99.0, rows=[("ICICI Bank", ICICI, 60.0), ("HDFC Bank", HDFC, 39.0)])
        p = [A.parse_sheet(r) for _, r in A._books(P.workbook([f]), "x.xlsx")][0]
        self.assertEqual((p["benchmark"], p["equity_total"], len(p["rows"]), p["problems"]), ("Nifty 50", 99.0, 2, []))


class Managers(unittest.TestCase):
    def test_every_fund_on_file_here_names_its_manager(self):
        for h in ("kotak", "edelweiss", "trust", "jm", "navi", "bajajlife", "hdfclife", "axismaxlife", "pnbmetlife", "kotaklife", "sbipension", "hdfcpension", "utipension", "licpension",
                  "axispension", "tatapension", "abslpension", "dsppension",
                  "absli", "indiafirst", "bandhanlife", "canarahsbc", "avivalife", "bhartiaxa", "generali"):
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
