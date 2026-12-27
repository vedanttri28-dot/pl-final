"""assets/old_names.csv: company names as the fund houses' own monthly sheets printed them beside an ISIN, from every month on this computer.
Insurers' factsheets print names only, and a company that merged or changed its name since (HDFC, Escorts, Bharti Infratel) is on no list of today.

    py scripts/old_names.py

A name that stood for two companies is left out. The ISIN is the latest one printed with the name."""
import collections
import glob
import json
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from providers.sbi_holdings import key  # noqa: E402

if __name__ == "__main__":
    seen = collections.defaultdict(dict)                       # name: {first nine of the ISIN: (month, ISIN, times)}
    for p in glob.glob(os.path.join(HERE, "data", "*", "20*", "normalized.json")):
        month = os.path.basename(os.path.dirname(p))
        with open(p, encoding="utf-8") as f:
            schemes = json.load(f).get("schemes") or {}
        for s in schemes.values():
            for h in s["holdings"]:
                i = h.get("isin") or ""
                if i.startswith("INE") and i[7:9] == "01" and (k := key(h["name"])):
                    m, was, n = seen[k].get(i[:9], ("", "", 0))
                    seen[k][i[:9]] = max((m, was), (month, i)) + (n + 1,)
    rows = []
    for k, by in seen.items():
        total = sum(n for _, _, n in by.values())
        m, i, n = max(by.values(), key=lambda x: x[2])
        if n >= 3 and n >= .95 * total:                        # a mistyped ISIN here and there does not make two companies
            rows.append((k, i, m))
    d = pd.DataFrame(rows, columns=["name", "isin", "last printed"]).sort_values("name")
    d.to_csv(os.path.join(HERE, "assets", "old_names.csv"), index=False, encoding="utf-8")
    print(len(seen), "names,", len(d), "kept")
