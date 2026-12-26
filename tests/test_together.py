"""Two people, one app: nobody's work is overwritten, a refused save is kept aside, a code is needed on the web, and every save leaves a receipt.
    py -m unittest tests.test_together -v
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import datastore as DS  # noqa: E402
import desk as DK  # noqa: E402
import editor as ED  # noqa: E402
import vault as V  # noqa: E402
from tests.test_vault import Hub  # noqa: E402

HEAD = "Fund,FM,Company,Date,Weight\n"
A, B, C = "F1,x,Tata,30-11-2026,1%\n", "F2,y,Infy,30-11-2026,2%\n", "F1,x,Tata,31-10-2026,3%\n"
j = lambda b, t, o, rel="x_data.csv", books=True: DS.join(rel, *(x.encode() for x in (b, t, o)), books=books).decode()


class Join(unittest.TestCase):
    def test_both_people_s_rows_are_kept(self):
        self.assertEqual(j(HEAD + A + B, HEAD + A.replace("1%", "5%") + B, HEAD + A + B.replace("2%", "7%")), HEAD + A.replace("1%", "5%") + B.replace("2%", "7%"))
        self.assertEqual(j(HEAD + A, HEAD + A + B, HEAD + A + C), HEAD + A + B + C)
        self.assertEqual(j(HEAD + A + B, HEAD + A + B + C, HEAD + B), HEAD + B + C)                      # one deletes, the other adds

    def test_the_same_fund_and_month_is_refused(self):
        with self.assertRaises(DS.Clash) as e:
            j(HEAD + A + B, HEAD + A.replace("1%", "5%") + B, HEAD + A.replace("1%", "9%") + B)
        self.assertIn("F1 (2026-11)", str(e.exception))
        self.assertEqual(j(HEAD + A, HEAD + A.replace("1%", "5%"), HEAD + A.replace("1%", "5%")), HEAD + A.replace("1%", "5%"))     # both made the same change

    def test_lists_and_notes(self):
        self.assertEqual(json.loads(DS.join("f.json", b'["a","b"]', b'["a","b","c"]', b'["b","d"]')), ["b", "c", "d"])
        self.assertEqual(json.loads(DS.join("r.json", b'[{"s":1}]', b'[{"s":2},{"s":1}]', b'[{"s":3},{"s":1}]')), [{"s": 3}, {"s": 2}, {"s": 1}])
        self.assertEqual(j("a,b\n1,2\n", "a,b\n1,2\n3,4\n", "a,b\n1,2\n5,6\n", "n.csv", False), "a,b\n1,2\n3,4\n5,6\n")
        self.assertEqual(j("a,b\n", "a,b\n3,4\n", "# mine\na,b\n1\n", "n.csv", False).split("\n").count("3,4"), 1)       # not a table any more: by line
        self.assertEqual(DS.join("n.csv", b"\xef\xbb\xbfa\r\n1\r\n", b"a\n1\n", b"a\n2\n"), b"a\n2\n")


class Shared(unittest.TestCase):
    """One throwaway copy of the app's folder, with a GitHub of its own."""
    live = False

    def setUp(self):
        self.t = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.t, "assets"))
        self.at = os.path.join(self.t, "icici_data.csv")
        self.p = [mock.patch.object(m, "HERE", self.t) for m in (DS, DK, V)] + [
            mock.patch.object(DS, "BACKUP_DIR", os.path.join(self.t, "backups")), mock.patch.object(DS, "data_file", lambda: self.at), mock.patch.object(DS, "LIVE", self.live), mock.patch.object(DK, "LOG", os.path.join(self.t, "assets", "update_log.csv")),
            mock.patch.object(DS, "tries", lambda fn, n=3: fn()), mock.patch.object(DS, "_resend", lambda: None), mock.patch.object(V, "event", lambda ev, wait=False: self.ev.append(ev))]
        [x.start() for x in self.p]
        self.ev = []
        self.put(HEAD + A + B)

    def tearDown(self):
        [x.stop() for x in self.p]
        for d in (DS.UNSAVED, DS._BASE, DS._LAST):
            d.clear()
        shutil.rmtree(self.t)

    def put(self, text, rel="icici_data.csv"):
        with open(os.path.join(self.t, rel), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def disk(self, rel="icici_data.csv"):
        with open(os.path.join(self.t, rel), encoding="utf-8-sig", newline="") as f:
            return f.read()

    def hub(self, text=None, rel="icici_data.csv"):
        return Hub({rel: (text or self.disk(rel)).encode()})

    def edit(self, base, a, b):
        return base.assign(Weight=base["Weight"].where(base["Fund"] != a, b))


class Save(Shared):
    def test_two_sessions_on_one_server(self):
        with self.hub() as h:
            one, two = DS.read_raw(), DS.read_raw()
            self.assertEqual(DS.save(self.edit(one, "F1", "5%"), "a", base=one)[0][0], "ok")
            self.assertEqual(DS.save(self.edit(two, "F2", "7%"), "b", base=two)[0][0], "ok")
        want = HEAD + A.replace("1%", "5%") + B.replace("2%", "7%")
        self.assertEqual((h.files["icici_data.csv"].decode(), self.disk()), (want, want))

    def test_a_colleague_saved_on_github_first(self):
        with self.hub(HEAD + A + B + C) as h:
            base = DS.read_raw()
            DS.save(self.edit(base, "F1", "5%"), "a", base=base)
        self.assertEqual((h.files["icici_data.csv"].decode(), self.disk()), (HEAD + A.replace("1%", "5%") + B + C,) * 2)

    def test_a_clash_changes_nothing_and_keeps_the_refused_version(self):
        theirs = HEAD + A.replace("1%", "5%") + B
        with self.hub(theirs) as h:
            base = DS.read_raw()
            out = DS.save(self.edit(base, "F1", "9%"), "a", base=base)
        self.assertEqual((out[0][0], h.files["icici_data.csv"].decode(), self.disk(), DS.UNSAVED), ("err", theirs, theirs, {}))
        kept = [f for f in os.listdir(DS.BACKUP_DIR) if f.startswith("refused_")]
        self.assertEqual(len(kept), 1)
        self.assertIn("9%", self.disk("backups/" + kept[0]))

    def test_a_save_that_waited_joins_what_came_in_between(self):
        with self.hub() as h:
            h.down = True
            base = DS.read_raw()
            self.assertEqual(DS.save(self.edit(base, "F1", "5%"), "a", base=base)[0][0], "err")
            h.files["icici_data.csv"] = (HEAD + A + B + C).encode()
            h.down = False
            base = DS.read_raw()
            DS.save(self.edit(base, "F2", "7%"), "b", base=base)                      # a second save goes first and takes the first one along
        self.assertEqual(sorted(h.files["icici_data.csv"].decode().splitlines()[1:]), sorted((A.replace("1%", "5%") + B.replace("2%", "7%") + C).splitlines()))
        self.assertEqual(DS.UNSAVED, {})

    def test_twenty_at_the_same_moment(self):
        with self.hub() as h:
            base = DS.read_raw()
            add = lambda i: DS.save(pd.concat([base, pd.DataFrame([[f"N{i}", "z", "X", "30-11-2026", "1%"]], columns=base.columns)]), "a", base=base)
            ts = [threading.Thread(target=add, args=(i,)) for i in range(20)] + [threading.Thread(target=DK.log_update, args=("icici", "month", f"m{i}")) for i in range(20)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            got = h.files["icici_data.csv"].decode()
        self.assertEqual(list(h.files), ["icici_data.csv"])                              # the update log quotes PL's calls: never in public
        log = self.disk("assets/update_log.csv")
        self.assertEqual({f"N{i}" for i in range(20)} - {x.split(",")[0] for x in got.splitlines()}, set())
        self.assertEqual((len(got.splitlines()), sum(f",m{i}," in log for i in range(20))), (23, 20))

    def test_a_receipt_for_every_save_and_the_excel_mark_stays(self):
        self.put("\ufeff" + HEAD + A + B)
        base = DS.read_raw()
        with mock.patch.object(DS, "github_config", lambda: None):
            DS.save(self.edit(base, "F1", "5%"), "a", base=base)
            DS.save(self.edit(DS.read_raw(), "F1", "6%"), "b")
        a, b = [json.loads(x) for x in self.disk("logs/saves.jsonl").splitlines()]
        with open(self.at, "rb") as f:
            raw = f.read()
        self.assertTrue(raw.startswith(DS.BOM))
        self.assertEqual((b["parent_event_id"], b["before"], b["after"], b["disclosure_date"]), (a["event_id"], a["after"], DS.blob_sha(raw[3:]), None))
        self.assertTrue(b["at_ist"].endswith("+05:30") and b["at_utc"].endswith("+00:00"))

    def test_an_open_text_box_does_not_wipe_a_colleague(self):
        self.put("a,b\n1,2\n", "assets/n.csv")
        with self.hub(rel="assets/n.csv") as h:
            DS.save_text("assets/n.csv", "a,b\n1,2\n3,4\n", "colleague")
            DS.save_text("assets/n.csv", "a,b\n1,9\n", "mine", base="a,b\n1,2\n")
            self.assertEqual(DS.save_text("assets/n.csv", "x", "nothing new", base="x")[0][0], "info")
        self.assertEqual(h.files["assets/n.csv"], b"a,b\n3,4\n1,9\n")


class Live(Shared):
    live = True

    def test_undo_takes_back_one_change_and_leaves_the_later_one(self):
        with self.hub() as h:
            blobs, real = {}, h.create_git_blob
            h.create_git_blob = lambda t, e: (lambda n: blobs.update({n.sha: t}) or n)(real(t, e))
            base = DS.read_raw()
            blobs[DS.blob_sha(self.disk().encode())] = __import__("base64").b64encode(self.disk().encode()).decode()
            DS.save(self.edit(base, "F1", "5%"), "wrong", base=base)
            base = DS.read_raw()
            DS.save(self.edit(base, "F2", "7%"), "right", base=base)
            h.get_git_blob = lambda sha: __import__("types").SimpleNamespace(content=blobs[sha])
            self.assertEqual(V.undo(self.ev[0])[0][0], "ok")
        self.assertEqual(sorted(h.files["icici_data.csv"].decode().splitlines()[1:]), sorted((A + B.replace("2%", "7%")).splitlines()))
        self.assertEqual([e["action"] for e in self.ev], ["save", "save", "undo"])

    def test_a_private_house_never_goes_to_the_public_repository(self):
        self.at = os.path.join(self.t, "marcellus_data.csv")
        self.put(HEAD + A, "marcellus_data.csv")
        with Hub({}) as h, mock.patch.object(V, "state") as keep:
            base = DS.read_raw()
            self.assertEqual(DS.save(self.edit(base, "F1", "5%"), "a", base=base)[0][0], "ok")
        self.assertEqual((h.files, keep.call_args[0][0]), ({}, ["marcellus_data.csv"]))


def page():
    import datastore as DS
    import editor as ED
    import streamlit as st
    ED.door()
    if ED.gate("change it"):
        st.write(f"in as {ED.name()}, owner {ED.owner()}")
    if st.button("save", key="go"):
        st.write("said: " + DS.save_text("assets/x.csv", "a\n1\n", "m")[0][1])


class Codes(Shared):
    live = True

    def run_page(self, secrets, who=None):
        from streamlit.testing.v1 import AppTest
        with mock.patch.object(DS, "_secret", lambda n, d=None: secrets.get(n, d)):
            at = AppTest.from_function(page, default_timeout=20).run()
            said = lambda: [x.value for x in [*at.markdown, *at.info, *at.error]]
            if who is not None:
                self.assertNotIn("in as", " ".join(said()))
                at.text_input(key="door_name").input(who[0])
                at.text_input(key="door_pw").input(who[1])
                at.button[0].click().run()
            seen = said()
            self.assertEqual(len(at.exception), 0, at.exception)
            if [b for b in at.button if b.key == "go"]:                         # only behind the door
                at.button(key="go").click().run()
                seen += said()
        self.assertEqual(len(at.exception), 0, at.exception)
        return " | ".join(seen)

    def test_who_gets_in(self):
        ED._WRONG.clear()
        both = {"DESK_PASSWORD": "owner-pass", "editors": {"Asha": "asha-code-1", "Weak": "123"}, "viewers": {"Ravi": "ravi-code-1", "Asha": "other-code-1"}}
        for secrets, who, want, saved in (({}, None, "no passwords are set yet", False), ({"DESK_PASSWORD": "short"}, None, "no passwords are set yet", False), (both, None, "Sign in", False),
                                          (both, ("Asha", "nope"), "do not match", False), (both, ("Weak", "123"), "do not match", False), (both, ("Nobody", "asha-code-1"), "do not match", False),
                                          (both, ("Ravi", "asha-code-1"), "do not match", False), (both, ("Asha", "other-code-1"), "do not match", False), (both, ("", "asha-code-1"), "Type your name", False),
                                          (both, ("Ravi", "ravi-code-1"), "Your sign-in is for looking", False), (both, ("asha ", "asha-code-1"), "in as Asha, owner False", True),
                                          (both, ("desk", "owner-pass"), "in as Desk, owner True", True)):
            with self.subTest(who), Hub({}) as h:
                got = self.run_page(secrets, who)
                self.assertIn(want, got)
                self.assertEqual("Saved for good" in got, saved, got)
                self.assertEqual("only an editor can change" in got, who == ("Ravi", "ravi-code-1"), got)
                self.assertEqual("assets/x.csv" in h.files, saved)
                self.assertEqual(os.path.exists(os.path.join(self.t, "assets", "x.csv")), saved)
                if saved:
                    os.remove(os.path.join(self.t, "assets", "x.csv"))
        self.assertEqual([e["actor"] for e in self.ev], ["Asha", "Desk"])

    def test_guessing_is_stopped_for_that_name_only(self):
        ED._WRONG.clear()
        with mock.patch.object(DS, "_secret", lambda n, d=None: {"DESK_PASSWORD": "owner-pass", "editors": {"Asha": "asha-code-1"}}.get(n, d)):
            self.assertEqual({ED.enter("Desk", "x") for _ in range(10)}, {ED.NO})
            self.assertIn("Too many", ED.enter("desk", "owner-pass"))
            self.assertEqual(ED.enter("Asha", "asha-code-1"), "")
        ED._WRONG.clear()

    def test_another_computer_must_sign_in(self):
        """The copy on a desk computer answers the whole office network: only the browser on that computer is let in without a password."""
        at = mock.Mock(return_value="192.168.1.20")
        with mock.patch.object(DS, "LIVE", False), mock.patch.object(ED, "_page", lambda: True), mock.patch.object(ED, "_address", at), mock.patch.object(DS, "_secret", lambda n, d=None: d):
            self.assertEqual(ED.person(), "")
            self.assertTrue(ED.refused())
            at.return_value = ""                                               # not known: not let in
            self.assertEqual(ED.person(), "")
            at.return_value = None
            self.assertEqual((ED.person(), ED.owner()), ("this computer", True))


class Viewer(unittest.TestCase):
    """Every way in to a change, tried by somebody who may only look."""
    def test_a_viewer_can_start_nothing(self):
        import calllog
        with mock.patch.object(DS, "LIVE", True), mock.patch.object(ED, "_page", lambda: True), mock.patch.object(ED, "_who", lambda: ("Ravi", "viewer")), \
                mock.patch.object(DK, "amc_fetch") as fetch, mock.patch.object(DK, "_save") as save, mock.patch.object(V, "keep") as keep, mock.patch.object(ED.st, "download_button") as dl:
            self.assertFalse(DK.fetch("hdfc"))
            self.assertFalse(DK.add_sheets("hdfc", [("x.xlsx", b"x")]))
            for go in (lambda: DK.import_valuation(b"x", "x.xlsx"), lambda: DK.add_report(b"x", "x.pdf"), lambda: DK.delete_reports(["x"]), lambda: DK.delete_calls([("x", "y")])):
                self.assertRaises(PermissionError, go)
            self.assertFalse(ED.download("Download", "x", "x.csv"))
            for m in (fetch, save, keep, dl):
                m.assert_not_called()

    def test_every_download_button_asks_first(self):
        import glob
        for p in glob.glob(os.path.join(ROOT, "*.py")):
            if os.path.basename(p) not in ("editor.py", "vault.py", "app_legacy.py", "pipeline.py", "github_store.py"):          # the vault's own is behind name(); the last three are not part of the app
                self.assertNotIn("download_button(", open(p, encoding="utf-8").read(), p)


class Door(unittest.TestCase):
    def test_nothing_runs_before_sign_in(self):
        """app.py itself, as on the live server: the form and no other word, and no data read."""
        from streamlit.testing.v1 import AppTest
        import data as D
        no = mock.Mock(side_effect=AssertionError("ran before sign-in"))
        for qp in ({}, {"provider": "home", "view": "desk"}, {"provider": "icici", "page": "valuation"}):
            for secrets, words in (({}, "This app is shut"), ({"DESK_PASSWORD": "owner-pass"}, "**Sign in**")):
                with self.subTest(qp), mock.patch.object(DS, "LIVE", True), mock.patch.object(DS, "_secret", lambda n, d=None: secrets.get(n, d)), mock.patch.object(V, "start", no), \
                        mock.patch.object(D, "load_core", no):
                    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=60)
                    for k, v in qp.items():
                        at.query_params[k] = v
                    at.run()
                    self.assertFalse(at.exception, at.exception)
                    self.assertIn(words, " ".join(x.value for x in [*at.markdown, *at.error]))
                    self.assertEqual((len(at.dataframe), len(at.selectbox), len(at.sidebar.children)), (0, 0, 0))
                    self.assertLessEqual(len(at.button), 1)


if __name__ == "__main__":
    unittest.main()
