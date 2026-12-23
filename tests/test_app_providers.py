"""Render checks for the provider gate. Slow (loads the ICICI data once). Run:
    py -m unittest tests.test_app_providers -v
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = os.path.join(ROOT, "app.py")


def run(qp=None, timeout=900):
    at = AppTest.from_file(APP, default_timeout=timeout)
    for k, v in (qp or {}).items():
        at.query_params[k] = v
    at.run()
    return at


def text(at):
    return " ".join(m.value for m in at.markdown)


class Gate(unittest.TestCase):
    def test_landing(self):
        at = run()
        self.assertFalse(at.exception, at.exception)
        self.assertIn("Who do you want to reach today?", text(at))
        keys = {b.key for b in at.button}
        self.assertLessEqual({"lp_go_icici", "lp_go_sbi"}, keys)
        for h in ("icici", "sbi", "nippon"):                              # every house: fetch and add a sheet
            self.assertLessEqual({f"dk_{h}_add", f"dk_{h}_fetch"}, keys)

    def test_every_home_view(self):
        for view in ("call", "results", "managers", "changes", "markets"):
            with self.subTest(view):
                at = run({"provider": "home", "view": view})
                self.assertFalse(at.exception, at.exception)

    def test_desk(self):
        at = run({"provider": "home", "view": "desk"})
        self.assertFalse(at.exception, at.exception)
        self.assertIn("PL ratings and calls", text(at))
        self.assertIn("Equity reports", text(at))

    def test_sbi_same_app_as_icici(self):
        at = run({"provider": "sbi"})
        self.assertFalse(at.exception, at.exception)
        t = text(at)
        self.assertIn("SBI Life Radar", t)
        self.assertNotIn("ICICI Pru Radar", t)
        self.assertEqual([b.label for b in at.button if (b.key or "").startswith("nav_")],
                         ["⌂ All houses", "Command", "Call Sheet", "Explorer", "X-Ray", "Deep-Dive", "Valuation", "Compare", "Macro & News", "Data"])
        self.assertTrue(any("Data gaps in SBI Life" in e.label for e in at.expander))

    def test_sbi_archive_renders_and_filters(self):
        at = run({"provider": "sbi", "page": "archive"})
        self.assertFalse(at.exception, at.exception)
        t = text(at)
        self.assertIn("SBI Life", t)
        self.assertIn("Top 10 disclosed; Others aggregated", t)
        self.assertIn("Sales-head summary", t)
        # default view: equity + hybrid only
        self.assertEqual(at.multiselect(key="sbi_classes").value, ["Pure Equity", "Hybrid"])
        # product filter narrows to that product's funds
        opts = at.selectbox(key="sbi_product").options
        rs = [o for o in opts if "111L135V02" in o]
        self.assertTrue(rs)
        at.selectbox(key="sbi_product").set_value(rs[0]).run()
        self.assertFalse(at.exception, at.exception)
        funds = at.selectbox(key="sbi_fund")
        self.assertTrue(funds.options and all("Pension" in o or "ULIF" in o for o in funds.options))
        # history view
        seg = next(b for b in at.get("button_group") if b.key == "sbi_view")
        seg.set_value("Full Historical Track").run()
        self.assertFalse(at.exception, at.exception)
        self.assertIn("Historical track", text(at))

    def test_icici_unchanged(self):
        at = run({"provider": "icici"})
        self.assertFalse(at.exception, at.exception)
        self.assertIn("ICICI Pru Radar", text(at))
        self.assertIn(at.query_params.get("provider"), ("icici", ["icici"]))


if __name__ == "__main__":
    unittest.main()
