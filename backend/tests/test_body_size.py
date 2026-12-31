"""How large a request may be. Without a limit, a few huge ones fill the server's memory."""

import json
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from app import passwords
from app.body_limit import BodyLimit
from app.config import get_settings
from app.models import Company, Filing, FilingStatus
from tests.fake_sec import FakeSec

JSON = {"Content-Type": "application/json"}
HUGE = json.dumps({"username": "ann", "password": "x" * 1_000_000, "question": "Why?"}).encode()

ACCOUNT_ROUTES = ["/account", "/session", "/account/password", "/account/delete"]
EVERY_ROUTE_THAT_TAKES_A_BODY = [*ACCOUNT_ROUTES, "/filings/1/ask"]


def in_pieces(body: bytes) -> Iterator[bytes]:
    """Sent like this, a request does not say beforehand how large it is."""
    for start in range(0, len(body), 10_000):
        yield body[start : start + 10_000]


def stored_filing(db: Session) -> Filing:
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
    return filing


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
    response = client.post(path, content=in_pieces(HUGE), headers=JSON)

    assert response.status_code == 413


@pytest.mark.parametrize("path", ACCOUNT_ROUTES)
@pytest.mark.parametrize("says_its_size", [True, False])
def test_the_refusal_looks_like_every_other_answer_about_an_account(
    client: TestClient, path: str, says_its_size: bool
) -> None:
    body = HUGE if says_its_size else in_pieces(HUGE)
    response = client.post(path, content=body, headers=JSON)

    assert response.json()["detail"]
    assert response.headers["Cache-Control"] == "no-store"


def test_the_limit_is_64_kb(client: TestClient) -> None:
    at_the_limit = b" " * 64 * 1024

    assert client.post("/session", content=at_the_limit, headers=JSON).status_code == 400
    assert client.post("/session", content=at_the_limit + b" ", headers=JSON).status_code == 413


def test_a_request_that_says_it_is_too_large_reaches_none_of_the_app() -> None:
    reached = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        reached.append(scope["path"])
        await Response()(scope, receive, send)

    client = TestClient(BodyLimit(app, max_body_size=10))

    assert client.post("/too-large", content=b"x" * 11).status_code == 413
    assert client.post("/just-right", content=b"x" * 10).status_code == 200
    assert reached == ["/just-right"]


def test_a_huge_request_to_process_a_filing_does_not_leave_it_stuck(
    client: TestClient, sec: FakeSec, db: Session
) -> None:
    # This route reads no body. It once marked the filing as being processed, and then the
    # refusal kept the processing itself from ever starting.
    filing = stored_filing(db)
    assert filing.status == FilingStatus.LISTED

    response = client.post(f"/filings/{filing.id}/ingest", content=HUGE, headers=JSON)

    assert response.status_code == 413
    db.refresh(filing)
    assert filing.status == FilingStatus.LISTED


def test_the_page_may_read_that_a_request_was_too_large(client: TestClient) -> None:
    # Without this header the browser hides the answer, and the page says the server is down.
    origin = get_settings().cors_origin_list[0]
    response = client.post("/session", content=HUGE, headers={**JSON, "Origin": origin})

    assert response.status_code == 413
    assert response.headers["Access-Control-Allow-Origin"] == origin


def test_a_question_that_is_only_somewhat_too_long_still_gets_the_reason(
    client: TestClient, db: Session
) -> None:
    filing = stored_filing(db)

    response = client.post(f"/filings/{filing.id}/ask", json={"question": "😀" * 5_000})

    assert response.status_code == 400
    assert "at most 500 characters" in response.json()["detail"]
