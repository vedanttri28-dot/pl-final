"""Result season across the houses: whose date wins, and who is called first. Also: one ticker, one company. Run:
    py -m unittest tests.test_season -v
"""
import csv
import io
import json
import os
import sys
import unittest
import urllib.error
from collections import defaultdict
from unittest import mock

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import engine as E  # noqa: E402
import season as S  # noqa: E402
import webdata as W  # noqa: E402

TODAY = pd.Timestamp("2026-12-23")
SYM = {"Alpha Ltd.": "ALPHA", "Beta & Co": "B&CO", "Gamma Ltd.": "GAMMA"}
CALLS = pd.DataFrame({"rating": ["BUY", "SELL"], "upside": [20.0, -25.0]}, index=["A IN", "B IN"])


def row(house, fund, co, bb, w, b, aum=1000.0, kind="exact", fits=1):
    return dict(house=house, House=house.upper(), Fund=fund, FM=f"{fund} manager", Company=co, BB=bb, w=w, b=b, gap=w - b, gap_cr=(w - b) * aum / 100,
                held_cr=w * aum / 100, aum=aum, kind=kind, fits=fits, cap=10.0)


BOOK = pd.DataFrame([row("h1", "F1", "Alpha Ltd.", "A IN", 1, 4), row("h2", "F2", "Alpha Ltd.", "A IN", 6, 4), row("h1", "F1", "Beta & Co", "B IN", 5, 1),
                     row("h1", "F1", "Gamma Ltd.", "G IN", 2, 1), row("h2", "F2", "Gamma Ltd.", "G IN", 5, 1), row("h2", "F3", "Gamma Ltd.", "G IN", 9, 0, kind="stand-in")])


def on(s, d):
    return dict(symbol=s, date=pd.Timestamp(d).to_pydatetime())


class Calendar(unittest.TestCase):
    def test_the_first_date_counts_and_says_who_gave_it(self):
        c = S.calendar([{**on("ALPHA", "2027-01-20"), "src": "NSE board meeting"}, {**on("ALPHA", "2027-01-12 18:00"), "src": "NSE event calendar"},
                        {**on("B&CO", "2027-01-15"), "src": "Yahoo Finance (estimate)"}, {**on("OTHER", "2027-01-02"), "src": "BSE"}], SYM, TODAY).set_index("symbol")
        self.assertEqual((c.at["ALPHA", "Date"], c.at["ALPHA", "sure"]), (pd.Timestamp("2027-01-12"), True))
        self.assertEqual((c.at["BCO", "Company"], c.at["BCO", "sure"]), ("Beta & Co", False))
        self.assertTrue(pd.isna(c.at["OTHER", "Company"]))

    def test_nothing_from_anyone(self):
        self.assertEqual(len(S.calendar([], SYM, TODAY)), 0)


class Expected(unittest.TestCase):
    """What a company that has announced nothing is expected to do."""
    def ask(self, yahoo=None, last=(), done=(), s="ALPHA", today=TODAY):
        return W.expected([s], yahoo or {}, last, done, today.to_pydatetime()).get(s)

    def test_yahoo_then_the_same_weekday_last_year(self):
        ly = [on("ALPHA", "2026-01-15")]
        self.assertEqual(self.ask(last=ly), (pd.Timestamp("2027-01-14"), "expected: last year's date"))             # a Thursday both years
        self.assertEqual(self.ask({"ALPHA": (pd.Timestamp("2027-01-12 09:30"), True)}, ly), (pd.Timestamp("2027-01-12"), "Yahoo Finance (estimate)"))

    def test_a_yahoo_guess_far_from_last_year_says_so(self):
        got = self.ask({"ALPHA": (pd.Timestamp("2027-01-07"), True)}, [on("ALPHA", "2026-02-06")])
        self.assertEqual(got[1], "Yahoo Finance (estimate; last year it was 06 Feb)")

    def test_a_company_that_has_reported_this_quarter_is_not_expected_again(self):
        late = pd.Timestamp("2027-01-20")
        self.assertIsNone(self.ask(last=[on("ALPHA", "2026-01-27")], done=[on("ALPHA", "2027-01-15")], today=late))
        self.assertIsNone(self.ask({"ALPHA": (pd.Timestamp("2027-01-22"), True)}, done=[on("ALPHA", "2027-01-15")], today=late))
        self.assertIsNotNone(self.ask({"ALPHA": (pd.Timestamp("2027-04-15"), True)}, done=[on("ALPHA", "2027-01-15")], today=late))

    def test_a_late_september_quarter_does_not_hide_the_december_one(self):
        self.assertEqual(self.ask(last=[on("ALPHA", "2025-12-05"), on("ALPHA", "2026-02-12")])[0], pd.Timestamp("2027-02-11"))

    def test_a_catch_up_after_listing_is_not_a_season_date(self):
        self.assertEqual(self.ask(last=[on("ALPHA", "2026-01-02"), on("ALPHA", "2026-02-05")])[0], pd.Timestamp("2027-02-04"))      # listed in December 2025
        self.assertIsNone(self.ask(last=[on("ALPHA", "2026-01-02")]))
        self.assertIsNotNone(self.ask(last=[on("ALPHA", "2026-05-29")], today=pd.Timestamp("2027-05-01")))                          # March quarter: 60 days

    def test_an_old_yahoo_date_and_an_unknown_company_give_nothing(self):
        self.assertIsNone(self.ask({"ALPHA": (pd.Timestamp("2026-10-01"), False)}))
        self.assertIsNone(self.ask())


