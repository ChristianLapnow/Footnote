"""How many wrong passwords and how many new accounts are allowed."""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import passwords
from app.config import get_settings
from app.models import AccountAttempt, AttemptKind, User
from app.routes import account
from tests.test_account import (
    PASSWORD,
    CountingHasher,
    all_places_taken,
    change_password,
    count,
    delete_account,
    is_signed_in,
    new_user,
    sign_up,
)

HOME = "203.0.113.9"
ELSEWHERE = "198.51.100.4"
WRONG = "not the right password"

TOO_MANY = "Too many wrong passwords. Try again in 15 minutes."
USED_UP = (
    "This site takes at most 20 new accounts a day, and today's are used up. "
    "Reading, asking and comparing work without one."
)


@pytest.fixture(autouse=True)
def behind_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lets a test choose the address a request comes from, as a proxy would write it down."""
    monkeypatch.setattr(get_settings(), "behind_proxy", True)


def sign_in(
    client: TestClient, username: str = "ann", password: str = PASSWORD, address: str = HOME
) -> httpx2.Response:
    return client.post(
        "/session",
        json={"username": username, "password": password},
        headers={"X-Forwarded-For": address},
    )


def try_wrong_passwords(
    client: TestClient, times: int, username: str = "ann", address: str = HOME
) -> None:
    for _ in range(times):
        assert sign_in(client, username, WRONG, address).status_code == 401


def everything_happened_earlier(db: Session, by: timedelta) -> None:
    db.execute(update(AccountAttempt).values(at=AccountAttempt.at - by))
    db.commit()


def wrong_passwords_counted(db: Session) -> int:
    query = select(func.count()).where(AccountAttempt.kind == AttemptKind.SIGN_IN)
    counted = db.scalar(query) or 0
    db.rollback()
    return counted


def all_at_once(times: int, request: Callable[[int], httpx2.Response]) -> list[httpx2.Response]:
    """Send this many requests from as many threads, all starting at the same moment."""
    start = threading.Barrier(times, timeout=10)

    def send(number: int) -> httpx2.Response:
        start.wait()
        return request(number)

    with ThreadPoolExecutor(times) as threads:
        return list(threads.map(send, range(times)))


# --- Wrong passwords -----------------------------------------------------------------


def test_after_ten_wrong_passwords_for_a_name_the_eleventh_is_not_looked_at(
    client: TestClient,
) -> None:
    new_user(client)
    try_wrong_passwords(client, 10)

    for password in (WRONG, PASSWORD):
        response = sign_in(client, password=password)

        assert response.status_code == 429
        assert response.json()["detail"] == TOO_MANY


def test_the_reader_can_still_sign_in_from_another_address(client: TestClient) -> None:
    # Otherwise anybody could lock somebody out by typing their name.
    new_user(client)
    try_wrong_passwords(client, 10)

    assert sign_in(client, address=HOME).status_code == 429
    assert sign_in(client, address=ELSEWHERE).status_code == 200


def test_another_name_can_still_sign_in_from_the_same_address(client: TestClient) -> None:
    new_user(client, "ann")
    new_user(client, "ben")
    try_wrong_passwords(client, 10, "ann")

    assert sign_in(client, "ann").status_code == 429
    assert sign_in(client, "ben").status_code == 200


def test_after_fifty_wrong_passwords_an_address_has_to_wait_whatever_the_name(
    client: TestClient,
) -> None:
    new_user(client)
    for number in range(50):
        try_wrong_passwords(client, 1, f"somebody-{number}")

    refused = sign_in(client)

    assert refused.status_code == 429
    assert refused.json()["detail"] == TOO_MANY
    assert sign_in(client, address=ELSEWHERE).status_code == 200


def test_two_addresses_of_one_ipv6_connection_are_counted_together(client: TestClient) -> None:
    new_user(client)
    for number in range(10):
        try_wrong_passwords(client, 1, address=f"2001:db8:1:2::{number}")

    assert sign_in(client, address="2001:db8:1:2:ffff::1").status_code == 429
    assert sign_in(client, address="2001:db8:1:3::1").status_code == 200


def test_after_fifteen_minutes_it_works_again(client: TestClient, db: Session) -> None:
    new_user(client)
    try_wrong_passwords(client, 10)

    everything_happened_earlier(db, by=timedelta(minutes=14))
    assert sign_in(client).status_code == 429

    everything_happened_earlier(db, by=timedelta(minutes=1))
    assert sign_in(client).status_code == 200


def test_trying_again_while_refused_does_not_make_the_wait_longer(
    client: TestClient, db: Session
) -> None:
    new_user(client)
    try_wrong_passwords(client, 10)

    for _ in range(3):
        assert sign_in(client).status_code == 429

    assert wrong_passwords_counted(db) == 10


def test_somebody_who_is_signed_in_stays_signed_in_while_others_guess(
    client: TestClient,
) -> None:
    token = new_user(client)
    try_wrong_passwords(client, 10)

    assert sign_in(client).status_code == 429
    assert is_signed_in(client, token)


def test_the_right_password_starts_the_count_for_that_name_and_address_again(
    client: TestClient, db: Session
) -> None:
    new_user(client)
    try_wrong_passwords(client, 9)
    try_wrong_passwords(client, 1, "ben")
    try_wrong_passwords(client, 1, address=ELSEWHERE)

    assert sign_in(client).status_code == 200

    assert wrong_passwords_counted(db) == 2  # Ben's, and the one from elsewhere
    try_wrong_passwords(client, 10)
    assert sign_in(client).status_code == 429


def test_a_name_counts_as_the_same_however_it_is_typed(client: TestClient) -> None:
    for username in ("ann", "Ann", " ann", "ANN ", "aNN"):
        try_wrong_passwords(client, 2, username)

    assert sign_in(client, "ann").status_code == 429


def test_an_unknown_name_is_refused_after_ten_as_well(client: TestClient) -> None:
    try_wrong_passwords(client, 10, "nobody")

    response = sign_in(client, "nobody")

    assert response.status_code == 429
    assert response.json()["detail"] == TOO_MANY


def test_wrong_passwords_on_the_account_page_count_too(client: TestClient) -> None:
    # Otherwise somebody with a stolen token could guess the password there.
    token = new_user(client)
    for _ in range(5):
        assert change_password(client, token, WRONG).status_code == 403
        assert delete_account(client, token, WRONG).status_code == 403

    for refused in (change_password(client, token), delete_account(client, token)):
        assert refused.status_code == 429
        assert refused.json()["detail"] == TOO_MANY


def test_the_right_password_on_the_account_page_starts_the_count_again(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)
    for _ in range(9):
        change_password(client, token, WRONG)

    assert change_password(client, token).status_code == 204

    assert wrong_passwords_counted(db) == 0


def test_a_new_password_that_breaks_a_rule_does_not_count_as_a_wrong_one(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)

    assert change_password(client, token, new_password="short").status_code == 400

    assert wrong_passwords_counted(db) == 0


def test_a_busy_server_does_not_count_as_a_wrong_password(client: TestClient, db: Session) -> None:
    token = new_user(client)

    with all_places_taken():
        for _ in range(4):  # 12 requests, and nobody looked at any of the passwords
            assert sign_in(client).status_code == 503
            assert change_password(client, token).status_code == 503
            assert delete_account(client, token).status_code == 503

    assert wrong_passwords_counted(db) == 0
    assert sign_in(client).status_code == 200


def test_a_busy_server_does_not_forget_the_wrong_passwords_before_it(
    client: TestClient, db: Session
) -> None:
    # Otherwise somebody guessing could keep the server busy on purpose and start again at zero.
    new_user(client)
    try_wrong_passwords(client, 3)

    with all_places_taken():
        assert sign_in(client).status_code == 503

    assert wrong_passwords_counted(db) == 3


def test_a_right_password_does_not_count_when_the_server_is_busy_after_it(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def nobody_gets_a_place(password: str) -> str:
        raise passwords.ServerBusy

    token = new_user(client)
    monkeypatch.setattr(account, "hash_password", nobody_gets_a_place)

    assert change_password(client, token).status_code == 503

    assert wrong_passwords_counted(db) == 0


def test_of_many_wrong_passwords_at_the_same_moment_only_ten_are_looked_at(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    new_user(client)
    hasher = CountingHasher()
    monkeypatch.setattr(passwords, "hasher", hasher)

    answers = all_at_once(30, lambda number: sign_in(client, password=f"{WRONG} {number}"))

    assert sorted(answer.status_code for answer in answers) == [401] * 10 + [429] * 20
    assert len(hasher.checked) == 10
    assert wrong_passwords_counted(db) == 10


def test_neither_names_nor_addresses_are_written_down(client: TestClient, db: Session) -> None:
    try_wrong_passwords(client, 1, "ann")

    [row] = db.execute(select(AccountAttempt.__table__)).mappings().all()

    stored = str(dict(row))
    assert "ann" not in stored
    assert HOME not in stored
    assert row["name_hash"] and row["address_hash"]


def test_the_hashes_cannot_be_made_without_the_key(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # There are few enough addresses to hash them all. Only the secret key prevents that.
    try_wrong_passwords(client, 1)
    another_key = type(get_settings().ip_hash_key)("another key")
    monkeypatch.setattr(get_settings(), "ip_hash_key", another_key)
    try_wrong_passwords(client, 1)

    rows = db.execute(select(AccountAttempt.name_hash, AccountAttempt.address_hash)).all()

    assert len(rows) == 2
    assert rows[0].name_hash != rows[1].name_hash
    assert rows[0].address_hash != rows[1].address_hash


def test_attempts_are_deleted_after_a_day(client: TestClient, db: Session) -> None:
    new_user(client)
    try_wrong_passwords(client, 3)
    everything_happened_earlier(db, by=timedelta(hours=23))
    try_wrong_passwords(client, 1)
    assert count(db, AccountAttempt) == 5

    everything_happened_earlier(db, by=timedelta(hours=2))
    try_wrong_passwords(client, 1)

    assert count(db, AccountAttempt) == 2


# --- New accounts ----------------------------------------------------------------------


def twenty_accounts_were_made(db: Session) -> None:
    db.add_all(AccountAttempt(kind=AttemptKind.SIGN_UP) for _ in range(20))
    db.commit()


def test_the_twenty_first_account_of_a_day_is_refused(client: TestClient, db: Session) -> None:
    for number in range(20):
        new_user(client, f"reader-{number}")

    response = sign_up(client, "one-too-many")

    assert response.status_code == 429
    assert response.json()["detail"] == USED_UP
    assert count(db, User) == 20


def test_a_refused_sign_up_costs_no_hashing(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_hashing(password: str) -> str:
        raise AssertionError("a password was hashed for nothing")

    new_user(client, "ann")
    monkeypatch.setattr("app.routes.account.hash_password", no_hashing)

    assert sign_up(client, "ann").status_code == 409
    twenty_accounts_were_made(db)
    assert sign_up(client, "ben").status_code == 429


def test_a_day_later_there_are_new_accounts_again(client: TestClient, db: Session) -> None:
    twenty_accounts_were_made(db)

    everything_happened_earlier(db, by=timedelta(hours=23, minutes=59))
    assert sign_up(client).status_code == 429

    everything_happened_earlier(db, by=timedelta(minutes=1))
    assert sign_up(client).status_code == 201


def test_only_accounts_that_were_really_made_count(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_signups_per_day", 2)
    new_user(client, "ann")

    assert sign_up(client, "ann").status_code == 409
    assert sign_up(client, "b").status_code == 400
    assert sign_up(client, "ben", "short").status_code == 400

    assert sign_up(client, "ben").status_code == 201
    assert sign_up(client, "cleo").status_code == 429


def test_deleting_an_account_does_not_make_room_for_another_that_day(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_signups_per_day", 1)
    token = new_user(client)
    assert delete_account(client, token).status_code == 204

    response = sign_up(client)

    assert response.status_code == 429
    assert "at most 1 new account a day" in response.json()["detail"]


def test_two_people_cannot_both_take_the_last_account_of_the_day(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_signups_per_day", 1)

    answers = all_at_once(6, lambda number: sign_up(client, f"reader-{number}"))

    assert sorted(answer.status_code for answer in answers) == [201] + [429] * 5
    assert count(db, User) == 1


def test_one_click_that_arrives_several_times_makes_one_account(
    client: TestClient, db: Session
) -> None:
    answers = all_at_once(6, lambda _: sign_up(client, "ann"))

    assert sorted(answer.status_code for answer in answers) == [201] + [409] * 5
    assert count(db, User) == 1
    assert count(db, AccountAttempt) == 1


def test_wrong_passwords_do_not_use_up_the_accounts_of_the_day(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_signups_per_day", 1)
    try_wrong_passwords(client, 3)

    assert sign_up(client).status_code == 201


def test_a_sign_up_is_written_down_without_a_name_or_an_address(
    client: TestClient, db: Session
) -> None:
    new_user(client)

    [row] = db.scalars(select(AccountAttempt)).all()

    assert (row.kind, row.name_hash, row.address_hash) == ("sign_up", None, None)
    assert datetime.now(UTC) - row.at < timedelta(minutes=1)
