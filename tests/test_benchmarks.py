"""Each fund against its own official benchmark, and one company under one name."""
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(os.path.join(sys.path[0], "scripts"))          # last: scripts/mandates.py must not hide mandates.py
import benchmarks as B  # noqa: E402
import engine as E  # noqa: E402


class Parse(unittest.TestCase):
    def legs(self, text):
        p = B.parse(text)
        return p["legs"], p["kind"]

    def test_every_kind(self):
        for text, legs, kind in [
            ("NIFTY 500 TRI", [("NIFTY 500", 1.0)], "exact"),
            ("Nifty LargeMidcap 250 TRI", [("NIFTY LargeMidcap 250", 1.0)], "exact"),
            ("BSE Teck TRI", [("BSE Teck", 1.0)], "exact"),
            ("67% NIFTY 50 / 33% NIFTY NEXT 50", [("NIFTY 50", .67), ("NIFTY NEXT 50", .33)], "exact"),
            ("BSE BANKEX TRI", [("NIFTY BANK", 1.0)], "near"),
            ("CRISIL Hybrid 35+65 - Aggressive Index", [("S&P Bse 200", .65)], "equity leg"),
            ("Nifty 50 (80%) LiquiFEX (20%)", [("NIFTY 50", .8)], "equity leg"),
            ("Nifty Housing TRI", [("BSE Housing", 1.0)], "stand-in"),
            ("Nifty Transportation &amp; Logistics TRI", [(B.STAND_IN, 1.0)], "stand-in"),
            ("Risk-O-Meter", [(B.STAND_IN, 1.0)], "stand-in"),
        ]:
            with self.subTest(text):
                self.assertEqual(self.legs(text), (legs, kind))

    def test_sector_fund_is_measured_against_its_sector(self):
        got = B.resolve("sbimf", ["Technology Opportunities Fund", "Banking & Financial Services Fund"])
        self.assertEqual({b["index"] for b in got.values()}, {"BSE Teck", "Nifty Financial Services"})

    def test_amfi_page_loses_only_to_two_sources_that_agree(self):
        pick = lambda *a: B.choose(*a)[0]["legs"][0][0]
        self.assertEqual(pick("BSE 500 TRI", "Nifty 500 - TRI", "Nifty 500-TRI"), "NIFTY 500")            # Groww ELSS: the page is old
        self.assertEqual(pick("Nifty 200 Quality 30 TRI", "Nifty 200 Quality 30", "NIFTY 500 TRI"),        # Motilal Quality: the workbook is wrong
                         pick("Nifty 200 Quality 30 TRI"))
        self.assertEqual(pick(None, "NIFTY 100", "BSE 100 Index (TRI)"), pick("BSE 100 TRI"))                # Jio Large Cap: the filing is old
        self.assertEqual(B.choose("BSE 500 TRI", None, "Nifty 500 TRI")[0]["legs"][0][0], B.parse("BSE 500 TRI")["legs"][0][0])

    def test_index_weights_add_up(self):
        for ix, g in B.weights().items():
            t = g.groupby("Month")["Weight"].sum()
            self.assertTrue(t.between(97, 101.5).all(), f"{ix}: {t.min():.1f}-{t.max():.1f}")

    def test_bank_index_keeps_its_cap(self):
        g = B.weights()["NIFTY BANK"]
        self.assertLess(g["Weight"].max(), 34)


class OneName(unittest.TestCase):
    def test_two_spellings_become_one_holding(self):
        d = pd.DataFrame(dict(Fund="A Fund", FM="X", Company=["HDFC Life Insurance Company Limited", "HDFC Life Insurance Company Ltd."],
                              Sector="Insurance", Date=pd.Timestamp("2026-11-30"), Weight=[1.0, 2.0], is_index=False, **{"BB code": None}))
        self.assertEqual(E.one_name(d)["Company"].nunique(), 1)


class Prices(unittest.TestCase):
    def test_a_crash_is_kept_and_a_split_is_not(self):
        import month_prices as MP
        d = pd.date_range("2026-09-21", periods=4)
        q = lambda *v: pd.Series(v, index=d, dtype=float)
        crash, br = MP.mend(q(1805, 1886, 1207, 1166), q(1793, 1805, 1698, 1230))          # opened 10% down, closed 36% down: real
        self.assertEqual((list(crash), br), ([1805, 1886, 1207, 1166], []))
        split, br = MP.mend(q(100, 100, 20, 21), q(100, 100, 20.2, 20))                     # opened 80% down: 5 for 1
        self.assertAlmostEqual(split.iloc[3] / split.iloc[0], 1.05)
        self.assertEqual(len(br), 1)


if __name__ == "__main__":
    unittest.main()
