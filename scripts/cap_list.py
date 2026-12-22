"""AMFI's large / mid / small list -> assets/cap_list.csv. Run:  py scripts/cap_list.py

AMFI ranks every listed company by its six-month average market cap, twice a year (June and December). Ranks 1-100 are
large, 101-250 mid, the rest small. All lists from December 2024 on are kept, so each month is judged by the one in force."""
import csv
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from providers import amc as A  # noqa: E402

PAGE = "https://www.amfiindia.com/otherdata/categorisation-of-stocks"


def main():
    html = A.http_get(PAGE, 60).decode("utf-8", "ignore")
    links = {}
    for u in re.findall(r"https://[^\"\\<>]*?AverageMarketCapitali[sz]ation[^\"\\<>]*?\.xlsx", html):
        m = re.search(r"(30Jun|31Dec)(20\d\d)\.xlsx", u)
        if m and (m[2], m[1]) >= ("2024", "31Dec"):
            links[f"{m[2]}-{'06' if m[1] == '30Jun' else '12'}"] = u
    rows = []
    for asof, u in sorted(links.items()):
        for _, cells in A._books(A.http_get(u, 90), "a.xlsx"):
            for r in cells:
                r = [A._txt(x) for x in r]
                if len(r) > 5 and re.fullmatch(r"\d+(\.0)?", r[0]) and re.match(r"IN", r[2]):
                    rows.append(dict(asof=asof, rank=int(float(r[0])), isin=r[2], symbol="" if r[5] in ("-", "nan") else r[5],
                                     company=re.sub(r"\s+", " ", r[1]).strip()))
        print(asof, sum(x["asof"] == asof for x in rows), u)
    for asof in links:
        n = [x["rank"] for x in rows if x["asof"] == asof]
        if len(n) < 1000 or sorted(n)[:250] != list(range(1, 251)):       # a changed layout must not overwrite a good list
            raise SystemExit(f"{asof}: ranks 1-250 not all there; assets/cap_list.csv left as it was")
    if not rows:
        raise SystemExit("no list found on AMFI's page; assets/cap_list.csv left as it was")
    out = os.path.join(HERE, "assets", "cap_list.csv")
    with open(out + ".tmp", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["asof", "rank", "isin", "symbol", "company"])
        w.writeheader()
        w.writerows(rows)
    os.replace(out + ".tmp", out)


if __name__ == "__main__":
    main()
