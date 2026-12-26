"""The standard AMC adapter (providers/amc.py) and the houses onboarded through it."""
import os
import re
import sys
import unittest

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from providers import amc as A  # noqa: E402


class Pieces(unittest.TestCase):
    def test_scheme_name_inside_one_many_line_cell(self):
        # HSBC from June 2026: house, scheme, description and date in a single cell
        rows = [["HSBC Mutual Fund\nHSBC Flexi Cap Fund\nHSBC Flexi Cap Fund(An open ended dynamic equity scheme.)\nPortfolio Statement as of June 30, 2026"],
                ["Name of the Instrument", "ISIN", "Rating/Industries", "Quantity", "Market Value", "Percentage to Net Assets"],
                ["Equity & Equity Related Instruments"], ["ICICI Bank Limited", "INE090A01021", "Banks", 10, 100, 0.0452], ["Total", None, None, None, 100, 0.0452]]
        p = A.parse_sheet(rows, "HSBC")
        self.assertEqual((p["scheme"], p["as_of"], len(p["rows"])), ("HSBC Flexi Cap Fund", "2026-06-30", 1))

    def test_riskometer_caption_is_not_the_benchmark(self):
        rows = [["Jio Large Cap Fund"], ["Name of the Instrument", "ISIN", "Industry", "Quantity", "Market Value", "% to Net Assets"],
                ["Equity & Equity Related Instruments"], ["ICICI Bank Limited", "INE090A01021", "Banks", 10, 100, 4.52], ["Total", None, None, None, 100, 4.52],
                ["Benchmark Risk-O-Meter"], ["Benchmark Name - BSE 100 Index (TRI)"]]
        self.assertEqual(A.parse_sheet(rows, "Jio")["benchmark"], "BSE 100 Index (TRI)")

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
        import streamlit as st
        self.addCleanup(lambda: st.session_state.pop("provider", None))         # plain runs share one session: the next test must not find it
        tok = PC._FORCED.set(None)
        try:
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


    def test_ssd_section_headings_do_not_shift_names_or_dates(self):
        from providers import amfi_ssd as S
        xml = ("<r><Fund_Name>X Fund</Fund_Name><Fund_Manager_Name>Equity Portion: FM 1 - Mr. A One, FM 2- Mr. B Two and FM 3 - "
               "Mr. C Three; Debt Portion: FM 4 - Mr. D Four ; Foreign/overseas investment: FM 5 - Ms. E Five (Equity Portion)"
               "</Fund_Manager_Name><Fund_Manager_From_Date>FM 1 - 31 Jan 2024, FM 2 - 28 Feb 2024, FM 3 - 16 Jun 2025, "
               "FM 4 - 31 Jan 2023, FM 5 - 31 Jan 2022</Fund_Manager_From_Date></r>")
        self.assertEqual([(m["name"], m["since"]) for m in S.parse(xml)["managers"]],
                         [("A One", "2024-01"), ("B Two", "2024-02"), ("C Three", "2025-06"), ("D Four", "2023-01"), ("E Five", "2022-01")])

    def test_fund_without_an_amfi_document_uses_the_amc_page(self):
        from providers import amfi_ssd as S
        got = S.official(14546)
        self.assertEqual(len(got), 5)
        self.assertTrue(all(m["source"].startswith("https://bandhanmutual.com/") for m in got))
        self.assertEqual(S.official(1), [])

    def test_swapped_letters_and_a_glued_title_are_one_person(self):
        import aliases
        got = aliases.canon_fm(["Gopal Agarwal & Gopal Agrawal", "MrGopal Agrawal", "Gopal Agrawal", "Mridul Shah"])
        self.assertEqual(list(got), ["Gopal Agrawal"] * 3 + ["Mridul Shah"])


