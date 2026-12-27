r"""The monthly update, start to finish: every house's new portfolio, the ratings, the checks, and only then GitHub.

    py scripts/monthly.py                 fetch, rebuild, check; nothing leaves this computer
    py scripts/monthly.py --push          the same, then commit and push, only if every check and test passed
    py scripts/monthly.py --month 2026-12 one month instead of the one now due
    py scripts/monthly.py --daily --push  every day: last month's portfolios as each house files them; stops early when nothing is new

--daily throws away whatever the last run left and starts from what GitHub has, so it only runs in a separate copy of the repository that holds
a file called .auto-copy. That copy also needs the parsed months Git does not carry (data/<house>/20*/normalized.json, data/index_funds) of
every public house: the company names and index weights are rebuilt from all of them. Never put that file in the folder you work in.

Portfolios are out by the 10th of the next month. A house whose site needs a browser, refuses scripts or publishes nothing is listed at the end: add
its file with Add Excel. Windows Task Scheduler runs scripts/monthly.cmd every evening from that separate copy ("PL dashboard daily").

Everything it did is in logs/monthly.log. If a check fails, the new data stays here, unpushed, for a person to look at."""
import argparse
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)              # first: scripts/mandates.py must not hide the app's mandates.py
LOG = os.path.join(HERE, "logs", "monthly.log")
TESTS = [["tests.test_app_providers"], ["tests.test_amc", "tests.test_invesco", "tests.test_one_month_house", "tests.test_season", "tests.test_deals"],
         ["tests.test_providers", "tests.test_benchmarks", "tests.test_mandates", "tests.test_who", "tests.test_calllog", "tests.test_monthly", "tests.test_names", "tests.test_saving", "tests.test_vault", "tests.test_backup"], ["tests.test_desk", "tests.test_search", "tests.test_upload"]]
TRAILER = "Automatic monthly update (scripts/monthly.py): every check and test passed."


