"""The home-screen / sidebar search: nicknames find houses, people are split out of teams, look-alikes stay apart."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import search as SR  # noqa: E402


class Search(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.idx = SR._index(SR._mtimes())

    def find(self, q):
        return [r for r in self.idx if q.lower() in r[0].lower()]

    def test_nicknames_find_houses(self):
        for q, house in (("ipru", "icici"), ("sbi life", "sbi"), ("invesco mf", "invesco")):
            self.assertIn(house, {r[2] for r in self.find(q) if r[1] == "house"}, q)

    def test_life_insurer_and_amc_of_same_group_are_separate(self):
        hits = self.find("sbi")
        self.assertIn(("house", "sbi"), {(r[1], r[2]) for r in hits})
        mf = [r for r in hits if r[1] in ("house", "pending") and "SBI Mutual Fund" in r[0]]
        self.assertEqual(len(mf), 1)
        self.assertNotEqual(mf[0][2], "sbi")                 # its own house, never routed to SBI Life

    def test_joint_managers_are_each_findable(self):
        people = [r for r in self.idx if r[1] == "manager"]
        self.assertTrue(people)
        self.assertFalse(any(" & " in r[0].split(" — ")[0] for r in people))   # one person per option
        for r in people:
            self.assertIn(r[2], SR.PC.PROVIDERS)

    def test_order_houses_then_managers_then_funds(self):
        kinds = [{"house": 0, "pending": 0, "manager": 1, "pmanager": 1, "fund": 2, "pfund": 2}[r[1]] for r in self.idx]
        self.assertEqual(kinds, sorted(kinds))

    def test_link(self):
        self.assertEqual(SR.link("sbi", "manager", "A & B"),
                         {"provider": "sbi", "page": "xray", "entity": "manager", "id": "A & B"})


if __name__ == "__main__":
    unittest.main()


class ManagerRoster(unittest.TestCase):
    def test_manager_of_a_house_without_holdings_is_findable_and_not_routed(self):
        import os
        import search
        if not os.path.exists(os.path.join(search._HERE, "data", "iti", "amfi_roster.csv")) or \
                os.path.exists(os.path.join(search._HERE, "iti_data.csv")):
            self.skipTest("ITI roster not built or ITI already has holdings")
        rows = [r for r in search._index(search._mtimes()) if r[1] == "pmanager" and "Dhimant Shah" in r[0]]
        self.assertTrue(rows)
        self.assertIsNone(rows[0][2])          # never opens another house in its place

    def test_houses_without_published_holdings_are_findable_with_their_reason(self):
        import search
        idx = search._index(search._mtimes())
        for q, house in (("Prashant Jain", "3P Investment Managers"), ("Rahul Veera", "Nippon India AIF"),
                         ("Sandip Bansal", "ASK Investment Managers"), ("Mrinal Singh", "Bandhan AMC Alternates PMS")):
            rows = [r for r in idx if r[1] == "pmanager" and q in r[0]]
            self.assertEqual([(r[2], r[4]) for r in rows], [(None, house)])
        self.assertIn("do not publish", search.PENDING_WHY["3P Investment Managers"])
