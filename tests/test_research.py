"""The four parts taken from the equity research project: news impact, results and calls, management credibility, the call brief."""
import json
import os
import re
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import brief as B
import callnotes as CN
import gemini as G
import impact as I
import newsrules as R
import season as S
import webdata as W

SYM = {"Alpha Ltd.": "ALPHA", "Beta & Co": "B&CO", "Gamma Ltd.": "GAMMA"}
C = pd.DataFrame({"rating": ["BUY", "SELL"], "tp": [120.0, 80.0], "upside": [20.0, -11.0], "cmp": [100.0, 90.0]}, index=["A IN", "B IN"])


def row(house, fund, co, bb, w, b, trade=0.0, aum=1000.0, fits=1, fm="Asha Rao"):
    return dict(house=house, House=house.upper(), Fund=fund, FM=fm, Company=co, BB=bb, w=w, b=b, gap=w - b, gap_cr=(w - b) * aum / 100, held_cr=w * aum / 100, trade=trade, trade_cr=trade * aum / 100, aum=aum,
                fits=fits, cap=10.0, kind="own", action="", Sector="X")


D = pd.DataFrame([row("h1", "F1", "Alpha Ltd.", "A IN", 1, 4, .5), row("h2", "F2", "Alpha Ltd.", "A IN", 6, 4), row("h1", "F1", "Beta & Co", "B IN", 5, 1, -1.0), row("h1", "F1", "Gamma Ltd.", "G IN", 2, 1)])
LN = pd.DataFrame([("ALPHA", "oil", 1, "sells oil", "Filed figure", "", ""), ("BCO", "oil", -1, "burns fuel", "Rule of thumb", "", ""), ("GAMMA", "oil", -1, "x", "Rule of thumb", "", "")],
                  columns=["symbol", "subject", "side", "why", "rests", "url", "page"])


class News(unittest.TestCase):
    def test_subject_and_direction(self):
        got = lambda t: {k: R.way(k, t, m) for k, m in R.about(t)}
        self.assertEqual(got("Crude oil falls 3% as OPEC raises output"), {"oil": -1})
        self.assertEqual(got("RBI cuts repo rate by 25 bps"), {"rates": -1})
        self.assertEqual(got("RBI review begins amid calls for a 25 bps rate hike"), {"rates": 0})
        self.assertEqual(got("Will crude oil fall below $60?"), {"oil": 0})
        self.assertEqual(got("Alpha shares surge as crude slips"), {})                                  # a stock story is not macro news

    def test_a_broker_is_never_named(self):
        it = [dict(title=t, link="", source="x", ts=None) for t in ("Crude oil rises, says PL " + "Capital", "Oil to stay high: Ram " + "Modi", "Crude oil rises 2%")]
        self.assertEqual([h["title"] for h, _ in I.subjects(it, {"oil"})["oil"]], ["Crude oil rises 2%"])

    def test_only_rated_stocks_and_the_side_follows_the_news(self):
        up, down = I.stocks("oil", 1, D, C, SYM, LN).set_index("Company"), I.stocks("oil", -1, D, C, SYM, LN).set_index("Company")
        self.assertEqual(set(up.index), {"Alpha Ltd.", "Beta & Co"})
        self.assertEqual((up.at["Alpha Ltd.", "effect"], down.at["Alpha Ltd.", "effect"], up.at["Beta & Co", "effect"]), ("Helped", "Hurt", "Hurt"))
        self.assertEqual((up.at["Alpha Ltd.", "rating"], up.at["Alpha Ltd.", "tp"], up.at["Alpha Ltd.", "who"]), ("BUY", 120, "H2 F2, H1 F1"))


class Calls(unittest.TestCase):
    def note(self, text, desc="Analysts/Institutional Investor Meet/Con. Call Updates", filed="24-Dec-2026 10:00:00"):
        return W.call_notices([dict(symbol="ALPHA", sm_name="Alpha", an_dt=filed, desc=desc, attchmntText=text, attchmntFile="https://nsearchives.nseindia.in/a.pdf")])

    def test_the_day_is_taken_only_from_the_notice(self):
        self.assertEqual(self.note("schedule of Analyst Meeting to be held on December 28, 2026.")[0]["date"], datetime(2026, 12, 28))
        self.assertEqual(self.note("Schedule of Investor Meet dated 30th December, 2026")[0]["date"], None)               # "dated" may be the letter's own day
        self.assertIsNone(self.note("Alpha has informed the Exchange about Schedule of meet")[0]["date"])
        self.assertIsNone(self.note("conference call on results for the quarter and nine months ending December 31, 2026")[0]["date"])

    def test_what_is_over_is_not_a_coming_call(self):
        for t in ("Transcript of the Investors Conference call", "Link of Recording", "Analyst Meeting held on December 24, 2026", "outcome of Analyst meet"):
            self.assertEqual(self.note(t), [], t)
        self.assertEqual(self.note("a press release", desc="Press Release"), [])

    def test_one_list_soonest_first_and_undated_last(self):
        today = pd.Timestamp("2026-12-28")
        ev = pd.DataFrame([("ALPHA", pd.Timestamp("2027-01-12"), "BSE", True, "Alpha Ltd.")], columns=["symbol", "Date", "src", "sure", "Company"])
        n = lambda s, d: dict(symbol=s, date=d, filed=datetime(2026, 12, 24), link="https://x", company="", text="")
        t = S.diary_rows(D, C, ev, [n("B&CO", None), n("ALPHA", datetime(2026, 12, 30)), n("GAMMA", datetime(2027, 6, 1)), n("NOBODY", None)], SYM, today, 30)
        self.assertEqual(list(zip(t["Company"], t["what"])), [("Alpha Ltd.", "Analyst or investor call"), ("Alpha Ltd.", "Results"), ("Beta & Co", "Call, date in the notice")])
        self.assertEqual(t["rating"].tolist(), ["BUY", "BUY", "SELL"])
        self.assertEqual(len(S.diary_rows(D, C, ev[:0], None, SYM, today, 30)), 0)


