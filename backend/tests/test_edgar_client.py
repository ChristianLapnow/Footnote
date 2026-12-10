"""The EDGAR client: polite requests to the SEC and parsing of what comes back."""

from datetime import date

import httpx2
import pytest

from app.sec.client import (
    TICKERS_URL,
    EdgarClient,
    EdgarNotConfigured,
    EdgarUnavailable,
)
from app.sec.throttle import Throttle
from tests.fake_sec import FakeSec, filing_row
from tests.test_throttle import FakeClock


def test_every_request_names_the_app_and_the_contact_email() -> None:
    sec = FakeSec()
    sec.add_company("AAPL", 320193, "Apple Inc.", [])
    client = sec.client(contact_email="me@example.com")

    client.ticker_to_cik("AAPL")
    client.company_submissions(320193)

    assert [request.headers["User-Agent"] for request in sec.requests] == [
        "Footnote me@example.com",
        "Footnote me@example.com",
    ]


def test_cannot_be_created_without_a_contact_email() -> None:
    with pytest.raises(EdgarNotConfigured, match="SEC_CONTACT_EMAIL"):
        EdgarClient(contact_email="  ", throttle=Throttle(rate=5))


def test_every_request_waits_for_the_throttle() -> None:
    sec = FakeSec()
    sec.add_company("AAPL", 320193, "Apple Inc.", [])
    clock = FakeClock()
    throttle = Throttle(rate=5, clock=clock.time, sleep=clock.sleep)
    client = EdgarClient("me@example.com", throttle, transport=httpx2.MockTransport(sec.handle))

    client.ticker_to_cik("AAPL")
    client.company_submissions(320193)
    client.company_submissions(320193)

    assert clock.sleeps == pytest.approx([0.2, 0.2])


def test_ticker_lookup_ignores_case() -> None:
    sec = FakeSec()
    sec.add_company("AAPL", 320193, "Apple Inc.", [])

    assert sec.client().ticker_to_cik("aapl") == 320193


def test_unknown_ticker_gives_none() -> None:
    sec = FakeSec()
    sec.add_company("AAPL", 320193, "Apple Inc.", [])

    assert sec.client().ticker_to_cik("ZZZZ") is None


def test_ticker_list_is_downloaded_once_and_reused() -> None:
    sec = FakeSec()
    sec.add_company("AAPL", 320193, "Apple Inc.", [])
    sec.add_company("MSFT", 789019, "MICROSOFT CORP", [])
    client = sec.client()

    client.ticker_to_cik("AAPL")
    client.ticker_to_cik("MSFT")
    client.ticker_to_cik("ZZZZ")

    assert [str(request.url) for request in sec.requests] == [TICKERS_URL]


def test_ticker_list_is_downloaded_again_after_a_day() -> None:
    sec = FakeSec()
    sec.add_company("AAPL", 320193, "Apple Inc.", [])
    clock = FakeClock()
    client = EdgarClient(
        "me@example.com",
        Throttle(rate=1000, sleep=lambda seconds: None),
        transport=httpx2.MockTransport(sec.handle),
        clock=clock.time,
    )

    client.ticker_to_cik("AAPL")
    clock.now += 25 * 60 * 60
    client.ticker_to_cik("AAPL")

    assert len(sec.requests) == 2


def test_submissions_are_requested_with_a_ten_digit_cik() -> None:
    sec = FakeSec()
    sec.add_company("AAPL", 320193, "Apple Inc.", [])

    sec.client().company_submissions(320193)

    assert str(sec.requests[0].url) == "https://data.sec.gov/submissions/CIK0000320193.json"


def test_submissions_keep_only_annual_and_quarterly_reports() -> None:
    sec = FakeSec()
    sec.add_company(
        "AAPL",
        320193,
        "Apple Inc.",
        [
            filing_row("8-K", "0000320193-25-000010", "2025-02-10"),
            filing_row("10-Q", "0000320193-25-000008", "2025-01-31", "2024-12-28"),
            filing_row("4", "0000320193-24-000130", "2024-11-15"),
            filing_row("10-K/A", "0000320193-24-000125", "2024-11-05", "2024-09-28"),
            filing_row("10-K", "0000320193-24-000123", "2024-11-01", "2024-09-28"),
        ],
    )

    submissions = sec.client().company_submissions(320193)

    assert submissions.name == "Apple Inc."
    assert submissions.tickers == ["AAPL"]
    assert [filing.form_type for filing in submissions.filings] == ["10-Q", "10-K"]


def test_each_filing_has_its_dates_and_a_link_to_the_document() -> None:
    sec = FakeSec()
    sec.add_company(
        "AAPL",
        320193,
        "Apple Inc.",
        [
            filing_row(
                "10-K", "0000320193-24-000123", "2024-11-01", "2024-09-28", "aapl-20240928.htm"
            )
        ],
    )

    [filing] = sec.client().company_submissions(320193).filings

    assert filing.accession_number == "0000320193-24-000123"
    assert filing.filing_date == date(2024, 11, 1)
    assert filing.period_end == date(2024, 9, 28)
    assert filing.source_url == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm"
    )


def test_a_filing_without_a_period_date_has_none() -> None:
    sec = FakeSec()
    sec.add_company(
        "AAPL", 320193, "Apple Inc.", [filing_row("10-Q", "0000320193-25-000008", "2025-01-31")]
    )

    [filing] = sec.client().company_submissions(320193).filings

    assert filing.period_end is None


def test_a_filing_without_a_document_is_skipped() -> None:
    # Very old filings were submitted on paper and have no document to download.
    sec = FakeSec()
    sec.add_company(
        "AAPL",
        320193,
        "Apple Inc.",
        [filing_row("10-K", "0000320193-94-000001", "1994-12-13", document="")],
    )

    assert sec.client().company_submissions(320193).filings == []


def test_an_error_status_from_the_sec_is_reported_as_unavailable() -> None:
    sec = FakeSec()
    sec.fail_with_status = 503

    with pytest.raises(EdgarUnavailable):
        sec.client().ticker_to_cik("AAPL")


def test_a_network_failure_is_reported_as_unavailable() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    client = EdgarClient(
        "me@example.com", Throttle(rate=1000), transport=httpx2.MockTransport(refuse)
    )

    with pytest.raises(EdgarUnavailable):
        client.ticker_to_cik("AAPL")


def test_a_response_in_an_unexpected_shape_is_reported_as_unavailable() -> None:
    def nonsense(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"unexpected": "shape"})

    client = EdgarClient(
        "me@example.com", Throttle(rate=1000), transport=httpx2.MockTransport(nonsense)
    )

    with pytest.raises(EdgarUnavailable):
        client.company_submissions(320193)


def test_a_filing_document_is_returned_as_text() -> None:
    sec = FakeSec()
    url = "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm"
    sec.add_document(url, "<html><body><p>Annual report</p></body></html>")

    assert sec.client().filing_document(url) == "<html><body><p>Annual report</p></body></html>"


def test_an_older_document_that_is_not_utf8_is_still_read_correctly() -> None:
    # Older filings were saved in the Windows-1252 encoding, where byte 0x97 is a dash.
    def old_document(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=b"<p>Risk Factors \x97 continued</p>")

    client = EdgarClient(
        "me@example.com", Throttle(rate=1000), transport=httpx2.MockTransport(old_document)
    )

    assert client.filing_document("https://www.sec.gov/x.htm") == "<p>Risk Factors — continued</p>"
