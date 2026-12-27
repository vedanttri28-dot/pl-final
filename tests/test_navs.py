"""The NAVs tab: official month-end NAVs, matched to the right fund and compared over the same months."""
import os
import sys
import unittest

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "scripts")]
import navs  # noqa: E402
import navview as N  # noqa: E402

FILE = """Scheme Code;Scheme Name;Plan;Option;ISIN Div Payout/ISIN Growth;ISIN Div Reinvestment;Net Asset Value;Date

Open Ended Schemes ( Equity Scheme - Mid Cap Fund )

HDFC Mutual Fund
1;HDFC Mid Cap Fund;Direct Plan;Growth;X;;21.5;30-Nov-2026
2;HDFC Mid Cap Fund;Regular Plan;Growth;X;;20.5;30-Nov-2026
3;HDFC Mid Cap Fund;Regular Plan;IDCW;X;;11.5;30-Nov-2026
4;HDFC Blank Fund;;;X;;31.50;30-Nov-2026
5;HDFC Blank Fund;;;X;;30.25;30-Nov-2026
6;HDFC Nifty 50 Index Fund;Regular Plan;Growth;X;;9.5;30-Nov-2026
7;HDFC Late Fund;Regular Plan;Growth;X;;N.A.;30-Nov-2026
"""


class Navs(unittest.TestCase):
    def test_only_the_regular_growth_plan_is_kept(self):
        d = navs.parse(FILE)
        self.assertEqual(len(d), 6)                                            # a fund with no NAV printed is left out, not zero
        self.assertEqual(sorted(navs.schemes(d, {("hdfc blank fund", 30.25)})["code"]), [2, 5])
        self.assertEqual(sorted(navs.schemes(d)["code"]), [2])                 # a blank plan is never guessed

    def test_returns_are_amfis_own(self):
        d, w = N._load(("test",))
        a = pd.read_csv(os.path.join(HERE, "assets", "amfi_month_end.csv")).dropna(subset=["house"])
        if pd.to_datetime(a["as_of"], format="mixed", dayfirst=True).max().strftime("%Y-%m") != w.index[-1]:
            self.skipTest("AMFI's month-end file is of another month")
        a["k"] = [N.key(f) for f in a["fund"]]
        m = a.merge(d.reset_index(), on=["house", "k"])
        self.assertGreater(len(m), 750)
        for y in (1, 3, 5):
            off = (m["code"].map(N.returns(w, 12 * y)) - m[f"ret_{y}y"]).dropna().abs()
            self.assertLess(off.median(), .1)
            self.assertLessEqual((off > 1).sum(), 2)

    def test_a_unit_split_is_not_a_fall(self):
        w = pd.DataFrame({"a": [100, 101, 51, 52.], "b": [10, 10.1, 10.2, 10.3], "c": [5, 5.1, 5.1, 5.2]}, index=["2026-01", "2026-02", "2026-03", "2026-04"])
        t = N.tidy(w)
        self.assertEqual(t["a"].notna().sum(), 2)
        self.assertEqual(t["b"].notna().sum(), 4)

    def test_labels(self):
        d, w = N._load(("test",))
        self.assertFalse(d["type"].str.contains(r"[\[\](){}]").any())
        self.assertTrue(d.index.is_unique)
        self.assertFalse(d["scheme"].str.contains("direct|index fund", case=False).any())

    def test_the_page_opens_and_every_span_works(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_string("import navview; navview.page()", default_timeout=120).run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        for man in at.selectbox(key="nv_man").options[:200:60]:
            at.selectbox(key="nv_man").set_value(man).run()
            self.assertFalse(at.exception, man)
        for s in N.SPANS:
            at.segmented_control(key="nv_span").set_value(s).run()
            self.assertFalse(at.exception, s)


if __name__ == "__main__":
    unittest.main()
