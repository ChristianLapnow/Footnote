"""Accounts: signing up, in and out, changing the password and deleting the account."""

import json
import re
import time
import traceback
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Literal

import httpx2
import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, func, select, text, update
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

from app import main, passwords
from app.config import Settings, get_settings
from app.db import SessionLocal, engine
from app.main import app
from app.models import AccountAttempt, Base, Company, Filing, SavedAnswer, User, UserSession
from app.routes import account
from app.sessions import delete_expired_sessions, start_session

PASSWORD = "seven quiet walnut trees"
NEW_PASSWORD = "eleven loud copper kettles"

WRONG_SIGN_IN = "The username or password is wrong."
WRONG_PASSWORD = "That password is wrong."
SIGN_IN_ENDED = "Your sign-in has ended. Sign in again."

# Every route about accounts, with a body the page could send.
ROUTES: list[tuple[str, str, dict[str, str] | None]] = [
    ("POST", "/account", {"username": "cleo", "password": PASSWORD}),
    ("POST", "/session", {"username": "ann", "password": PASSWORD}),
    ("DELETE", "/session", None),
    ("GET", "/account", None),
    ("POST", "/account/password", {"password": PASSWORD, "new_password": NEW_PASSWORD}),
    ("POST", "/account/delete", {"password": PASSWORD}),
]
PRIVATE_ROUTES = ROUTES[2:]


def sign_up(client: TestClient, username: str = "ann", password: str = PASSWORD) -> httpx2.Response:
    return client.post("/account", json={"username": username, "password": password})


def sign_in(client: TestClient, username: str = "ann", password: str = PASSWORD) -> httpx2.Response:
    return client.post("/session", json={"username": username, "password": password})


def sign_in_with_token(client: TestClient, token: str) -> httpx2.Response:
    """Sign in, for tests that try several requests in turn. It does not need the token."""
    return sign_in(client)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def new_user(client: TestClient, username: str = "ann") -> str:
    """Sign somebody up and return their token."""
    response = sign_up(client, username)
    assert response.status_code == 201
    token: str = response.json()["token"]
    return token


def change_password(
    client: TestClient, token: str, password: str = PASSWORD, new_password: str = NEW_PASSWORD
) -> httpx2.Response:
    body = {"password": password, "new_password": new_password}
    return client.post("/account/password", json=body, headers=bearer(token))


def delete_account(client: TestClient, token: str, password: str = PASSWORD) -> httpx2.Response:
    return client.post("/account/delete", json={"password": password}, headers=bearer(token))


def is_signed_in(client: TestClient, token: str) -> bool:
    return client.get("/account", headers=bearer(token)).status_code == 200


def count(db: Session, table: type[Base]) -> int:
    return db.scalar(select(func.count()).select_from(table)) or 0


# --- Signing up -------------------------------------------------------------------


def test_signing_up_makes_an_account_and_signs_in(client: TestClient) -> None:
    response = sign_up(client)

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"username", "token", "expires_at"}
    assert body["username"] == "ann"
    lasts = datetime.fromisoformat(body["expires_at"]) - datetime.now(UTC)
    assert timedelta(hours=23, minutes=59) < lasts <= timedelta(hours=24)
    assert is_signed_in(client, body["token"])


def test_a_username_is_stored_in_lower_case_and_capitals_do_not_matter(
    client: TestClient, db: Session
) -> None:
    assert sign_up(client, "Ann").json()["username"] == "ann"

    assert db.scalars(select(User.username)).all() == ["ann"]
    assert sign_in(client, "ann").status_code == 200
    assert sign_in(client, "ANN").status_code == 200
    assert sign_up(client, "ANN").status_code == 409


def test_spaces_around_a_username_are_ignored(client: TestClient) -> None:
    # Phones and password managers add them.
    assert sign_up(client, " ann ").json()["username"] == "ann"
    assert sign_in(client, "ann ").status_code == 200


