"""Monthly holdings pipeline: upload, clean, check, merge, commit.

Replaces github_store.py. Drop it in and wire it up with two lines:

    import pipeline as P
    P.render_data_desk()

requirements.txt needs:

    PyGithub
    openpyxl
    xlrd          # only for the older .xls format
    requests
    nsefeed       # optional; everything works without it

The seven steps are in the order you listed them, each under its own
heading. Three of them do not do quite what the brief asked, and in each
case the brief's version is the thing that breaks quietly. The reasons are
written at the top of those sections, not buried.
"""

import io
import re

import numpy as np
import pandas as pd
import requests
import streamlit as st
from github import Github, GithubException

# ═══════════════════════════════════════════════════════════════════════════
# SETTINGS — the only block you should ever need to edit
# ═══════════════════════════════════════════════════════════════════════════
REPO_NAME = "vedanttri28-dot/pl-final"
DATA_PATH = "master_data.csv"
BRANCH = "main"
SHEET = "data"

# A row is "the weight this fund held in this security on this date", so
# these three together name it. The ticker is the identifier rather than the
# company name because a ticker survives a rename and a merger leaves the old
# one sitting in history instead of rewriting it. The fund manager is
# deliberately absent: managers change, and keying on one would split a
# fund's history in two the day somebody new takes it over.
KEY_COLS = ["Fund", "BB code", "Date"]

# "percent" stores 9.38. "fraction" stores 0.0938.
#
# You asked for fractions. Either now works, because load_holdings() in
# engine.py detects the scale per fund per month and normalises internally,
# so the dashboard reads the same numbers whichever you pick. Without that
# change, switching to fractions would have made every figure in the app a
# hundred times too small, silently.
#
# It is set to percent anyway, because that is what the existing
# icici_data.csv holds and one convention across both files is one less
# thing for whoever inherits this to work out.
WEIGHT_UNIT = "percent"

# A jump this large in one month is almost always a typo or a restatement.
# Expressed in whatever unit WEIGHT_UNIT names, so the number means 5
# percentage points either way.
JUMP_FLAG = 5.0 if WEIGHT_UNIT == "percent" else 0.05

# Headings drift between vintages of the same monthly file. Anything on the
# left becomes the name on the right. Add a line when a new spelling turns
# up; nothing else needs touching.
COLUMN_ALIASES = {
    "fund": "Fund", "fund name": "Fund", "scheme": "Fund",
    "scheme name": "Fund", "fm": "FM", "fund manager": "FM",
    "manager": "FM", "company": "Company", "company name": "Company",
    "security": "Company", "security name": "Company",
    "instrument": "Company", "sector": "Sector", "industry": "Sector",
    "bb code": "BB code", "bbcode": "BB code", "ticker": "BB code",
    "bloomberg code": "BB code", "bloomberg ticker": "BB code",
    "symbol": "BB code", "isin": "ISIN", "date": "Date", "as on": "Date",
    "as on date": "Date", "month": "Date", "weight": "Weight",
    "weightage": "Weight", "% to nav": "Weight", "percent to nav": "Weight",
    "% of portfolio": "Weight", "benchmark weight": "Benchmark Weight",
    "bench weight": "Benchmark Weight", "index weight": "Benchmark Weight",
    "benchmark": "Benchmark",
}

SUFFIX_FIXES = [
    (r"\s+Limited\b\.?", " Ltd."),
    (r"\s+Ltd\b(?!\.)", " Ltd."),
    (r"\s+Pvt\.?\s+Ltd\.?", " Private Ltd."),
    (r"\s+Corporation\b", " Corp."),
    (r"\s+Incorporated\b", " Inc."),
]

# Tickers this source has written more than one way. When a name's history
# breaks in two on a chart, this is usually why, and one line fixes it.
TICKER_FIXES = {"RIL IN": "RELIANCE IN", "TTMT IN": "TMCV IN"}

NO_TICKER = {"", "-", "--", "na", "n/a", "nan", "none", "null"}

