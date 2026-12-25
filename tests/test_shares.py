"""Number of shares beside the weights: the split rule, how a count is written, and the sheet's other rows."""
import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import shares as SH  # noqa: E402
from providers import amc as A  # noqa: E402


class Shares(unittest.TestCase):
    def test_a_bonus_is_told_from_a_fall(self):
        p0, p1, adj = (np.array(x) for x in ([1000.0, 1000.0, 100.0, 100.0], [500.0, 600.0, 105.0, 50.0], [1.0, .6, np.nan, np.nan]))
        k = SH.split_ratio(p0, p1, adj)
        self.assertEqual(list(k[:3]), [2, 1, 1])           # 1:1 bonus; a real 40% fall; an ordinary month with no adjusted price
        self.assertTrue(np.isnan(k[3]))                    # halved and nothing to check it against: not said

    def test_a_bonus_is_not_buying(self):
        d = pd.DataFrame([("F", "2025-07-31", "HDFC Bank Ltd.", 100.0, 2000.0), ("F", "2025-08-29", "HDFC Bank Ltd.", 210.0, 950.0),
                          ("F", "2025-07-31", "Gone Ltd.", 40.0, 10.0), ("F", "2025-08-29", "New Ltd.", 7.0, 10.0)],
                         columns=["Fund", "Date", "Company", "shares", "price"])
        d["Date"] = pd.to_datetime(d["Date"])
        c = SH._changes(d)
        c = c[c["Date"] == "2025-08-29"].set_index("Company")["change"]
        self.assertEqual(c.to_dict(), {"HDFC Bank Ltd.": 10, "Gone Ltd.": -40, "New Ltd.": 7})

    def test_text(self):
        self.assertEqual([SH.text(x) for x in (0, 999, 1000, 12500000, np.nan)], ["0", "999", "1,000", "1,25,00,000", "not disclosed"])
        self.assertEqual((SH.text(1234567, True), SH.text(-1000)), ("+12,34,567", "−1,000"))
        self.assertEqual(SH.words(np.nan, 1.2, 1.2), "held via ETF")

    def test_the_rest_of_a_sheet(self):
        rows = [["Name of the Instrument", "ISIN", "Rating", "Quantity", "Market Value (Rs. in Lakhs)", "% to NAV", "YTM"],
                ["Equity & Equity related", None, None, None, None, None, None], ["HDFC Bank", "INE040A01034", "Banks", 10, 900, .9, None],
                ["Total", None, None, None, 900, .9, None], ["Government Securities", None, None, None, None, None, None],
                ["7.18% GOI 2033", "IN0020230085", "SOV", 500, 80, .08, .0672], ["Net Receivables", None, None, None, 20, .02, None],
                ["GRAND TOTAL", None, None, None, 1000, 1, None], ["a note", None, None, None, 5, 5, None]]
        out = A.rest_rows(rows, [dict(isin="INE040A01034", weight=90.0)])
        self.assertEqual([(x["section"], x["name"], x["weight"], x["yield"]) for x in out],
                         [("Government Securities", "7.18% GOI 2033", 8.0, 6.72), ("Cash, repo and receivables", "Net Receivables", 2.0, None)])


if __name__ == "__main__":
    unittest.main()