def say(m):
    line = f"{datetime.now():%d %b %H:%M:%S} {m}"
    print(line, flush=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def py(*args, timeout=3600):
    """Run one of the project's own scripts. (worked?, its last lines)"""
    try:
        r = subprocess.run([sys.executable, "-W", "ignore", *args], cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        return r.returncode == 0, (r.stdout.strip() or r.stderr.strip())[-600:]
    except subprocess.TimeoutExpired:
        return False, "took too long"


def git(*args):
    r = subprocess.run(["git", *args], cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def due(today=None):
    """The newest month whose portfolios should be out."""
    return str((pd.Timestamp(today or datetime.now()) - pd.Timedelta(days=12)).to_period("M") - 1)


def last_month(today=None):
    """The month houses are filing now: they come in one by one between the 1st and about the 10th."""
    return str(pd.Timestamp(today or datetime.now()).to_period("M") - 1)


def start_clean():
    """Back to exactly what GitHub has, so a run that failed yesterday cannot block today's. Only in the automatic copy."""
    if not os.path.exists(os.path.join(HERE, ".auto-copy")):
        say("stopped: --daily only runs in the separate automatic copy (see the top of scripts/monthly.py)")
        return False
    for step in (("fetch", "origin"), ("checkout", "-f", "main"), ("reset", "--hard", "origin/main")):
        ok, o = git(*step)
        if not ok:
            say(f"stopped, git {step[0]} failed: {o[-400:]}")
            return False
    return True


def sort_houses(month):
    """(to fetch, to add by hand) among the houses that do not have the month yet."""
    import desk as DK
    import provider_ctx as PC
    from providers.amc_registry import AMCS
    label, fetch, hand = pd.Timestamp(month + "-01").strftime("%b %Y"), [], []
    for h, p in PC.PROVIDERS.items():
        if label in set(DK.months_status(h, p["data"])["Month"]):
            continue
        (hand if h == "icici" or AMCS.get(h, {}).get("inbox_only") else fetch).append(h)
    return fetch, hand


def stale_houses():
    """Houses whose holdings changed since their ratings were written."""
    import desk as DK
    import mandates as M
    import provider_ctx as PC
    out = []
    for h, p in PC.PROVIDERS.items():
        full, s = os.path.join(HERE, f"{h}_hybrid.csv"), M.path(h, "ratings_stamp.txt")
        if not os.path.exists(s) or open(s).read().strip() != DK.data_stamp(full if os.path.exists(full) else p["data"]):
            out.append(h)
    return out


def fetch_one(h, month):
    if h == "sbi":
        ok, t = py("scripts/sbi_portfolios.py", "--start", month, "--end", month)
        return (h, ok, t) if not ok else (h, *py("-m", "providers.sbi_holdings"))
    if h == "invesco":
        return (h, *py("-c", f"from providers import invesco as I, invesco_holdings as H; I.refresh({month!r}, {month!r}); H.build()"))
    return (h, *py("-m", "providers.amc", "--amc", h, "--start", month, "--end", month))


def checks():
    """[(name, passed, last lines)]: the figures against AMFI, then every test."""
    out = [("figures against AMFI", *py("scripts/verify.py"))]
    with ThreadPoolExecutor(3) as ex:
        got = list(zip(TESTS, ex.map(lambda g: py("-m", "unittest", *g), TESTS)))
    for g, (ok, o) in got:
        name = "tests " + " ".join(t.split(".")[1] for t in g)
        if not ok:                                               # two groups can want one file at the same moment: once more, alone
            say(f"{name}: failed beside the others, trying it alone. {o[-300:]}")
            ok, o = py("-m", "unittest", *g)
        out.append((name, ok, o))
    return out


def shrunk():
    """Shared tables that lost a fifth of their lines or more: rebuilt from too few files, never a real month."""
    out = []
    for f in git("diff", "HEAD", "--name-only", "--", "assets/*.csv")[1].splitlines():
        if f == "assets/big_deals.csv" or not f.endswith(".csv"):                     # a rolling window: allowed to shrink
            continue
        old, p = git("show", f"HEAD:{f}")[1].count("\n") + 1, os.path.join(HERE, f)
        with open(p, encoding="utf-8") as h:
            new = sum(1 for _ in h)
        if new < .8 * old:
            out.append(f"{f} {old} -> {new} lines")
    return out


def push(month):
    """Commit and push what changed; True when GitHub has it. Never forced: the live app saves there too."""
    git("add", "-u")                      # only files the repository already has: a private house added by hand must never ride along
    ok, o = py("scripts/scan_staged.py")
    if not ok:
        git("reset")
        say("NOT PUSHED, something private was staged:\n" + o)
        return False
    if git("diff", "--cached", "--quiet")[0]:
        say("nothing changed, nothing to push")
        return True
    git("commit", "-m", f"data: {pd.Timestamp(month + '-01'):%B %Y} portfolios\n\n{TRAILER}")
    for step in (("fetch", "origin"), ("rebase", "origin/main"), ("push", "origin", "HEAD:main")):
        ok, o = git(*step)
        if not ok:
            if step[0] == "rebase":
                git("rebase", "--abort")
            say(f"NOT PUSHED, git {step[0]} failed: {o[-400:]}")
            return False
    return True


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--push", action="store_true")
    a.add_argument("--month")
    a.add_argument("--daily", action="store_true")
    a = a.parse_args()
    month = a.month or (last_month() if a.daily else due())
    say(f"── {month} ──")
    if a.daily and not start_clean():
        return 1
    if a.push and (git("rev-parse", "--abbrev-ref", "HEAD")[1] != "main" or git("status", "--porcelain", "-uno")[1]):
        say("stopped: this folder has unsaved work or is not on main, and an automatic update must not publish it")
        return 1
    if a.push:
        git("pull", "--rebase", "origin", "main")
    fetch, hand = sort_houses(month)
    with ThreadPoolExecutor(3) as ex:
        got = list(ex.map(lambda h: fetch_one(h, month), fetch))
    failed = [h for h, ok, _ in got if not ok]
    for h, ok, o in got:
        say(f"{h}: {'ok' if ok else 'FAILED'} {o.splitlines()[-1][:160] if o else ''}")
    if a.daily and not set(fetch) - set(sort_houses(month)[0]) and not stale_houses():
        say(f"nothing new today; still waiting for {len(fetch) + len(hand)} houses" if fetch or hand else "nothing new today; every house has the month")
        return 0
    broken = []
    for name, args in (("index weights", ["scripts/index_weights.py", "--scan"]), ("closing prices", ["scripts/month_prices.py"]), ("AMFI returns", ["scripts/amfi_performance.py"]), ("fund NAVs", ["scripts/navs.py"]),
                       ("company names", ["scripts/company_names.py"])):
        ok, o = py(*args)
        say(f"{name}: {'ok' if ok else 'FAILED ' + o[-200:]}")
        if not ok and name in ("index weights", "company names"):   # the others keep their last good file
            broken.append((name, False, o))
    with ThreadPoolExecutor(3) as ex:                                # again, now that the month's index weights are on file
        list(ex.map(lambda h: py("-c", f"from providers import amc as A; A.build({h!r})"), [h for h in fetch if h not in ("sbi", "invesco", *failed)]))
    stale = stale_houses()
    if stale:
        with ThreadPoolExecutor(4) as ex:
            bad = [h for h, (ok, o) in zip(stale, ex.map(lambda h: py("scripts/mandates.py", h), stale)) if not ok]
        say(f"ratings: {len(stale) - len(bad)} of {len(stale)} houses rated" + (f", FAILED {', '.join(bad)}" if bad else ""))
        failed += [h for h in bad if h not in failed]
    ok, o = py("-c", "import glob, os, past; [past.write(os.path.basename(p)[:-9]) for p in glob.glob('*_data.csv')]")
    say(f"every month on file: {'ok' if ok else 'FAILED ' + o[-200:]}")
    broken += [] if ok else [("every month on file", False, o)]
    try:
        import deals
        import who
        say(f"block and bulk deals: {deals.save(deals.since(who.books()))}")
    except Exception as e:  # noqa: BLE001
        say(f"block and bulk deals: not fetched ({type(e).__name__})")
    res = checks() + broken + [("shared tables", False, s) for s in shrunk()]
    for n, ok, o in res:
        say(f"{n}: {'passed' if ok else 'FAILED ' + o[-400:]}")
    if hand or failed:
        say("add these by hand (Add Excel): " + ", ".join(sorted(hand + failed)))
    if stale_houses():
        res.append(("ratings", False, ""))
    if not all(ok for _, ok, _ in res):
        say("NOT PUSHED: a check failed. The new data is on this computer only")
        return 1
    if a.push:
        ok = push(month)
        say("pushed. The live app picks it up by itself" if ok else "stopped")
        return 0 if ok else 1
    say("done, not pushed (run with --push to publish)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