@pytest.mark.parametrize(
    "username",
    [
        "",
        "ab",
        "a" * 31,
        "-ann",
        "_ann",
        "ann smith",
        "ann.smith",
        "ann@example.com",
        "ann\x00",
        "\u00e4nn",
        "\u0430nn",  # the first letter is Cyrillic
        "\uff41\uff4e\uff4e",  # wide letters, as used beside Chinese characters
        "\u212aate",  # the sign for kelvin, whose lower case is an ordinary k
    ],
)
def test_a_username_that_breaks_the_rule_is_refused(client: TestClient, username: str) -> None:
    response = sign_up(client, username)

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "A username is 3 to 30 letters, digits, - or _, and starts with a letter or a digit."
    )


@pytest.mark.parametrize("username", ["ann", "a" * 30, "7of9", "a-b_c", "Kate"])
def test_a_username_that_keeps_the_rule_is_accepted(client: TestClient, username: str) -> None:
    assert sign_up(client, username).status_code == 201


@pytest.mark.parametrize(
    ("password", "sentence"),
    [
        (
            "short",
            "A password needs at least 15 characters. A few unrelated words work well.",
        ),
        ("walnut " * 20, "A password can have at most 128 characters."),
        (
            "hello, this is Ann speaking",
            "A password must not contain the username or the name of this site.",
        ),
        ("passwordpassword", "That password is too easy to guess. Choose another."),
    ],
)
def test_a_password_that_breaks_a_rule_is_refused(
    client: TestClient, db: Session, password: str, sentence: str
) -> None:
    response = sign_up(client, password=password)

    assert response.status_code == 400
    assert response.json()["detail"] == sentence
    assert count(db, User) == 0


def test_a_name_that_is_taken_is_refused_and_the_first_account_keeps_working(
    client: TestClient,
) -> None:
    sign_up(client)

    response = sign_up(client, password=NEW_PASSWORD)

    assert response.status_code == 409
    assert response.json()["detail"] == "That username is taken."
    assert sign_in(client).status_code == 200
    assert sign_in(client, password=NEW_PASSWORD).status_code == 401


def test_a_name_that_was_taken_while_the_password_was_hashed_is_refused_too(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hash_while_somebody_else_signs_up(password: str) -> str:
        monkeypatch.setattr(account, "hash_password", passwords.hash_password)
        assert sign_up(client, password=NEW_PASSWORD).status_code == 201
        return passwords.hash_password(password)

    monkeypatch.setattr(account, "hash_password", hash_while_somebody_else_signs_up)

    response = sign_up(client)

    assert response.status_code == 409
    assert response.json()["detail"] == "That username is taken."
    assert count(db, User) == 1
    assert sign_in(client, password=NEW_PASSWORD).status_code == 200


def test_the_password_and_the_token_are_nowhere_in_the_database(
    client: TestClient, db: Session
) -> None:
    signed_up = sign_up(client).json()
    signed_in = sign_in(client).json()

    [stored] = db.scalars(select(User.password_hash)).all()
    assert stored.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    everything = "".join(
        str(row) for table in Base.metadata.sorted_tables for row in db.execute(select(table))
    )
    assert "ann" in everything
    for secret in (PASSWORD, signed_up["token"], signed_in["token"]):
        assert secret not in everything


@pytest.mark.parametrize(
    "body",
    [
        b'{"username": "ann"}',
        b'{"password": "seven quiet walnut trees"}',
        b'{"username": 7, "password": "seven quiet walnut trees"}',
        b'{"username": "ann", "password": ["seven quiet walnut trees"]}',
        b'["seven quiet walnut trees"]',
        b"seven quiet walnut trees",
        b"",
    ],
)
def test_a_body_that_is_not_two_texts_gets_a_sentence_and_not_its_password_back(
    client: TestClient, body: bytes
) -> None:
    # FastAPI's own answer is a list that repeats what was sent.
    for path in ("/account", "/session"):
        response = client.post(path, content=body, headers={"Content-Type": "application/json"})

        assert response.status_code == 400
        assert isinstance(response.json()["detail"], str)
        assert "walnut" not in response.text


def test_half_of_an_emoji_is_no_reason_to_fail(client: TestClient) -> None:
    # Browsers send one as "\ud83d". It is a character no text in UTF-8 can hold.
    def send(path: str, username: str, password: str) -> int:
        body = json.dumps({"username": username, "password": password})
        headers = {"Content-Type": "application/json"}
        return client.post(path, content=body, headers=headers).status_code

    assert send("/account", "ann\ud83d", PASSWORD) == 400
    assert send("/session", "ann\ud83d", PASSWORD) == 401
    assert send("/account", "ann", PASSWORD + "\ud83d") == 201
    assert send("/session", "ann", PASSWORD + "\ud83d") == 200
    assert send("/session", "ann", PASSWORD) == 401


# --- Signing in and out -------------------------------------------------------------


def test_signing_in_gives_a_token_of_its_own_every_time(client: TestClient) -> None:
    first = new_user(client)

    response = sign_in(client)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"username", "token", "expires_at"}
    assert body["username"] == "ann"
    assert body["token"] != first
    assert is_signed_in(client, first)
    assert is_signed_in(client, body["token"])


