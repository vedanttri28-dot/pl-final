"""The monthly update: what it calls due, that it stops rather than publish something wrong, and that the staged-file scan finds private things. Run:
    py -m unittest tests.test_monthly -v
"""
import gzip
import importlib.util
import os
import subprocess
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


    def test_the_daily_check_looks_at_the_month_just_ended(self):
        self.assertEqual([MO.last_month(d) for d in ("2026-12-24", "2027-01-01", "2027-01-31")], ["2026-11", "2026-12", "2026-12"])


class AsAScript(unittest.TestCase):
    def test_run_as_a_script_it_uses_the_apps_own_mandates(self):
        """Python puts scripts/ first on the path of a script there, and scripts/mandates.py is another file."""
        code = ("import runpy, sys; sys.path[0] = sys.argv[1]; runpy.run_path(sys.argv[1] + '/monthly.py'); "
                "import mandates; mandates.path('sbi', 'x')")
        r = subprocess.run([sys.executable, "-W", "ignore", "-c", code, os.path.join(ROOT, "scripts")], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-600:])


class Daily(unittest.TestCase):
    def go(self, houses):
        """houses: what sort_houses says before the fetch, then after it."""
        pushed, said = [], []
        with mock.patch.object(MO, "start_clean", lambda: True), mock.patch.object(MO, "git", lambda *a: (True, "main" if a[0] == "rev-parse" else "")), \
                mock.patch.object(MO, "say", said.append), mock.patch.object(MO, "py", lambda *a, **k: (True, "")), \
                mock.patch.object(MO, "sort_houses", mock.Mock(side_effect=houses)), mock.patch.object(MO, "stale_houses", lambda: []), \
                mock.patch.object(MO, "checks", lambda: [("tests", True, "")]), mock.patch.object(MO, "push", lambda m: pushed.append(m) or True), \
                mock.patch.dict(sys.modules, {"deals": mock.MagicMock(), "who": mock.MagicMock()}), \
                mock.patch.object(sys, "argv", ["monthly.py", "--month", "2026-12", "--daily", "--push"]):
            return MO.main(), pushed, " ".join(said)

    def test_a_quiet_day_publishes_nothing_and_a_new_house_is_published(self):
        code, pushed, said = self.go([(["aa", "bb"], []), (["aa", "bb"], [])])
        self.assertEqual((code, pushed), (0, []))
        self.assertIn("waiting for 2 houses", said)
        self.assertEqual(self.go([(["aa", "bb"], []), (["bb"], [])])[:2], (0, ["2026-12"]))

    def test_never_resets_a_folder_someone_works_in(self):
        ran = []
        with mock.patch.object(MO, "HERE", os.path.join(ROOT, "no such folder")), mock.patch.object(MO, "say"), \
                mock.patch.object(MO, "git", lambda *a: ran.append(a) or (True, "")):
            self.assertFalse(MO.start_clean())
        self.assertEqual(ran, [])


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

    def test_a_failed_table_or_one_that_shrank_is_not_published(self):
        with mock.patch.object(MO, "shrunk", lambda: ["assets/company_names.csv 6820 -> 3420 lines"]):
            self.assertEqual(self.go()[:2], (1, []))
        with mock.patch.object(MO, "git", lambda *a: (True, "assets/index_sources.csv" if a[0] == "diff" else "x\n" * 10 ** 6)):
            self.assertEqual(len(MO.shrunk()), 1)

    def test_never_publishes_someones_unsaved_work(self):
        self.assertEqual(self.go(dirty=" M app.py")[:2], (1, []))

    def test_a_private_file_staged_stops_the_push_and_nothing_is_forced(self):
        ran = []
        with mock.patch.object(MO, "git", lambda *a: ran.append(a) or (True, "")), mock.patch.object(MO, "say"), mock.patch.object(MO, "py", lambda *a: (False, "x")):
            self.assertFalse(MO.push("2026-12"))
        self.assertEqual([a[0] for a in ran], ["add", "reset"])
        with open(MO.__file__, encoding="utf-8") as f:
            self.assertNotIn("--force", f.read())


class LiveApp(unittest.TestCase):
    def test_a_running_app_reloads_when_a_house_gets_new_holdings(self):
        import streamlit as st
        import provider_ctx as PC
        PC.install()
        ran = []

        @st.cache_data(show_spinner=False)
        def load():
            ran.append(1)
            return len(ran)

        with mock.patch.object(PC, "scope", lambda: "sbi"):
            with mock.patch.object(PC, "stamp", lambda: (1, 1)):
                self.assertEqual([load(), load()], [1, 1])
            with mock.patch.object(PC, "stamp", lambda: (2, 1)):
                self.assertEqual(load(), 2)
        self.assertTrue(all(PC.stamp()))


class Scan(unittest.TestCase):
    def test_finds_private_files_secrets_and_contacts_even_zipped(self):
        self.assertTrue(SC.look("assets/call_log.csv", b"x"))
        self.assertTrue(SC.look("data/x/added/a.csv", b"x"))
        self.assertTrue(SC.look("a.py", b"t = 'gh" + b"p_" + b"a" * 30 + b"'"))
        self.assertTrue(SC.look("a.csv.gz", gzip.compress(b"name\nsomeone@example.org"), {"someone@example.org"}))
        self.assertEqual(SC.look("a.py", b"the client's own name; a client of NSE"), [])


if __name__ == "__main__":
    unittest.main()
