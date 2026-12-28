"""Three small files for the home page, out of the equity research project's database (read only; that project is not in this repository):
    assets/news_links.csv      which way a stock moves when oil, rates, the rupee... rise, why, and what that rests on
    assets/call_notes.csv      how management answers on its newest earnings call, beside its own usual
    assets/call_findings.csv   targets moved and figures dropped between two calls

    py scripts/export_research.py <folder of the research project>

Left out on purpose: that project's own values, targets, verdicts and growth guidance table (private there), findings marked a false alarm, and any text naming a broker."""
import csv
import os
import re
import sqlite3
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import newsrules as R

MOST, LONG = 4, 220            # findings a company, letters a quote


def short(t):
    t = re.sub(r"\s+", " ", t or "").strip()
    return t if len(t) <= LONG else t[:LONG].rsplit(" ", 1)[0] + "…"


def write(name, cols, rows):
    rows = [r for r in rows if not any(R.HIDE.search(str(v)) for v in r)]
    with open(os.path.join(HERE, "assets", name), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        w.writerows(rows)
    print(name, len(rows), "rows,", len({r[0] for r in rows}), "stocks")


def main(root):
    sys.path[:0] = [os.path.join(root, "dashboard"), os.path.join(root, "scripts")]
    import factors
    import macro
    import views
    con = sqlite3.connect(f"file:{os.path.join(root, 'data', 'research.db')}?mode=ro", uri=True)
    sym = {i: s for i, s in con.execute("SELECT isin, symbol FROM company_classification WHERE symbol IS NOT NULL")}
    links = []
    for k, m in macro.reach(con, set(factors.signs(con)) | set(sym)).items():
        links += [(sym[i], k, side, why, kind, url or "", page or "") for i, (side, why, kind, url, page) in m.items() if i in sym and side]
    write("news_links.csv", ["symbol", "subject", "side", "why", "rests", "url", "page"], sorted(links))
    notes, found = [], []
    for i, s in sorted(sym.items(), key=lambda x: x[1]):
        v = views.voice(con, i)
        notes += [(s, v["call"], v["calls"], m["k"], m["v"], m["usual"] or "", int(m["odd"])) for m in v["measures"]]
        got = [g for g in views.gap_rows(con, i) if g["verdict"] != "False alarm" and all(g["quote"])]
        found += [(s, g["what"], g["before"], g["now"], *map(short, g["quote"]), g["url"] or "") for g in sorted(got, key=lambda g: -views.age(g["at"]))[:MOST]]
    write("call_notes.csv", ["symbol", "call", "calls", "measure", "value", "usual", "odd"], notes)
    write("call_findings.csv", ["symbol", "what", "before", "now", "said_before", "said_now", "url"], found)


if __name__ == "__main__":
    main(sys.argv[1])
