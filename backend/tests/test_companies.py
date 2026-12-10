"""GET /companies/{ticker}: resolve a ticker and list the company's recent reports."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import Company, Filing
from tests.fake_sec import FakeSec, filing_row

APPLE_10Q = filing_row(
    "10-Q", "0000320193-25-000008", "2025-01-31", "2024-12-28", "aapl-20241228.htm"
)
APPLE_8K = filing_row("8-K", "0000320193-25-000002", "2025-01-30")
APPLE_10K = filing_row(
    "10-K", "0000320193-24-000123", "2024-11-01", "2024-09-28", "aapl-20240928.htm"
)


def add_apple(sec: FakeSec) -> None:
    sec.add_company("AAPL", 320193, "Apple Inc.", [APPLE_10Q, APPLE_8K, APPLE_10K])


def test_lists_annual_and_quarterly_reports_newest_first(client: TestClient, sec: FakeSec) -> None:
    add_apple(sec)

    response = client.get("/companies/AAPL")

    assert response.status_code == 200
    body = response.json()
    assert body["cik"] == 320193
    assert body["name"] == "Apple Inc."
    assert body["tickers"] == ["AAPL"]
    assert [filing["form_type"] for filing in body["filings"]] == ["10-Q", "10-K"]
    newest = body["filings"][0]
    assert isinstance(newest.pop("id"), int)
    assert newest == {
        "accession_number": "0000320193-25-000008",
        "form_type": "10-Q",
        "filing_date": "2025-01-31",
        "period_end": "2024-12-28",
        "source_url": (
            "https://www.sec.gov/Archives/edgar/data/320193/000032019325000008/aapl-20241228.htm"
        ),
        "status": "listed",
    }


def test_unknown_ticker_is_a_404_that_names_the_ticker(client: TestClient, sec: FakeSec) -> None:
    add_apple(sec)

    response = client.get("/companies/ZZZZ")

    assert response.status_code == 404
    assert response.json() == {"detail": "No company found for ticker ZZZZ."}


def test_ticker_matches_whatever_its_case_or_share_class_separator(
    client: TestClient, sec: FakeSec
) -> None:
    # The SEC writes Berkshire's class B shares as BRK-B; people often type brk.b.
    sec.add_company(
        "BRK-B",
        1067983,
        "BERKSHIRE HATHAWAY INC",
        [filing_row("10-K", "0001067983-25-000010", "2025-02-24", "2024-12-31")],
    )

    response = client.get("/companies/brk.b")

    assert response.status_code == 200
    assert response.json()["name"] == "Berkshire Hathaway Inc"


def test_a_malformed_ticker_is_rejected_without_calling_the_sec(
    client: TestClient, sec: FakeSec
) -> None:
    response = client.get("/companies/NOT A TICKER!")

    assert response.status_code == 422
    assert sec.requests == []


def test_a_second_search_is_answered_from_the_database(client: TestClient, sec: FakeSec) -> None:
    add_apple(sec)

    first = client.get("/companies/AAPL")
    requests_after_first = len(sec.requests)
    second = client.get("/companies/aapl")

    assert second.json() == first.json()
    assert len(sec.requests) == requests_after_first


def test_filing_list_is_refreshed_after_a_day_without_duplicates(
    client: TestClient, sec: FakeSec, db: Session
) -> None:
    add_apple(sec)
    before = client.get("/companies/AAPL").json()

    # A day later the company has filed one more quarterly report.
    yesterday = datetime.now(UTC) - timedelta(hours=25)
    db.execute(update(Company).values(filings_synced_at=yesterday))
    db.commit()
    newer_10q = filing_row("10-Q", "0000320193-25-000057", "2025-05-02", "2025-03-29")
    sec.add_company("AAPL", 320193, "Apple Inc.", [newer_10q, APPLE_10Q, APPLE_8K, APPLE_10K])

    after = client.get("/companies/AAPL").json()

    assert [filing["filing_date"] for filing in after["filings"]] == [
        "2025-05-02",
        "2025-01-31",
        "2024-11-01",
    ]
    # The filings we already had keep their rows (and ids) instead of being re-created.
    assert after["filings"][1:] == before["filings"]
    assert db.scalar(select(func.count()).select_from(Filing)) == 3


def test_an_older_filing_list_is_served_when_the_sec_is_down(
    client: TestClient, sec: FakeSec, db: Session
) -> None:
    add_apple(sec)
    before = client.get("/companies/AAPL").json()
    yesterday = datetime.now(UTC) - timedelta(hours=25)
    db.execute(update(Company).values(filings_synced_at=yesterday))
    db.commit()
    sec.fail_with_status = 503

    response = client.get("/companies/AAPL")

    assert response.status_code == 200
    assert response.json() == before


def test_at_most_twelve_filings_are_returned(client: TestClient, sec: FakeSec) -> None:
    rows = [
        filing_row("10-Q", f"0000320193-{year}-000001", f"20{year}-05-01")
        for year in range(10, 25)  # fifteen filings, 2010 to 2024
    ]
    sec.add_company("AAPL", 320193, "Apple Inc.", rows)

    filings = client.get("/companies/AAPL").json()["filings"]

    assert len(filings) == 12
    assert filings[0]["filing_date"] == "2024-05-01"
    assert filings[-1]["filing_date"] == "2013-05-01"


def test_an_sec_outage_is_a_502(client: TestClient, sec: FakeSec) -> None:
    sec.fail_with_status = 503

    response = client.get("/companies/AAPL")

    assert response.status_code == 502
    assert response.json() == {"detail": "SEC EDGAR did not answer. Try again in a minute."}


def test_nothing_is_saved_when_the_sec_fails_partway(
    client: TestClient, sec: FakeSec, db: Session
) -> None:
    # The ticker list knows the company, but its filing list is missing (a 404).
    sec.add_company("AAPL", 320193, "Apple Inc.", [])
    sec.pages.clear()

    response = client.get("/companies/AAPL")

    assert response.status_code == 502
    assert db.scalar(select(func.count()).select_from(Company)) == 0


def test_a_missing_contact_email_is_a_503_that_says_what_to_set(client: TestClient) -> None:
    # No fake here: this is the real client, which refuses to start without an email.
    response = client.get("/companies/AAPL")

    assert response.status_code == 503
    assert "SEC_CONTACT_EMAIL" in response.json()["detail"]


def test_ready_companies_lists_only_companies_with_a_filing_ready_to_read(
    client: TestClient, sec: FakeSec, db: Session
) -> None:
    # The home page offers these as places to start, so each one must open at once.
    add_apple(sec)
    sec.add_company(
        "MCD", 63908, "MCDONALDS CORP", [filing_row("10-K", "0000063908-25-000001", "2025-02-20")]
    )
    sec.add_company(
        "ZZZ", 1, "Nothing Ready Inc.", [filing_row("10-K", "0000000001-25-000001", "2025-02-20")]
    )
    for ticker in ("AAPL", "MCD", "ZZZ"):
        client.get(f"/companies/{ticker}")
    db.execute(
        update(Filing)
        .where(Filing.accession_number.in_(["0000320193-24-000123", "0000063908-25-000001"]))
        .values(status="ready")
    )
    db.commit()

    response = client.get("/companies")

    assert response.status_code == 200
    assert response.json() == [
        {"ticker": "AAPL", "name": "Apple Inc."},
        {"ticker": "MCD", "name": "McDonalds Corp"},
    ]


def test_ready_companies_is_empty_before_anything_has_been_read(client: TestClient) -> None:
    response = client.get("/companies")

    assert response.status_code == 200
    assert response.json() == []