class CountingHasher(PasswordHasher):
    """Hashes for real, and notes the settings of every hash it had to check."""

    def __init__(self) -> None:
        super().__init__(time_cost=2, memory_cost=19_456, parallelism=1)
        self.checked: list[str] = []

    def verify(self, hash: str | bytes, password: str | bytes) -> Literal[True]:
        self.checked.append(str(hash).rsplit("$", 2)[0])  # without the salt and the result
        return super().verify(hash, password)


def test_an_unknown_name_and_a_wrong_password_cannot_be_told_apart(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    new_user(client)
    hasher = CountingHasher()
    monkeypatch.setattr(passwords, "hasher", hasher)

    wrong_password = sign_in(client, "ann", "not the right password")
    unknown_name = sign_in(client, "ben", "not the right password")

    assert wrong_password.status_code == unknown_name.status_code == 401
    assert wrong_password.json() == unknown_name.json() == {"detail": WRONG_SIGN_IN}
    # The same work was done for both, so the time it takes tells nothing either.
    assert hasher.checked == ["$argon2id$v=19$m=19456,t=2,p=1"] * 2


@pytest.mark.parametrize("username", ["", "ann\x00", "a" * 10_000, "' OR 1=1 --"])
def test_a_name_nobody_can_have_is_simply_unknown(client: TestClient, username: str) -> None:
    new_user(client)

    response = sign_in(client, username)

    assert response.status_code == 401
    assert response.json()["detail"] == WRONG_SIGN_IN


@pytest.mark.parametrize(("method", "path", "body"), PRIVATE_ROUTES)
def test_without_a_good_token_a_private_route_says_that_the_sign_in_has_ended(
    client: TestClient, db: Session, method: str, path: str, body: dict[str, str] | None
) -> None:
    expired = new_user(client)
    signed_out = sign_in(client).json()["token"]
    client.delete("/session", headers=bearer(signed_out))
    good = sign_in(client).json()["token"]
    # Expired last, because the next sign-in would delete the row. It must not work even so.
    oldest = select(func.min(UserSession.id)).scalar_subquery()
    db.execute(update(UserSession).where(UserSession.id == oldest).values(expires_at=func.now()))
    db.commit()
    assert count(db, UserSession) == 2

    refused = [
        {},
        bearer(""),
        bearer("made-up"),
        bearer("\u00e9\u00e8"),
        bearer(expired),
        bearer(signed_out),
        {"Authorization": f"Basic {good}"},
        {"Authorization": good},
    ]
    for headers in refused:
        encoded = {name: value.encode("latin-1") for name, value in headers.items()}
        response = client.request(method, path, json=body, headers=encoded)

        assert response.status_code == 401
        assert response.json() == {"detail": SIGN_IN_ENDED}
        assert response.headers["WWW-Authenticate"] == "Bearer"
    assert is_signed_in(client, good)


def test_signing_out_ends_this_sign_in_and_no_other(client: TestClient) -> None:
    here = new_user(client)
    elsewhere = sign_in(client).json()["token"]

    response = client.delete("/session", headers=bearer(here))

    assert response.status_code == 204
    assert response.content == b""
    assert not is_signed_in(client, here)
    assert is_signed_in(client, elsewhere)


def test_a_sign_in_lasts_24_hours_and_using_it_does_not_make_it_longer(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)
    ends = db.scalar(select(UserSession.expires_at))
    db.rollback()

    assert is_signed_in(client, token)

    assert db.scalar(select(UserSession.expires_at)) == ends


def test_signing_in_removes_sign_ins_that_have_expired(client: TestClient, db: Session) -> None:
    new_user(client, "ben")
    db.execute(update(UserSession).values(expires_at=func.now()))
    db.commit()
    new_user(client, "ann")

    sign_in(client, "ann")

    assert count(db, UserSession) == 2  # both of them Ann's


def test_a_hash_made_with_older_settings_is_replaced_at_the_next_sign_in(
    client: TestClient, db: Session
) -> None:
    new_user(client)
    older = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)
    db.execute(update(User).values(password_hash=older))
    db.commit()

    assert sign_in(client, password="not the right password").status_code == 401
    assert db.scalar(select(User.password_hash)) == older
    db.rollback()
    assert sign_in(client).status_code == 200

    stored = db.scalar(select(User.password_hash)) or ""
    assert stored.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert sign_in(client).status_code == 200