class YahooAnswers(unittest.TestCase):
    def test_a_refusal_is_asked_again_and_an_answer_is_shared(self):
        asked, codes = [], {"AAA": 429, "BBB": 404, "CCC": 200}

        class Opener:
            def open(self, req, timeout=None):
                s = req.full_url.split("/")[-1].split(".NS")[0]
                asked.append(s)
                if codes[s] != 200:
                    raise urllib.error.HTTPError(req.full_url, codes[s], "", {}, None)
                return io.BytesIO(json.dumps({"quoteSummary": {"result": [{"calendarEvents": {"earnings": {"earningsDate": [{"raw": 1800000000}], "isEarningsDateEstimate": True}}}]}}).encode())
        with mock.patch.object(W, "_yahoo_opener", lambda: (Opener(), "x")), mock.patch.dict(W._YAHOO, clear=True):
            self.assertEqual(list(W.yahoo_earnings.__wrapped__(("AAA", "BBB", "CCC"))), ["CCC"])
            asked.clear()
            W.yahoo_earnings.__wrapped__(("AAA", "BBB", "CCC"))
            self.assertEqual(asked, ["AAA"])                       # 404 is an answer (no date), 429 is not
            self.assertEqual(list(W.yahoo_known(["CCC", "ZZZ"])), ["CCC"])


class WhoToCall(unittest.TestCase):
    def setUp(self):
        self.ev = S.calendar([{**on(s, "2027-01-12"), "src": "NSE event calendar"} for s in SYM.values()], SYM, TODAY)
        self.p = S.plan(BOOK, CALLS, self.ev).set_index("Company")

    def test_a_buy_goes_to_the_shortest_and_a_sell_to_the_longest(self):
        self.assertEqual((self.p.at["Alpha Ltd.", "Fund"], self.p.at["Alpha Ltd.", "call"]), ("F1", "Buy ₹30 cr"))
        self.assertEqual((self.p.at["Beta & Co", "Fund"], self.p.at["Beta & Co", "call"]), ("F1", "Trim ₹40 cr"))

    def test_no_pl_call_names_the_biggest_overweight_with_a_real_benchmark(self):
        self.assertEqual((self.p.at["Gamma Ltd.", "Fund"], self.p.at["Gamma Ltd.", "call"]), ("F2", "biggest overweight"))      # F3's index is a stand-in
        self.assertEqual((self.p.at["Gamma Ltd.", "houses"], self.p.at["Gamma Ltd.", "over"]), (2, 2))

    def test_every_manager_who_holds_it_is_listed(self):
        b = BOOK[BOOK["w"] > 0]
        for co in b["Company"].unique():
            x = b[b["Company"] == co]
            want = {(h, m.strip()) for h, fm in zip(x["house"], x["FM"]) for m in fm.split("&")}
            t = S.H.callers(BOOK.assign(action="", trade=0.0, via=0.0), co)
            self.assertEqual(set(zip(t["house"], t["p"])), want)            # stand-in and close to index funds too
            self.assertFalse(t.duplicated(["house", "p"]).any())
        two = BOOK[BOOK["w"] > 0].head(1).assign(FM="Ann A & Bob B", action="", trade=0.0, via=0.0)
        self.assertEqual(list(S.H.callers(two, two["Company"].iloc[0])["p"]), ["Ann A", "Bob B"])

    def test_a_stock_held_only_through_an_etf_is_said_so(self):
        one = BOOK[BOOK["w"] > 0].head(1).assign(action="", trade=0.0, FM="Ann A")
        co = one["Company"].iloc[0]
        both = pd.concat([one.assign(Fund="Bank ETF holder", via=one["w"]), one.assign(Fund="Picks it", via=0.0), one.assign(Fund="Wraps it", FM="Bob B", via=one["w"])], ignore_index=True)
        t = S.H.callers(both, co).set_index("p")
        self.assertEqual((t.at["Ann A", "funds"], t.at["Ann A", "how"]), ("Picks it", "Directly"))
        self.assertEqual((t.at["Bob B", "how"], list(t.index)), ("Only through an ETF", ["Ann A", "Bob B"]))

    def test_only_an_announced_result_of_today_makes_the_card(self):
        now = pd.Timestamp.now(tz="Asia/Kolkata").normalize().tz_localize(None)
        a, b, c = list(SYM.values())[:3]
        rows = [{**on(a, str(now.date())), "src": "NSE event calendar"}, {**on(b, str(now.date())), "src": "Yahoo Finance"}, {**on(c, str((now + pd.Timedelta(days=1)).date())), "src": "NSE event calendar"}]
        book = BOOK.assign(action="", trade=0.0, via=0.0)
        S._today.clear()
        with mock.patch.object(S.W, "results_calendar", lambda *a: rows), mock.patch.object(S.H, "books", lambda: book), mock.patch.object(S, "symbols", lambda: SYM), mock.patch.object(S.H, "_stamp", lambda n: ("t",)):
            self.assertEqual(list(S.today_reports()), [k for k, v in SYM.items() if v == a])
        S._today.clear()
        with mock.patch.object(S.W, "results_calendar", lambda *a: []):
            self.assertEqual(S.today_reports(), {})                          # nothing is said before the exchange has answered

    def test_by_house(self):
        g = S.by_house(BOOK, CALLS, self.ev).set_index("house")
        self.assertAlmostEqual(g.at["h1", "pct"], 8.0)           # 1 + 5 + 2 of F1
        self.assertEqual(g.at["h1", "call"], "Trim Beta & Co, ₹40 cr")
        self.assertEqual(g.at["h2", "call"], "—")

    def test_no_ratings_on_file(self):
        """Without a ratings file the page still lists who reports, with nobody rated."""
        p = S.plan(BOOK, CALLS.iloc[:0], self.ev)
        self.assertEqual((set(p["rating"]), p["ask_cr"].notna().any()), ({"—"}, False))

    def test_nothing_reporting(self):
        none = self.ev.iloc[:0]
        self.assertTrue(S.plan(BOOK, CALLS, none).empty)
        self.assertTrue(S.by_house(BOOK, CALLS, none).empty)