class Credibility(unittest.TestCase):
    def test_a_read_company_and_one_nobody_read(self):
        s = CN._read(tuple(os.path.getmtime(os.path.join(CN.HERE, f)) for f in ("call_notes.csv", "call_findings.csv")))[0]["symbol"].iloc[0]
        self.assertGreater(len(CN.read(s)[0]), 2)
        self.assertEqual([len(t) for t in CN.read("NOSUCHNAME")], [0, 0])
        self.assertEqual(CN.what("Stopped giving a figure: capex"), "May have stopped giving a figure: capex")


class Published(unittest.TestCase):
    def test_the_files_name_no_broker_and_carry_no_own_view(self):
        for f in ("news_links.csv", "call_notes.csv", "call_findings.csv"):
            t = Path(HERE, "assets", f).read_text(encoding="utf-8")
            self.assertIsNone(R.HIDE.search(t), f)
            self.assertIsNone(re.search(r"\bDCF\b|verdict", t, re.I), f)
            self.assertLess(len(t), 400_000, f)


F = {"funds": [{"scheme": "F1", "size": "₹1,000 cr", "1 year against its benchmark": "-2.4 pp"}],
     "stocks": {"Alpha": {"house rating": "BUY", "house target": "₹120", "the ask": "Buy about ₹30 cr in F1", "fund weight": "1.00%"}, "Beta": {"house rating": "SELL", "house target": "₹80"}}, "news": []}


class Brief(unittest.TestCase):
    def ok(self, s):
        return G.guard(s, F, R.HIDE)[0] == s

    def test_true_sentences_stay(self):
        for s in ("The fund is 2.4 pp behind its benchmark.", "Alpha is rated BUY with a house target of ₹120.", "Buy about ₹30 cr of Alpha in F1, which holds 1.00%.", "Beta has a house rating of SELL."):
            self.assertTrue(self.ok(s), (s, G.guard(s, F, R.HIDE)))

    def test_what_is_not_the_house_view_goes(self):
        for s in ("Alpha has a house target of ₹150.", "Alpha has a house target of ₹80.", "Beta is rated BUY.", "Our DCF puts Alpha at ₹120.", "The price implies slow growth for Alpha.", "PL " + "Capital likes Alpha.",
                  "I recommend Alpha.", "They also hold Reliance."):
            self.assertFalse(self.ok(s), s)

    def test_a_heading_left_with_nothing_goes(self):
        self.assertEqual(G.guard("## The calls\n- Alpha is worth ₹999.\n## Open with\nThe fund is 2.4 pp behind.", F, R.HIDE)[0], "## Open with\nThe fund is 2.4 pp behind.")

    def test_facts_hold_the_house_view_and_no_name(self):
        x = B.people(D[D["house"] == "h1"])
        f = B.facts(x, C, pd.DataFrame(), {"Alpha Ltd.": (pd.Timestamp("2027-01-12"), True)}, {"oil": [({"title": "Crude oil rises 2%"}, 1)]}, LN, SYM)
        a = f["stocks"][next(k for k in f["stocks"] if k.startswith("Alpha"))]
        self.assertEqual((a["house rating"], a["house target"], a["the ask"], a["results"]), ("BUY", "₹120", "Buy about ₹30 cr in F1", "12 Jan 2027"))
        self.assertEqual(len(f["news"]), 1)
        self.assertNotIn("Gamma", json.dumps(f["news"]))                                                  # not rated: not in the news part
        self.assertNotIn("Asha", json.dumps(f))
        self.assertIn("## The calls", B.plain(f))
        self.assertEqual(G.guard(B.plain(f), f, R.HIDE)[1], [])                                           # our own words pass our own check

    def test_no_key_no_request(self):
        with mock.patch.object(G, "key", lambda: None), mock.patch.object(G, "post", side_effect=AssertionError("asked without a key")):
            self.assertRaises(G.Spent, G.ask, "s", "t")

    def test_the_answer_is_checked_and_asked_once(self):
        said = {"candidates": [{"content": {"parts": [{"text": "## The calls\n- Alpha is rated BUY. Alpha is worth ₹999."}]}}]}
        with mock.patch.object(G, "key", lambda: "k"), mock.patch.object(G, "post", return_value=said) as p, mock.patch.dict(B.ANSWERS, clear=True):
            self.assertEqual(B.write(F), ("## The calls\n- Alpha is rated BUY.", 1))
            B.write(F)
            self.assertEqual(p.call_count, 1)

    def test_the_page_never_sends_a_private_house(self):
        from streamlit.testing.v1 import AppTest
        import desk as DK
        import editor as ED
        import who as H
        d = H.books()
        for private in (False, True):
            with mock.patch.object(G, "key", lambda: "k"), mock.patch.object(ED, "_who", lambda: ("Asha", "editor")), mock.patch.object(DK, "_private", lambda h: private), mock.patch.object(G, "post", side_effect=AssertionError("sent without a click")):
                at = AppTest.from_string("import brief\nbrief.panel()", default_timeout=120).run()
                at.selectbox(key="br_h").set_value("hdfc" if "hdfc" in set(d["house"]) else d["house"].iloc[0]).run()
                self.assertFalse(at.exception, at.exception)
                self.assertEqual("br_go" in {b.key for b in at.button}, not private)


if __name__ == "__main__":
    unittest.main()
