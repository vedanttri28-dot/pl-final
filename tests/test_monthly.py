"""The monthly update: what it calls due, that it stops rather than publish something wrong, and that the staged-file scan finds private things. Run:
    py -m unittest tests.test_monthly -v
"""
import gzip
import importlib.util
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def load(name):
    s = importlib.util.spec_from_file_location("script_" + name, os.path.join(ROOT, "scripts", name + ".py"))
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


MO, SC = load("monthly"), load("scan_staged")


class Due(unittest.TestCase):
    def test_a_month_is_due_from_the_12th_of_the_next(self):
        self.assertEqual([MO.due(d) for d in ("2026-12-24", "2027-01-05", "2027-01-13")], ["2026-11", "2026-11", "2026-12"])


class Stops(unittest.TestCase):
    def go(self, tests_pass=True, dirty="", push=True):
        pushed, said = [], []
        with mock.patch.object(MO, "git", lambda *a: (True, "main" if a[0] == "rev-parse" else dirty if a[0] == "status" else "")), mock.patch.object(MO, "say", said.append), \
                mock.patch.object(MO, "py", lambda *a, **k: (True, "")), mock.patch.object(MO, "sort_houses", lambda m: (["aa"], ["icici"])), \
                mock.patch.object(MO, "stale_houses", lambda: []), mock.patch.object(MO, "checks", lambda: [("tests", tests_pass, "")]), \
                mock.patch.object(MO, "push", lambda m: pushed.append(m) or True), mock.patch.dict(sys.modules, {"deals": mock.MagicMock(), "who": mock.MagicMock()}), \
                mock.patch.object(sys, "argv", ["monthly.py", "--month", "2026-12"] + ["--push"] * push):
            return MO.main(), pushed, " ".join(said)

    def test_pushes_only_when_everything_passed(self):
        self.assertEqual(self.go()[:2], (0, ["2026-12"]))
        self.assertEqual(self.go(tests_pass=False)[:2], (1, []))
        self.assertEqual(self.go(push=False)[:2], (0, []))
        self.assertIn("by hand (Add Excel): icici", self.go()[2])

    def test_never_publishes_someones_unsaved_work(self):
        self.assertEqual(self.go(dirty=" M app.py")[:2], (1, []))

    def test_a_private_file_staged_stops_the_push_and_nothing_is_forced(self):
        ran = []
        with mock.patch.object(MO, "git", lambda *a: ran.append(a) or (True, "")), mock.patch.object(MO, "say"), mock.patch.object(MO, "py", lambda *a: (False, "x")):
            self.assertFalse(MO.push("2026-12"))
        self.assertEqual([a[0] for a in ran], ["add", "reset"])
        with open(MO.__file__, encoding="utf-8") as f:
            self.assertNotIn("--force", f.read())


class Scan(unittest.TestCase):
    def test_finds_private_files_secrets_and_contacts_even_zipped(self):
        self.assertTrue(SC.look("assets/call_log.csv", b"x"))
        self.assertTrue(SC.look("data/x/added/a.csv", b"x"))
        self.assertTrue(SC.look("a.py", b"t = 'gh" + b"p_" + b"a" * 30 + b"'"))
        self.assertTrue(SC.look("a.csv.gz", gzip.compress(b"name\nsomeone@example.org"), {"someone@example.org"}))
        self.assertEqual(SC.look("a.py", b"the client's own name; a client of NSE"), [])


if __name__ == "__main__":
    unittest.main()
