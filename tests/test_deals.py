"""Block and bulk deals, and the ten calls for today. Made-up companies, no network. Run:
    py -m unittest tests.test_deals -v
"""
import os
import sys
import types
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import calllog as L  # noqa: E402
import deals as X  # noqa: E402
import morning as MO  # noqa: E402
import provider_ctx as PC  # noqa: E402

TODAY = pd.Timestamp("2026-12-24")


def deal(client, side, qty, price=100.0, kind="block", sym="ALPHA", date="2026-12-16"):
    return dict(date=date, symbol=sym, name="Alpha Ltd", client=client, side=side, qty=qty, price=price, kind=kind)


class Clients(unittest.TestCase):
    def test_an_insurer_and_the_fund_house_of_its_group_are_two_clients(self):
        for name, want in (("ICICI PRUDENTIAL MUTUAL  FUND", "icicimf"), ("ICICI PRUDENTIAL LIFE INSURANCECOMPANY LIMITED", "icici"), ("SBI LIFE INSURANCE COMPANY LIMITED", "sbi"),
                           ("SBI MUTUAL FUND", "sbimf"), ("SBI MUTUAL FUND A/C SBI SMALL CAP FUND", "sbimf"), ("HDFC MUTUAL FUND", "hdfc")):
            self.assertEqual(X.house_of(name), (want, True), name)

    def test_strangers_are_not_our_houses(self):
        self.assertEqual(X.house_of("MAX LIFE INSURANCE COMPANY LIMITED"), (None, True))
        for name in ("FACTORY MUTUAL INSURANCE COMPANY", "AMERICAN FUNDS INSURANCE SERIES", "LIFE LINE MARKETING PVT LTD.", "SBICAP SECURITIES", "TIGER STRATEGIES FUND -I"):
            self.assertEqual(X.house_of(name), (None, False), name)

    def test_every_brand_leads_to_a_house_that_exists(self):
        from providers.amc_registry import AMCS
        self.assertEqual([k for _, k in X.BRANDS if k not in PC.PROVIDERS and k not in AMCS], [])


class Tidy(unittest.TestCase):
    def test_a_block_repeated_in_the_bulk_list_counts_once(self):
        g = X.tidy([deal("SBI MUTUAL FUND", "BUY", 1e6), deal("SBI MUTUAL FUND", "BUY", 5e5), deal("SBI  MUTUAL FUND", "BUY", 1.5e6, kind="bulk")])
        self.assertEqual((len(g), g["cr"][0]), (1, 15.0))

    def test_same_day_in_and_out_is_not_a_view(self):
        self.assertEqual(len(X.tidy([deal("A TRADER", "BUY", 1e6), deal("A TRADER", "SELL", 9.5e5)])), 0)
        g = X.tidy([deal("A TRADER", "BUY", 1e6), deal("A TRADER", "SELL", 4e5)])
        self.assertEqual((g["side"][0], round(g["cr"][0], 1)), ("BUY", 6.0))

    def test_against_the_last_portfolio(self):
        r = lambda cr, h="hdfc": types.SimpleNamespace(house=h, Company="Alpha", cr=cr)
        held = {("hdfc", "Alpha"): 200.0}
        self.assertEqual(X.meaning(r(50), held), "adds to ₹200 cr")
        self.assertEqual(X.meaning(r(-50), held), "sold 25% of ₹200 cr")
        self.assertEqual(X.meaning(r(50), {}), "was not in their last portfolio")
        self.assertEqual(X.meaning(r(50, None), held), "holdings not on file")


def call(house, co, ask, score, bb="A IN", trade=0.0):
    return dict(house=house, Company=co, ask_cr=ask, score=score, BB=bb, trade=trade)


class Ten(unittest.TestCase):
    def test_one_call_a_house_and_a_stock_at_most_twice(self):
        x = pd.DataFrame([call(f"h{i}", "Alpha", 100, 100 - i) for i in range(5)] + [call("h0", "Beta", 90, 50), call("h3", "Beta", 90, 40)])
        t = MO.pick(x, lambda r: [])
        self.assertEqual(sorted(zip(t["house"], t["Company"])), [("h0", "Alpha"), ("h1", "Alpha"), ("h3", "Beta")])

    def test_a_reason_today_beats_a_slightly_bigger_gap_and_done_calls_go(self):
        x = pd.DataFrame([call("h1", "Alpha", 100, 10), call("h2", "Beta", 100, 9)])
        t = MO.pick(x, lambda r: [(3, "PL rating moved")] if r.Company == "Beta" else [])
        self.assertEqual((list(t["Company"]), list(t["why"])), (["Beta", "Alpha"], ["PL rating moved", ""]))
        self.assertEqual(list(MO.pick(x, lambda r: [], {("h2", "Beta")})["Company"]), ["Alpha"])

    def test_reasons_are_facts_with_their_direction(self):
        r = types.SimpleNamespace(**call("h1", "Alpha", 100, 1, trade=-.4))
        big = {"Alpha": [dict(house="h1", cr=60, date=TODAY, who="H1"), dict(house="h2", cr=70, date=pd.Timestamp("2026-12-22"), who="H2"), dict(house="h3", cr=-90, date=TODAY, who="H3")]}
        got = MO.reasons(r, {}, {"Alpha": TODAY + pd.Timedelta(days=1)}, {"Alpha": dict(pct=-4.2, time=TODAY)}, big, TODAY)
        self.assertEqual([t for _, t in got], ["reports tomorrow", "down 4.2% today", "H2 bought ₹70 cr on 22 Dec", "they sold 40 bps last month"])
        self.assertEqual(MO.already_bought(big, pd.DataFrame([call("h1", "Alpha", 100, 1), call("h1", "Alpha", 200, 1), call("h3", "Alpha", 100, 1)])), {("h1", "Alpha")})


class Early(unittest.TestCase):
    def test_a_block_by_that_house_since_the_call_shows_before_holdings(self):
        big = [dict(house="x", Company="Alpha", date=pd.Timestamp("2026-12-16"), cr=40.0), dict(house="x", Company="Alpha", date=pd.Timestamp("2026-12-01"), cr=99.0),
               dict(house="y", Company="Alpha", date=pd.Timestamp("2026-12-16"), cr=70.0)]
        self.assertEqual(L.early(dict(date="2026-12-10", house="x", company="Alpha"), big), "bought ₹40 cr in a block on 16 Dec; ")
        self.assertEqual(L.early(dict(date="2026-12-20", house="x", company="Alpha"), big), "")


if __name__ == "__main__":
    unittest.main()
