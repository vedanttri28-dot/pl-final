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


if __name__ == "__main__":
    unittest.main()
