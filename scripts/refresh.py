"""Monthly refresh and historical backfill for provider data. Safe to run any number of times.

    py scripts/refresh.py --provider sbi                 latest newsletter only (monthly job)
    py scripts/refresh.py --provider sbi --backfill      every month the archive has, skipping ones already parsed
    py scripts/refresh.py --provider sbi --month 2024-03 one month
    py scripts/refresh.py --provider sbi --reparse       parse PDFs on disk again (after a parser fix), no network
    py scripts/refresh.py --provider icici               ICICI fund universe -> data/icici/fund_universe.json

ICICI Prudential Life keeps its own pipeline (pipeline.py); this script does not touch it.
Log: data/<provider>/refresh.log. Per-month warnings: data/<provider>/warnings/<YYYY-MM>.log
"""
import argparse
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from providers import sbi_life as S  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="sbi", choices=["sbi", "icici"])
    ap.add_argument("--backfill", action="store_true")
    ap.add_argument("--month")
    ap.add_argument("--reparse", action="store_true")
    ap.add_argument("--force", action="store_true", help="parse again even if the PDF is unchanged")
    a = ap.parse_args()
    if a.provider == "icici":
        from providers import icici_pru
        icici_pru.discover()
        return
    os.makedirs(S.ROOT, exist_ok=True)
    logf = open(os.path.join(S.ROOT, "refresh.log"), "a", encoding="utf-8")

    def log(msg):
        line = f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    src = os.path.join(S.ROOT, "sources.json")
    if a.reparse:
        known = json.load(open(src, encoding="utf-8")) if os.path.exists(src) else []
        urls = {m: d["url"] for m, d in S.pick_per_month(known).items()}
        for m in sorted(d for d in os.listdir(S.ROOT) if os.path.exists(os.path.join(S.ROOT, d, "raw", "ulip_newsletter.pdf"))):
            S.process_month(m, urls.get(m), log=log, force=True)
    else:
        found = S.discover(log=log, years=None if (a.backfill or a.month) else 1)
        if found:  # merge with what we knew, so an offline or partial crawl never forgets a month
            old = json.load(open(src, encoding="utf-8")) if os.path.exists(src) else []
            merged = {d["url"].split("?")[0]: d for d in old + found}
            json.dump(sorted(merged.values(), key=lambda d: (d["month"] or "", d["file"])),
                      open(src, "w", encoding="utf-8"), indent=1)
            found = list(merged.values())
        elif os.path.exists(src):
            log("offline: using the last saved source list")
            found = json.load(open(src, encoding="utf-8"))
        per = S.pick_per_month(found)
        todo = ([a.month] if a.month else sorted(per) if a.backfill else sorted(per)[-1:])
        for m in todo:
            if m not in per:
                log(f"{m}: no newsletter found in the archive")
                continue
            try:
                r = S.process_month(m, per[m]["url"], log=log, force=a.force)
                if r == "unchanged":
                    log(f"{m}: unchanged, skipped")
            except Exception as e:  # one bad month must not stop the backfill
                log(f"{m}: FAILED {e!r}")
    S.rebuild_sql()
    log(f"database rebuilt: {len(S.months_on_disk())} months in {S.db_path()}")


if __name__ == "__main__":
    main()