class OneTickerOneCompany(unittest.TestCase):
    def test_no_code_belongs_to_two_companies(self):
        """Vedanta Aluminium once carried Restaurant Brands Asia's code, and with it PL's rating."""
        for name in ("BB code", "symbol"):
            seen = defaultdict(set)
            for r in csv.DictReader(open(os.path.join(HERE, "assets", "company_names.csv"), encoding="utf-8")):
                if r[name]:
                    seen[r[name]].add(r["Company"])
            self.assertEqual({k: v for k, v in seen.items() if len(v) > 1}, {}, name)

    def test_the_symbol_table_agrees_with_nse(self):
        nse = {r["symbol"]: r["company"] for r in csv.DictReader(open(os.path.join(HERE, "assets", "universe.csv"), encoding="utf-8"))}
        t = {r["BB code"]: r["symbol"].replace(".NS", "") for r in csv.DictReader(open(os.path.join(HERE, "assets", "nse_symbols.csv"), encoding="utf-8"))}
        for bb, name in (("RBA IN", "Restaurant Brands Asia"), ("QUESS IN", "Quess Corp"), ("SAPPHIRE IN", "Sapphire Foods"), ("VAML IN", "Vedanta Aluminium"), ("VEDPOWER IN", "Vedanta Power")):
            self.assertIn(name, nse[t[bb]])

    def test_a_source_row_is_mended_from_its_own_name(self):
        d = E.mend_source_rows(pd.DataFrame({
            "Company_icici format": ["Restaurant Brands Asia Limited", "Talwandi Sabo Power Limited", None, "SRF Limited", "Vedanta Oil & Gas Limited", "ITC Hotels Limited"],
            "Company": ["Vedanta Aluminium Metal Limited", "Vedanta Power Limited", "Vedanta Ltd.", None, "Vedanta Iron & Steel Limited", "ITC Ltd."],
            "BB code": ["RBA IN", None, "VEDL IN", None, None, "ITC IN"]}))
        self.assertEqual(list(d["Company"])[:5], ["Restaurant Brands Asia Limited", "Vedanta Power Limited", "Vedanta Ltd.", "SRF Limited", "Vedanta Oil & Gas Limited"])
        self.assertNotEqual(d["BB code"].iloc[5], "ITC IN")


if __name__ == "__main__":
    unittest.main()
