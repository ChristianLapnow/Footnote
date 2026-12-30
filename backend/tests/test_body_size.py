"""How large a request may be. Without a limit, a few huge ones fill the server's memory."""

import json
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import passwords
from app.config import get_settings
from app.models import Company, Filing

JSON = {"Content-Type": "application/json"}
HUGE = json.dumps({"username": "ann", "password": "x" * 1_000_000, "question": "Why?"}).encode()

EVERY_ROUTE_THAT_TAKES_A_BODY = [
    "/account",
    "/session",
    "/account/password",
    "/account/delete",
    "/filings/1/ask",
]


@pytest.fixture(autouse=True)
def no_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object) -> None:
        raise AssertionError("a request that is too large got as far as the password")

    monkeypatch.setattr(passwords, "normalised", refuse)


@pytest.mark.parametrize("path", EVERY_ROUTE_THAT_TAKES_A_BODY)
def test_a_huge_request_is_refused(client: TestClient, path: str) -> None:
    response = client.post(path, content=HUGE, headers=JSON)

    assert response.status_code == 413


@pytest.mark.parametrize("path", EVERY_ROUTE_THAT_TAKES_A_BODY)
def test_a_huge_request_that_does_not_say_its_size_is_refused_too(
    client: TestClient, path: str
) -> None:
    def in_pieces() -> Iterator[bytes]:
        for start in range(0, len(HUGE), 10_000):
            yield HUGE[start : start + 10_000]

    response = client.post(path, content=in_pieces(), headers=JSON)

    assert response.status_code == 413


def test_the_page_may_read_that_a_request_was_too_large(client: TestClient) -> None:
    # Without this header the browser hides the answer, and the page says the server is down.
    origin = get_settings().cors_origin_list[0]
    response = client.post("/session", content=HUGE, headers={**JSON, "Origin": origin})

    assert response.status_code == 413
    assert response.headers["Access-Control-Allow-Origin"] == origin


def test_a_question_that_is_only_somewhat_too_long_still_gets_the_reason(
    client: TestClient, db: Session
) -> None:
    company = Company(cik=1, name="Acme Corp")
    db.add(company)
    db.flush()
    filing = Filing(
        company_id=company.id,
        accession_number="0000000001-26-000001",
        form_type="10-K",
        filing_date=date(2026, 2, 20),
        source_url="https://www.sec.gov/acme.htm",
    )
    db.add(filing)
    db.commit()

    response = client.post(f"/filings/{filing.id}/ask", json={"question": "😀" * 5_000})

    assert response.status_code == 400
    assert "at most 500 characters" in response.json()["detail"]