# --- The account ---------------------------------------------------------------------


def test_the_account_says_who_is_signed_in_and_nothing_more(client: TestClient) -> None:
    token = new_user(client)

    response = client.get("/account", headers=bearer(token))

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"username", "created_at"}
    assert body["username"] == "ann"
    age = datetime.now(UTC) - datetime.fromisoformat(body["created_at"])
    assert timedelta(0) <= age < timedelta(minutes=1)


def test_changing_the_password_ends_every_other_sign_in_and_keeps_this_one(
    client: TestClient,
) -> None:
    elsewhere = new_user(client)
    here = sign_in(client).json()["token"]

    response = change_password(client, here)

    assert response.status_code == 204
    assert is_signed_in(client, here)
    assert not is_signed_in(client, elsewhere)
    assert sign_in(client, password=PASSWORD).status_code == 401
    assert sign_in(client, password=NEW_PASSWORD).status_code == 200


def test_the_password_is_not_changed_without_the_old_one(client: TestClient) -> None:
    elsewhere = new_user(client)
    here = sign_in(client).json()["token"]

    response = change_password(client, here, password="not the right password")

    assert response.status_code == 403
    assert response.json()["detail"] == WRONG_PASSWORD
    assert is_signed_in(client, elsewhere)
    assert sign_in(client, password=PASSWORD).status_code == 200


def test_a_new_password_follows_the_same_rules_as_the_first(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)

    short = change_password(client, token, new_password="short")
    with_name = change_password(client, token, new_password="my name is Ann, hello")

    assert short.status_code == with_name.status_code == 400
    assert "at least 15" in short.json()["detail"]
    assert "must not contain the username" in with_name.json()["detail"]
    assert sign_in(client, password=PASSWORD).status_code == 200


def test_deleting_the_account_needs_the_password(client: TestClient) -> None:
    token = new_user(client)

    response = delete_account(client, token, password="not the right password")

    assert response.status_code == 403
    assert response.json()["detail"] == WRONG_PASSWORD
    assert is_signed_in(client, token)


def everything_stored(db: Session) -> dict[str, list[dict[str, object]]]:
    return {
        table.name: [dict(row) for row in db.execute(select(table)).mappings()]
        for table in Base.metadata.sorted_tables
    }