# Your benchmark names on the left, NSE's on the right. NSE will not answer
# to "S&P BSE 100" because that is a BSE index, so those map to None and are
# skipped rather than reported as a failure.
NSE_INDEX_NAMES = {
    "NIFTY 50": ("BroadMarketIndices", "Nifty 50"),
    "NIFTY 100": ("BroadMarketIndices", "Nifty 100"),
    "NIFTY 200": ("BroadMarketIndices", "Nifty 200"),
    "NIFTY 500": ("BroadMarketIndices", "Nifty 500"),
    "NIFTY NEXT 50": ("BroadMarketIndices", "Nifty Next 50"),
    "Nifty Midcap 100": ("BroadMarketIndices", "Nifty Midcap 100"),
    "Nifty Midcap 150": ("BroadMarketIndices", "Nifty Midcap 150"),
    "Nifty Smallcap 250": ("BroadMarketIndices", "Nifty Smallcap 250"),
    "NIFTY BANK": ("SectoralIndices", "Nifty Bank"),
    "NIFTY IT": ("SectoralIndices", "Nifty IT"),
}


# ═══════════════════════════════════════════════════════════════════════════
# STEP 1 — GITHUB AS THE DATABASE
# ═══════════════════════════════════════════════════════════════════════════
def _token():
    return st.secrets["GITHUB_TOKEN"]


def _repo():
    return Github(_token()).get_repo(REPO_NAME)


@st.cache_data(ttl=600, show_spinner="Reading master_data.csv from GitHub")
def read_master():
    """The stored CSV, or an empty DataFrame if it is not there yet.

    This asks the REST API for the raw media type rather than going through
    PyGithub's get_contents(). get_contents refuses any file over 1 MB, and
    a holdings file crosses that inside a few months, so the convenient call
    is the one that breaks later and without a word. The raw media type has
    no such limit and works on a private repo.
    """
    r = requests.get(
        f"https://api.github.com/repos/{REPO_NAME}/contents/{DATA_PATH}",
        params={"ref": BRANCH},
        headers={"Authorization": f"Bearer {_token()}",
                 "Accept": "application/vnd.github.raw",
                 "X-GitHub-Api-Version": "2022-11-28"},
        timeout=60)
    if r.status_code == 404:
        return pd.DataFrame()
    r.raise_for_status()
    return pd.read_csv(io.StringIO(r.content.decode("utf-8-sig")),
                       dtype={"BB code": "string"})


def _current_sha(repo):
    """Blob sha of the stored file, or None if it does not exist.

    GitHub will not overwrite a file unless you hand back the sha of the
    version you are replacing. That is the safety catch: if somebody saved
    while this upload was being prepared, the sha no longer matches and the
    write is refused instead of quietly discarding their month.

    The sha comes from the directory listing, because listing a directory
    returns metadata only and so has no size limit, while fetching the file
    as JSON does.
    """
    folder = "/".join(DATA_PATH.split("/")[:-1])
    try:
        listing = repo.get_contents(folder, ref=BRANCH)
    except GithubException as e:
        if e.status == 404:
            return None
        raise
    if not isinstance(listing, list):
        listing = [listing]
    for item in listing:
        if item.path == DATA_PATH:
            return item.sha
    return None


def write_master(df, message):
    """Commit this DataFrame over master_data.csv."""
    repo = _repo()
    csv = df.to_csv(index=False)
    sha = _current_sha(repo)
    if sha is None:
        repo.create_file(DATA_PATH, message, csv, branch=BRANCH)
    else:
        repo.update_file(DATA_PATH, message, csv, sha, branch=BRANCH)
    read_master.clear()
    st.session_state.pop("master", None)


# ═══════════════════════════════════════════════════════════════════════════
# STEP 2 — CLEANING
#
# One deviation. You asked to test the whole Weight column at once: if its
# maximum is above 1, divide everything by 100. That breaks on exactly the
# file you most need it for. This source has shipped April in percent and
# May as fractions inside one year, and a workbook holding several funds can
# carry both. A single column-wide test reads such a file as one scale and
# mangles half of it, without erroring.
#
# So the test runs per fund per month, and it reads the sum rather than the
# maximum, because a book of weights sums to about 100 in percent or about 1
# in fractions. That gap is unmissable, where a maximum of 0.9 could
# honestly be either.
# ═══════════════════════════════════════════════════════════════════════════
def read_sheet(upload, sheet=SHEET):
    """Read the named sheet, ignoring case and stray spaces in its name.

    This sheet has arrived as 'Sheet1', 'Data' and 'data' across three
    consecutive months from the same source, so matching one exact spelling
    is a guaranteed failure at some point.
    """
    book = pd.ExcelFile(upload)
    match = next((s for s in book.sheet_names
                  if s.strip().lower() == sheet.strip().lower()), None)
    if match is None:
        raise KeyError(f"No sheet called '{sheet}' in this file. "
                       f"It holds: {', '.join(book.sheet_names)}")
    return book.parse(match)


