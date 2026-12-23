"""My calls: what a manager's funds did after a call, and that the log can never reach a public place. Run:
    py -m unittest tests.test_calllog -v
"""
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import calllog as L  # noqa: E402
import datastore as DS  # noqa: E402

BOOKS = pd.DataFrame([dict(house="x", Fund="Big", FM="Asha Rao & Dev Sen", aum=10000.0), dict(house="x", Fund="Small", FM="Asha Rao", aum=1000.0),
                      dict(house="x", Fund="Other", FM="Kiran Das", aum=5000.0), dict(house="y", Fund="Big", FM="Asha Rao", aum=9000.0)])


def trades(*rows):
    return pd.DataFrame(rows, columns=["house", "Fund", "d1", "Company", "trade_pp"]).assign(d1=lambda d: pd.to_datetime(d["d1"]))


def call(**k):
    return {**dict(id="1", date="2026-12-10", house="x", manager="Asha Rao", company="Alpha", ask="Buy more", said="", note=""), **k}


class Outcome(unittest.TestCase):
    def test_no_holdings_after_the_call_is_waiting_not_a_no(self):
        t = trades(("x", "Big", "2026-11-30", "Alpha", 1.0))
        self.assertEqual(L.outcome(call(), BOOKS, t)[0], "waiting")
        self.assertEqual(L.tell({**call(), "status": "waiting", "net": 0, "ends": []}), "waiting for December's holdings")

    def test_counts_only_that_managers_funds_in_that_house_in_rupees(self):
        t = trades(("x", "Big", "2026-12-31", "Alpha", 0.5), ("x", "Small", "2026-12-31", "Alpha", -1.0), ("x", "Other", "2026-12-31", "Alpha", -9.0),
                   ("y", "Big", "2026-12-31", "Alpha", -9.0), ("x", "Big", "2026-12-31", "Beta", -9.0))
        self.assertEqual(L.outcome(call(), BOOKS, t)[:2], ("did", 40.0))                          # +50 cr in Big, -10 cr in Small
        self.assertEqual(L.outcome(call(ask="Cut"), BOOKS, t)[0], "against")
        self.assertEqual(L.outcome(call(company="Gamma"), BOOKS, t)[0], "nothing")
        self.assertEqual(L.outcome(call(manager="Dev Sen"), BOOKS, t)[1], 50.0)

    def test_followed_for_three_month_ends_and_no_longer(self):
        t = trades(*[("x", "Big", d, "Beta", 1.0) for d in ("2026-12-31", "2027-01-31", "2027-02-28")], ("x", "Big", "2027-03-31", "Alpha", 1.0))
        self.assertEqual((L.outcome(call(), BOOKS, t)[0], len(L.outcome(call(), BOOKS, t)[2])), ("nothing", 3))

    def test_a_waiting_call_does_not_lower_a_managers_rate(self):
        t = trades(("x", "Big", "2026-12-31", "Alpha", 0.5))
        r = L.results(pd.DataFrame([call(), call(id="2", date="2027-01-05")]), BOOKS, t)
        m = L.by_manager(r).iloc[0]
        self.assertEqual((m["calls"], m["judged"], m["did"]), (2, 1, 1))


class File(unittest.TestCase):
    def test_a_house_with_one_month_has_no_trades_and_does_not_crash(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("script_mandates", os.path.join(ROOT, "scripts", "mandates.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        cols = ["Fund", "d1", "Company", "trade_pp", "action"]
        self.assertEqual(list(m.recent_trades(pd.DataFrame(columns=cols)).columns), cols)
        t = pd.DataFrame([["F", d, "Alpha", .12345, "Add"] for d in pd.date_range("2026-01-31", periods=6, freq="ME")], columns=cols)
        self.assertEqual(list(m.recent_trades(t)["d1"]), ["2026-03-31", "2026-04-30", "2026-05-31", "2026-06-30"])


class Log(unittest.TestCase):
    def test_the_same_call_typed_again_corrects_it_and_delete_removes_one(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(L, "HERE", d), mock.patch.object(DS, "HERE", d), \
                mock.patch.object(DS, "BACKUP_DIR", os.path.join(d, "b")), mock.patch.object(DS, "github_config", lambda: None):
            for said, co in (("No", "Alpha"), ("Interested", "Alpha"), ("No", "Beta, \"B\" Ltd")):
                L.add(call(said=said, company=co))
            self.assertEqual(list(zip(L.load()["company"], L.load()["said"])), [("Alpha", "Interested"), ('Beta, "B" Ltd', "No")])
            L.delete([L.load()["id"][0]])
            self.assertEqual(list(L.load()["company"]), ['Beta, "B" Ltd'])
            self.assertEqual(len(os.listdir(os.path.join(d, "b"))), 1)


class Private(unittest.TestCase):
    def go(self, private):
        sent, repo = [], types.SimpleNamespace(private=private, get_contents=lambda *a, **k: [], create_file=lambda *a, **k: sent.append(a))
        gh = types.SimpleNamespace(Github=lambda t: types.SimpleNamespace(get_repo=lambda n: repo), GithubException=RuntimeError)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(DS, "HERE", d), mock.patch.dict(sys.modules, {"github": gh}), \
                mock.patch.object(DS, "github_config", lambda: dict(token="t", repo="o/r", branch="main", path="p")):
            return DS.save_private("assets/call_log.csv", "a", "m")[0][0], len(sent)

    def test_never_sent_to_a_repository_that_is_not_private(self):
        self.assertEqual(self.go(False), ("warn", 0))
        self.assertEqual(self.go(None), ("warn", 0))
        self.assertEqual(self.go(True), ("ok", 1))

    def test_shut_on_the_web_without_a_password(self):
        with mock.patch.object(L, "LIVE", True), mock.patch.object(DS, "_secret", lambda n, d=None: None), mock.patch.object(L.H, "head"), mock.patch.object(L.st, "info"):
            self.assertFalse(L.gate())
        with mock.patch.object(L, "LIVE", False):
            self.assertTrue(L.gate())

    def test_git_ignores_the_log(self):
        r = subprocess.run(["git", "check-ignore", "-q", "assets/call_log.csv"], cwd=ROOT)
        self.assertEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
