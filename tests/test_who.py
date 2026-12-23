"""Who to call: the arithmetic behind the home page's calls, and that a cut-off stock list never makes a trade. Run:
    py -m unittest tests.test_who -v
"""
import os
import sys
import unittest
from unittest import mock

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import data as D  # noqa: E402
import who as W  # noqa: E402


def row(fund, bb, w, b, aum=1000.0, fits=1, kind="exact", cap=10.0):
    return dict(house="x", Fund=fund, BB=bb, Company=bb, w=w, b=b, gap=w - b, aum=aum, fits=fits, kind=kind, cap=cap)


CALLS = pd.DataFrame({"rating": ["BUY", "SELL", "HOLD"], "upside": [20.0, -15.0, 3.0]}, index=["AAA IN", "BBB IN", "CCC IN"])


class BestCalls(unittest.TestCase):
    def ask(self, *rows):
        x = W.best_calls(pd.DataFrame(rows), CALLS)
        return dict(zip(zip(x["Fund"], x["BB"]), x["ask_cr"].round(2))) if len(x) else {}

    def test_underweight_a_buy_and_overweight_a_sell(self):
        got = self.ask(row("F1", "AAA IN", 1, 4), row("F1", "BBB IN", 5, 2), row("F1", "CCC IN", 0, 5))
        self.assertEqual(got, {("F1", "AAA IN"): 30.0, ("F1", "BBB IN"): -30.0})      # 3% of 1,000 cr each way; a Hold is no call

    def test_no_call_on_the_side_the_fund_is_already_on(self):
        self.assertEqual(self.ask(row("F1", "AAA IN", 5, 2), row("F1", "BBB IN", 1, 4)), {})

    def test_mandate_stand_in_benchmark_and_unknown_size_give_no_call(self):
        self.assertEqual(self.ask(row("F1", "AAA IN", 0, 4, fits=0), row("F2", "AAA IN", 0, 4, kind="stand-in"), row("F3", "AAA IN", 0, 4, aum=None)), {})

    def test_never_asked_past_ten_percent_in_one_stock(self):
        got = self.ask(row("F1", "AAA IN", 9, 13), row("F2", "AAA IN", 10, 13), row("Sector", "AAA IN", 9, 13, cap=None))
        self.assertEqual(got, {("F1", "AAA IN"): 10.0, ("Sector", "AAA IN"): 40.0})


class ByHouse(unittest.TestCase):
    def test_a_house_is_measured_on_all_its_money(self):
        d = pd.DataFrame([row("Bank Fund", "AAA IN", 0, 8, aum=100.0), row("Mid Fund", "ZZZ IN", 5, 5, aum=900.0)]).assign(House="X")
        d["gap_cr"] = d["gap"] * d["aum"] / 100
        h = W.by_house(d, d[d["BB"] == "AAA IN"])
        self.assertAlmostEqual(h["bps"].iloc[0], -80)            # 8 cr short of an index, in a house of 1,000 cr


class CutOffList(unittest.TestCase):
    def core(self):
        d0, d1 = pd.Timestamp("2026-04-30"), pd.Timestamp("2026-05-31")
        f = pd.DataFrame([("F", d0, "Kept", 6.0), ("F", d0, "Absent", 4.0), ("F", d1, "Kept", 5.0), ("F", d1, "Fresh", 3.0)],
                         columns=["Fund", "Date", "Company", "Weight"])
        return dict(lut={}, funds=f, sector_all={}, caps={}, chain=[], fund_fm={"F": "A Manager"})

    def acts(self, cut):
        with mock.patch.object(D, "cut_off", return_value=cut):
            t = D.trades.__wrapped__(self.core())
        return dict(zip(t["Company"], t["action"]))

    def test_a_stock_missing_from_a_cut_off_list_was_not_sold(self):
        self.assertEqual(self.acts(set()), {"Kept": "Trim", "Absent": "Exit", "Fresh": "New"})
        self.assertNotIn("Absent", self.acts({("F", "2026-05")}))
        self.assertNotIn("Fresh", self.acts({("F", "2026-04")}))


class Codes(unittest.TestCase):
    def test_a_stock_the_house_never_held_still_has_its_code(self):
        rows = lambda co, bb, ix: pd.DataFrame({"Company": [co], "BB code": [bb], "Date": [pd.Timestamp("2026-11-30")], "is_index": [ix]})
        core = dict(lt=pd.concat([rows("Held Ltd.", "HELD IN", False), rows("Index Ltd.", "IDX IN", True), rows("Blank Ltd.", "-", True)]),
                    funds=rows("Held Ltd.", "HELD IN", False))
        with mock.patch.object(D.E, "company_names", lambda: {"BLANK LTD": ("Blank Ltd.", "BLNK IN"), "NO CODE": ("No Code Ltd.", "")}):
            self.assertEqual(D.company_bb(core), {"Held Ltd.": "HELD IN", "Index Ltd.": "IDX IN", "Blank Ltd.": "BLNK IN"})

    def test_every_book_row_has_the_one_code_of_its_company(self):
        known = {co: bb for co, bb in D.E.company_names().values() if bb}
        b = W.books()
        b = b[b["Company"].isin(known)]
        wrong = b[b["BB"].fillna("") != b["Company"].map(known)]
        self.assertEqual(wrong.groupby(["Company", "BB"], dropna=False).size().head(5).to_dict(), {})

    def test_the_shared_code_is_pls_own_and_belongs_to_one_company(self):
        known = {co: bb for co, bb in D.E.company_names().values() if bb}
        self.assertEqual(len(set(known.values())), len(known))
        self.assertEqual(sorted(set(W.calls().index) - set(known.values())), [])

    def test_a_printed_code_gives_way_to_the_shared_one(self):
        d = pd.DataFrame({"Company": ["Alpha Limited", "Alpha Limited", "Unlisted Co"], "BB code": ["OLD IN", "", "UN IN"]})
        with mock.patch.object(D.E, "company_names", lambda: {"Alpha Limited": ("Alpha Ltd.", "NEW IN"), "Unlisted Co": ("Unlisted Co", "")}):
            self.assertEqual(list(D.E.one_name(d)["BB code"]), ["NEW IN", "NEW IN", "UN IN"])


if __name__ == "__main__":
    unittest.main()
