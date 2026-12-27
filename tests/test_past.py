"""Old months: what goes into a house's history file, and the History tab. Run:  py -m unittest tests.test_past -v"""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "scripts")]
import history as HI  # noqa: E402
import past  # noqa: E402


def row(m, f, c, w, n=None):
    return dict(Month=m, Fund=f, Company=c, ISIN="INE000A01010", Industry="Banks", Weight=w, Shares=n, Value_cr=1.0)


class File(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t)
        p = mock.patch.object(past, "HERE", self.t)
        p.start()
        self.addCleanup(p.stop)
        with open(os.path.join(self.t, "h_hybrid.csv"), "w", encoding="utf-8") as f:
            f.write("Fund,FM,Company,Sector,Date,Weight\nF1,Asha,Alpha,Banks,30-04-2025,5%\nNIFTY 50,NIFTY 50,Alpha,Banks,30-04-2025,9%\n")

    def test_old_months_stay_and_current_ones_come_from_the_house_file(self):
        past.write("h", pd.DataFrame([row("2013-06", "F1", "Alpha", 3, 10), row("2025-04", "F1", "Alpha", 99)]))
        past.write("h", pd.DataFrame([row("2014-01", "F1", "Beta", 2)]))        # a computer that has other old files
        d = past.write("h")                                                     # a later rebuild has no old months to give
        self.assertEqual({m: w for m, w in zip(d["Month"], d["Weight"])}, {"2013-06": 3, "2014-01": 2, "2025-04": 5})
        self.assertEqual(set(past.stock("Alpha")["Fund"]), {"F1"})              # the index is not a holder
        self.assertEqual(tuple(past.spans("h").loc["F1"]), ("2013-06", "2025-04", 3))

    def test_moves(self):
        d = pd.DataFrame([row("2013-06", "F1", "Alpha", 3), row("2013-06", "F1", "Beta", 2), row("2014-06", "F1", "Alpha", 4), row("2014-06", "F1", "Gamma", 1)])
        x = past.moves(d, "2014-06", "2013-06").set_index("Company")
        self.assertEqual(dict(x["What"]), {"Alpha": "Held", "Beta": "Exited", "Gamma": "New"})
        self.assertEqual(x.at["Beta", "Weight_now"], 0)


