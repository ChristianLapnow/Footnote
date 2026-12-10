"""A small client for EDGAR, the SEC's public database of company filings.

The SEC asks automated visitors for two things
(https://www.sec.gov/about/webmaster-frequently-asked-questions):

  1. a User-Agent header that says who is calling and gives a contact email
  2. no more than 10 requests per second

Every request the app makes goes through EdgarClient._fetch, so both rules are
enforced in one place.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx2

from app.sec.throttle import Throttle

logger = logging.getLogger(__name__)

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
DOCUMENT_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"

# The only filings Footnote reads: annual (10-K) and quarterly (10-Q) reports.
FORM_TYPES = ("10-K", "10-Q")

# The SEC's ticker list changes rarely, so one download a day is plenty.
TICKER_LIST_MAX_AGE_SECONDS = 24 * 60 * 60


class EdgarNotConfigured(Exception):
    """The app has no contact email, so it must not call the SEC."""


class EdgarUnavailable(Exception):
    """The SEC could not be reached, or it sent something we could not read."""


@dataclass(frozen=True)
class FilingSummary:
    """One line of a company's filing list."""

    accession_number: str  # the SEC's unique id for a filing, e.g. 0000320193-24-000123
    form_type: str
    filing_date: date
    period_end: date | None  # the last day of the year or quarter the report covers
    source_url: str  # where the filing's main document can be downloaded


@dataclass(frozen=True)
class CompanySubmissions:
    """A company and its annual and quarterly reports, as listed by the SEC."""

    cik: int  # Central Index Key: the SEC's permanent number for a company
    name: str
    tickers: list[str]
    filings: list[FilingSummary]


class EdgarClient:
    def __init__(
        self,
        contact_email: str,
        throttle: Throttle,
        transport: httpx2.BaseTransport | None = None,  # tests pass a fake here
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not contact_email.strip():
            raise EdgarNotConfigured(
                "SEC_CONTACT_EMAIL is not set. The SEC requires a contact email on every "
                "request, so add it to .env and restart the API."
            )
        self._throttle = throttle
        self._clock = clock
        self._http = httpx2.Client(
            headers={"User-Agent": f"Footnote {contact_email.strip()}"},
            timeout=30.0,
            transport=transport,
        )
        self._cik_by_ticker: dict[str, int] = {}
        self._tickers_loaded_at: float | None = None

    def ticker_to_cik(self, ticker: str) -> int | None:
        """Look up the SEC's company number for a stock ticker, or None if there is none."""
        if (
            self._tickers_loaded_at is None
            or self._clock() - self._tickers_loaded_at > TICKER_LIST_MAX_AGE_SECONDS
        ):
            self._cik_by_ticker = self._fetch(TICKERS_URL, parse_ticker_list)
            self._tickers_loaded_at = self._clock()
        return self._cik_by_ticker.get(ticker.upper())

    def company_submissions(self, cik: int) -> CompanySubmissions:
        """Fetch a company's name, tickers and list of annual and quarterly reports."""
        url = SUBMISSIONS_URL.format(cik=cik)
        return self._fetch(url, lambda response: parse_submissions(cik, response.json()))

    def filing_document(self, url: str) -> str:
        """Download a filing's main document and return its HTML."""
        return self._fetch(url, decode_document)

    def _fetch[T](self, url: str, parse: Callable[[httpx2.Response], T]) -> T:
        """GET a URL within the SEC's rules and turn the response into the value we want."""
        self._throttle.wait()
        try:
            response = self._http.get(url)
            response.raise_for_status()
            return parse(response)
        except httpx2.HTTPError as error:
            logger.warning("Request to %s failed: %s", url, error)
            raise EdgarUnavailable(f"Request to {url} failed.") from error
        except (KeyError, TypeError, ValueError) as error:
            logger.warning("Unexpected response from %s: %r", url, error)
            raise EdgarUnavailable(f"Unexpected response from {url}.") from error


def decode_document(response: httpx2.Response) -> str:
    """Turn the downloaded bytes into text.

    Modern filings are UTF-8. Older ones were saved in the Windows-1252
    encoding, which is tried second. NUL characters are removed because
    PostgreSQL cannot store them in a text column.
    """
    try:
        text = response.content.decode("utf-8")
    except UnicodeDecodeError:
        text = response.content.decode("cp1252", errors="replace")
    return text.replace("\x00", "")


def parse_ticker_list(response: httpx2.Response) -> dict[str, int]:
    # The file looks like {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, ...}
    rows = response.json().values()
    return {row["ticker"].upper(): int(row["cik_str"]) for row in rows}


def parse_submissions(cik: int, payload: dict[str, Any]) -> CompanySubmissions:
    """Pick the annual and quarterly reports out of a company's filing history.

    "recent" holds the company's latest filings: at least one year of them, or
    the last 1,000 if that is more. The SEC sends it as one list per column
    (all forms, all dates, ...) instead of one object per filing, so zip() is
    used to walk the columns together, one filing at a time.
    """
    recent = payload["filings"]["recent"]
    columns = zip(
        recent["form"],
        recent["accessionNumber"],
        recent["filingDate"],
        recent["reportDate"],
        recent["primaryDocument"],
        strict=True,
    )
    filings = [
        FilingSummary(
            accession_number=accession,
            form_type=form,
            filing_date=date.fromisoformat(filed),
            period_end=date.fromisoformat(period) if period else None,
            source_url=DOCUMENT_URL.format(
                cik=cik, accession=accession.replace("-", ""), document=document
            ),
        )
        for form, accession, filed, period, document in columns
        # Amended reports (10-K/A) are left out on purpose, and so are very old
        # paper filings, which have no document to download.
        if form in FORM_TYPES and document
    ]
    return CompanySubmissions(
        cik=cik,
        name=payload["name"],
        tickers=[ticker.upper() for ticker in payload["tickers"]],
        filings=filings,
    )