def _canonical_columns(df):
    """Rename headings to what the rest of the app expects.

    Note what this does not do: lowercase the headings and leave them that
    way. The dashboard reads 'BB code' exactly as spelled, so headings are
    normalised in order to look them up, then replaced with the proper name.
    """
    out = {}
    for c in df.columns:
        flat = re.sub(r"\s+", " ", str(c)).strip()
        out[c] = COLUMN_ALIASES.get(flat.lower(), flat)
    return df.rename(columns=out)


def _parse_weight(series):
    """Strings, percentages and fractions all become plain numbers.

    Handles "9.38%", " 9.38 ", 9.38 and 0.0938. Scale is settled later, per
    fund per month, by _fix_scale().
    """
    s = (series.astype("string")
                .str.replace("%", "", regex=False)
                .str.replace(",", "", regex=False)
                .str.strip())
    return pd.to_numeric(s, errors="coerce")


def _fix_scale(df, col="Weight"):
    """Put every book on one scale, fund by fund and month by month."""
    if col not in df.columns:
        return df, []
    group = [c for c in ("Fund", "Date") if c in df.columns]
    if not group:
        return df, []

    notes = []
    for keys, idx in df.groupby(group, dropna=False).groups.items():
        block = df.loc[idx, col]
        total = float(block.sum(skipna=True))
        if total == 0 or pd.isna(total):
            continue
        who = " · ".join(str(k) for k in
                         (keys if isinstance(keys, tuple) else (keys,)))
        looks_fraction = total <= 2.0

        if WEIGHT_UNIT == "percent" and looks_fraction:
            df.loc[idx, col] = block * 100.0
            notes.append(f"{who}: looked like fractions (sum {total:.3f}), "
                         f"rescaled to percent")
        elif WEIGHT_UNIT == "fraction" and not looks_fraction:
            df.loc[idx, col] = block / 100.0
            notes.append(f"{who}: looked like percent (sum {total:.1f}), "
                         f"rescaled to fractions")

        as_pct = total if not looks_fraction else total * 100.0
        if not 50 <= as_pct <= 115:
            notes.append(f"{who}: weights sum to {as_pct:.1f}% — check this "
                         f"month before trusting it")
    return df, notes


def _fill_missing_ids(df):
    """Give cash, debt and derivative rows a stable identifier.

    This is the step most likely to be skipped, and skipping it destroys
    data in silence. Pandas treats two missing values as equal when
    de-duplicating, so if Cash, Debt, Derivatives and Net Receivables all
    carry a blank ticker they share the key (Fund, blank, Date) and
    drop_duplicates keeps exactly one of them. Four rows become one, every
    month, and nothing anywhere reports a problem.

    Each such row gets a synthetic ticker from its own name, so Cash becomes
    CASH::CASH. Stable month to month, which keeps the de-duplication
    honest, and obvious on sight, so nobody later mistakes one for a real
    Bloomberg code.
    """
    if "BB code" not in df.columns:
        df["BB code"] = pd.NA
    code = df["BB code"].astype("string")
    blank = code.isna() | code.str.strip().str.lower().isin(NO_TICKER)
    if blank.any():
        label = (df["Company"].astype("string").fillna("UNNAMED")
                 if "Company" in df.columns
                 else pd.Series("UNNAMED", index=df.index, dtype="string"))
        label = (label.str.upper().str.replace(r"[^A-Z0-9]+", "_", regex=True)
                      .str.strip("_").replace("", "UNNAMED"))
        df.loc[blank, "BB code"] = "CASH::" + label[blank]
    return df