class Checked(unittest.TestCase):
    def test_a_sheet_that_does_not_add_up_is_left_out(self):
        s = lambda t, *w: dict(equity_total=t, holdings=[dict(weight=x) for x in w])
        self.assertTrue(HI.good(s(95.2, 50, 45))[0])
        self.assertTrue(HI.good(s(None, 50, 45))[0])
        self.assertTrue(HI.good(s(95, 50, 45, -20))[0])                         # shares match the printed total; the short future is left out
        for bad in (s(95, 50, 30), s(None, 60, 50), s(10), s(90, 95, -5)):
            self.assertFalse(HI.good(bad)[0])

    def test_foreign_shares_inside_the_equity_block(self):
        from providers import amc as A
        p = A.parse_sheet([["Name of the Scheme: PPFAS Long Term Value Fund (An Open Ended Scheme)"], ["Portfolio Statement as on June 30, 2014"],
                           ["Name of Instrument", "ISIN", "Industry", "Quantity", "Market Value", "% to NAV"], ["EQUITY & EQUITY RELATED"],
                           ["Axis Bank Ltd", "INE238A01026", "Banks", 10, 600, .6], ["Foreign Equity & ADRs"], ["3M CO", "US88579Y1010", "Industrial", 1, 300, .3],
                           ["Total of all Equity", None, None, None, 900, .9]], A.prefixes("ppfas"))
        self.assertEqual((p["scheme"], [x["weight"] for x in p["rows"]], p["equity_total"], p["problems"]), ("PPFAS Long Term Value Fund", [60], 60, []))

    def test_index_options_in_the_equity_total(self):
        from providers import amc as A
        p = A.parse_sheet([["SUNDARAM GROWTH FUND"], ["ISIN CODE", "Name of the instrument", "Quantity", "% of Net Asset"], ["", "Equity & Equity Related"],
                           ["INE238A01026", "Axis Bank Ltd", 10, .883], ["", "Sub Total", None, .883], ["", "NIFTY OPTION DEC2017", 5, .109], ["", "Sub Total", None, .109],
                           ["", "Total for Equity & Equity Related", None, .992]], A.prefixes("sundaram"))
        self.assertEqual((p["equity_total"], p["problems"]), (88.3, []))

    def test_a_sheet_from_before_isins(self):
        from providers import amc as A
        sheet = [["", "HDFC", "Equity Fund"], ["", "Name of Instrument", "", "Industry +", "Quantity", "Market/", "% to"], ["", "", "", "", "", "Fair Value", "NAV"],
                 ["", "EQUITY & EQUITY RELATED"], ["", "(a) Listed / awaiting listing"], ["l", "ICICI Bank Ltd.", "", "Banks", 4600000, 35392.4, 58.97],
                 ["l", "Videsh Sanchar Nigam Ltd.", "", "Telecom - Services", 1978614, 10165.13, 40.34], ["", "Subtotal", "", "", "", "45,557.53", 99.31], ["", "Total", "", "", "", "45,557.53", 99.31],
                 ["", "MONEY MARKET INSTRUMENTS"], ["", "Net Assets", "", "", "", 1, 100]]
        p = A.parse_sheet(sheet, "HDFC")
        self.assertEqual((p["scheme"], p["equity_total"], [(r["name"], r["isin"], r["weight"]) for r in p["rows"]], p["problems"]),
                         ("HDFC Equity Fund", 99.31, [("ICICI Bank Ltd.", "", 58.97), ("Videsh Sanchar Nigam Ltd.", "", 40.34)], []))
        self.assertEqual(HI.printed_names()[__import__("providers.sbi_holdings", fromlist=["key"]).key("Videsh Sanchar Nigam Ltd.")], "INE151A01")

    def test_hdfc_units_and_crores(self):
        from providers import amc as A
        p = A.parse_sheet([["HDFC Equity Fund"], ["Portfolio as on December 31, 2011"], ["", "Name Of Instrument", "Industry/Rating", "Units", "Market Value (in Crs.)", "% to NAV"],
                           ["", "Equity & Equity Related"], ["l", "State Bank of India", "Banks", 3593661, 581.83, 6.8], ["", "Total", "", "", "", 6.8]], "HDFC")
        self.assertEqual([(r["name"], r["quantity"], round(r["value_lakh"]), r["weight"]) for r in p["rows"]], [("State Bank of India", 3593661, 58183, 6.8)])

    def test_axis_title_left_over_from_the_first_sheet(self):
        from providers import amc as A
        head = ["", "Name of the Instrument", "ISIN", "Industry", "Quantity", "Market/Fair Value (Rs. in Lakhs)"]
        body = [["", "Equity & Equity related"], ["X1", "HDFC Bank Limited", "INE040A01026", "Banks", 100, 50.0, 0.0905], ["", "Total", "", "", "", 50.0, 0.0905]]
        p = A.parse_sheet([["AXIS100", "Axis Short Term Fund"], ["", "Axis Bluechip Fund"], ["", "Monthly Portfolio Statement as on September 30, 2019"], head + ["% to Net Assets"], *body], "Axis")
        self.assertEqual((p["scheme"], round(p["rows"][0]["weight"], 2)), ("Axis Bluechip Fund", 9.05))
        p = A.parse_sheet([["", "Axis Bluechip Fund"], head + ["Market/Fair Value (Rs. in Lakhs)"], *body], "Axis")              # August 2017: the % column headed as the value
        self.assertEqual((p["rows"][0]["value_lakh"], round(p["rows"][0]["weight"], 2)), (50.0, 9.05))

    def test_fund_units_are_not_shares(self):
        self.assertFalse(HI.good({"holdings": [{"name": "Liquid Fund", "isin": "INF754K01GM4", "weight": 95.97}], "equity_total": 95.97})[0])

    def test_a_sheet_goes_under_its_own_month(self):
        from providers import amc as A
        self.assertEqual(A.month_of("jio", "2025-11", {"as_of": "2026-01-31"}), "2026-01")
        self.assertEqual(A.month_of("jio", "2025-11", {"as_of": None}), "2025-11")
        self.assertEqual(A.month_of("dsppension", "2024-05", {"as_of": "2024-01-05"}), "2024-05")              # day and month swapped by the house
        self.assertTrue(A.closer("2020-03-31", "2020-03-13", "2020-03"))                                    # a mid-month sheet
        self.assertTrue(A.closer("2020-03-31", "2020-02-29", "2020-03"))
        self.assertFalse(A.closer("2020-04-30", "2020-03-31", "2020-03"))
        self.assertFalse(A.closer(None, None, "2020-03"))

    def test_month_ended_is_a_date(self):
        from providers import amc as A
        for t in ("Monthly Portfolio Statement for the month ended 31 May 2024", "PORTFOLIO STATEMENT FOR THE PERIOD ENDED May 31, 2024", "Portfolio as on 31-May-2024"):
            self.assertEqual(A._as_of(t), "2024-05-31")
        self.assertIsNone(A._as_of("Total for the month"))

    def test_lic_pension_to_october_2024(self):
        from providers import amc as A
        head = ["Security Name", "ISIN Code", "Units", "Market Value", "NAV%"]
        p = A.parse_sheet([["LIC Pension Fund LTD"], ["Statement as on: 30th June, 2023"], ["Details of Portfolio for Scheme: Corp CG"], ["(A)Equity Instruments:"], head,
                           ["RELIANCE INDUSTRIES LTD.", "INE002A01018", 157700, 402174425.0, 14.6], ["", "", 157700, 402174425.0, 14.6], ["(B) Government Securities:"], head,
                           ["7.17% GOI 2028", "IN0020170174", 100, 10000.0, 98.8]], "")
        self.assertEqual((p["scheme"], p["as_of"], p["equity_total"], [(r["name"], r["quantity"], r["weight"]) for r in p["rows"]]),
                         ("Scheme - Corporate CG", "2023-06-30", 14.6, [("RELIANCE INDUSTRIES LTD.", 157700, 14.6)]))

    def test_fund_units_explain_the_gap(self):
        s = {"holdings": [{"name": "A", "isin": "INE000A01011", "weight": 88.0}], "equity_total": 97.9, "problems": []}
        self.assertFalse(HI.good(s)[0])
        self.assertTrue(HI.good({**s, "problems": ["fund units in the equity total: 9.9%"]})[0])

    def test_a_trust_left_out_of_the_printed_total(self):
        s = {"holdings": [{"name": "A", "isin": "INE000A01011", "weight": 93.75}, {"name": "Brookfield India REIT", "isin": "INE0FDU25010", "weight": 1.11}], "equity_total": 93.75, "problems": []}
        self.assertTrue(HI.good(s)[0])
        self.assertFalse(HI.good({**s, "equity_total": 91.0})[0])

    def test_companies_split_off_before_they_had_codes(self):
        from providers import amc as A
        cells = [["TATA RESOURCES & ENERGY FUND"], ["PORTFOLIO AS ON 30th April 2026"], ["NAME OF THE INSTRUMENT", "INDUSTRY", "ISIN CODE", "QUANTITY", "MKT VAL (Rs. Lacs)", "% to NAV"],
                 ["EQUITY & EQUITY RELATED"], ["VEDANTA LTD", "Diversified Metals", "INE205A01025", 1350000, 3665.93, 2.73],
                 ["TALWANDI SABO POWER LTD", "Power", None, 1350000, 1633.84, 1.22], ["MALCO ENERGY LTD", "Consumable Fuels", None, 1350000, 1633.84, 1.22]]
        self.assertEqual([r["isin"] for r in A.parse_sheet(cells, "Tata")["rows"]], ["INE205A01025", "INE694L01019", "INE704J01044"])

    def test_insurers_names_from_before_a_merger(self):
        from providers import insurer_pdf as P
        self.assertEqual(P._isin("Housing Development Finance Corporation"), "INE001A01036")
        self.assertEqual(P._isin("Escorts Limited"), "INE042A01014")
        self.assertIsNone(P._isin("Tata Steel Ltd Partly Paid Shares"))

    def test_a_share_printed_without_its_isin(self):
        s = {"holdings": [{"name": "A", "isin": "INE000A01011", "weight": 90.0}], "equity_total": 92.0, "problems": ["a row with no ISIN was left out: EQ SHEELA FOAM LTD. 2.01%"]}
        self.assertEqual([(r["name"], r["weight"]) for r in HI.no_isin(s)], [("SHEELA FOAM LTD.", 2.01)])
        self.assertEqual(HI.no_isin({**s, "equity_total": 90.0}), [])                                       # the sheet's total does not count it: neither do we

    def test_series_names_read_alike(self):
        from providers import amc as A
        n = A.Source("sbimf", old=True).short_name
        self.assertEqual({n("SBI TAX ADVANTAGE FUND-SERIES-II"), n("SBI TAX ADVANTAGE FUND - SERIES II"), n("SBI Tax Advantage Fund - Series II")}, {"Tax Advantage Fund - Series II"})

    def test_a_zip_in_a_zip_and_a_bad_file_beside_it(self):
        import io
        import zipfile
        from providers import amc as A
        x, inner, outer = io.BytesIO(), io.BytesIO(), io.BytesIO()
        pd.DataFrame([["a", 1]]).to_excel(x, index=False, header=False)
        with zipfile.ZipFile(inner, "w") as z:
            z.writestr("book.xlsx", x.getvalue())
        with zipfile.ZipFile(outer, "w") as z:
            z.writestr("old.xls", b"not a workbook")
            z.writestr("__MACOSX/._book.xlsx", b"junk")
            z.writestr("pf.zip", inner.getvalue())
        self.assertEqual([r for _, r in A._books(outer.getvalue(), "m.zip")], [[["a", 1]]])

    def test_house_pages_do_not_load_the_old_months(self):
        from providers import amc as A
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t)
        for m in ("2013-06", "2025-04"):
            os.makedirs(os.path.join(t, m))
            open(os.path.join(t, m, "normalized.json"), "w").close()
        self.assertEqual(A.prefixes("navi"), "")                                 # no prefix of its own: an old name must not narrow it
        self.assertTrue(A.scheme_name("Navi Flexi Cap Fund", A.prefixes("navi")))
        self.assertEqual(A.Source("absl").short_name("BIRLA SUN LIFE MNC FUND"), "MNC Fund")
        self.assertEqual(A.Source("absl").short_name("Aditya Birla Sun Life Birla Sunlife Buy India Fund"), "Buy India Fund")
        self.assertEqual(A.Source("dsp").short_name("DSP BlackRock Top 100 Equity Fund"), "Top 100 Equity Fund")
        new, old = A.Source("ppfas"), A.Source("ppfas", old=True)
        new.ROOT = old.ROOT = t
        self.assertEqual((new.months_on_disk(), old.months_on_disk()), (["2025-04"], ["2013-06", "2025-04"]))


