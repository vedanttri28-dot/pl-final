"""Nothing a person adds on the live app may be lost by a restart: files are kept before they are read, private ones come back, a cut-off
import is finished, a failed save is tried again, and what cannot be kept is refused.  py -m unittest tests.test_vault -v
"""
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import calllog as L  # noqa: E402
import datastore as DS  # noqa: E402
import desk as DK  # noqa: E402
import vault as V  # noqa: E402
from tests.test_saving import Hub as _Hub  # noqa: E402

N = types.SimpleNamespace


class Hub(_Hub):
    permissions, default_branch, down = N(push=True), "main", False

    def get_git_ref(self, x):
        if self.down:
            raise ConnectionError("GitHub is down")
        return super().get_git_ref(x)

    def get_git_tree(self, sha, recursive):
        return N(tree=super().get_git_tree(sha, recursive).tree, truncated=False)

    def edit(self, _, force):
        self.commits.append(self.next[0])
        for p in self.next[1]:
            if p.sha is None:
                del self.files[p.path]
            else:
                self.files[p.path] = self.blobs[p.sha]


class Live(unittest.TestCase):
    """A live server on a throwaway disk. restart() wipes the disk and the memory, as Streamlit does."""

    def setUp(self):
        self.p = [mock.patch.object(DS, "LIVE", True), mock.patch.object(DS.time, "sleep", lambda s: None), mock.patch.object(DS, "_resend", lambda: None),
                  mock.patch.object(V, "_cfg", lambda: dict(token="t", repo="o/pl-dashboard-vault", branch="main"))]
        [x.start() for x in self.p]
        self.disk = None
        self.restart()

    def tearDown(self):
        [x.stop() for x in [*self.d, *self.p]]
        shutil.rmtree(self.disk)
        DS.UNSAVED.clear()
        V._S.update(at=0.0, why="not checked yet", restored=False, waiting={})

    def restart(self):
        if self.disk:
            [x.stop() for x in self.d]
            shutil.rmtree(self.disk)
        self.disk = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.disk, "assets"))
        self.d = [mock.patch.object(m, "HERE", self.disk) for m in (V, DS, DK, L)] + [mock.patch.object(DK, "LOG", os.path.join(self.disk, "assets", "update_log.csv")),
                                                                                    mock.patch.object(DS, "BACKUP_DIR", os.path.join(self.disk, "backups"))]
        [x.start() for x in self.d]
        DS.UNSAVED.clear()
        V._S.update(at=0.0, why="not checked yet", restored=False, waiting={})

    def test_a_logged_call_is_there_after_a_restart(self):
        with Hub({}, private=True) as h:
            V.start()
            self.assertEqual(L.add(dict(house="sbi", manager="A", company="X", ask="Cut"))[0][0], "ok")
            self.restart()
            self.assertEqual(len(L.load()), 0)
            V.start()
            self.assertEqual(L.load()["manager"].tolist(), ["A"])
            L.add(dict(house="sbi", manager="B", company="Y", ask="Cut"))
            self.restart()
            V.start()
            self.assertEqual(L.load()["manager"].tolist(), ["A", "B"])
        self.assertEqual(list(h.files), ["state/assets/call_log.csv"])

    def test_private_holdings_and_their_log_line_come_back(self):
        with Hub({}, private=True):
            V.start()
            with open(os.path.join(self.disk, "marcellus_data.csv"), "w") as f:
                f.write("Fund\nF\n")
            DK._log_line("marcellus", "Nov 2026", "by hand")
            self.assertFalse(os.path.exists(DK.LOG))                         # the public log never names it
            said = []
            self.assertTrue(DK.publish("marcellus", {}, "Nov 2026", said.append))
            self.restart()
            V.start()
            self.assertTrue(os.path.exists(os.path.join(self.disk, "marcellus_data.csv")))
            self.assertEqual(DK.load_log()["house"].tolist(), ["marcellus"])

    def test_pl_s_own_files_live_in_the_vault_and_come_back(self):
        with Hub({"state/pl_coverage.csv": b"ticker,rating\nTCS IN,BUY\n"}, private=True) as h, mock.patch("editor.refused", lambda: ""), mock.patch("editor.name", lambda: "A"):
            V.start()                                                        # a new server: GitHub's public copy of the app does not have it
            f = os.path.join(self.disk, "pl_coverage.csv")
            self.assertEqual(open(f, "rb").read(), b"ticker,rating\nTCS IN,BUY\n")
            said = DK._save("pl_coverage.csv", "ticker,rating\nTCS IN,HOLD\n", "new sheet")
            self.assertIn("private vault", said[0][1])
            self.assertEqual(h.files["state/pl_coverage.csv"], b"ticker,rating\nTCS IN,HOLD\n")
            self.assertNotIn("pl_coverage.csv", h.files)
            self.restart()
            V.start()
            self.assertIn(b"HOLD", open(os.path.join(self.disk, "pl_coverage.csv"), "rb").read())

    def test_a_vault_that_does_not_answer_is_said_on_the_page(self):
        with Hub({}, private=True) as h, mock.patch.object(DS, "github_config", lambda: {}), mock.patch("streamlit.warning") as said:
            h.down = True
            V.start()
            V.banner()
        self.assertIn("could not be read", said.call_args[0][0])

    def test_an_upload_cut_off_by_a_restart_is_finished_once(self):
        with Hub({}, private=True) as h:
            V.start()
            V.keep("mahindra", [("Nov 2026.xlsx", b"sheet")], wait=True)
            self.restart()
            with mock.patch.object(DK, "add_sheets") as go:
                V.start()
                V.start()
            go.assert_called_once_with("mahindra", [("Nov 2026.xlsx", b"sheet")])
            self.assertEqual([p.split("/")[0] for p in h.files], ["originals"])      # the file itself stays for good

    def test_a_finished_upload_is_not_imported_again(self):
        with Hub({}, private=True) as h:
            held = V.keep("mahindra", [("a.xlsx", b"1")], wait=True)
            V.release(held)
            self.assertEqual([p.split("/")[0] for p in h.files], ["originals"])

    def test_a_save_github_refused_is_remembered_and_sent_later(self):
        with Hub({}, private=True) as h:
            V.start()
            h.down = True
            self.assertEqual(L.add(dict(house="sbi", manager="A"))[0][0], "err")
            self.assertEqual(len(DS.UNSAVED), 1)
            with mock.patch("streamlit.error") as red:
                V.banner()
            self.assertIn("Do not reboot yet", red.call_args[0][0])
            h.down = False
            next(iter(DS.UNSAVED.values()))()
            self.assertIn("state/assets/call_log.csv", h.files)

    def test_what_cannot_be_kept_is_refused(self):
        def add(house):
            with mock.patch.object(DK.threading, "Thread", lambda target, **k: N(start=target)):
                DK.add_sheets(house, [("a.xlsx", b"x")])
            j = DK.job(house)
            return j["done"], j["log"][-1]
        with Hub({}, private=False) as h:                                    # a vault anyone can read is no vault
            self.assertIn("public", V.why_not())
            done, said = add("marcellus")
            self.assertEqual(done, "failed")
            self.assertIn("could not be stored safely", said)
            self.assertEqual(h.files, {})
        with mock.patch.object(DS, "github_config", lambda: None):
            self.assertIn("no GitHub key", add("mahindra")[1])

    def test_an_unreachable_vault_is_never_overwritten_by_an_empty_disk(self):
        with Hub({"state/assets/call_log.csv": b"id,date\n1,x\n"}, private=True) as h:
            h.down = True
            self.assertTrue(V.why_not())
            L.add(dict(house="sbi", manager="new"))
            self.assertEqual(h.files, {"state/assets/call_log.csv": b"id,date\n1,x\n"})

    def test_a_computer_keeps_the_original_once_and_sends_nothing(self):
        from providers import amc as A
        with mock.patch.object(DS, "LIVE", False), mock.patch.object(A, "INBOX", self.disk), Hub({}, private=True) as h:
            V.start()
            V.banner()
            for _ in range(2):
                self.assertEqual(V.keep("sbi", [("a", b"1")], need=True), [])
            kept = os.path.join(self.disk, "originals", "sbi")
            self.assertEqual([open(os.path.join(kept, f), "rb").read() for f in os.listdir(kept)], [b"1"])
            self.assertEqual(h.files, {})


if __name__ == "__main__":
    unittest.main()
