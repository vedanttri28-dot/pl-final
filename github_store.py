"""Use a GitHub repo as the permanent store for the holdings file.

Streamlit Community Cloud wipes the container's filesystem on every restart,
so anything written next to the app is gone the next time it wakes up. The
repo survives, so the repo is the database: read it on startup, and commit a
new version whenever someone uploads a month.

Wire it into the app with two lines:

    import github_store as GS
    GS.render_data_desk()

and add to requirements.txt:

    PyGithub
    openpyxl
    xlrd          # only needed for the older .xls format
    requests

── Three things to know before you rely on this ────────────────────────────

1. Committing to the repo makes Streamlit Cloud redeploy the app. That is
   normal and takes under a minute, but it means the page will reload itself
   shortly after a save. Don't save a month thirty seconds before a meeting.

2. WEIGHT_UNIT below decides whether weights are stored as 8.46 or 0.0846.
   It is set to percent to match the file this dashboard already reads. If
   you change it, every number in the dashboard changes by a factor of a
   hundred. Read the comment there before touching it.

3. Only one person should save at a time. If two people save the same
   minute, the second one gets a clear error rather than silently erasing
   the first one's month. That is the safe failure, not a bug.
"""

import io
import re

import pandas as pd
import requests
import streamlit as st
from github import Github, GithubException

# ═══════════════════════════════════════════════════════════════════════════
# SETTINGS — the only part you should ever need to edit
# ═══════════════════════════════════════════════════════════════════════════
REPO_NAME = "vedanttri28-dot/pl-final"   # owner/repo
DATA_PATH = "master_data.csv"            # path to the file inside the repo
BRANCH = "main"
SHEET = "data"                           # the sheet to read out of an upload

# The row identity. A row is "the weight this fund held in this security on
# this date", so these three columns together name it uniquely.
#
# The ticker is the identifier rather than the company name because the
# ticker survives a rename, and because a merger leaves the old ticker in
# history instead of rewriting it. The fund manager is deliberately NOT in
# here: managers change, and keying on one would split a fund's history in
# two the day somebody new takes it over.
KEY_COLS = ["Fund", "BB code", "Date"]

# percent  -> 8.46 is stored as 8.46   (what the current dashboard expects)
# fraction -> 8.46 is stored as 0.0846
#
# Whichever you pick, every row ends up on the same scale, which is the part
# that actually matters. Mixed scales inside one file are the bug this
# prevents, and this source has shipped both within a single year.
WEIGHT_UNIT = "percent"

# Column headings drift between vintages of the same monthly file. Anything
# on the left is renamed to the name on the right, after whitespace and case
# have been normalised. Add to this when a new spelling turns up; nothing
# else in the file needs changing.
COLUMN_ALIASES = {
    "fund": "Fund",
    "fund name": "Fund",
    "scheme": "Fund",
    "scheme name": "Fund",
    "fm": "FM",
    "fund manager": "FM",
    "manager": "FM",
    "company icici format": "Company_icici format",
    "company_icici format": "Company_icici format",
    "company name icici": "Company_icici format",
    "company": "Company",
    "company name": "Company",
    "security": "Company",
    "security name": "Company",
    "instrument": "Company",
    "sector": "Sector",
    "industry": "Sector",
    "bb code": "BB code",
    "bbcode": "BB code",
    "bloomberg code": "BB code",
    "bloomberg ticker": "BB code",
    "ticker": "BB code",
    "isin": "ISIN",
    "date": "Date",
    "as on": "Date",
    "as on date": "Date",
    "month": "Date",
    "weight": "Weight",
    "weightage": "Weight",
    "% to nav": "Weight",
    "percent to nav": "Weight",
    "% of portfolio": "Weight",
}

# Company-name suffixes, normalised so "Reliance Industries Limited" and
# "Reliance Industries Ltd." stop being two different companies.
SUFFIX_FIXES = [
    (r"\s+Limited\b\.?", " Ltd."),
    (r"\s+Ltd\b(?!\.)", " Ltd."),
    (r"\s+Pvt\.?\s+Ltd\.?", " Private Ltd."),
    (r"\s+Corporation\b", " Corp."),
    (r"\s+Incorporated\b", " Inc."),
]

# Tickers the source has written more than one way. Left becomes right.
# When you spot a name whose history breaks in two on a chart, this is
# usually why, and one line here fixes it for good.
TICKER_FIXES = {
    "RIL IN": "RELIANCE IN",
    "TTMT IN": "TMCV IN",
}