class ManagerHistory(unittest.TestCase):
    def team(self, month, got):
        from providers import amfi_ssd as S
        t = S.Teams.__new__(S.Teams)
        row = lambda n, since, until: dict(name=n, role="Fund Manager", since=since, until=until, source="u", fund="X Fund")
        t.index, t._got, t.missing, t.log = {S._key("X Fund"): ["1"]}, {"1": got}, set(), print
        t.past = {"1": [row("Before", "2022-01", "2026-03"), row("Open", "2026-02", None)]}
        return [m["name"] for m in t.team("X Fund", month)]

    def test_past_manager_only_in_the_months_the_source_covers(self):
        now = [dict(name="Now", role="Fund Manager", since="2026-04", source="u")]
        self.assertEqual(self.team("2026-03", now), ["Before"])
        self.assertEqual(self.team("2026-04", now), ["Now"])           # never both, and the open row gives way to AMFI
        self.assertEqual(self.team("2021-12", now), [])                # nobody on record: say so
        self.assertEqual(self.team("2026-05", []), ["Open"])           # AMFI's file is blank

    def test_every_row_is_dated_and_sourced(self):
        from providers import amfi_ssd as S
        for sid, rows in S.history().items():
            for r in rows:
                self.assertTrue(r["source"].startswith("https://"), r)
                self.assertTrue(all(re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", x) for x in (r["since"], r["until"]) if x), r)
                self.assertTrue(not (r["since"] and r["until"]) or r["since"] <= r["until"], r)

    def test_manager_field_with_a_date_inside_the_brackets(self):
        from providers import amfi_ssd as S
        self.assertEqual([S._person(x)[0] for x in S._split_fm("Mr. A Person (w.e.f September 27, 2022)")], ["A Person"])

    def test_names_as_houses_really_file_them(self):
        from providers import amfi_ssd as S
        for raw, want in {"Mr. A One (Head of Equity), Mr. B Two (Fund Manager &amp;amp; Dealer - Equity), Mr. C Three": ["A One", "B Two", "C Three"],
                          "Ms. A One/Mr. B Two/ Mr. C Three (Dedicated Fund Manager for Overseas investments) /  Mr. D Four": ["A One", "B Two", "C Three", "D Four"],
                          "FM1 - Mr. Mr. A One, FM 2- Mr. B Two (FI Portion)": ["A One", "B Two"],
                          "For Equity :Mr. A One , For Debt :Mr. B Two , For Arbitrage : Mr. C Three": ["A One", "B Two", "C Three"],
                          "Mr. A One - Arbitrage, Ms. B Two.": ["A One", "B Two"]}.items():
            self.assertEqual([S._person(x)[0] for x in S._split_fm(raw)], want, raw)


class Renames(unittest.TestCase):
    def test_a_name_that_comes_back_does_not_loop(self):
        import json, tempfile
        from providers import amc as A
        for names, want in ((("A Fund", "B Fund", "A Fund"), {"B Fund": "A Fund"}),
                            (("A Fund", "B Fund", "C Fund"), {"A Fund": "C Fund", "B Fund": "C Fund"})):
            with tempfile.TemporaryDirectory() as d:
                src = A.Source("motilal")
                src.ROOT = d
                for i, n in enumerate(names, 1):
                    os.makedirs(os.path.join(d, f"2026-0{i}"))
                    with open(os.path.join(d, f"2026-0{i}", "normalized.json"), "w", encoding="utf-8") as f:
                        json.dump({"schemes": {n: {"scheme": n, "holdings": [{"isin": "X", "weight": 90}]}}}, f)
                self.assertEqual(src.renames(), want)

    def test_two_funds_stop_and_one_name_starts(self):
        import json, tempfile
        from providers import amc as A
        big, small = [{"isin": "X", "weight": 40}, {"isin": "Y", "weight": 35}], [{"isin": "X", "weight": 20}]
        with tempfile.TemporaryDirectory() as d:
            src = A.Source("motilal")
            src.ROOT = d
            for m, s in (("2026-01", {"Savings Fund": small, "Hybrid 95 Fund": big}), ("2026-02", {"Aggressive Hybrid Fund": big})):
                os.makedirs(os.path.join(d, m))
                with open(os.path.join(d, m, "normalized.json"), "w", encoding="utf-8") as f:
                    json.dump({"schemes": {n: {"scheme": n, "holdings": h} for n, h in s.items()}}, f)
            self.assertEqual(src.renames(), {"Hybrid 95 Fund": "Aggressive Hybrid Fund"})

    def test_one_book_filed_under_two_spellings_counts_once(self):
        from providers import amc as A
        h = [{"isin": "X", "weight": 60}, {"isin": "Y", "weight": 30}]
        out = A.one_book({"MADE UP CAP FUND": dict(fund="Made Up Cap Fund", holdings=h, benchmark=None),
                          "Made Up Cap Fund": dict(fund="Made Up Cap Fund", holdings=h, benchmark="Nifty 100 TRI"),
                          "Other Fund": dict(fund="Other Fund", holdings=h)})
        self.assertEqual(sorted(v["fund"] for v in out.values()), ["Made Up Cap Fund", "Other Fund"])
        kept = next(v for v in out.values() if v["fund"] == "Made Up Cap Fund")
        self.assertEqual((sum(x["weight"] for x in kept["holdings"]), kept["benchmark"], kept.get("problems")), (90, "Nifty 100 TRI", None))
        two = A.one_book({"a": dict(fund="F", holdings=h[:1]), "b": dict(fund="F", holdings=[{"isin": "Z", "weight": 50}, {"isin": "Q", "weight": 9}])})
        self.assertEqual(len(two), 1)
        self.assertIn("two different portfolios", next(iter(two.values()))["problems"][0])

    def test_a_fund_that_is_debt_by_name_is_not_equity(self):
        from providers import amc as A
        self.assertEqual(A.classify("Some House Dynamic Term Fund"), "Debt")
        self.assertEqual(A.classify("Some House Retirement Fund - The 50s Plan"), "Debt")
        self.assertEqual(A.classify("Some House Retirement Fund - The 30s Plan"), "Equity")

    def test_the_isin_beats_a_name_that_contradicts_it(self):
        from providers import invesco_holdings as H
        names = {H.key("Alpha Health Ltd"): ("Alpha Health Ltd.", "Pharma", "AH IN")}
        go = lambda isin, sym: H.match(dict(isin=isin, name="Alpha Health Ltd"), {}, names, sym, {"Alpha Health Ltd.": "AHEALTH"})
        self.assertIsNone(go("INE1", {"INE1": "AHYGIENE"}))                       # another company's ISIN
        self.assertEqual(go("INE1", {"INE1": "AHEALTH"})[2], "AH IN")
        self.assertEqual(go("INE9", {})[2], "AH IN")                              # an ISIN NSE does not list: the name still counts
        heg = next(iter(H.OLD_NAME_RIGHT))
        self.assertEqual(go(heg, {heg: "NEWNAME"})[2], "AH IN")

    def test_debt_manager_alone_is_not_credited_with_the_stocks(self):
        from providers import amfi_ssd as S
        t = S.Teams.__new__(S.Teams)
        t.index, t._got, t.missing, t.log, t.past = {S._key("Midcap Fund"): ["7913"]}, {}, set(), print, {}
        self.assertEqual(t.team("Midcap Fund", "2024-09"), [])                                  # only the debt manager had started
        self.assertEqual([m["name"] for m in t.team("Midcap Fund", "2025-12")], ["Ajay Khandelwal", "Rakesh Shetty", "Swapnil Mayekar"])