class Renames(unittest.TestCase):
    def test_a_rename_where_the_old_files_meet_the_new(self):
        rows = [(m, f, c, w) for m, f, s in [("2025-02", "Top 100 Fund", "AB"), ("2025-03", "Top 100 Fund", "AB"), ("2025-03", "Value Fund", "CD"), ("2025-03", "Closed Fund", "XY"),
                                             ("2025-04", "Large Cap Fund", "AB"), ("2025-04", "Value Fund", "CD"), ("2025-04", "New Fund", "CX")] for c, w in zip(s, (60, 30))]
        d = past._join_names(pd.DataFrame(rows, columns=["Month", "Fund", "Company", "Weight"]), "2025-04")
        self.assertEqual(sorted(d.groupby("Fund")["Month"].nunique().items()), [("Closed Fund", 1), ("Large Cap Fund", 3), ("New Fund", 1), ("Value Fund", 2)])

    def test_a_debt_fund_with_a_few_of_the_same_shares_is_not_the_old_name(self):
        import json
        from providers import amc as A
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t)
        hold = lambda k: [dict(isin=f"INE00{i}A01010", weight=w * k) for i, w in enumerate((40, 30, 25))]
        for m, funds in (("2018-05", {"DSP MIP Fund": .2, "DSP Top 100 Fund": 1}), ("2018-06", {"DSP Large Cap Fund": 1})):
            os.makedirs(os.path.join(t, m))
            with open(os.path.join(t, m, "normalized.json"), "w") as f:
                json.dump(dict(schemes={n: dict(scheme=n, holdings=hold(k)) for n, k in funds.items()}), f)
        src = A.Source("dsp", old=True)
        src.ROOT = t
        self.assertEqual(src.renames(), {"Top 100 Fund": "Large Cap Fund"})

    def test_two_schemes_each_missing_a_month_are_not_one(self):
        import json
        from providers import amc as A
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t)
        hold = lambda s: [dict(isin=f"INE00{c}A01010", weight=w) for c, w in zip(s, (40, 30, 25))]
        for m, funds in (("2025-02", {"State Fund": "123", "Corporate Fund": "124"}), ("2025-03", {"State Fund": "123"}), ("2025-04", {"Corporate Fund": "124"})):
            os.makedirs(os.path.join(t, m))
            with open(os.path.join(t, m, "normalized.json"), "w") as f:
                json.dump(dict(schemes={n: dict(scheme=n, holdings=hold(k)) for n, k in funds.items()}), f)
        src = A.Source("dsp", old=True)
        src.ROOT = t
        self.assertEqual(src.renames(), {})

    def test_a_new_fund_under_an_old_name_is_not_the_old_fund(self):
        import json
        from providers import amc as A
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t)
        hold = lambda s: [dict(isin=f"INE00{c}A01010", weight=w) for c, w in zip(s, (40, 30, 25))]
        for m, funds in (("2018-03", {"Balanced Advantage Fund": "123"}), ("2018-04", {"Hybrid Equity Fund": "123"}),
                         ("2021-02", {"Hybrid Equity Fund": "123", "Balanced Advantage Fund": "456"}), ("2021-03", {"Aggressive Hybrid Fund": "123", "Balanced Advantage Fund": "456"})):
            os.makedirs(os.path.join(t, m))
            with open(os.path.join(t, m, "normalized.json"), "w") as f:
                json.dump(dict(schemes={n: dict(scheme=n, holdings=hold(k)) for n, k in funds.items()}), f)
        src = A.Source("pgim", old=True)
        src.ROOT = t
        self.assertEqual([sorted(v["fund"] for v in src.load_month(m)["schemes"].values()) for m in ("2018-03", "2018-04", "2021-02", "2021-03")],
                         [["Aggressive Hybrid Fund"]] * 2 + [["Aggressive Hybrid Fund", "Balanced Advantage Fund"]] * 2)


if __name__ == "__main__":
    unittest.main()