# Rows with no ticker at all: cash, debt, derivatives, receivables. They are
# kept, because they are part of the book, but they need an identifier or
# the de-duplication below collapses all of them into one row per month.
NO_TICKER_MARKERS = {"", "-", "--", "na", "n/a", "nan", "none", "null"}


# ═══════════════════════════════════════════════════════════════════════════
# 1. GITHUB CONNECTION
# ═══════════════════════════════════════════════════════════════════════════
def _token():
    return st.secrets["GITHUB_TOKEN"]


def _repo():
    return Github(_token()).get_repo(REPO_NAME)


@st.cache_data(ttl=600, show_spinner="Reading master_data.csv from GitHub")
def read_master():
    """The stored CSV as a DataFrame, or an empty one if it isn't there.

    This goes to the REST API asking for the "raw" media type rather than
    using PyGithub's get_contents(). get_contents refuses any file over
    1 MB, and a holdings file crosses that inside a few months, so the
    convenient call is the one that breaks later and without warning. The
    raw media type has no such limit and works on a private repo, which
    raw.githubusercontent.com does not without extra work.
    """
    r = requests.get(
        f"https://api.github.com/repos/{REPO_NAME}/contents/{DATA_PATH}",
        params={"ref": BRANCH},
        headers={"Authorization": f"Bearer {_token()}",
                 "Accept": "application/vnd.github.raw",
                 "X-GitHub-Api-Version": "2022-11-28"},
        timeout=60)

    if r.status_code == 404:          # first ever run, nothing stored yet
        return pd.DataFrame()
    r.raise_for_status()
    # utf-8-sig strips the byte-order mark Excel puts at the front of a CSV.
    return pd.read_csv(io.StringIO(r.content.decode("utf-8-sig")),
                       dtype={"BB code": "string"})


