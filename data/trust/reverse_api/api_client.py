"""
TRUST Mutual Fund – Portfolio Disclosure API client
====================================================
Fetches the list of portfolio-disclosure files from www.trustmf.com
and can download any of them locally.

No authentication or cookies are required. The API is public.
"""

import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

import requests

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Load any .env beside this file (no external dependency required)
_ENV_PATH = Path(__file__).parent / ".env"
if _ENV_PATH.exists():
    for line in _ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())

API_BASE_URL = "https://www.trustmf.com/api/api/Trust/GetData"

# Headers that mirror what the browser sends; no token needed.
_HEADERS = {
    "Content-Type": "application/json; charset=UTF-8",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/159.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.trustmf.com/disclosures?activeTab=portfolio-disclosures",
}

# Disclosure-type slugs we care about
_PORTFOLIO_SLUGS = (
    "portfolio-fortnightly-disclosure,"
    "portfolio-monthly-disclosure,"
    "portfolio-quarterly-disclosure,"
    "portfolio-half-yearly-disclosure"
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _normalise_url(raw: str) -> str:
    """Add https:// if the stored fileurl is missing the scheme."""
    raw = raw.strip()
    if raw.startswith("http"):
        return raw
    return "https://" + raw


def _parse_upload_date(date_str: str) -> Optional[datetime]:
    """Parse dates like '5/8/2025 12:00:00 AM' or '12/9/2026 12:00:00 AM'."""
    try:
        return datetime.strptime(date_str.strip(), "%m/%d/%Y %I:%M:%S %p")
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# API calls
# ---------------------------------------------------------------------------

def get_portfolio_disclosures(session: requests.Session) -> list[dict]:
    """
    Call GetDisclosureByType and return the full list of portfolio disclosure
    records (all types: fortnightly, monthly, quarterly, half-yearly).

    Each record has keys:
        title, uploaddate, slug, fileurl, disclosuretypes,
        matching_slugs, lastmodifieddate
    """
    payload = {
        "systemQueryFileName": "disclosuresweb.xml",
        "tagName": "GetDisclosureByType",
        "searchField": "",
        "searchValue": "",
        "sortField": "uploaddate",
        "sortDirection": "DESC",
        "replaceField": "_slug_",
        "replaceValue": _PORTFOLIO_SLUGS,
    }
    resp = session.post(API_BASE_URL, json=payload, headers=_HEADERS, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    return data.get("resultSetArray") or []


def filter_monthly(records: list[dict], since: Optional[datetime] = None) -> list[dict]:
    """
    Keep only monthly-portfolio records, optionally filtered to those with an
    upload date >= *since*.
    """
    out = []
    for rec in records:
        slugs = rec.get("matching_slugs", "")
        if "portfolio-monthly-disclosure" not in slugs:
            continue
        if since is not None:
            dt = _parse_upload_date(rec.get("uploaddate", ""))
            if dt is None or dt < since:
                continue
        out.append(rec)
    return out


def download_disclosure(
    session: requests.Session,
    record: dict,
    dest_dir: Path = Path("."),
) -> Path:
    """
    Download the Excel workbook for *record* into *dest_dir*.

    Returns the local path of the saved file.
    """
    url = _normalise_url(record["fileurl"])
    filename = url.split("/")[-1]
    # Clean up percent-encoding or spaces in filename
    filename = re.sub(r"%[0-9A-Fa-f]{2}", "_", filename)
    dest = dest_dir / filename

    resp = session.get(url, headers=_HEADERS, timeout=60, stream=True)
    resp.raise_for_status()
    with open(dest, "wb") as fh:
        for chunk in resp.iter_content(chunk_size=65536):
            fh.write(chunk)
    return dest


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    since = datetime(2025, 4, 1)   # fetch back to April 2025

    with requests.Session() as session:
        print("Fetching portfolio disclosure list from trustmf.com …")
        all_records = get_portfolio_disclosures(session)
        print(f"  Total records returned: {len(all_records)}")

        monthly = filter_monthly(all_records, since=since)
        print(f"  Monthly disclosures since {since.strftime('%B %Y')}: {len(monthly)}")

        if not monthly:
            print("No matching records found.")
            return

        # -----------------------------------------------------------------
        # Print the list (title, as-on date, URL)
        # -----------------------------------------------------------------
        print()
        print(f"{'#':<4} {'Title':<60} {'Upload date':<14} File URL")
        print("-" * 140)
        for i, rec in enumerate(monthly, 1):
            title = rec.get("title", "")[:58]
            udate = rec.get("uploaddate", "")[:10]
            url = _normalise_url(rec.get("fileurl", ""))
            print(f"{i:<4} {title:<60} {udate:<14} {url}")

        # -----------------------------------------------------------------
        # Download the most-recent monthly workbook
        # -----------------------------------------------------------------
        dest_dir = Path(__file__).parent
        latest = monthly[0]
        print()
        print(f"Downloading most-recent monthly report: {latest['title']}")
        saved = download_disclosure(session, latest, dest_dir=dest_dir)
        print(f"  Saved to: {saved}")


if __name__ == "__main__":
    main()
