"""An added month must outlive a restart of the live server: GitHub gets it, nobody's work is overwritten, private houses stay private.
    py -m unittest tests.test_saving -v
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import datastore as DS  # noqa: E402
import desk as DK  # noqa: E402
from providers.amc_registry import AMCS  # noqa: E402

N = types.SimpleNamespace


class Refused(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.status = status


class Hub:
    """The parts of GitHub commit_files uses, in memory."""

    def __init__(self, files, private=False, races=0):
        self.files, self.private, self.races, self.blobs, self.commits = dict(files), private, races, {}, []

    def get_git_ref(self, _):
        return N(object=N(sha="head"), edit=self.edit)

    def get_git_commit(self, _):
        return N(tree=N(sha="t"))

    def get_git_tree(self, _, recursive):
        return N(tree=[N(path=p, sha=DS.blob_sha(b), type="blob") for p, b in self.files.items()])

    def get_git_blob(self, sha):
        return N(content=base64.b64encode(next(b for b in self.files.values() if DS.blob_sha(b) == sha)).decode())

    def create_git_blob(self, text, _):
        b = base64.b64decode(text)
        self.blobs[DS.blob_sha(b)] = b
        return N(sha=DS.blob_sha(b))

    def create_git_tree(self, parts, _):
        return parts

    def create_git_commit(self, msg, parts, _):
        self.next = (msg, parts)
        return N(sha="new")

    def edit(self, _, force):
        assert force is False
        if self.races:
            self.races -= 1
            raise Refused(422)
        self.commits.append(self.next[0])
        self.files.update({p.path: self.blobs[p.sha] for p in self.next[1]})

    def __enter__(self):
        gh = N(Github=lambda tok: N(get_repo=lambda r: self), GithubException=Refused, InputGitTreeElement=lambda path, m, t, sha: N(path=path, sha=sha))
        self.p = [mock.patch.dict(sys.modules, github=gh), mock.patch.object(DS, "github_config", lambda: dict(token="t", repo="r", branch="main"))]
        [x.start() for x in self.p]
        return self

    def __exit__(self, *_):
        [x.stop() for x in self.p]


class Commit(unittest.TestCase):
    def test_several_files_are_one_commit_and_a_race_is_tried_again(self):
        with Hub({"a": b"1", "other": b"x"}, races=1) as h:
            self.assertTrue(DS.commit_files({"a": (b"1", b"2"), "new": (None, b"n")}, "m"))
            self.assertEqual((h.files, h.commits), ({"a": b"2", "new": b"n", "other": b"x"}, ["m"]))
            self.assertFalse(DS.commit_files({"a": (b"1", b"2")}, "again"))

    def test_someone_elses_change_is_never_overwritten(self):
        with Hub({"a": b"theirs"}) as h:
            with self.assertRaises(RuntimeError):
                DS.commit_files({"a": (b"old", b"mine"), "b": (None, b"b")}, "m")
            self.assertEqual((h.files, h.commits), ({"a": b"theirs"}, []))
            DS.commit_files({"a": (b"old", b"mine")}, "m", merge={"a": lambda t, o: t + b"+" + o})
            self.assertEqual(h.files["a"], b"theirs+mine")

    def test_a_private_house_is_refused_by_a_public_repository(self):
        with Hub({}) as h:
            with self.assertRaises(DS.PublicRepo):
                DS.commit_files({"a": (None, b"secret")}, "m", private=True)
            self.assertEqual(h.files, {})
        with Hub({}, private=True) as h:
            self.assertTrue(DS.commit_files({"a": (None, b"secret")}, "m", private=True))

    def test_pl_s_own_files_never_reach_a_public_repository(self):
        for f in DK.PL_OWN:
            with Hub({}) as h:
                with self.assertRaises(DS.PublicRepo):
                    DS.commit_files({f: (None, b"x"), "sbi_data.csv": (None, b"y")}, "m")
                self.assertEqual(h.files, {})


class Publish(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.t, "assets"))
        self.p = [mock.patch.object(DK, "HERE", self.t), mock.patch.object(DK, "LOG", os.path.join(self.t, "assets", "update_log.csv"))]
        [x.start() for x in self.p]

    def tearDown(self):
        [x.stop() for x in self.p]
        shutil.rmtree(self.t)

    def put(self, rel, text):
        with open(os.path.join(self.t, rel), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def test_a_new_house_reaches_github_and_its_log_line_the_vault(self):
        self.put("assets/update_log.csv", "when,house,kind,what,detail\r\nold,x,month,y,z\r\n")
        was, said = DK._bytes([*DK.house_files("mahindra"), *DK._SHARED]), []
        self.put("mahindra_data.csv", "Fund,Date\r\nF,30-11-2026\r\n")
        DK._log_line("mahindra", "Nov 2026", "added by hand")
        with Hub({}) as h, mock.patch.object(DS, "LIVE", True), mock.patch("vault.state") as keep, mock.patch("vault.event"):
            self.assertTrue(DK.publish("mahindra", was, "Nov 2026", said.append))
        self.assertEqual(h.files, {"mahindra_data.csv": b"Fund,Date\nF,30-11-2026\n"})          # the log quotes PL's calls: vault only
        self.assertEqual(keep.call_args[0][0], ["assets/update_log.csv"])
        self.assertEqual(said, ["saved to GitHub"])

    def test_a_private_house_says_it_was_not_saved(self):
        self.put("marcellus_data.csv", "Fund\nF\n")
        said = []
        with Hub({}) as h:
            self.assertFalse(DK.publish("marcellus", {}, "Nov 2026", said.append))
        self.assertEqual(h.files, {})
        self.assertIn("NOT saved for good", said[0])

    def test_without_a_token_nothing_is_said_or_sent(self):
        self.put("mahindra_data.csv", "Fund\nF\n")
        said = []
        with mock.patch.object(DS, "github_config", lambda: None):
            self.assertIsNone(DK.publish("mahindra", {}, "Nov 2026", said.append))
        self.assertEqual(said, [])

    def test_private_kinds_are_exactly_the_houses_git_ignores(self):
        out = subprocess.run(["git", "check-ignore", "--stdin"], cwd=ROOT, input="\n".join(f"{h}_data.csv" for h in AMCS).encode(), capture_output=True).stdout.decode()
        self.assertEqual({x[:-9] for x in out.split()}, {h for h, c in AMCS.items() if c.get("kind", "AMC") in DK.PRIVATE})


class History(unittest.TestCase):
    def test_a_server_with_only_the_newest_month_keeps_the_others(self):
        from providers import invesco_holdings as H
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "f.csv")
            pd.DataFrame({"Fund": ["F", "F"], "Date": ["31-10-2026", "30-11-2026"], "Weight": ["1%", "2%"]}).to_csv(f, index=False)
            new = pd.DataFrame({"Fund": ["F"], "Date": ["30-11-2026"], "Weight": ["3%"]})
            self.assertEqual(list(H._with_old(new, f, "Date", {"2026-11"})["Weight"]), ["1%", "3%"])
            self.assertEqual(list(H._with_old(new, f, "Date", {"2026-10", "2026-11"})["Weight"]), ["3%"])
            pd.DataFrame({"Month": ["Oct 2026", "Nov 2026"], "x": [1, 2]}).to_csv(f, index=False)
            self.assertEqual(len(H._stay(f, "Month", {"2026-11"})[0]), 1)
            self.assertEqual(len(H._with_old(new, os.path.join(t, "none.csv"), "Date", set())), 1)


if __name__ == "__main__":
    unittest.main()