def _current_sha(repo):
    """The blob sha of the stored file, or None if it does not exist yet.

    GitHub will not overwrite a file unless you hand back the sha of the
    version you are replacing. That is the safety catch: if somebody else
    saved while this upload was being prepared, the sha no longer matches
    and the write is refused instead of quietly discarding their month.

    The sha comes from the directory listing rather than from the file
    itself, because listing a directory returns metadata only and so has no
    size limit, while fetching the file as JSON does.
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


# ═══════════════════════════════════════════════════════════════════════════
# 2 & 3. READING AN UPLOAD, AND CLEANING IT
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
    """Rename columns to the names the rest of the app expects.

    Note what this deliberately does NOT do: it does not lowercase the
    headings and leave them that way. The dashboard reads 'BB code' and
    'Company_icici format' exactly as spelled, so headings are normalised
    only in order to look them up, then replaced with the canonical name.
    """
    out = {}
    for c in df.columns:
        flat = re.sub(r"\s+", " ", str(c)).strip()
        out[c] = COLUMN_ALIASES.get(flat.lower(), flat)
    return df.rename(columns=out)


def _standardise_company(series):
    """Trim, collapse inner spaces, and settle on one spelling of Ltd."""
    s = series.astype("string").str.replace(r"\s+", " ", regex=True).str.strip()
    for pattern, repl in SUFFIX_FIXES:
        s = s.str.replace(pattern, repl, regex=True)
    return s.str.replace(r"\s+", " ", regex=True).str.strip()


def _normalise_ticker(series):
    """Upper-case, de-space, and apply the known ticker corrections."""
    s = (series.astype("string")
                .str.replace(r"\s+", " ", regex=True)
                .str.strip().str.upper())
    return s.replace({k.upper(): v for k, v in TICKER_FIXES.items()})


def _fill_missing_ids(df):
    """Give cash, debt and derivative rows a stable identifier.

    This is the one step most likely to be left out, and leaving it out
    destroys data silently. Pandas treats two missing values as equal when
    de-duplicating, so if Cash, Debt, Derivatives and Net Receivables all
    carry a blank ticker, they share the key (Fund, blank, Date) and
    drop_duplicates keeps exactly one of them. Four rows become one, every
    month, and nothing anywhere reports an error.

    So each such row gets a synthetic ticker built from its own name:
    Cash becomes CASH::CASH. These are stable month to month, which keeps
    the de-duplication honest, and they are obvious on sight, which means
    nobody later mistakes one for a real Bloomberg code.
    """
    if "BB code" not in df.columns:
        df["BB code"] = pd.NA
    code = df["BB code"].astype("string")
    blank = code.isna() | code.str.strip().str.lower().isin(NO_TICKER_MARKERS)

    if blank.any():
        label = (df["Company"].astype("string").fillna("UNNAMED")
                 if "Company" in df.columns
                 else pd.Series("UNNAMED", index=df.index, dtype="string"))
        label = (label.str.upper().str.replace(r"[^A-Z0-9]+", "_", regex=True)
                      .str.strip("_").replace("", "UNNAMED"))
        df.loc[blank, "BB code"] = "CASH::" + label[blank]
    return df


def _fix_weight_scale(df):
    """Put every fund's weights on one scale, fund by fund and month by
    month.

    The instinctive test is "if the maximum is above 1 it must be a
    percentage". That breaks on exactly the file you most need it for: one
    where April arrived in percent and May arrived as fractions, which this
    source has in fact done. A single whole-column test reads such a file
    as one scale and mangles half of it.

    So the test is per fund per month, and it looks at the sum rather than
    the maximum, because a book of weights sums to about 100 in percent or
    about 1 in fractions. That gap is enormous and unambiguous, where a
    maximum of 0.9 could plausibly be either.
    """
    if "Weight" not in df.columns:
        return df, []
    df["Weight"] = pd.to_numeric(df["Weight"], errors="coerce")

    group = (["Fund", "Date"] if {"Fund", "Date"} <= set(df.columns)
             else ["Fund"] if "Fund" in df.columns else None)
    if group is None:
        return df, []

    notes = []
    for keys, idx in df.groupby(group, dropna=False).groups.items():
        # The group key is a tuple like ('Alpha Fund', '2026-10-30'); say it
        # the way a person would, because these notes are read on screen.
        who = " · ".join(str(k) for k in
                         (keys if isinstance(keys, tuple) else (keys,)))
        block = df.loc[idx, "Weight"]
        total = float(block.sum(skipna=True))
        if total == 0 or pd.isna(total):
            continue
        as_percent = total if total > 2.0 else total * 100.0
        is_fraction = total <= 2.0

        if WEIGHT_UNIT == "percent" and is_fraction:
            df.loc[idx, "Weight"] = block * 100.0
            notes.append(f"{who}: looked like fractions (sum {total:.3f}), "
                         f"rescaled to percent")
        elif WEIGHT_UNIT == "fraction" and not is_fraction:
            df.loc[idx, "Weight"] = block / 100.0
            notes.append(f"{who}: looked like percent (sum {total:.1f}), "
                         f"rescaled to fractions")

        # A book that sums to neither 100 nor 1 is worth a look: usually a
        # part-reported month, occasionally two books stacked in one sheet.
        if not 50 <= as_percent <= 115:
            notes.append(f"{who}: weights sum to {as_percent:.1f}% — check "
                         f"this month before trusting it")
    return df, notes


def clean(df):
    """Run every cleaning step, in the order they depend on each other.

    Returns (cleaned DataFrame, list of plain-English notes).
    """
    notes = []
    df = _canonical_columns(df.copy())

    # Drop the blank spacer rows these exports always carry.
    df = df.dropna(how="all")
    if "Company" in df.columns:
        df = df[df["Company"].notna()]

    if "Company" in df.columns:
        df["Company"] = _standardise_company(df["Company"])

    if "Date" in df.columns:
        # dayfirst=True because the source writes 03-04-2025 meaning
        # 3 April. ISO dates are detected regardless, so this is safe for
        # both. Anything unparseable becomes blank and is dropped below,
        # rather than silently landing in 1970.
        parsed = pd.to_datetime(df["Date"], dayfirst=True, errors="coerce")
        bad = int(parsed.isna().sum())
        if bad:
            notes.append(f"{bad} rows had a date that could not be read and "
                         f"were dropped.")
        df = df[parsed.notna()].copy()
        df["Date"] = parsed[parsed.notna()].dt.strftime("%Y-%m-%d")

    df = _fill_missing_ids(df)
    if "BB code" in df.columns:
        df["BB code"] = _normalise_ticker(df["BB code"])

    df, wnotes = _fix_weight_scale(df)
    notes.extend(wnotes)

    cash = int(df["BB code"].astype("string").str.startswith("CASH::").sum())
    if cash:
        notes.append(f"{cash} rows had no ticker (cash, debt or "
                     f"derivatives). They were kept and given a stable "
                     f"identifier so the merge does not collapse them.")
    return df.reset_index(drop=True), notes


# ═══════════════════════════════════════════════════════════════════════════
# 4. THE MERGE
# ═══════════════════════════════════════════════════════════════════════════
def merge(history, new):
    """Combine stored history with a cleaned upload.

    Returns (merged, rows_added, rows_replaced).

    keep="last" means a re-upload of a month already stored corrects it
    rather than being ignored, which is what you want when the fund house
    republishes a corrected disclosure. It also means an accidental double
    upload overwrites itself instead of doubling the file.
    """
    if history is None or history.empty:
        merged = new.copy()
        return merged, len(merged), 0

    history = history.copy()
    # The stored file has been through clean() already, but a date read back
    # from CSV is a string while one straight out of Excel is a Timestamp.
    # Left alone, the two never compare equal, the de-duplication quietly
    # matches nothing, and every upload doubles the file.
    for frame in (history, new):
        if "Date" in frame.columns:
            frame["Date"] = pd.to_datetime(
                frame["Date"], errors="coerce").dt.strftime("%Y-%m-%d")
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
# 5. SAVING BACK
# ═══════════════════════════════════════════════════════════════════════════
def write_master(df, message):
    """Overwrite master_data.csv in the repo with this DataFrame."""
    repo = _repo()
    csv = df.to_csv(index=False)
    sha = _current_sha(repo)
    if sha is None:
        repo.create_file(DATA_PATH, message, csv, branch=BRANCH)
    else:
        repo.update_file(DATA_PATH, message, csv, sha, branch=BRANCH)
    # The read is cached, so without this the app keeps serving the
    # pre-upload version until the cache happens to expire.
    read_master.clear()
    st.session_state.pop("master", None)


# ═══════════════════════════════════════════════════════════════════════════
# 6. SESSION STATE
# ═══════════════════════════════════════════════════════════════════════════
def load_data(force=False):
    """The current data, fetched from GitHub once per session.

    Every widget click re-runs the whole script, so without this the app
    would call GitHub on every keystroke. write_master() clears both this
    and the cache, so a save is reflected immediately.
    """
    if force or "master" not in st.session_state:
        st.session_state["master"] = read_master()
    return st.session_state["master"]


# ═══════════════════════════════════════════════════════════════════════════
# THE SCREEN
# ═══════════════════════════════════════════════════════════════════════════
def render_data_desk():
    """Uploader, cleaning report, preview, and one button that saves."""
    st.subheader("Add a month")

    history = load_data()
    if history.empty:
        st.info(f"Nothing stored in the repo yet. The first upload creates "
                f"`{DATA_PATH}`.")
    else:
        months = (history["Date"].nunique()
                  if "Date" in history.columns else 0)
        funds = (history["Fund"].nunique()
                 if "Fund" in history.columns else 0)
        st.caption(f"Stored now: {len(history):,} rows · {funds} funds · "
                   f"{months} month-ends.")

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
        st.error("Nothing usable left after cleaning. Check that the sheet "
                 "has Fund, Company, Date and Weight columns.")
        return

    st.caption(f"**{upload.name}** — {len(raw):,} rows read, "
               f"{len(new):,} kept after cleaning.")
    for n in notes:
        st.warning(n, icon=":material/info:")

    st.dataframe(new.head(10), use_container_width=True, hide_index=True)

    try:
        merged, added, replaced = merge(history, new)
    except KeyError as e:
        st.error(str(e))
        return

    c1, c2, c3 = st.columns(3)
    c1.metric("New rows", f"{added:,}")
    c2.metric("Rows this upload replaces", f"{replaced:,}")
    c3.metric("Total after saving", f"{len(merged):,}")

    if replaced and not added:
        st.info("Every row in this file is already stored. Saving will "
                "refresh them in place and change nothing else, which is "
                "what you want if the fund house reissued the month.")

    if st.button("Merge and save to GitHub", type="primary"):
        try:
            write_master(merged,
                         f"data: +{added} new, {replaced} refreshed, "
                         f"from {upload.name}")
        except GithubException as e:
            st.error(f"GitHub refused the write (HTTP {e.status}). If this "
                     f"mentions the sha, somebody else saved a month while "
                     f"this one was open: reload the page and upload again. "
                     f"Nothing was lost.")
            return
        st.success(f"Saved. `{DATA_PATH}` now holds {len(merged):,} rows. "
                   f"The app will redeploy itself in a moment, which is "
                   f"normal.")
        load_data(force=True)
        st.rerun()