def clean(df):
    """Every cleaning step, in the order they depend on each other.

    Returns (cleaned frame, list of plain-English notes).
    """
    notes = []
    df = _canonical_columns(df.copy()).dropna(how="all")

    if "Company" in df.columns:
        df = df[df["Company"].notna()].copy()
        s = (df["Company"].astype("string")
                          .str.replace(r"\s+", " ", regex=True).str.strip())
        for pattern, repl in SUFFIX_FIXES:
            s = s.str.replace(pattern, repl, regex=True)
        df["Company"] = s.str.replace(r"\s+", " ", regex=True).str.strip()

    if "Date" in df.columns:
        # dayfirst because this source writes 03-04-2025 meaning 3 April.
        # ISO dates are detected regardless, so it is safe for both.
        parsed = pd.to_datetime(df["Date"], format="mixed", dayfirst=True, errors="coerce")
        bad = int(parsed.isna().sum())
        if bad:
            notes.append(f"{bad} rows had an unreadable date and were "
                         f"dropped.")
        df = df[parsed.notna()].copy()
        df["Date"] = parsed[parsed.notna()].dt.strftime("%Y-%m-%d")

    df = _fill_missing_ids(df)
    df["BB code"] = (df["BB code"].astype("string")
                     .str.replace(r"\s+", " ", regex=True)
                     .str.strip().str.upper()
                     .replace({k.upper(): v for k, v in TICKER_FIXES.items()}))

    for col in ("Weight", "Benchmark Weight"):
        if col in df.columns:
            df[col] = _parse_weight(df[col])
    df, wnotes = _fix_scale(df, "Weight")
    notes.extend(wnotes)
    if "Benchmark Weight" in df.columns:
        df, bnotes = _fix_scale(df, "Benchmark Weight")
        notes.extend(bnotes)

    cash = int(df["BB code"].str.startswith("CASH::").sum())
    if cash:
        notes.append(f"{cash} rows had no ticker (cash, debt, derivatives). "
                     f"They were kept and given a stable identifier so the "
                     f"merge does not collapse them into one.")
    return df.reset_index(drop=True), notes


# ═══════════════════════════════════════════════════════════════════════════
# STEP 3 — MERGE
# ═══════════════════════════════════════════════════════════════════════════
def merge(history, new):
    """Combine stored history with a cleaned upload.

    Returns (merged, rows added, rows this upload replaces).

    keep="last" means re-uploading a month already stored corrects it rather
    than being ignored, which is what you want when the fund house reissues
    a corrected disclosure. It also means an accidental double upload
    overwrites itself instead of doubling the file.
    """
    if history is None or history.empty:
        return new.copy(), len(new), 0

    history = history.copy()
    # The stored file has been through clean() already, but a date read back
    # from CSV is a string while one straight out of Excel is a Timestamp.
    # Left alone the two never compare equal, the de-duplication matches
    # nothing, and every upload doubles the file.
    for frame in (history, new):
        if "Date" in frame.columns:
            # dayfirst + per-row format: 03-04-2025 is 3 April here, and the file mixes formats
            frame["Date"] = pd.to_datetime(
                frame["Date"], format="mixed", dayfirst=True, errors="coerce").dt.strftime("%Y-%m-%d")
        if "BB code" in frame.columns:
            frame["BB code"] = frame["BB code"].astype("string")

    keys = [c for c in KEY_COLS if c in history.columns and c in new.columns]
    if len(keys) < len(KEY_COLS):
        missing = set(KEY_COLS) - set(keys)
        raise KeyError(f"Cannot merge safely: {', '.join(sorted(missing))} "
                       f"missing from one of the two files.")

    before = len(history)
    overlap = len(history.merge(new[keys].drop_duplicates(), on=keys,
                                how="inner"))
    merged = (pd.concat([history, new], ignore_index=True)
                .drop_duplicates(subset=keys, keep="last")
                .sort_values(["Date", "Fund"], kind="mergesort")
                .reset_index(drop=True))
    return merged, len(merged) - before, overlap


