"""Preload the demo companies, so the public site has filings ready to read.

This script is a visitor that never gets bored. It uses the same public API as
the web app (look up a ticker, ask for a filing to be processed, check back
until it is ready), so it needs no database password and works the same
against a laptop and against the live site:

    python -m app.seed                              the API on this machine
    python -m app.seed --api-url https://...        a deployed API
    python -m app.seed MCD UAL                      only these tickers

Running it again is safe: filings that are already ready are left alone.
"""

import argparse
import re
import sys
import time
from collections.abc import Callable, Sequence
from typing import Any

import httpx2

# Ten well-known companies with headquarters in or near Chicago.
DEMO_TICKERS = (
    "MCD",  # McDonald's, Chicago
    "UAL",  # United Airlines, Chicago
    "ABT",  # Abbott Laboratories, Abbott Park
    "ABBV",  # AbbVie, North Chicago
    "MDLZ",  # Mondelez International, Chicago
    "MSI",  # Motorola Solutions, Chicago
    "CME",  # CME Group, Chicago
    "ADM",  # Archer-Daniels-Midland, Chicago
    "ULTA",  # Ulta Beauty, Bolingbrook
    "H",  # Hyatt Hotels, Chicago
)

# The newest filing of each of these forms is made ready for every company.
FORM_TYPES = ("10-K", "10-Q")

POLL_SECONDS = 3.0  # how often to ask whether a filing is ready yet
GIVE_UP_AFTER_SECONDS = 600.0  # how long to wait for one filing

# After one of these answers no later request would succeed either: the site's
# daily limit is used up (429), or the server is missing a setting or its
# database (503).
STOP_STATUSES = (429, 503)


class Stop(Exception):
    """The API cannot do any more for now. The message says why."""


def seed(
    api: httpx2.Client,
    tickers: Sequence[str] = DEMO_TICKERS,
    sleep: Callable[[float], None] = time.sleep,  # tests pass a fake here
    report: Callable[[str], None] = print,
) -> int:
    """Make the newest 10-K and 10-Q of each company ready to read.

    Returns how many things went wrong, so 0 means everything is ready.
    """
    problems = 0
    try:
        for ticker in tickers:
            problems += _seed_company(api, ticker, sleep, report)
    except Stop as stop:
        report(f"Stopped: {stop}")
        problems += 1
    except httpx2.HTTPError as error:
        report(f"Stopped: trouble talking to the API at {api.base_url}: {error}")
        problems += 1
    return problems


def _seed_company(
    api: httpx2.Client,
    ticker: str,
    sleep: Callable[[float], None],
    report: Callable[[str], None],
) -> int:
    """Seed one company. Returns how many of its filings could not be made ready."""
    response = api.get(f"/companies/{ticker}")
    if not response.is_success:
        report(f"{ticker}: {_explain(response)}")
        return 1
    company = response.json()
    report(f"{ticker}: {company['name']}")

    filings = _newest_of_each_form(company["filings"])
    if not filings:
        report("  no annual or quarterly reports are listed")
        return 1
    return sum(not _make_ready(api, filing, sleep, report) for filing in filings)


def _newest_of_each_form(filings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The API lists filings newest first, so the first one of each form is the newest."""
    newest: dict[str, dict[str, Any]] = {}
    for filing in filings:
        if filing["form_type"] in FORM_TYPES:
            newest.setdefault(filing["form_type"], filing)  # keeps the first one seen
    return list(newest.values())


def _make_ready(
    api: httpx2.Client,
    filing: dict[str, Any],
    sleep: Callable[[float], None],
    report: Callable[[str], None],
) -> bool:
    """Have one filing processed and wait for it. Returns whether it ended up ready."""
    label = f"  {filing['form_type']} filed {filing['filing_date']}"
    if filing["status"] == "ready":
        report(f"{label}: already ready")
        return True

    started = api.post(f"/filings/{filing['id']}/ingest")
    if not started.is_success:
        report(f"{label}: {_explain(started)}")
        return False

    filing = _wait_until_done(api, filing["id"], sleep)
    if filing["status"] == "ready":
        report(f"{label}: ready")
        return True
    if filing["status"] == "failed":
        report(f"{label}: failed. {filing['error']}")
    else:
        minutes = round(GIVE_UP_AFTER_SECONDS / 60)
        report(f"{label}: still being processed after {minutes} minutes")
    return False


def _wait_until_done(
    api: httpx2.Client, filing_id: int, sleep: Callable[[float], None]
) -> dict[str, Any]:
    """Ask for the filing every few seconds until it is ready, has failed, or time is up."""
    waited = 0.0
    while True:
        response = api.get(f"/filings/{filing_id}")
        response.raise_for_status()
        filing: dict[str, Any] = response.json()
        if filing["status"] in ("ready", "failed") or waited >= GIVE_UP_AFTER_SECONDS:
            return filing
        sleep(POLL_SECONDS)
        waited += POLL_SECONDS


def _explain(response: httpx2.Response) -> str:
    """Why a request failed, in the API's own words where it gave any.

    Raises Stop instead when the answer means that nothing else would work either.
    """
    try:
        detail = response.json()["detail"]
    except (ValueError, KeyError, TypeError):
        detail = None  # not the API's own error format, for example a proxy's error page
    reason = detail if isinstance(detail, str) else f"the API answered {response.status_code}"
    if response.status_code in STOP_STATUSES:
        raise Stop(reason)
    return reason


# --- The command line ---------------------------------------------------------


def _api_url(value: str) -> str:
    if not value.startswith(("http://", "https://")):
        raise argparse.ArgumentTypeError("must start with http:// or https://")
    return value.rstrip("/")


def _ticker(value: str) -> str:
    # The ticker becomes part of a URL, so only what a ticker can contain is let through.
    if not re.fullmatch(r"[A-Za-z0-9.\-]{1,10}", value):
        raise argparse.ArgumentTypeError(f"{value!r} is not a ticker")
    return value.upper()


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.seed",
        description="Preload the newest 10-K and 10-Q of the demo companies through the API.",
    )
    parser.add_argument(
        "--api-url",
        type=_api_url,
        default="http://localhost:8000",
        help="where the Footnote API is (default: %(default)s)",
    )
    parser.add_argument(
        "tickers",
        nargs="*",
        type=_ticker,
        default=DEMO_TICKERS,
        help=f"which companies to preload (default: {' '.join(DEMO_TICKERS)})",
    )
    options = parser.parse_args(arguments)

    # The timeout is long because the first request may have to wake a sleeping server.
    with httpx2.Client(base_url=options.api_url, timeout=60.0) as api:
        problems = seed(api, options.tickers)
    if problems == 0:
        print("Everything is ready.")
        return 0
    print(f"Not everything is ready: {problems} problem(s), listed above.")
    return 1  # a non-zero exit code tells a calling script that something went wrong


if __name__ == "__main__":
    sys.exit(main())