def test_deleting_an_account_leaves_nothing_about_that_user_in_any_table(
    client: TestClient, db: Session
) -> None:
    company = Company(cik=1234567, name="Example Corp", tickers=["EXMP"])
    db.add(company)
    db.flush()
    filing = Filing(
        company_id=company.id,
        accession_number="0001234567-25-000001",
        form_type="10-K",
        filing_date=date(2025, 2, 1),
        source_url="https://www.sec.gov/example.htm",
    )
    db.add(filing)
    db.commit()
    before = everything_stored(db)
    db.rollback()
    token = new_user(client)
    sign_in(client)
    sign_in(client, password="not the right password")
    assert client.put("/watchlist/1234567", headers=bearer(token)).status_code == 204
    db.add(
        SavedAnswer(
            user_id=db.scalars(select(User.id)).one(),
            filing_id=filing.id,
            question="Did revenue grow?",
            answered=True,
            answer="Yes.",
            citations=[],
            company_name=company.name,
            form_type=filing.form_type,
            filing_date=filing.filing_date,
        )
    )
    db.commit()
    assert all(everything_stored(db)[table] for table in ("watched_companies", "saved_answers"))
    db.rollback()

    response = delete_account(client, token)

    assert response.status_code == 204
    assert not is_signed_in(client, token)
    assert sign_in(client).status_code == 401
    db.execute(delete(AccountAttempt).where(AccountAttempt.kind == "sign_in"))
    left = everything_stored(db)
    # Only the count of the day's new accounts is left, and it does not say whose it was.
    [counted] = left.pop("account_attempts")
    assert counted["name_hash"] is None
    assert counted["address_hash"] is None
    # The company they watched and its filing belong to nobody, and stay as they were.
    assert len(left["companies"]) == len(left["filings"]) == 1
    del before["account_attempts"]
    assert left == before


def test_deleting_an_account_also_forgets_the_wrong_passwords_tried_for_it(
    client: TestClient, db: Session
) -> None:
    token = new_user(client)
    sign_in(client, password="not the right password")
    sign_in(client, "ben", "not the right password")

    delete_account(client, token)

    # Ben's one is left. Which one that is shows in the test for counting by name.
    kinds = db.scalars(select(AccountAttempt.kind).order_by(AccountAttempt.id)).all()
    assert kinds == ["sign_up", "sign_in"]


def test_a_deleted_name_can_be_taken_again_and_gets_an_account_of_its_own(
    client: TestClient,
) -> None:
    old = new_user(client)
    delete_account(client, old)

    new = sign_up(client, password=NEW_PASSWORD).json()["token"]

    assert is_signed_in(client, new)
    assert not is_signed_in(client, old)


def test_nothing_one_reader_does_touches_the_account_of_another(
    client: TestClient, db: Session
) -> None:
    ben = new_user(client, "ben")
    ben_elsewhere = sign_in(client, "ben").json()["token"]
    query = select(User.id, User.username, User.password_hash).where(User.username == "ben")
    before = db.execute(query).one()
    db.rollback()

    ann = new_user(client, "ann")
    assert change_password(client, ann).status_code == 204
    signed_out = sign_in(client, "ann", NEW_PASSWORD).json()["token"]
    assert client.delete("/session", headers=bearer(signed_out)).status_code == 204
    assert delete_account(client, ann, NEW_PASSWORD).status_code == 204

    assert db.execute(query).one() == before
    assert count(db, UserSession) == 2
    for token in (ben, ben_elsewhere):
        assert client.get("/account", headers=bearer(token)).json()["username"] == "ben"


def test_the_password_of_another_reader_does_not_help(client: TestClient) -> None:
    client.post("/account", json={"username": "ben", "password": NEW_PASSWORD})
    ann = new_user(client, "ann")

    assert delete_account(client, ann, NEW_PASSWORD).status_code == 403
    assert change_password(client, ann, NEW_PASSWORD, "a third one, long enough").status_code == 403


# --- Two things at once --------------------------------------------------------------


def right_after_the_next_check(
    monkeypatch: pytest.MonkeyPatch, happens: Callable[[], object]
) -> None:
    """Let something else happen between the next check of a password and what follows it."""

    def verify(stored: str | None, password: str) -> bool:
        monkeypatch.setattr(account, "verify_password", passwords.verify_password)
        was_right = passwords.verify_password(stored, password)
        happens()
        return was_right

    monkeypatch.setattr(account, "verify_password", verify)