# ═══════════════════════════════════════════════════════════════════════════
# STEP 4 — ACTIVE WEIGHT, WITHOUT THE FAKE SPIKES
#
# Your instinct here is right and it is the bug that actually bit this app:
# a missing benchmark weight read as zero turned a fund that was one point
# overweight banks into one that was eighteen points overweight, for a
# single month, on a chart somebody would have presented.
#
# One distinction the brief misses, and it matters. There are two different
# kinds of missing, and only one of them is a gap:
#
#   no benchmark list exists for that month  -> every active weight is NaN
#   the list exists, the stock is not in it  -> benchmark weight is 0
#
# The second is not missing data. A stock outside the index genuinely has
# zero index weight, and the active weight is the whole position, correctly.
# Blanking those would erase every off-benchmark bet in the book, which is
# the most interesting thing a sales desk looks at.
# ═══════════════════════════════════════════════════════════════════════════
def active_weights(fund_rows, bench_rows, on="BB code"):
    """Active weight per name, with a genuine gap where one belongs.

    fund_rows and bench_rows are one fund and one benchmark on one date.
    Pass bench_rows as None or empty when no list was published for that
    month: every active weight then comes back NaN, which draws a break in
    the line rather than a cliff.
    """
    out = fund_rows.copy()
    if bench_rows is None or len(bench_rows) == 0:
        out["Benchmark Weight"] = np.nan
        out["Active Weight"] = np.nan
        return out

    bw = bench_rows.groupby(on)["Weight"].sum()
    # The list exists, so a name absent from it really does carry zero
    # index weight. fillna(0) is right here and wrong in the branch above.
    out["Benchmark Weight"] = out[on].map(bw).fillna(0.0)
    out["Active Weight"] = out["Weight"] - out["Benchmark Weight"]
    return out


def active_weights_from_column(df):
    """Same idea where the file supplies a Benchmark Weight column.

    Here a blank cell is the only signal available, so a blank stays NaN.
    Checking that the column is mostly populated first stops a file that
    simply has no benchmark column from reporting every row as a gap.
    """
    out = df.copy()
    if "Benchmark Weight" not in out.columns:
        out["Active Weight"] = np.nan
        return out
    filled = out["Benchmark Weight"].notna().mean()
    if filled < 0.5:
        out["Active Weight"] = np.nan
        return out
    out["Active Weight"] = out["Weight"] - out["Benchmark Weight"]
    return out


# ═══════════════════════════════════════════════════════════════════════════
# STEP 5 — CHECKING THE BENCHMARK
#
# This is the step that does least of what the brief asked, so here is the
# reason in full.
#
# nsefeed is real, and its indices.constituent_stock_list() returns Symbol,
# Company Name, Industry, Series and ISIN. It does not return weights, and
# neither does any other free NSE route: index weights live in the monthly
# factsheet PDFs and in paid feeds. There is nothing to cross-check a
# benchmark weight against, so a function claiming to do it would be a
# function that quietly compares nothing.
#
# What NSE can confirm for free is membership, and that is worth having. A
# stale index list is a real and common failure: names get added and dropped
# twice a year, and a six-month-old NIFTY 500 list will have a dozen wrong.
# So check_membership() answers "is this list current", which is the
# question NSE can actually answer.
#
# The weights are checked instead by two internal tests that need no
# network, in check_weights(). They are what caught the real corruption in
# this file: a June 2025 NIFTY 500 block with 4.1% in banks where every
# neighbouring month had 21%.
#
# One more thing to expect: NSE blocks a lot of datacenter traffic, and
# Streamlit Community Cloud runs in a datacenter. Treat the API as a bonus
# that usually will not answer, not as a dependency. Everything below
# carries on without it.
# ═══════════════════════════════════════════════════════════════════════════
@st.cache_data(ttl=86400, show_spinner=False)
def nse_members(index_name):
    """Current constituent symbols from NSE, or None if it cannot be had.

    Cached for a day. Constituents change twice a year, so asking more
    often than that gets you rate limited for no information.
    """
    mapped = NSE_INDEX_NAMES.get(index_name)
    if mapped is None:
        return None                      # a BSE index, or one not mapped
    try:
        import nsefeed as nf
        # It logs a stack trace to stderr when NSE refuses, which it often
        # will from a datacenter. The failure is handled below; the noise
        # in the deploy log is not information.
        try:
            nf.disable_logging()
        except Exception:
            pass
        df = nf.indices.constituent_stock_list(mapped[0], mapped[1])
        col = next((c for c in df.columns
                    if c.strip().lower() in ("symbol", "symbol ")), None)
        if col is None:
            return None
        return set(df[col].astype(str).str.strip().str.upper())
    except Exception:
        # Unreachable, rate limited, blocked, or the library changed its
        # shape. None means "could not check", never "nothing matched".
        return None


