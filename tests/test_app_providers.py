"""Render checks for the provider gate. Slow (loads the ICICI data once). Run:
    py -m unittest tests.test_app_providers -v
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from streamlit.testing.v1 import AppTest  # noqa: E402
import editor  # noqa: E402

editor._address = lambda: None          # these pages are drawn as in a browser on this computer; signing in has its own tests (test_together)

APP = os.path.join(ROOT, "app.py")


def run(qp=None, timeout=900):
    at = AppTest.from_file(APP, default_timeout=timeout)
    for k, v in (qp or {}).items():
        at.query_params[k] = v
    at.run()
    return at


def text(at):
    return " ".join(m.value for m in at.markdown)


class Address(unittest.TestCase):
    @staticmethod
    def at_address(at, q):
        for k in list(at.query_params):
            del at.query_params[k]
        for k, v in q.items():
            at.query_params[k] = v

    def test_a_click_beats_a_late_address_and_back_still_works(self):
        at = run({"provider": "bandhanlife", "page": "command"})
        first = {"provider": "bandhanlife", "page": "command"}
        at.button(key="nav_3").click().run()
        self.assertEqual(at.session_state["page"], "Manager X-Ray")
        self.at_address(at, first)                                       # the browser has not heard of X-Ray yet
        at.button(key="nav_4").click().run()
        self.assertEqual((at.session_state["page"], at.query_params["page"]), ("Deep-Dive", "deepdive"))
        self.at_address(at, first)                                       # a control inside the page, same delay
        at.segmented_control(key="w_dd_mode").set_value("Sector").run()
        self.assertEqual((at.session_state["page"], at.session_state["dd_mode"]), ("Deep-Dive", "Sector"))
        at.run()                                                         # the button's own click is over
        self.at_address(at, first)                                       # Back: the address changes and no control does
        at.run()
        self.assertEqual(at.session_state["page"], "Command Centre")
        self.assertFalse(at.exception, at.exception)


class Gate(unittest.TestCase):
    def test_landing(self):
        at = run()
        self.assertFalse(at.exception, at.exception)
        self.assertIn("Who do you want to reach today?", text(at))
        keys = {b.key for b in at.button}
        self.assertLessEqual({"lp_go_icici", "lp_go_sbi"}, keys)
        for h in ("icici", "sbi", "nippon"):                              # every house: fetch and add a sheet
            self.assertLessEqual({f"dk_{h}_add", f"dk_{h}_fetch", f"dk_{h}_log"}, keys)

    def test_a_viewer_gets_no_button_that_changes_or_takes_data(self):
        import re
        from unittest import mock
        import editor as ED
        change = re.compile("fetch|excel|upload|download|log$|delete|add |reset|remove|re-read", re.I)
        card = re.compile("dk_[a-z0-9]+_(fetch|add|export|log)$")          # on every card for everybody; their windows ask for a sign-in: the test below
        for qp in ({}, {"provider": "home", "view": "desk"}, {"provider": "invesco", "page": "data"}):
            seen = {}
            for who in (("Ravi", "viewer"), ("Asha", "editor")):
                with self.subTest(qp, who=who), mock.patch.object(ED, "_who", lambda: who):
                    at = run(qp)
                    self.assertFalse(at.exception, at.exception)
                    seen[who[1]] = [b.label for b in at.button if change.search(b.label) and not card.match(b.key or "")] + [k for k in ("file_uploader", "download_button") for _ in at.get(k)]
            self.assertEqual(seen["viewer"], [], qp)
            self.assertTrue(seen["editor"] or not qp, qp)
            print(qp, "editor sees", sorted(set(seen["editor"])))

    def test_a_visitor_sees_the_card_buttons_and_must_sign_in(self):
        from unittest import mock
        import datastore as DS
        import desk as DK
        import editor as ED
        said = {"password": {"DESK_PASSWORD": "owner-pass"}, "none set": {}}
        for case, secrets in said.items():
            with mock.patch.object(ED, "_at_home", lambda: False), mock.patch.object(DS, "_secret", lambda n, d=None: secrets.get(n, d)), mock.patch.object(DK, "fetch") as fetch:
                for what in ("fetch", "add", "export"):
                    with self.subTest(case, what=what):
                        at = run({})
                        at.button(key=f"dk_sbi_{what}").click().run()
                        self.assertFalse(at.exception, at.exception)
                        self.assertEqual([k for k in ("file_uploader", "download_button") for _ in at.get(k)], [])
                        self.assertEqual("window_name" in {t.key for t in at.text_input}, case == "password")
                        self.assertEqual(any("DESK_PASSWORD" in c.value for c in at.code), case == "none set")
                fetch.assert_not_called()

    def test_houses_without_data_stay_and_no_size_is_not_zero(self):
        import landing as L
        import provider_ctx as PC
        from providers.amc_registry import AMCS
        wait = [k for k in AMCS if k not in PC.PROVIDERS]
        at = run({})
        at.segmented_control(key="lp_which").set_value(f"No data yet ({len(wait)})").run()
        self.assertFalse(at.exception, at.exception)
        keys = {b.key for b in at.button}
        self.assertLessEqual({f"dk_{k}_add" for k in wait}, keys)                 # every one of them can still be given a file
        self.assertNotIn("dk_sbi_add", keys)
        self.assertEqual([k for k in PC.PROVIDERS if L.house_stats(k, L._mtime(k))["aum_cr"] == 0], [])

    def test_export_holds_the_whole_month(self):
        import io
        import landing as L
        import pandas as pd
        months, book = L.month_book("sbi")
        d = pd.read_excel(io.BytesIO(book))
        self.assertGreater(len(months), 12)
        self.assertTrue(((d["Fund"] == "Midcap Fund") & d["Company"].str.contains("Jupiter Life")).any())
        self.assertEqual({p.to_period("M") for p in pd.to_datetime(d["Date"], dayfirst=True)}, {months[0]})

    def test_every_home_view(self):
        for view in ("call", "results", "log", "managers", "changes", "markets", "impact", "ask"):
            with self.subTest(view):
                at = run({"provider": "home", "view": view})
                self.assertFalse(at.exception, at.exception)
                self.assertGreater(len(at.selectbox(key="hs_all").options), 2000)          # the same search box on every page

    def test_the_search_bar_opens_a_stock_and_a_manager(self):
        at = run({"provider": "home", "view": "markets"})
        bar = at.selectbox(key="hs_all")
        bar.set_value(next(o for o in bar.options if o.startswith("Stock · HDFC Bank · "))).run()
        self.assertFalse(at.exception, at.exception)
        self.assertEqual((at.query_params["view"], at.selectbox(key="wh_call").value), ("call", (0, "HDFC Bank Ltd.")))
        self.assertIsNone(at.selectbox(key="hs_all").value)
        bar = at.selectbox(key="hs_all")
        bar.set_value(next(o for o in bar.options if o.startswith("Manager · ") and "— Invesco" in o)).run()
        self.assertFalse(at.exception, at.exception)
        self.assertEqual((at.query_params["provider"], at.query_params["page"]), ("invesco", "xray"))
        self.assertTrue(at.selectbox(key="gsearch_sb").options)

    def test_my_calls_is_the_last_tab(self):
        import landing
        self.assertEqual(list(landing.VIEWS)[-1], "log")

    def test_the_month_log_opens_from_its_button(self):
        at = run({"provider": "home"})
        at.button(key="dk_hdfc_log").click().run()
        self.assertFalse(at.exception)
        self.assertIn("Nov 2026", " ".join(m.value for m in at.markdown))
        import desk as DK
        import provider_ctx as PC
        t = next(d.value for d in at.dataframe if "How" in d.value)
        self.assertEqual(len(t), len(DK.months_status("hdfc", PC.PROVIDERS["hdfc"]["data"])))       # every month on file, not the last six

    def test_a_call_is_logged_from_the_page_and_shows_as_waiting(self):
        import tempfile
        from unittest import mock
        import calllog
        import datastore
        with tempfile.TemporaryDirectory() as d, mock.patch.object(calllog, "HERE", d), mock.patch.object(datastore, "HERE", d), \
                mock.patch.object(datastore, "BACKUP_DIR", os.path.join(d, "b")), mock.patch.object(datastore, "github_config", lambda: None):
            at = run({"provider": "home", "view": "log"})
            self.assertTrue(at.button(key="cl_save").disabled)
            at.selectbox(key="cl_house").set_value("hdfc").run()
            at.selectbox(key="cl_fm").set_value(at.selectbox(key="cl_fm").options[0]).run()
            co = at.selectbox(key="cl_co")
            co.select_index(0).run()
            at.button(key="cl_save").click().run()
            self.assertFalse(at.exception)
            log = calllog.load()
            self.assertEqual((len(log), log["house"][0], log["ask"][0]), (1, "hdfc", "Buy more"))
            self.assertIn("waiting for", " ".join(str(v) for t in at.dataframe for v in t.value.to_numpy().ravel()))

    def test_desk(self):
        at = run({"provider": "home", "view": "desk"})
        self.assertFalse(at.exception, at.exception)
        self.assertIn("PL ratings", text(at))
        self.assertIn("Equity reports", text(at))

    def test_sbi_same_app_as_icici(self):
        at = run({"provider": "sbi"})
        self.assertFalse(at.exception, at.exception)
        t = text(at)
        self.assertIn("SBI Life Radar", t)
        self.assertNotIn("ICICI Pru Radar", t)
        self.assertEqual([b.label for b in at.button if (b.key or "").startswith("nav_")],
                         ["⌂ All houses", "Command", "Call Sheet", "Explorer", "X-Ray", "Deep-Dive", "Valuation", "Compare", "Macro & News", "Data"])
        self.assertTrue(any("Data gaps in SBI Life" in e.label for e in at.expander))

    def test_sbi_archive_renders_and_filters(self):
        at = run({"provider": "sbi", "page": "archive"})
        self.assertFalse(at.exception, at.exception)
        t = text(at)
        self.assertIn("SBI Life", t)
        self.assertIn("Top 10 disclosed; Others aggregated", t)
        self.assertIn("Sales-head summary", t)
        # default view: equity + hybrid only
        self.assertEqual(at.multiselect(key="sbi_classes").value, ["Pure Equity", "Hybrid"])
        # product filter narrows to that product's funds
        opts = at.selectbox(key="sbi_product").options
        rs = [o for o in opts if "111L135V02" in o]
        self.assertTrue(rs)
        at.selectbox(key="sbi_product").set_value(rs[0]).run()
        self.assertFalse(at.exception, at.exception)
        funds = at.selectbox(key="sbi_fund")
        self.assertTrue(funds.options and all("Pension" in o or "ULIF" in o for o in funds.options))
        # history view
        seg = next(b for b in at.get("button_group") if b.key == "sbi_view")
        seg.set_value("Full Historical Track").run()
        self.assertFalse(at.exception, at.exception)
        self.assertIn("Historical track", text(at))

    def test_icici_unchanged(self):
        at = run({"provider": "icici"})
        self.assertFalse(at.exception, at.exception)
        self.assertIn("ICICI Pru Radar", text(at))
        self.assertIn(at.query_params.get("provider"), ("icici", ["icici"]))


if __name__ == "__main__":
    unittest.main()
