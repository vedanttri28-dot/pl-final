"""Desk and ingest tests. Run:  py -m unittest tests.test_desk -v"""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pandas as pd  # noqa: E402

import desk as DK  # noqa: E402
import engine as E  # noqa: E402


def month(date, rows, fund="Equity Fund"):
    return pd.DataFrame([dict(Fund=fund, FM="A", **{"Company_icici format": c}, Company=c, Sector="Bank",
                              **{"BB code": ""}, Date=date, Weight=w) for c, w in rows])


class Headers(unittest.TestCase):
    def test_mismatched_titles_are_aligned(self):
        csv = ("Portfolio report\n"
               "Fund Name,Fund Manager,Name of the Company,Industry,Bloomberg Code,As on Date,% to AUM\n"
               "Equity Fund,A,HDFC Bank,Bank,HDFCB IN,30-11-2026,9.5\n").encode()
        df, note = E.read_monthly_file(csv, "nov.csv")
        self.assertIsNotNone(df, note)
        self.assertEqual(df.iloc[0]["Company"], "HDFC Bank")
        self.assertEqual(df.iloc[0]["Weight"], 9.5)
        self.assertEqual(df.iloc[0]["BB code"], "HDFCB IN")
        self.assertIn("Column titles matched", note)

    def test_exact_titles_untouched(self):
        m, notes = E.align_headers(["Fund", "FM", "Company_icici format", "Company", "Sector", "BB code", "Date", "Weight"])
        self.assertEqual(set(m.values()), set(E.INGEST_COLS))
        self.assertEqual(notes, [])

    def test_typo_closest_match(self):
        m, notes = E.align_headers(["Fund", "Compnay", "Sector", "Date", "Wieght"])
        self.assertEqual(m["Compnay"], "Company")
        self.assertEqual(m["Wieght"], "Weight")


class SameMonth(unittest.TestCase):
    def setUp(self):
        self.existing = E.to_csv_rows(month("30-11-2026", [("HDFC Bank", 9.5), ("ICICI Bank", 8.0)]))

    def test_same_document_twice_is_skipped(self):
        clean, notes = E.ingest_month(month("30-11-2026", [("HDFC Bank", 9.5), ("ICICI Bank", 8.0)]), self.existing)
        self.assertTrue(clean.empty)
        self.assertTrue(any("uploaded twice" in n for n in notes))

    def test_newer_version_replaces(self):
        clean, notes = E.ingest_month(month("29-11-2026", [("HDFC Bank", 9.9), ("ICICI Bank", 7.6)]), self.existing)
        self.assertEqual(len(clean), 2)
        self.assertEqual(clean.attrs["replace"], [("Equity Fund", "2026-11")])

    def test_new_month_appends(self):
        clean, _ = E.ingest_month(month("31-12-2026", [("HDFC Bank", 9.9)]), self.existing)
        self.assertEqual(len(clean), 1)
        self.assertEqual(clean.attrs["replace"], [])

    def test_rows_repeated_inside_file(self):
        clean, _ = E.ingest_month(month("31-12-2026", [("HDFC Bank", 9.9), ("HDFC Bank", 9.9)]), self.existing)
        self.assertEqual(len(clean), 1)


class Calls(unittest.TestCase):
    def test_same_call_once_and_newer_wins(self):
        d = tempfile.mkdtemp()
        files = {}

        def fake_save(rel, text, msg):
            files[rel] = text
            open(os.path.join(d, os.path.basename(rel)), "w", encoding="utf-8").write(text)
            return []
        with mock.patch.object(DK, "_save", fake_save), mock.patch.object(DK, "CALLS", os.path.join(d, "calls_log.csv")), \
                mock.patch.object(DK, "LOG", os.path.join(d, "update_log.csv")), \
                mock.patch("research.NOTES_FILE", os.path.join(d, "research_notes.csv")):
            row = dict(date="2026-12-22", company="HDFC Bank", bb="HDFCB IN", rating="BUY", tp="2000")
            self.assertTrue(DK.add_call(row)[0])
            self.assertFalse(DK.add_call(row)[0])                    # same call again: kept once
            self.assertTrue(DK.add_call(dict(row, rating="ACCUMULATE"))[0])   # changed call same day: replaces
            calls = DK.load_calls()
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls.iloc[0]["rating"], "ACCUMULATE")


class Pitch(unittest.TestCase):
    def test_calm_day_go(self):
        self.assertEqual(DK.pitch_check("BUY", 0.4, 0.2, "BANK", 0.3, 1.0, 0.12, [])[0], "go")

    def test_major_macro_on_sector_waits(self):
        lvl, why = DK.pitch_check("BUY", 0.1, 0.0, "", 0.0, 0.0, 0.1,
                                  [dict(title="RBI hikes repo rate", major=True, macro=["RBI & rates"])])
        self.assertEqual(lvl, "wait")
        self.assertIn("RBI hikes", why[0])

    def test_falling_stock_caution_then_wait(self):
        self.assertEqual(DK.pitch_check("ACCUMULATE", -2.0)[0], "caution")
        self.assertEqual(DK.pitch_check("ACCUMULATE", -3.5)[0], "wait")

    def test_past_target_caution(self):
        self.assertEqual(DK.pitch_check("BUY", upside=-0.05)[0], "caution")

    def test_sell_call_reads_tape_the_other_way(self):
        self.assertEqual(DK.pitch_check("SELL", -4.0)[0], "go")
        self.assertEqual(DK.pitch_check("SELL", 4.0)[0], "caution")

    def test_hold_has_nothing_to_time(self):
        self.assertEqual(DK.pitch_check("HOLD", -5)[0], "none")


class Points(unittest.TestCase):
    def test_rules_pick_five_sentences_word_for_word(self):
        text = " ".join([f"Revenue grew {i}% YoY with EBITDA margin up {i * 10} bps on strong demand." for i in range(1, 9)]
                        + ["This report is for information only and is not an offer."] * 3)
        pts = DK.five_points_rules(text, "X")
        self.assertEqual(len(pts), 5)
        for p in pts:
            self.assertIn(p["detail"], text)


if __name__ == "__main__":
    unittest.main()