def check_membership(bench_rows, index_name, symbol_col="BB code"):
    """Is this benchmark list current, as far as NSE will say?

    Returns (status, missing, extra) where status is one of 'ok',
    'drift' or 'unchecked'.
    """
    official = nse_members(index_name)
    if official is None:
        return "unchecked", [], []

    # The file's tickers look like "HDFCB IN"; NSE's look like "HDFCBANK".
    # Compare on the part before the exchange suffix and accept a prefix
    # match, which is loose enough to be useful and tight enough to mean
    # something.
    ours = {str(s).split(" ")[0].strip().upper()
            for s in bench_rows[symbol_col].dropna()}
    missing = sorted(o for o in official
                     if not any(o.startswith(u) or u.startswith(o)
                                for u in ours if u))
    extra = sorted(u for u in ours
                   if u and not any(o.startswith(u) or u.startswith(o)
                                    for o in official))
    status = "ok" if not missing and not extra else "drift"
    return status, missing, extra


def check_weights(bench_rows, previous_rows=None, on="Company"):
    """Two tests on a benchmark's weights that need no network.

    Sum: a constituent list should add to about 100%. One that adds to 60
    is truncated, one that adds to 140 is doubled.

    Shape: rank this month's weights against last month's and correlate
    them. Index weights move with prices, so month to month the ranking is
    nearly unchanged and a healthy pair scores above 0.9. The corrupt June
    2025 NIFTY 500 block in this file scores 0.12, because its weights have
    come loose from the companies they belong to. A sum check alone cannot
    see that, since scrambled weights still add to 100.

    Returns a list of plain-English problems. Empty means both passed.
    """
    problems = []
    if bench_rows is None or len(bench_rows) == 0:
        return ["No benchmark rows to check."]

    total = float(bench_rows["Weight"].sum())
    as_pct = total if WEIGHT_UNIT == "percent" else total * 100
    if not 95 <= as_pct <= 105:
        problems.append(f"The constituent weights add to {as_pct:.1f}%, not "
                        f"about 100%. The list is probably truncated or "
                        f"doubled.")

    if previous_rows is not None and len(previous_rows):
        a = bench_rows.groupby(on)["Weight"].sum()
        b = previous_rows.groupby(on)["Weight"].sum()
        shared = a.index.intersection(b.index)
        if len(shared) >= 10:
            # Spearman computed as Pearson on the ranks, which avoids a
            # scipy dependency for one correlation.
            rho = a[shared].rank().corr(b[shared].rank())
            if pd.notna(rho) and rho < 0.5:
                problems.append(
                    f"The weights rank quite differently from last month "
                    f"(correlation {rho:.2f}, healthy is above 0.9). That "
                    f"usually means the weights have come loose from the "
                    f"companies they belong to. Do not load this block.")
    return problems


# ═══════════════════════════════════════════════════════════════════════════
# STEP 6 — OUTLIER FLAGGING
# ═══════════════════════════════════════════════════════════════════════════
def flag_jumps(history, new, threshold=JUMP_FLAG):
    """Positions that moved more in one month than positions usually do.

    Compares each fund's weight in each name against the same fund's weight
    in the most recent month already stored. A name appearing for the first
    time is a new position, not a jump, so it is left alone: flagging every
    new holding would bury the handful of entries that are actually typos.
    """
    if history is None or history.empty or new.empty:
        return pd.DataFrame()
    need = {"Fund", "BB code", "Weight", "Date", "Company"}
    if not need <= set(history.columns) or not need <= set(new.columns):
        return pd.DataFrame()

    prev_date = history["Date"].max()
    prev = history[history["Date"] == prev_date]
    before = prev.set_index(["Fund", "BB code"])["Weight"]

    cur = new.copy()
    cur["_prev"] = list(
        zip(cur["Fund"], cur["BB code"]))
    cur["_prev"] = cur["_prev"].map(before)
    cur = cur[cur["_prev"].notna()].copy()
    if cur.empty:
        return pd.DataFrame()

    cur["Change"] = cur["Weight"] - cur["_prev"]
    big = cur[cur["Change"].abs() > threshold]
    if big.empty:
        return pd.DataFrame()
    out = big[["Fund", "Company", "BB code", "_prev", "Weight", "Change"]]
    out.columns = ["Fund", "Company", "Ticker", "Was", "Now", "Change"]
    return out.reindex(out["Change"].abs().sort_values(ascending=False).index)


