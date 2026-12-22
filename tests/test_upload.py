"""Adding a holdings sheet by hand. Run:
    py -m unittest tests.test_upload -v
"""
import io
import os
import shutil
import sys
import tempfile
import time
import unittest

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from providers import amc as A  # noqa: E402
from providers import upload as U  # noqa: E402

HEAD = ["Fund", "Month", "Company", "Weight %", "ISIN", "Industry", "Manager"]


def sheet(*rows):
    b = io.BytesIO()
    pd.DataFrame(rows, columns=HEAD).to_excel(b, index=False)
    return b.getvalue()


ROW = ["My Strategy", "Nov 2026", "HDFC Bank Ltd.", 60, "INE040A01034", "Financials", "A One & B Two"]


class Add(unittest.TestCase):
    def setUp(self):
        self.old, A.INBOX = A.INBOX, tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(A.INBOX)
        A.INBOX = self.old

    def refuse(self, data, says, name="x.xlsx"):
        with self.assertRaises(U.Refused) as e:
            U.add("marcellus", name, data)
        self.assertIn(says, str(e.exception))
        self.assertEqual(sum(len(f) for _, _, f in os.walk(A.INBOX)), 0)       # nothing kept

    def test_sample_is_accepted(self):
        got, undo = U.add("marcellus", "x.xlsx", U.sample())
        self.assertEqual(got, {"2026-11": {"My Flexi Cap Fund": 2}})
        self.assertEqual(list(A.inbox("marcellus")), ["2026-11"])
        undo()
        self.assertEqual(A.inbox("marcellus"), {})

    def test_refusals(self):
        self.refuse(b"not a workbook", "does not open")
        self.refuse(sheet(ROW), "Add an Excel file", "../../x.py")
        self.refuse(sheet([*ROW[:2], "No Such Company Xyz", 5, None, None, None]), "No Such Company Xyz")
        self.refuse(sheet(ROW, ROW), "listed twice")
        self.refuse(sheet(ROW, [*ROW[:2], "Infosys Ltd.", 70, "INE009A01021", None, None]), "add to 130")
        self.refuse(sheet([ROW[0], "soon", *ROW[2:]]), "not a month")
        self.refuse(sheet([*ROW[:3], "n/a", *ROW[4:]]), "No usable weight")

    def test_isin_from_name_two_months_and_fractions(self):
        got, _ = U.add("marcellus", "x.xlsx", sheet([ROW[0], "Oct 2026", "Infosys Ltd.", .5, None, None, None],
                                                    [ROW[0], "Nov 2026", "Infosys Ltd.", .4, None, None, None]))
        self.assertEqual(sorted(got), ["2026-10", "2026-11"])
        p = A.inbox("marcellus")["2026-11"][0][8:]
        s = A.parse_sheet(next(A._books(open(p, "rb").read(), p))[1])
        self.assertEqual((s["rows"][0]["isin"], s["rows"][0]["weight"]), ("INE009A01021", 40))

    def test_a_corrected_file_takes_over(self):
        U.add("marcellus", "x.xlsx", sheet(ROW))
        U.add("marcellus", "x.xlsx", sheet([*ROW[:3], 55, *ROW[4:]]))
        self.assertEqual(len(A.inbox("marcellus")["2026-11"]), 1)
        self.assertEqual(len(os.listdir(os.path.join(A.INBOX, "marcellus", "replaced"))), 1)     # set aside, not deleted


class Import(unittest.TestCase):
    """The whole path for a house with nothing on file, then a clean exit."""
    H = "marcellus"

    def setUp(self):
        self.files = [os.path.join(ROOT, f"{self.H}_{k}.csv") for k in ("data", "hybrid")]
        self.dir = os.path.join(ROOT, "data", self.H)
        if any(map(os.path.exists, [*self.files, self.dir])):
            self.skipTest("this house has real data here")
        import desk
        self.D, self.old, self.log = desk, A.INBOX, desk.LOG
        A.INBOX = tempfile.mkdtemp()
        desk.LOG = os.path.join(A.INBOX, "log.csv")

    def tearDown(self):
        if hasattr(self, "D"):
            shutil.rmtree(A.INBOX)
            A.INBOX, self.D.LOG = self.old, self.log
            shutil.rmtree(self.dir, ignore_errors=True)
            for f in self.files:
                if os.path.exists(f):
                    os.remove(f)

    def go(self, *rows):
        self.D.add_sheets(self.H, [("x.xlsx", sheet(*rows))])
        for _ in range(600):
            if not self.D.job(self.H)["running"]:
                return self.D.job(self.H)
            time.sleep(.1)

    def test_import(self):
        j = self.go(ROW, [*ROW[:2], "Infosys Ltd.", 30, None, None, None])
        self.assertEqual(j["done"], "ok", j["log"])
        d = pd.read_csv(self.files[0], encoding="utf-8-sig")
        mine = d[d["Fund"] == "My Strategy"]
        self.assertEqual((len(mine), set(mine["FM"])), (2, {"A One & B Two"}))
        j = self.go([ROW[0], "Dec 2026", "Nobody Knows This Ltd.", 5, None, None, None])
        self.assertEqual(j["done"], "failed")
        self.assertEqual(len(pd.read_csv(self.files[0], encoding="utf-8-sig")), len(d))          # the good month is untouched


if __name__ == "__main__":
    unittest.main()
