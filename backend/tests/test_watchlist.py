"""The watchlist: adding a company, removing it, and the list with the newest report of each."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any
from urllib.parse import quote

import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, update
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import SessionLocal, engine
from app.models import Company, Filing, User, UserSession, WatchedCompany
from tests.fake_sec import FakeSec
from tests.test_account import (
    SIGN_IN_ENDED,
    bearer,
    count,
    delete_account,
    new_user,
    sign_in,
    wait_until_somebody_waits_for_a_lock,
)
from tests.test_account_limits import all_at_once

APPLE = 320193
MICROSOFT = 789019
TESLA = 1318605

UNKNOWN_COMPANY = "Footnote does not know this company."
LIST_IS_FULL = "You can watch at most 50 companies. Stop watching one to add another."

ROUTES = [
    ("GET", "/watchlist"),
    ("PUT", f"/watchlist/{APPLE}"),
    ("DELETE", f"/watchlist/{APPLE}"),
    ("PUT", "/watchlist/abc"),
    ("DELETE", "/watchlist/abc"),
]


@pytest.fixture(autouse=True)
def never_asks_the_sec(sec: FakeSec) -> Iterator[None]:
    """The watchlist shows what Footnote knows already. No test here may reach the SEC.

    The companies below were never looked up, so code that refreshes them would ask at once.
    """
    yield
    assert sec.requests == []


def add_company(
    db: Session, cik: int, name: str = "Example Corp", tickers: tuple[str, ...] = ("EXMP",)
) -> int:
    """Store a company as if somebody had searched for it before. Returns its id."""
    company = Company(cik=cik, name=name, tickers=list(tickers))
    db.add(company)
    db.commit()
    return company.id


def add_filing(db: Session, company_id: int, form_type: str, filing_date: date) -> None:
    number = count(db, Filing)
    db.add(
        Filing(
            company_id=company_id,
            accession_number=f"0000000000-26-{number:06}",
            form_type=form_type,
            filing_date=filing_date,
            source_url="https://www.sec.gov/example.htm",
        )
    )
    db.commit()


def already_watching(db: Session, companies: int) -> None:
    """Give the only reader there is this many companies, with the CIKs 1, 2, 3 and so on."""
    user_id = db.scalars(select(User.id)).one()
    for number in range(1, companies + 1):
        company = Company(cik=number, name=f"Company {number}", tickers=[f"C{number}"])
        db.add(company)
        db.flush()
        db.add(WatchedCompany(user_id=user_id, company_id=company.id))
    db.commit()


def watch(client: TestClient, token: str, cik: int | str) -> httpx2.Response:
    return client.put(f"/watchlist/{quote(str(cik), safe='')}", headers=bearer(token))


def stop_watching(client: TestClient, token: str, cik: int | str) -> httpx2.Response:
    return client.delete(f"/watchlist/{quote(str(cik), safe='')}", headers=bearer(token))


def watchlist(client: TestClient, token: str) -> list[dict[str, Any]]:
    response = client.get("/watchlist", headers=bearer(token))
    assert response.status_code == 200
    companies: list[dict[str, Any]] = response.json()
    return companies


def watched_ciks(client: TestClient, token: str) -> list[int]:
    return [company["cik"] for company in watchlist(client, token)]


# --- The list -----------------------------------------------------------------------


def test_a_watched_company_is_shown_with_its_newest_report(client: TestClient, db: Session) -> None:
    token = new_user(client)
    united = add_company(db, 100517, "United Airlines Holdings, Inc.", ("UAL",))
    add_filing(db, united, "10-Q", date(2026, 10, 16))

    response = watch(client, token, 100517)

    assert response.status_code == 204
    assert response.content == b""
    [shown] = watchlist(client, token)
    added_at = datetime.fromisoformat(shown.pop("added_at"))
    assert added_at == db.scalar(select(WatchedCompany.added_at))
    assert shown == {
        "cik": 100517,
        "name": "United Airlines Holdings, Inc.",
        "tickers": ["UAL"],
        "latest_filing": {"form_type": "10-Q", "filing_date": "2026-10-16"},
    }


def test_a_reader_who_watches_nothing_gets_an_empty_list(client: TestClient, db: Session) -> None:
    add_company(db, APPLE)

    assert watchlist(client, new_user(client)) == []


def test_companies_are_in_order_of_the_name_as_it_is_shown_whatever_its_capitals(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)
    names = ["ZOETIS INC", "eBay Inc.", "ABBOTT LABORATORIES", "Costco Corp", "COSTCO CORP /NEW"]
    # Stored with the highest number first, so that the right order is not there by chance.
    for cik in range(len(names), 0, -1):
        add_company(db, cik, names[cik - 1])
        watch(client, token, cik)

    # Two companies can be shown under one name. They are then in order of their numbers.
    assert [(company["name"], company["cik"]) for company in watchlist(client, token)] == [
        ("Abbott Laboratories", 3),
        ("Costco Corp", 4),
        ("Costco Corp", 5),
        ("eBay Inc.", 2),
        ("Zoetis Inc", 1),
    ]


def test_the_newest_of_several_reports_is_the_one_shown(client: TestClient, db: Session) -> None:
    token = new_user(client)
    apple = add_company(db, APPLE, "Apple Inc.")
    microsoft = add_company(db, MICROSOFT, "Microsoft Corp")
    add_company(db, TESLA, "Tesla, Inc.")
    add_filing(db, apple, "10-K", date(2025, 10, 31))
    add_filing(db, apple, "10-Q", date(2026, 7, 31))
    add_filing(db, apple, "10-Q", date(2026, 5, 1))
    # Two on one day: the one stored last counts.
    add_filing(db, microsoft, "10-Q", date(2026, 7, 30))
    add_filing(db, microsoft, "10-K", date(2026, 7, 30))
    for cik in (APPLE, MICROSOFT, TESLA):
        watch(client, token, cik)

    newest = {company["cik"]: company["latest_filing"] for company in watchlist(client, token)}

    assert newest == {
        APPLE: {"form_type": "10-Q", "filing_date": "2026-07-31"},
        MICROSOFT: {"form_type": "10-K", "filing_date": "2026-07-30"},
        TESLA: None,
    }


def test_a_company_without_a_ticker_is_listed_like_any_other(
    client: TestClient, db: Session
) -> None:
    # The SEC can take the ticker away from a company, for example when it is bought.
    token = new_user(client)
    add_company(db, APPLE, tickers=())
    add_company(db, MICROSOFT, tickers=("GOOG", "GOOGL"))
    for cik in (APPLE, MICROSOFT):
        watch(client, token, cik)

    assert [company["tickers"] for company in watchlist(client, token)] == [[], ["GOOG", "GOOGL"]]


@contextmanager
def statements_sent() -> Iterator[list[str]]:
    """Every SQL statement the app sends while this is open."""
    sent: list[str] = []

    def note(connection: object, cursor: object, statement: str, *rest: object) -> None:
        sent.append(statement)

    event.listen(engine, "before_cursor_execute", note)
    try:
        yield sent
    finally:
        event.remove(engine, "before_cursor_execute", note)


def test_a_long_list_takes_no_more_queries_than_a_short_one(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)
    already_watching(db, 20)
    with statements_sent() as for_twenty:
        assert len(watchlist(client, token)) == 20
    for number in range(2, 21):
        stop_watching(client, token, number)
    with statements_sent() as for_one:
        assert len(watchlist(client, token)) == 1

    assert for_twenty == for_one
    # The text of a filing is megabytes, and the list has no use for it.
    assert not any("raw_html" in statement for statement in for_twenty)


# --- Adding and removing ----------------------------------------------------------------


def test_watching_a_company_twice_changes_nothing(client: TestClient, db: Session) -> None:
    token = new_user(client)
    add_company(db, APPLE)
    watch(client, token, APPLE)
    before = watchlist(client, token)

    response = watch(client, token, APPLE)

    assert response.status_code == 204
    assert watchlist(client, token) == before
    assert count(db, WatchedCompany) == 1


def test_a_company_that_is_no_longer_watched_is_gone_from_the_list(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)
    for cik in (APPLE, MICROSOFT):
        add_company(db, cik)
        watch(client, token, cik)

    first, again = stop_watching(client, token, APPLE), stop_watching(client, token, APPLE)

    assert (first.status_code, first.content) == (204, b"")
    assert (again.status_code, again.content) == (204, b"")
    assert watched_ciks(client, token) == [MICROSOFT]
    assert count(db, Company) == 2


def test_a_company_footnote_does_not_know_cannot_be_watched_but_removing_it_is_fine(
    client: TestClient,
) -> None:
    token = new_user(client)

    added, removed = watch(client, token, APPLE), stop_watching(client, token, APPLE)

    assert added.status_code == 404
    assert added.json() == {"detail": UNKNOWN_COMPANY}
    assert removed.status_code == 204


@pytest.mark.parametrize(
    "cik",
    [
        "abc",
        "0",
        "-1",
        "+1",
        " 1",
        "1 ",
        "1\n",
        "1\x00",
        "1.0",
        "1e0",
        "0x1",
        "1_0",  # Python reads this as 10
        "\uff11\uff12\uff13",  # 123 in full-width digits, which Python reads as 123
        "\u0661",  # an Arabic one
        "\u00b2",  # a small raised two: a digit to Python, but not a number
        "2147483647",  # the largest number the column can hold
        "2147483648",
        "9" * 30,
        "9" * 5000,  # more digits than Python agrees to read
    ],
)
def test_whatever_is_not_the_number_of_a_company_is_one_that_footnote_does_not_know(
    client: TestClient, db: Session, cik: str
) -> None:
    token = new_user(client)
    for known in (1, 10, 123):
        add_company(db, known)

    added = watch(client, token, cik)

    assert added.status_code == 404
    assert added.json() == {"detail": UNKNOWN_COMPANY}
    assert watchlist(client, token) == []

    for known in (1, 10, 123):
        watch(client, token, known)
    assert stop_watching(client, token, cik).status_code == 204
    assert watched_ciks(client, token) == [1, 10, 123]


def test_a_cik_may_be_written_with_ten_digits_as_the_sec_does(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)
    add_company(db, APPLE)

    assert watch(client, token, "0000320193").status_code == 204
    assert watched_ciks(client, token) == [APPLE]
    assert stop_watching(client, token, "0000320193").status_code == 204
    assert watched_ciks(client, token) == []


# --- At most fifty ----------------------------------------------------------------------


def test_the_51st_company_is_refused_until_there_is_a_place_again(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)
    already_watching(db, 49)
    for cik in (APPLE, MICROSOFT):
        add_company(db, cik)

    assert watch(client, token, APPLE).status_code == 204  # the 50th
    full = watchlist(client, token)

    refused = watch(client, token, MICROSOFT)
    assert refused.status_code == 409
    assert refused.json() == {"detail": LIST_IS_FULL}
    assert watch(client, token, APPLE).status_code == 204  # one of the 50, so nothing is added
    assert watch(client, token, TESLA).status_code == 404  # unknown, which no place would help
    assert watchlist(client, token) == full

    stop_watching(client, token, 1)
    assert watch(client, token, MICROSOFT).status_code == 204
    assert MICROSOFT in watched_ciks(client, token)
    assert count(db, WatchedCompany) == 50


def test_the_companies_of_other_readers_do_not_count(client: TestClient, db: Session) -> None:
    new_user(client, "ann")
    already_watching(db, 50)
    ben = new_user(client, "ben")

    assert watch(client, ben, 1).status_code == 204
    assert watched_ciks(client, ben) == [1]


def test_of_many_requests_at_once_only_one_gets_the_last_place(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)
    already_watching(db, 49)
    for number in range(10):
        add_company(db, 1000 + number)

    answers = all_at_once(10, lambda number: watch(client, token, 1000 + number))

    assert sorted(response.status_code for response in answers) == [204] + [409] * 9
    assert count(db, WatchedCompany) == 50


def test_a_request_waits_for_one_that_is_just_taking_the_last_place(
    client: TestClient, db: Session
) -> None:
    # The same as above, but with the order of events fixed, so it cannot pass by luck.
    token = new_user(client)
    already_watching(db, 49)
    microsoft = add_company(db, MICROSOFT)
    add_company(db, APPLE)

    # `other` is somebody else's connection. Its changes are not saved until it commits.
    with SessionLocal() as other, ThreadPoolExecutor(1) as threads:
        user_id = other.scalars(select(User.id).with_for_update()).one()
        other.add(WatchedCompany(user_id=user_id, company_id=microsoft))
        other.flush()
        response = threads.submit(watch, client, token, APPLE)
        wait_until_somebody_waits_for_a_lock()
        other.commit()

        assert response.result(timeout=10).status_code == 409
    assert count(db, WatchedCompany) == 50


# --- Whose list it is ----------------------------------------------------------------------


def test_nothing_one_reader_does_shows_in_the_list_of_another(
    client: TestClient, db: Session
) -> None:
    for cik in (APPLE, MICROSOFT, TESLA):
        add_company(db, cik)
    ann, ben = new_user(client, "ann"), new_user(client, "ben")
    for cik in (APPLE, MICROSOFT):
        watch(client, ann, cik)
    before = watchlist(client, ann)

    assert watchlist(client, ben) == []

    for cik in (APPLE, TESLA):
        assert watch(client, ben, cik).status_code == 204
    assert watched_ciks(client, ben) == [APPLE, TESLA]
    assert watchlist(client, ann) == before

    # Ann watches both of these, Ben only the first.
    for cik in (APPLE, MICROSOFT):
        assert stop_watching(client, ben, cik).status_code == 204
    assert watched_ciks(client, ben) == [TESLA]
    assert watchlist(client, ann) == before


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_without_a_good_token_nothing_is_shown_or_changed(
    client: TestClient, db: Session, method: str, path: str
) -> None:
    for cik in (APPLE, MICROSOFT):
        add_company(db, cik)
    expired = new_user(client)
    signed_out = sign_in(client).json()["token"]
    client.delete("/session", headers=bearer(signed_out))
    good = sign_in(client).json()["token"]
    # Expired last, because the next sign-in would delete the row. It must not work even so.
    oldest = select(func.min(UserSession.id)).scalar_subquery()
    db.execute(update(UserSession).where(UserSession.id == oldest).values(expires_at=func.now()))
    db.commit()
    # For PUT the list must not get Apple, and for DELETE it must not lose it.
    if method == "DELETE":
        watch(client, good, APPLE)
    before = watchlist(client, good)

    for headers in ({}, bearer("made-up"), bearer(expired), bearer(signed_out)):
        response = client.request(method, path, headers=headers)

        assert response.status_code == 401
        assert response.json() == {"detail": SIGN_IN_ENDED}
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert response.headers["Cache-Control"] == "no-store"
    assert watchlist(client, good) == before


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_on_a_server_without_accounts_there_is_no_watchlist(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    token = new_user(client)

    with monkeypatch.context() as turned_off:
        turned_off.setattr(get_settings(), "accounts_enabled", False)
        without_accounts = [
            client.request(method, path, headers=headers) for headers in ({}, bearer(token))
        ]
    monkeypatch.setenv("IP_HASH_KEY", "")
    monkeypatch.setattr(get_settings(), "ip_hash_key", Settings(_env_file=None).ip_hash_key)
    without_the_key = client.request(method, path, headers=bearer(token))

    for response in without_accounts:
        assert response.status_code == 503
        assert response.json() == {"detail": "Accounts are turned off on this server."}
        assert response.headers["Cache-Control"] == "no-store"
    assert without_the_key.status_code == 503
    assert "IP_HASH_KEY is missing" in without_the_key.json()["detail"]
    assert without_the_key.headers["Cache-Control"] == "no-store"


def test_no_answer_about_a_watchlist_may_be_kept_by_a_browser_or_a_proxy(
    client: TestClient, db: Session
) -> None:
    # The answers 401 and 503 are checked in the two tests above.
    token = new_user(client)
    already_watching(db, 49)
    for cik in (APPLE, MICROSOFT):
        add_company(db, cik)

    answers = [
        (204, watch(client, token, APPLE)),
        (204, watch(client, token, APPLE)),
        (409, watch(client, token, MICROSOFT)),
        (404, watch(client, token, TESLA)),
        (404, watch(client, token, "abc")),
        (200, client.get("/watchlist", headers=bearer(token))),
        (204, stop_watching(client, token, APPLE)),
        (204, stop_watching(client, token, "abc")),
    ]

    for expected, response in answers:
        assert response.status_code == expected
        assert response.headers["Cache-Control"] == "no-store"


# --- While the account is being deleted -----------------------------------------------------


def test_adding_a_company_to_an_account_that_is_being_deleted_ends_the_sign_in(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)
    add_company(db, APPLE)

    with SessionLocal() as other, ThreadPoolExecutor(1) as threads:
        other.delete(other.scalars(select(User).with_for_update()).one())
        other.flush()
        # The sign-in still looks good to this request: the deletion is not saved yet.
        response = threads.submit(watch, client, token, APPLE)
        wait_until_somebody_waits_for_a_lock()
        other.commit()

        refused = response.result(timeout=10)
    assert refused.status_code == 401
    assert refused.json() == {"detail": SIGN_IN_ENDED}
    assert refused.headers["Cache-Control"] == "no-store"
    assert count(db, WatchedCompany) == 0
    assert count(db, Company) == 1


def test_deleting_an_account_takes_along_a_company_that_was_being_added(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)
    apple = add_company(db, APPLE)

    with SessionLocal() as other, ThreadPoolExecutor(1) as threads:
        user_id = other.scalars(select(User.id).with_for_update()).one()
        other.add(WatchedCompany(user_id=user_id, company_id=apple))
        other.flush()
        response = threads.submit(delete_account, client, token)
        wait_until_somebody_waits_for_a_lock()
        other.commit()

        assert response.result(timeout=10).status_code == 204
    assert count(db, WatchedCompany) == 0
    assert count(db, Company) == 1