def test_a_sign_in_that_overlaps_a_password_change_is_refused(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = new_user(client)
    right_after_the_next_check(
        monkeypatch, lambda: change_password(client, token).raise_for_status()
    )

    response = sign_in(client, password=PASSWORD)

    assert response.status_code == 401
    assert response.json()["detail"] == WRONG_SIGN_IN
    assert count(db, UserSession) == 1  # the one that changed the password
    assert is_signed_in(client, token)


def test_a_sign_in_that_overlaps_the_deletion_of_the_account_is_refused(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = new_user(client)
    right_after_the_next_check(
        monkeypatch, lambda: delete_account(client, token).raise_for_status()
    )

    response = sign_in(client)

    assert response.status_code == 401
    assert response.json()["detail"] == WRONG_SIGN_IN
    assert count(db, UserSession) == 0


def test_of_two_password_changes_at_once_the_first_to_be_saved_counts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    here = new_user(client)
    elsewhere = sign_in(client).json()["token"]
    right_after_the_next_check(
        monkeypatch, lambda: change_password(client, elsewhere).raise_for_status()
    )

    response = change_password(client, here, new_password="a third one, long enough")

    assert response.status_code == 403
    assert response.json()["detail"] == WRONG_PASSWORD
    assert is_signed_in(client, elsewhere)
    assert not is_signed_in(client, here)
    assert sign_in(client, password=NEW_PASSWORD).status_code == 200


def test_a_deletion_that_overlaps_a_password_change_does_not_go_through(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Somebody who knows the old password must not get their deletion in at the last moment.
    here = new_user(client)
    elsewhere = sign_in(client).json()["token"]
    right_after_the_next_check(
        monkeypatch, lambda: change_password(client, here).raise_for_status()
    )

    response = delete_account(client, elsewhere)

    assert response.status_code == 403
    assert is_signed_in(client, here)


@pytest.mark.parametrize("overlapping", [change_password, delete_account])
def test_an_account_that_was_deleted_in_the_meantime_ends_the_sign_in(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    overlapping: Callable[[TestClient, str], httpx2.Response],
) -> None:
    token = new_user(client)
    right_after_the_next_check(
        monkeypatch, lambda: delete_account(client, token).raise_for_status()
    )

    response = overlapping(client, token)

    assert response.status_code == 401
    assert response.json()["detail"] == SIGN_IN_ENDED


@pytest.mark.parametrize("overlapping", [sign_in_with_token, change_password, delete_account])
def test_a_right_password_is_never_called_wrong_when_a_sign_in_renews_its_hash(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    overlapping: Callable[[TestClient, str], httpx2.Response],
) -> None:
    # After the hash settings were made stronger, the first sign-in stores a new hash of the
    # same password. To a request that checked the old one, it looks like another password.
    token = new_user(client)
    older = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)
    db.execute(update(User).values(password_hash=older))
    db.commit()
    right_after_the_next_check(monkeypatch, lambda: sign_in(client).raise_for_status())

    response = overlapping(client, token)

    assert response.status_code == 409
    assert response.json()["detail"] == "This account was changed at the same moment. Try again."
    assert overlapping(client, token).is_success


def wait_until_somebody_waits_for_a_lock() -> None:
    """Return once PostgreSQL reports that a connection is waiting for another one."""
    waiting = text("SELECT count(*) FROM pg_locks WHERE NOT granted")
    deadline = time.monotonic() + 10
    with engine.connect() as connection:
        while not connection.scalar(waiting):
            assert time.monotonic() < deadline, "nobody waited for the lock"
            time.sleep(0.01)


@pytest.mark.parametrize("change", ["password", "deletion"])
def test_a_sign_in_waits_for_a_change_that_is_being_saved_and_is_then_refused(
    client: TestClient, db: Session, change: str
) -> None:
    new_user(client)
    changed_hash = passwords.hash_password(NEW_PASSWORD)

    # `other` is somebody else's connection. Its changes are not saved until it commits.
    with SessionLocal() as other, ThreadPoolExecutor(1) as threads:
        user = other.scalars(select(User).with_for_update()).one()
        if change == "password":
            user.password_hash = changed_hash
        else:
            other.delete(user)
        other.execute(delete(UserSession))
        other.flush()
        # The old password still fits what this sign-in reads: the change is not saved yet.
        response = threads.submit(sign_in, client)
        wait_until_somebody_waits_for_a_lock()
        other.commit()

        assert response.result(timeout=10).status_code == 401
    assert count(db, UserSession) == 0


def test_a_password_change_also_ends_a_sign_in_that_was_being_saved_when_it_came(
    client: TestClient, db: Session
) -> None:
    here = new_user(client)

    with SessionLocal() as other, ThreadPoolExecutor(1) as threads:
        user = other.scalars(select(User).with_for_update()).one()
        elsewhere, _ = start_session(other, user.id)
        other.flush()
        response = threads.submit(change_password, client, here)
        wait_until_somebody_waits_for_a_lock()
        other.commit()

        assert response.result(timeout=10).status_code == 204
    assert is_signed_in(client, here)
    assert not is_signed_in(client, elsewhere)


def test_removing_expired_sign_ins_never_waits_for_somebody_else(
    client: TestClient, db: Session
) -> None:
    # Two sign-ins that wait for each other's rows would both be stuck.
    new_user(client, "ann")
    new_user(client, "ben")
    db.execute(update(UserSession).values(expires_at=func.now()))
    db.commit()

    with SessionLocal() as other:
        other.scalars(select(UserSession).limit(1).with_for_update()).one()
        db.execute(text("SET LOCAL lock_timeout = '1s'"))
        delete_expired_sessions(db)
        db.commit()

    assert count(db, UserSession) == 1


def test_no_database_connection_is_held_while_a_password_is_hashed(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hashing is slow and people wait in line for it. The rest of the site needs the database."""
    held: list[int] = []

    class Watching(PasswordHasher):
        def hash(self, password: str | bytes, *, salt: bytes | None = None) -> str:
            held.append(engine.pool.checkedout())  # type: ignore[attr-defined]
            return super().hash(password, salt=salt)

        def verify(self, hash: str | bytes, password: str | bytes) -> Literal[True]:
            held.append(engine.pool.checkedout())  # type: ignore[attr-defined]
            return super().verify(hash, password)

    monkeypatch.setattr(passwords, "hasher", Watching(2, 19_456, 1))
    token = new_user(client)  # one hash
    older = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)
    db.execute(update(User).values(password_hash=older))
    db.commit()
    assert sign_in(client).status_code == 200  # a check, and a new hash with today's settings
    assert sign_in(client, "nobody").status_code == 401  # a check
    assert change_password(client, token).status_code == 204  # a check and a hash
    assert delete_account(client, token, NEW_PASSWORD).status_code == 204  # a check

    assert held == [0] * 7


# --- What every answer has in common ----------------------------------------------------


@contextmanager
def all_places_taken() -> Iterator[None]:
    """Two passwords are being hashed, and nobody wants to wait."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(passwords, "LONGEST_WAIT_SECONDS", 0.01)
        passwords.places.acquire()
        passwords.places.acquire()
        yield
        passwords.places.release(2)


def test_a_busy_server_says_so(client: TestClient) -> None:
    token = new_user(client)

    with all_places_taken():
        answers = [
            sign_up(client, "ben"),
            sign_in(client),
            change_password(client, token),
            delete_account(client, token),
        ]

    for response in answers:
        assert response.status_code == 503
        assert response.json()["detail"] == "The server is busy. Try again in a moment."
    assert sign_in(client).status_code == 200


def test_no_answer_about_an_account_may_be_kept_by_a_browser_or_a_proxy(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = new_user(client)
    answers = {
        201: sign_up(client, "ben"),
        409: sign_up(client, "ben"),
        400: sign_up(client, password="short"),
        200: client.get("/account", headers=bearer(token)),
        401: client.get("/account"),
        403: delete_account(client, token, "not the right password"),
        204: change_password(client, token),
    }
    malformed = client.post("/session", json={"username": "ann"})
    signed_in = sign_in(client, password=NEW_PASSWORD)
    refused = sign_in(client)
    signed_out = client.delete("/session", headers=bearer(token))
    with all_places_taken():
        busy = sign_in(client)
    monkeypatch.setattr(get_settings(), "max_signups_per_day", 0)
    used_up = sign_up(client, "cleo")
    monkeypatch.setattr(get_settings(), "accounts_enabled", False)
    turned_off = client.get("/account")

    assert {status: response.status_code for status, response in answers.items()} == {
        status: status for status in answers
    }
    others = [malformed, signed_in, refused, signed_out, busy, used_up, turned_off]
    assert [response.status_code for response in others] == [400, 200, 401, 204, 503, 429, 503]
    for response in [*answers.values(), *others]:
        assert response.headers["Cache-Control"] == "no-store"


def test_a_failing_database_does_not_put_a_hash_in_the_log(client: TestClient) -> None:
    # The error names the SQL that failed, normally together with every value in it.
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE sessions RENAME COLUMN expires_at TO gone"))
    try:
        with pytest.raises(ProgrammingError) as failure:
            sign_up(client)
    finally:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE sessions RENAME COLUMN gone TO expires_at"))

    logged = "".join(traceback.format_exception(failure.value))
    assert "INSERT INTO sessions" in logged
    assert not re.search(r"[0-9a-f]{64}", logged)


def test_the_page_may_send_a_token_and_every_method_and_other_sites_may_not(
    client: TestClient,
) -> None:
    def preflight(origin: str, method: str) -> httpx2.Response:
        """What a browser asks before it sends such a request to another address."""
        return client.options(
            "/session",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "authorization",
            },
        )

    for method in ("GET", "POST", "PUT", "DELETE"):
        allowed = preflight("http://localhost:5173", method)
        assert allowed.status_code == 200
        assert allowed.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
        assert method in allowed.headers["Access-Control-Allow-Methods"]
        assert "authorization" in allowed.headers["Access-Control-Allow-Headers"].lower()
        # Cookies are never accepted from another address, and none are used.
        assert "Access-Control-Allow-Credentials" not in allowed.headers

        refused = preflight("https://elsewhere.example", method)
        assert refused.status_code == 400
        assert "Access-Control-Allow-Origin" not in refused.headers


# --- A server without accounts -------------------------------------------------------------


def test_accounts_are_off_unless_they_are_turned_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ACCOUNTS_ENABLED")  # the test setup turns them on; undo that here

    assert Settings(_env_file=None).accounts_enabled is False


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_with_accounts_off_every_route_about_them_says_so(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    body: dict[str, str] | None,
) -> None:
    token = new_user(client)
    monkeypatch.setattr(get_settings(), "accounts_enabled", False)

    for headers in ({}, bearer(token)):
        response = client.request(method, path, json=body, headers=headers)

        assert response.status_code == 503
        assert response.json()["detail"] == "Accounts are turned off on this server."


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_without_the_key_for_the_hashes_accounts_do_not_work(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    body: dict[str, str] | None,
) -> None:
    monkeypatch.setenv("IP_HASH_KEY", "")
    monkeypatch.setattr(get_settings(), "ip_hash_key", Settings(_env_file=None).ip_hash_key)

    response = client.request(method, path, json=body)

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "Accounts are not set up on this server: IP_HASH_KEY is missing."
    )


def test_everything_else_works_with_accounts_off(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "accounts_enabled", False)

    assert client.get("/health").json() == {"status": "ok", "database": "ok", "accounts": "off"}
    assert client.get("/companies").status_code == 200
    assert client.get("/filings/1").status_code == 404
    assert client.post("/filings/1/ask", json={"question": "Why?"}).status_code == 404


# --- When the server starts -----------------------------------------------------------------


def test_starting_the_server_removes_what_has_expired(client: TestClient, db: Session) -> None:
    new_user(client, "ann")
    sign_in(client, "ann", "not the right password")
    db.execute(update(UserSession).values(expires_at=func.now()))
    db.execute(update(AccountAttempt).values(at=datetime.now(UTC) - timedelta(hours=25)))
    db.commit()
    new_user(client, "ben")

    with TestClient(app):
        pass

    assert count(db, UserSession) == 1
    assert count(db, AccountAttempt) == 1
    assert count(db, User) == 2


def test_the_server_starts_without_a_database(monkeypatch: pytest.MonkeyPatch) -> None:
    # Nothing listens on port 1, so every query fails to connect.
    unreachable = create_engine(
        "postgresql+psycopg://nobody:nobody@127.0.0.1:1/nothing",
        connect_args={"connect_timeout": 1},
    )
    monkeypatch.setattr(main, "reset_interrupted_ingests", lambda: None)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=unreachable))

    with TestClient(app) as started:
        assert started.get("/health").status_code == 200
