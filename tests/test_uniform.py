"""Every page reads who.books(): it must hold what the houses' own files say for their latest month. Same funds, same managers, same money."""
import os
import re
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aliases
import provider_ctx as PC
import who

INDEX = re.compile(r"index|nifty|equal weight", re.I)


def plain(s):
    return re.sub(r"\s+", " ", str(s).replace("\xa0", " ")).strip()


class SameEverywhere(unittest.TestCase):
    def test_every_house_every_fund_every_manager(self):
        b, funds = who.books(), 0
        b = b[b["w"] > 0].assign(f=b["Fund"].map(plain))
        for h, info in PC.PROVIDERS.items():
            files = [p for p in dict.fromkeys((info["data"], os.path.join(PC.HERE if hasattr(PC, "HERE") else os.getcwd(), f"{h}_hybrid.csv"))) if os.path.exists(p)]
            d = pd.concat([pd.read_csv(p, encoding="utf-8-sig", dtype=str) for p in files]).drop_duplicates()
            d = d.assign(t=pd.to_datetime(d["Date"], format="mixed", dayfirst=True, errors="coerce"), w=pd.to_numeric(d["Weight"].str.rstrip("%"), errors="coerce"), f=d["Fund"].map(plain))
            d = d[d["t"].notna() & (d["Fund"] != d["FM"]) & (d["w"] > 0)]
            d = d[d["t"].dt.to_period("M") == d["t"].max().to_period("M")]
            x = b[b["house"] == h]
            with self.subTest(h):
                self.assertEqual(set(x["Month"]), {d["t"].max().strftime("%Y-%m")}, "another month than the house's own file")
                self.assertEqual({f for f in set(d["f"]) - set(x["f"]) if not INDEX.search(f)}, set(), "funds no page would show")
                raw, seen = d.groupby("f")["w"].sum(), x.groupby("f")["w"].sum()
                off = (raw - seen).abs().dropna()
                self.assertEqual(off[off > .6].round(2).to_dict(), {}, "weights that do not add up to the file's")
                fm = d.assign(m=aliases.canon_fm(d["FM"]).astype(str).str.replace(" · manager not parsed", "", regex=False)).drop_duplicates("f").set_index("f")["m"]
                got = x.drop_duplicates("f").set_index("f")["FM"]
                self.assertEqual({f: got[f] for f in got.index if set(re.split(r"\s+&\s+", got[f])) != set(re.split(r"\s+&\s+", fm[f]))}, {}, "other managers than the file's")
                funds += len(seen)
        print(funds, "funds agree with their files")


if __name__ == "__main__":
    unittest.main()