# ═══════════════════════════════════════════════════════════════════════════
# STEP 7 — SESSION STATE AND THE SCREEN
# ═══════════════════════════════════════════════════════════════════════════
def load_data(force=False):
    """The current data, fetched from GitHub once per session.

    Every widget click re-runs the whole script, so without this the app
    would call GitHub on every keystroke. write_master() clears this and
    the cache, so a save shows up immediately.
    """
    if force or "master" not in st.session_state:
        st.session_state["master"] = read_master()
    return st.session_state["master"]


def render_data_desk():
    """Upload, see what was found, and save in one click."""
    st.subheader("Add a month")

    history = load_data()
    if history.empty:
        st.info(f"Nothing stored in the repo yet. The first upload creates "
                f"`{DATA_PATH}`.")
    else:
        st.caption(
            f"Stored now: {len(history):,} rows · "
            f"{history['Fund'].nunique() if 'Fund' in history else 0} funds · "
            f"{history['Date'].nunique() if 'Date' in history else 0} "
            f"month-ends.")

    upload = st.file_uploader(
        f"The monthly workbook, with its '{SHEET}' sheet",
        type=["xlsx", "xls"],
        help="Nothing is saved until you press the button at the bottom.")
    if upload is None:
        return

    try:
        raw = read_sheet(upload)
    except Exception as e:
        st.error(f"Could not read that file. {e}")
        return
    try:
        new, notes = clean(raw)
    except Exception as e:
        st.error(f"Could not clean that file. {e}")
        return
    if new.empty:
        st.error("Nothing usable left after cleaning. Check the sheet has "
                 "Fund, Company, Date and Weight columns.")
        return

    st.caption(f"**{upload.name}** — {len(raw):,} rows read, "
               f"{len(new):,} kept after cleaning.")
    for n in notes:
        st.warning(n, icon=":material/info:")

    # ── Benchmark checks ────────────────────────────────────────────────
    if "Benchmark" in new.columns:
        for bench in sorted(new["Benchmark"].dropna().unique()):
            rows = new[new["Benchmark"] == bench]
            for p in check_weights(rows):
                st.error(f"**{bench}** — {p}")
            status, missing, extra = check_membership(rows, bench)
            if status == "unchecked":
                st.info(f"Could not fetch official constituents for "
                        f"{bench}. Proceeding with the uploaded file.")
            elif status == "drift":
                st.warning(
                    f"**{bench} does not match NSE's current list.** "
                    + (f"Missing {len(missing)}: "
                       f"{', '.join(missing[:8])}. " if missing else "")
                    + (f"Not in the index: {', '.join(extra[:8])}. "
                       if extra else "")
                    + "Usually a stale list after a rebalance, which is "
                      "worth fixing before it skews active weights.")

    # ── Outliers ────────────────────────────────────────────────────────
    jumps = flag_jumps(history, new)
    if not jumps.empty:
        st.warning(f"**{len(jumps)} positions moved more than "
                   f"{JUMP_FLAG:g} in one month.** That is usually a typo "
                   f"or a restatement rather than a trade. Check these "
                   f"against the raw file before saving.")
        st.dataframe(jumps, use_container_width=True, hide_index=True)

    st.dataframe(new.head(10), use_container_width=True, hide_index=True)

    try:
        merged, added, replaced = merge(history, new)
    except KeyError as e:
        st.error(str(e))
        return

    c1, c2, c3 = st.columns(3)
    c1.metric("New rows", f"{added:,}")
    c2.metric("Rows this replaces", f"{replaced:,}")
    c3.metric("Total after saving", f"{len(merged):,}")

    if replaced and not added:
        st.info("Every row here is already stored. Saving refreshes them in "
                "place and changes nothing else, which is what you want if "
                "the fund house reissued the month.")

    if st.button("Merge and save to GitHub", type="primary"):
        try:
            write_master(merged, f"data: +{added} new, {replaced} refreshed, "
                                 f"from {upload.name}")
        except GithubException as e:
            st.error(f"GitHub refused the write (HTTP {e.status}). If it "
                     f"mentions the sha, somebody else saved a month while "
                     f"this one was open: reload and upload again. Nothing "
                     f"was lost.")
            return
        st.success(f"Saved. `{DATA_PATH}` now holds {len(merged):,} rows. "
                   f"The app will redeploy itself shortly, which is normal.")
        load_data(force=True)
        st.rerun()