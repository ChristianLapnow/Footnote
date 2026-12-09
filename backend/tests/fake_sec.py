"""A stand-in for the SEC's website, so tests never touch the network.

FakeSec answers the same URLs the real site does, using data the test gives
it, and records every request so a test can check what the app asked for.
"""

from typing import Any

import httpx2

from app.sec.client import SUBMISSIONS_URL, TICKERS_URL, EdgarClient
from app.sec.throttle import Throttle


def filing_row(
    form: str,
    accession: str,
    filed: str,
    period: str = "",
    document: str = "report.htm",
) -> dict[str, str]:
    """One filing, as a test wants to describe it."""
    return {
        "form": form,
        "accessionNumber": accession,
        "filingDate": filed,
        "reportDate": period,
        "primaryDocument": document,
    }


class FakeSec:
    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.fail_with_status: int | None = None  # set to e.g. 503 to simulate an outage
        self._tickers: dict[str, dict[str, Any]] = {}
        self.pages: dict[str, httpx2.Response] = {}

    def add_company(self, ticker: str, cik: int, name: str, filings: list[dict[str, str]]) -> None:
        """Register a company, or replace its filing list if it is already known."""
        self._tickers[ticker] = {"cik_str": cik, "ticker": ticker, "title": name}
        # The real API sends one list per column rather than one object per filing.
        columns = ["form", "accessionNumber", "filingDate", "reportDate", "primaryDocument"]
        payload = {
            "name": name,
            "tickers": [ticker],
            "filings": {"recent": {column: [row[column] for row in filings] for column in columns}},
        }
        self.pages[SUBMISSIONS_URL.format(cik=cik)] = httpx2.Response(200, json=payload)

    def add_document(self, url: str, html: str) -> None:
        """Register the text of one filing document."""
        self.pages[url] = httpx2.Response(200, html=html)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.fail_with_status is not None:
            return httpx2.Response(self.fail_with_status)
        url = str(request.url)
        if url == TICKERS_URL:
            numbered = {str(index): row for index, row in enumerate(self._tickers.values())}
            return httpx2.Response(200, json=numbered)
        return self.pages.get(url, httpx2.Response(404))

    def client(self, contact_email: str = "tester@example.com") -> EdgarClient:
        """An EdgarClient wired to this fake, with a throttle that never really sleeps."""
        throttle = Throttle(rate=1000, sleep=lambda seconds: None)
        return EdgarClient(contact_email, throttle, transport=httpx2.MockTransport(self.handle))
