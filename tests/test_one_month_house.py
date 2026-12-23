"""A house with a single month on file (Carnelian, or a first uploaded sheet) must still draw every page. Run:
    py -m unittest tests.test_one_month_house -v
"""
import os
import unittest

from tests.test_app_providers import ROOT, run


@unittest.skipUnless(os.path.exists(os.path.join(ROOT, "carnelian_data.csv")), "Carnelian is not on file")
class OneMonth(unittest.TestCase):
    def test_every_page(self):
        for page in ("command", "callsheet", "explore", "xray", "deepdive", "valuation", "compare", "data"):
            with self.subTest(page):
                at = run({"provider": "carnelian", "page": page})
                self.assertFalse(at.exception, at.exception)


class SmallHouse(unittest.TestCase):
    def test_a_house_with_two_funds_keeps_every_month(self):
        """A rule for ICICI's own export (a date needs five books) once deleted whole months of the small houses."""
        import pandas as pd
        import engine as E
        import provider_ctx as PC
        for h in ("ppfas", "abakkus", "unifi"):
            d = pd.read_csv(PC.PROVIDERS[h]["data"], encoding="utf-8-sig", dtype=str)
            d = d[(d["Fund"] != d["FM"]) & (d["Date"] != "Date")]
            token = PC._FORCED.set(h)
            try:
                got = E.load_holdings()
            finally:
                PC._FORCED.reset(token)
            self.assertEqual(got.loc[~got["is_index"], "Date"].nunique(), d["Date"].nunique(), h)


if __name__ == "__main__":
    unittest.main()
