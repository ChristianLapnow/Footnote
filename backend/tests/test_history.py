"""The question history: what is kept when a signed-in reader asks, and showing and deleting it."""

import json
import logging
import traceback
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from threading import Event
from typing import Any
from urllib.parse import quote

import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, func, make_url, select, text, update
from sqlalchemy.orm import Session

from app.ai import EmbeddingNotConfigured
from app.answering import NOT_FOUND_ANSWER, AnswerError, Draft, Source
from app.asking import OUTLINE_TITLE
from app.config import Settings, get_settings
from app.db import SessionLocal, engine
from app.deps import get_embedder
from app.history import save_answer
from app.main import app
from app.models import (
    EMBEDDING_DIMENSIONS,
    Company,
    Filing,
    Passage,
    Question,
    SavedAnswer,
    Section,
    User,
    UserSession,
)
from app.reprocess import reprocess
from app.routes import ask as ask_route
from tests.conftest import TEST_DATABASE_URL
from tests.fake_sec import FakeSec, filing_row
from tests.test_account import (
    SIGN_IN_ENDED,
    bearer,
    change_password,
    count,
    delete_account,
    everything_stored,
    new_user,
    sign_in,
    wait_until_somebody_waits_for_a_lock,
)
from tests.test_account_limits import all_at_once
from tests.test_ask import ARCHIVE, QUESTION, ScriptedAnswerer, ask, questions_stored, use
from tests.test_ask_outline import ABOUT_RISKS, RISKS, CitesItsLastSource
from tests.test_body_size import HUGE, in_pieces
from tests.test_compare_route import report_with
from tests.test_search import WordEmbedder
from tests.test_watchlist import statements_sent

# Neither is in the filing, so finding one of them somewhere means that it was put there.
ANSWER = "Pelican sales did well, at better prices [1]."
SECRET_QUESTION = "Did my neighbour Marguerite sell her widgets?"

NOT_THERE = "This saved answer does not exist."

ROUTES = [
    ("GET", "/history"),
    ("DELETE", "/history"),
    ("GET", "/history/1"),
    ("DELETE", "/history/1"),
    ("GET", "/history/abc"),
    ("DELETE", "/history/abc"),
]


@pytest.fixture
def filing_ids(client: TestClient, sec: FakeSec) -> list[int]:
    """Two annual reports. The first is ready to read; the second is only listed."""
    app.dependency_overrides[get_embedder] = WordEmbedder
    rows = [
        filing_row("10-K", "0001234567-25-000001", "2025-02-01", "2024-12-31", "exmp.htm"),
        filing_row("10-K", "0001234567-24-000001", "2024-02-01", "2023-12-31", "older.htm"),
    ]
    sec.add_company("EXMP", 1234567, "Example Corp", rows)
    sec.add_document(f"{ARCHIVE}/000123456725000001/exmp.htm", report_with(RISKS))
    ids = [filing["id"] for filing in client.get("/companies/EXMP").json()["filings"]]
    client.post(f"/filings/{ids[0]}/ingest")
    use(ScriptedAnswerer(Draft(answered=True, text=ANSWER)))
    return ids


@pytest.fixture
def filing_id(filing_ids: list[int]) -> int:
    return filing_ids[0]


class Interrupted(ScriptedAnswerer):
    """A model during whose writing something else happens."""

    def __init__(self, happens: Callable[[], object]) -> None:
        super().__init__(Draft(answered=True, text=ANSWER))
        self.happens = happens

    def answer(self, question: str, sources: list[Source]) -> Draft:
        self.happens()
        return super().answer(question, sources)


def history(client: TestClient, token: str) -> list[dict[str, Any]]:
    response = client.get("/history", headers=bearer(token))
    assert response.status_code == 200
    answers: list[dict[str, Any]] = response.json()
    return answers


def open_answer(client: TestClient, token: str, answer_id: int | str) -> httpx2.Response:
    return client.get(f"/history/{quote(str(answer_id), safe='')}", headers=bearer(token))


def delete_answer(client: TestClient, token: str, answer_id: int | str) -> httpx2.Response:
    return client.delete(f"/history/{quote(str(answer_id), safe='')}", headers=bearer(token))


def delete_history(client: TestClient, token: str) -> httpx2.Response:
    return client.delete("/history", headers=bearer(token))


def ask_and_open(
    client: TestClient, token: str, filing_id: int, question: str = QUESTION
) -> dict[str, Any]:
    """Ask a question and return the answer as the history shows it."""
    saved_id = ask(client, filing_id, question, token).json()["saved_id"]
    opened: dict[str, Any] = open_answer(client, token, saved_id).json()
    return opened


def user_id_of(db: Session, username: str = "ann") -> int:
    return db.scalars(select(User.id).where(User.username == username)).one()


def saved_answer(user_id: int, filing_id: int, question: str, **other: Any) -> SavedAnswer:
    details: dict[str, Any] = {"answered": True, "answer": "Yes.", "citations": []} | other
    return SavedAnswer(
        user_id=user_id,
        filing_id=filing_id,
        question=question,
        company_name="Example Corp",
        form_type="10-K",
        filing_date=datetime(2025, 2, 1).date(),
        **details,
    )


def already_saved(db: Session, user_id: int, filing_id: int, answers: int) -> list[int]:
    """Give a reader this many saved answers. Returns their ids, the oldest first."""
    ids = []
    for number in range(1, answers + 1):
        saved = saved_answer(user_id, filing_id, f"Question {number}?")
        db.add(saved)
        db.flush()
        ids.append(saved.id)
    db.commit()
    return ids


def saved_ids(db: Session, user_id: int) -> list[int]:
    db.rollback()  # so that this reads what is stored now
    ids = select(SavedAnswer.id).where(SavedAnswer.user_id == user_id).order_by(SavedAnswer.id)
    return list(db.scalars(ids))


def stored_anywhere(db: Session, words: str) -> bool:
    """Whether these words are in any column of any table."""
    db.rollback()
    return words in str(everything_stored(db))


def tokens_that_do_not_work(client: TestClient, db: Session) -> dict[str, str]:
    """One of each kind. All but the made-up one belonged to Ann, who can still sign in."""
    expired = new_user(client)
    signed_out = sign_in(client).json()["token"]
    client.delete("/session", headers=bearer(signed_out))
    db.execute(update(UserSession).values(expires_at=func.now()))
    db.commit()
    return {"made-up": "made-up", "expired": expired, "signed out": signed_out}


# --- What is kept ---------------------------------------------------------------------


def test_an_answer_is_kept_with_its_sources_and_can_be_opened_later(
    client: TestClient, filing_id: int
) -> None:
    token = new_user(client)

    asked = ask(client, filing_id, token=token)

    assert asked.status_code == 200
    body = asked.json()
    assert body["answer"] == ANSWER
    assert isinstance(body["saved_id"], int)
    assert body["sign_in_ended"] is False

    opened = open_answer(client, token, body["saved_id"])
    assert opened.status_code == 200
    kept = opened.json()
    age = datetime.now(UTC) - datetime.fromisoformat(kept.pop("asked_at"))
    assert timedelta(0) <= age < timedelta(minutes=1)
    assert kept == {
        "id": body["saved_id"],
        "question": QUESTION,
        "answered": True,
        "answer": ANSWER,
        # The filing is as it was, so the links are the ones the answer came with.
        "citations": body["citations"],
        "filing": {
            "id": filing_id,
            "form_type": "10-K",
            "period_end": "2024-12-31",
            "filing_date": "2025-02-01",
            "company_name": "Example Corp",
            "ticker": "EXMP",
        },
    }
    assert len(kept["citations"]) == 1


def test_the_list_has_the_newest_first_and_no_answers_or_sources(
    client: TestClient, filing_id: int
) -> None:
    token = new_user(client)
    for question in ("First?", "Second?", "Third?"):
        ask(client, filing_id, question, token)

    with statements_sent() as statements:
        listed = history(client, token)

    assert [answer["question"] for answer in listed] == ["Third?", "Second?", "First?"]
    opened = open_answer(client, token, listed[0]["id"]).json()
    assert set(opened) - set(listed[0]) == {"answer", "citations"}
    assert listed[0] == {field: opened[field] for field in listed[0]}
    # They are not even read. A hundred answers with their sources are a megabyte.
    assert not any("citations" in statement for statement in statements)


def test_a_reader_who_has_asked_nothing_has_an_empty_history(client: TestClient) -> None:
    assert history(client, new_user(client)) == []


def test_that_a_filing_does_not_answer_a_question_is_kept_too(
    client: TestClient, filing_id: int
) -> None:
    use(ScriptedAnswerer(Draft(answered=False, text="")))
    token = new_user(client)

    kept = ask_and_open(client, token, filing_id)

    assert kept["answered"] is False
    assert kept["answer"] == NOT_FOUND_ANSWER
    assert kept["citations"] == []
    assert history(client, token)[0]["answered"] is False


def test_the_stored_sources_are_copies_without_any_id(
    client: TestClient, filing_id: int, db: Session
) -> None:
    ask(client, filing_id, token=new_user(client))

    [source] = db.scalars(select(SavedAnswer.citations)).one()

    assert set(source) == {"number", "section_item", "section_title", "text", "excerpt"}


def test_what_a_report_does_not_have_is_null(
    client: TestClient, filing_id: int, db: Session
) -> None:
    # Some filings came without the last day of their period, and a company can lose its ticker.
    db.execute(update(Company).values(tickers=[], name="EXAMPLE STEEL CORP /NEW"))
    db.execute(update(Filing).values(period_end=None))
    db.commit()

    filing = ask_and_open(client, new_user(client), filing_id)["filing"]

    assert filing["ticker"] is None
    assert filing["period_end"] is None
    assert filing["company_name"] == "Example Steel Corp"


def test_of_several_tickers_the_first_is_kept_and_later_changes_do_not_reach_an_old_answer(
    client: TestClient, filing_id: int, db: Session
) -> None:
    db.execute(update(Company).values(tickers=["GOOG", "GOOGL"]))
    db.commit()
    token = new_user(client)
    before = ask_and_open(client, token, filing_id)
    assert before["filing"]["ticker"] == "GOOG"

    db.execute(update(Company).values(tickers=["NEW"], name="Another Name Inc."))
    db.commit()

    assert open_answer(client, token, before["id"]).json() == before


def test_a_question_comes_back_as_it_was_sent(client: TestClient, filing_id: int) -> None:
    question = "Is it \"good\" or 'bad'?\n<script>alert(1)</script> 🦩 100% \\ [9] {x} \u202e"
    use(ScriptedAnswerer(Draft(answered=True, text=f"You asked: {question} 🦩\n<b>Yes</b> [1].")))
    token = new_user(client)

    asked = ask(client, filing_id, question, token).json()
    kept = open_answer(client, token, asked["saved_id"]).json()

    assert kept["question"] == asked["question"] == question
    assert kept["answer"] == asked["answer"]
    assert "<b>Yes</b> [1]." in kept["answer"]
    assert history(client, token)[0]["question"] == question


# --- The words of a question, and the questions of the day -------------------------------


def test_the_words_of_a_signed_in_reader_are_only_in_their_history(
    client: TestClient, filing_id: int, db: Session
) -> None:
    token = new_user(client)

    ask(client, filing_id, SECRET_QUESTION, token)

    [asked] = db.scalars(select(Question)).all()
    assert (asked.text, asked.filing_id) == ("", filing_id)
    assert stored_anywhere(db, "Marguerite")

    assert delete_history(client, token).status_code == 204
    assert not stored_anywhere(db, "Marguerite")


def test_without_a_token_a_question_is_stored_as_before_and_belongs_to_nobody(
    client: TestClient, filing_id: int, db: Session
) -> None:
    token = new_user(client)

    body = ask(client, filing_id, SECRET_QUESTION).json()

    assert body["answer"] == ANSWER
    assert (body["saved_id"], body["sign_in_ended"]) == (None, False)
    assert db.scalars(select(Question.text)).all() == [SECRET_QUESTION]
    assert history(client, token) == []
    assert count(db, SavedAnswer) == 0


@pytest.mark.parametrize("kind", ["made-up", "expired", "signed out"])
def test_with_a_token_that_does_not_work_the_answer_comes_and_no_word_is_kept(
    client: TestClient, filing_id: int, db: Session, kind: str
) -> None:
    token = tokens_that_do_not_work(client, db)[kind]

    response = ask(client, filing_id, SECRET_QUESTION, token)

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == ANSWER
    assert (body["saved_id"], body["sign_in_ended"]) == (None, True)
    assert questions_stored(db) == 1
    assert not stored_anywhere(db, "Marguerite")
    assert not stored_anywhere(db, "Pelican")


def test_where_accounts_are_off_a_token_is_ignored(
    client: TestClient, filing_id: int, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = new_user(client)

    with monkeypatch.context() as turned_off:
        turned_off.setattr(get_settings(), "accounts_enabled", False)
        without_accounts = ask(client, filing_id, "Accounts off?", token)
    monkeypatch.setenv("IP_HASH_KEY", "")
    monkeypatch.setattr(get_settings(), "ip_hash_key", Settings(_env_file=None).ip_hash_key)
    without_the_key = ask(client, filing_id, "Key missing?", token)

    for response in (without_accounts, without_the_key):
        assert response.status_code == 200
        assert response.json()["answer"] == ANSWER
        assert response.json()["saved_id"] is None
        assert response.json()["sign_in_ended"] is False
        assert "Cache-Control" not in response.headers
    questions = db.scalars(select(Question.text).order_by(Question.id)).all()
    assert questions == ["Accounts off?", "Key missing?"]
    assert count(db, SavedAnswer) == 0


def test_signed_in_questions_count_and_deleting_the_history_gives_none_back(
    client: TestClient, filing_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_questions_per_day", 2)
    token = new_user(client)
    first = ask(client, filing_id, token=token).json()["saved_id"]
    ask(client, filing_id, token=token)

    assert ask(client, filing_id, token=token).status_code == 429
    delete_answer(client, token, first)
    delete_history(client, token)

    assert ask(client, filing_id, token=token).status_code == 429
    assert ask(client, filing_id).status_code == 429


def test_a_question_that_got_no_answer_is_not_kept(
    client: TestClient, filing_ids: list[int], db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready, listed = filing_ids
    token = new_user(client)

    not_ready = ask(client, listed, SECRET_QUESTION, token)
    use(ScriptedAnswerer(error=AnswerError("Ollama could not be reached.")))
    failed = ask(client, ready, SECRET_QUESTION, token)
    monkeypatch.setattr(get_settings(), "max_questions_per_day", 0)
    used_up = ask(client, ready, SECRET_QUESTION, token)

    assert [r.status_code for r in (not_ready, failed, used_up)] == [409, 502, 429]
    assert failed.json() == {"detail": "Ollama could not be reached."}
    assert history(client, token) == []
    assert questions_stored(db) == 0
    assert not stored_anywhere(db, "Marguerite")


# --- What browsers and proxies may keep ----------------------------------------------------


def every_kind_of_answer_to_asking(
    client: TestClient, filing_ids: list[int], headers: dict[str, str]
) -> list[tuple[int, httpx2.Response]]:
    """The status that is expected, and what came."""
    ready, listed = filing_ids
    as_json = {**headers, "Content-Type": "application/json"}

    def send(filing: int | str, question: str = QUESTION) -> httpx2.Response:
        body = {"question": question}
        return client.post(f"/filings/{filing}/ask", json=body, headers=headers)

    def without_an_embedder() -> None:
        raise EmbeddingNotConfigured("No key.")

    before = dict(app.dependency_overrides)
    answers = [
        (200, send(ready)),
        (404, send(999_999)),
        (400, send(ready, "  ")),
        (409, send(listed)),
        (422, send("abc")),
        (422, client.post(f"/filings/{ready}/ask", json={}, headers=headers)),
        (413, client.post(f"/filings/{ready}/ask", content=in_pieces(HUGE), headers=as_json)),
    ]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(get_settings(), "max_questions_per_day", 0)
        answers.append((429, send(ready)))
    use(ScriptedAnswerer(error=AnswerError("Ollama could not be reached.")))
    answers.append((502, send(ready)))
    app.dependency_overrides[get_embedder] = without_an_embedder
    answers.append((503, send(ready)))
    app.dependency_overrides.update(before)
    return answers


@pytest.mark.parametrize("token_works", [True, False])
def test_no_answer_to_a_question_with_a_token_may_be_kept(
    client: TestClient, filing_ids: list[int], token_works: bool
) -> None:
    token = new_user(client) if token_works else "made-up"

    for expected, response in every_kind_of_answer_to_asking(client, filing_ids, bearer(token)):
        assert response.status_code == expected
        assert response.headers.get("Cache-Control") == "no-store", response.text


def test_the_answers_to_a_question_without_a_token_have_the_headers_they_had(
    client: TestClient, filing_ids: list[int]
) -> None:
    for expected, response in every_kind_of_answer_to_asking(client, filing_ids, {}):
        assert response.status_code == expected
        assert "Cache-Control" not in response.headers


def test_no_answer_about_the_history_may_be_kept(client: TestClient, filing_id: int) -> None:
    # The answers 401 and 503 are checked further down.
    token = new_user(client)
    saved_id = ask(client, filing_id, token=token).json()["saved_id"]

    answers = [
        (200, client.get("/history", headers=bearer(token))),
        (200, open_answer(client, token, saved_id)),
        (404, open_answer(client, token, "abc")),
        (204, delete_answer(client, token, saved_id)),
        (404, delete_answer(client, token, saved_id)),
        (204, delete_history(client, token)),
        (204, delete_history(client, token)),
    ]

    for expected, response in answers:
        assert response.status_code == expected
        assert response.headers["Cache-Control"] == "no-store"


# --- While the model writes ------------------------------------------------------------------


def sign_out(client: TestClient, token: str) -> httpx2.Response:
    return client.delete("/session", headers=bearer(token))


def change_password_elsewhere(client: TestClient, token: str) -> httpx2.Response:
    return change_password(client, sign_in(client).json()["token"])


def end_by_itself(client: TestClient, token: str) -> None:
    with SessionLocal() as other:
        other.execute(update(UserSession).values(expires_at=func.now()))
        other.commit()


@pytest.mark.parametrize(
    "happens", [delete_account, sign_out, change_password_elsewhere, end_by_itself]
)
def test_when_the_sign_in_ends_while_the_model_writes_nothing_is_kept(
    client: TestClient,
    filing_id: int,
    db: Session,
    happens: Callable[[TestClient, str], httpx2.Response | None],
) -> None:
    token = new_user(client)
    done: list[httpx2.Response | None] = []
    use(Interrupted(lambda: done.append(happens(client, token))))

    response = ask(client, filing_id, SECRET_QUESTION, token)

    assert [r.status_code for r in done if r is not None] in ([], [204])
    assert len(done) == 1
    assert response.status_code == 200
    body = response.json()
    assert (body["question"], body["answer"]) == (SECRET_QUESTION, ANSWER)
    assert len(body["citations"]) == 1
    assert (body["saved_id"], body["sign_in_ended"]) == (None, True)
    assert count(db, SavedAnswer) == 0
    assert questions_stored(db) == 1
    assert not stored_anywhere(db, "Marguerite")
    assert not stored_anywhere(db, "Pelican")


def test_a_change_of_password_in_the_same_tab_does_not_stop_the_answer_from_being_kept(
    client: TestClient, filing_id: int
) -> None:
    token = new_user(client)
    use(Interrupted(lambda: change_password(client, token).raise_for_status()))

    body = ask(client, filing_id, token=token).json()

    assert body["sign_in_ended"] is False
    assert [answer["id"] for answer in history(client, token)] == [body["saved_id"]]


def test_an_answer_goes_to_the_reader_who_asked_not_to_who_signed_in_since(
    client: TestClient, filing_id: int
) -> None:
    ann = new_user(client, "ann")
    others: list[str] = []
    use(Interrupted(lambda: others.append(new_user(client, "ben"))))

    saved_id = ask(client, filing_id, token=ann).json()["saved_id"]

    assert [answer["id"] for answer in history(client, ann)] == [saved_id]
    assert history(client, others[0]) == []


# --- When saving goes wrong ---------------------------------------------------------------------


@contextmanager
def refused_by_the_table() -> Iterator[None]:
    """PostgreSQL then explains itself with the whole row: question, answer and sources."""
    with engine.begin() as connection:
        rule = "ALTER TABLE saved_answers ADD CONSTRAINT never CHECK (false)"
        connection.execute(text(rule))
    try:
        yield
    finally:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE saved_answers DROP CONSTRAINT never"))


@contextmanager
def refused_at_the_last_moment() -> Iterator[None]:
    """The row is taken, and then the commit fails, with the question in the message."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE FUNCTION refuse() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                "RAISE EXCEPTION USING MESSAGE = NEW.question || NEW.answer; END $$"
            )
        )
        connection.execute(
            text(
                "CREATE CONSTRAINT TRIGGER refuse AFTER INSERT ON saved_answers "
                "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION refuse()"
            )
        )
    try:
        yield
    finally:
        with engine.begin() as connection:
            connection.execute(text("DROP FUNCTION refuse CASCADE"))


@contextmanager
def without_a_database() -> Iterator[None]:
    """From the moment the model writes, nobody can connect any more."""
    name = make_url(TEST_DATABASE_URL).database
    postgres = make_url(TEST_DATABASE_URL).set(database="postgres")
    server = create_engine(postgres, isolation_level="AUTOCOMMIT")

    def allow_connections(allow: bool) -> None:
        with server.connect() as connection:
            connection.execute(text(f'ALTER DATABASE "{name}" ALLOW_CONNECTIONS {allow}'))

    def take_away() -> None:
        allow_connections(False)
        with server.connect() as connection:
            open_ones = "FROM pg_stat_activity WHERE datname = :name"
            connection.execute(
                text(f"SELECT pg_terminate_backend(pid) {open_ones}"), {"name": name}
            )

    use(Interrupted(take_away))
    try:
        yield
    finally:
        allow_connections(True)
        server.dispose()


@contextmanager
def without_the_filing() -> Iterator[None]:
    def remove_it() -> None:
        with SessionLocal() as other:
            other.execute(delete(Filing))
            other.commit()

    use(Interrupted(remove_it))
    yield


def everything_logged(caplog: pytest.LogCaptureFixture) -> str:
    """The whole log with every traceback in it, whichever part of the program wrote it."""
    parts = [caplog.text]
    for record in caplog.records:
        parts += [record.getMessage(), repr(record.args), record.exc_text or ""]
        if record.exc_info:
            parts += traceback.format_exception(*record.exc_info)
    return "\n".join(parts)


@pytest.mark.parametrize(
    ("added", "trouble", "reason"),
    [
        ("\x00", nullcontext, "DataError"),
        ("\ud83d", nullcontext, "UnicodeEncodeError"),  # half an emoji
        ("", refused_by_the_table, "IntegrityError, SQLSTATE 23514"),
        ("", refused_at_the_last_moment, "SQLSTATE P0001"),
        ("", without_a_database, "OperationalError"),
        ("", without_the_filing, "NoResultFound"),
    ],
)
def test_whatever_goes_wrong_with_saving_the_reader_gets_the_answer_and_the_log_stays_silent_on_it(
    client: TestClient,
    filing_id: int,
    caplog: pytest.LogCaptureFixture,
    added: str,
    trouble: Callable[[], AbstractContextManager[None]],
    reason: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    token = new_user(client, "marguerites-neighbour")
    body = json.dumps({"question": SECRET_QUESTION + added})
    headers = {**bearer(token), "Content-Type": "application/json"}

    with trouble():
        response = client.post(f"/filings/{filing_id}/ask", content=body, headers=headers)

    assert response.status_code == 200
    answer = response.json()
    assert answer["question"].startswith(SECRET_QUESTION)
    assert answer["answer"] == ANSWER
    [source] = answer["citations"]
    assert (answer["saved_id"], answer["sign_in_ended"]) == (None, False)
    assert history(client, token) == []

    [record] = [record for record in caplog.records if record.name == "app.routes.ask"]
    assert record.levelno == logging.ERROR
    assert f"about filing {filing_id}" in record.getMessage()
    assert reason in record.getMessage()
    assert record.exc_info is None
    logged = everything_logged(caplog)
    for secret in ("Marguerite", "marguerite", "Pelican", source["text"][:40], token):
        assert secret not in logged


def test_a_connection_that_breaks_in_the_middle_of_saving_does_not_cost_the_answer(
    client: TestClient, filing_id: int, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    token = new_user(client)

    with SessionLocal() as other, ThreadPoolExecutor(1) as threads:
        other.scalars(select(User.id).with_for_update()).one()
        response = threads.submit(ask, client, filing_id, SECRET_QUESTION, token)
        wait_until_somebody_waits_for_a_lock()
        db.execute(text("SELECT pg_terminate_backend(pid) FROM pg_locks WHERE NOT granted"))

        answered = response.result(timeout=10)
    assert answered.status_code == 200
    assert answered.json()["answer"] == ANSWER
    assert answered.json()["saved_id"] is None
    assert answered.json()["sign_in_ended"] is False
    assert count(db, SavedAnswer) == 0
    assert "SQLSTATE 57P01" in caplog.text
    assert "Marguerite" not in everything_logged(caplog)


# --- Links into the filing -------------------------------------------------------------------


def process_again(db: Session, html: str | None = None) -> None:
    """Split the filing again, after its text was changed if there is a new one."""
    if html is not None:
        db.execute(update(Filing).where(Filing.raw_html.is_not(None)).values(raw_html=html))
        db.commit()
    assert reprocess(db, WordEmbedder(), batch_size=64, report=lambda line: None) == 0


def without_links(answer: dict[str, Any]) -> dict[str, Any]:
    sources = [
        {name: value for name, value in source.items() if name not in ("section_id", "passage_id")}
        for source in answer["citations"]
    ]
    return {**answer, "citations": sources}


def sections_by_item(client: TestClient, filing_id: int) -> dict[str, int]:
    sections = client.get(f"/filings/{filing_id}").json()["sections"]
    return {section["item"]: section["id"] for section in sections}


def test_after_the_filing_is_processed_again_the_links_lead_to_the_new_passages(
    client: TestClient, filing_id: int, db: Session
) -> None:
    token = new_user(client)
    before = ask_and_open(client, token, filing_id)

    process_again(db)
    after = open_answer(client, token, before["id"]).json()

    assert without_links(after) == without_links(before)
    [old], [new] = before["citations"], after["citations"]
    assert new["section_id"] != old["section_id"]
    assert new["passage_id"] != old["passage_id"]
    section = client.get(f"/filings/{filing_id}/sections/{new['section_id']}").json()
    texts = {passage["id"]: passage["text"] for passage in section["passages"]}
    assert texts[new["passage_id"]] == new["text"]


def test_when_the_text_has_changed_the_link_leads_to_the_section(
    client: TestClient, filing_id: int, db: Session
) -> None:
    token = new_user(client)
    before = ask_and_open(client, token, filing_id)
    changed = report_with(RISKS).replace("Revenue grew 10%", "Revenue rose 10%")

    process_again(db, changed)
    after = open_answer(client, token, before["id"]).json()

    assert without_links(after) == without_links(before)
    [source] = after["citations"]
    assert source["section_id"] == sections_by_item(client, filing_id)["Item 7"]
    assert source["passage_id"] is None


def test_when_the_section_is_gone_there_is_no_link(
    client: TestClient, filing_id: int, db: Session
) -> None:
    token = new_user(client)
    before = ask_and_open(client, token, filing_id)
    assert before["citations"][0]["section_item"] == "Item 7"
    without_it = report_with(RISKS).split("<div>PART II</div>")[0] + "</body></html>"

    process_again(db, without_it)
    after = open_answer(client, token, before["id"]).json()

    assert "Item 7" not in sections_by_item(client, filing_id)
    assert without_links(after) == without_links(before)
    [source] = after["citations"]
    assert (source["section_id"], source["passage_id"]) == (None, None)


def add_section(db: Session, filing_id: int, item: str, title: str, *texts: str) -> Section:
    position = db.scalar(select(func.max(Section.position)).where(Section.filing_id == filing_id))
    section = Section(
        filing_id=filing_id,
        position=0 if position is None else position + 1,
        item=item,
        title=title,
        passages=[
            Passage(
                filing_id=filing_id,
                position=number,
                text=passage,
                embedding=[0.5] * EMBEDDING_DIMENSIONS,
                embedding_model="words",
            )
            for number, passage in enumerate(texts)
        ],
    )
    db.add(section)
    db.commit()
    return section


def links_of(
    client: TestClient, db: Session, token: str, filing_id: int, *sources: tuple[str, str, str]
) -> list[tuple[int | None, int | None]]:
    """The links of a saved answer with these sources: the item, the title and the text of each."""
    citations = [
        {"number": n, "section_item": item, "section_title": title, "text": words, "excerpt": "…"}
        for n, (item, title, words) in enumerate(sources, start=1)
    ]
    saved = saved_answer(user_id_of(db), filing_id, "Where?", citations=citations)
    db.add(saved)
    db.commit()
    opened = open_answer(client, token, saved.id).json()
    assert [source["number"] for source in opened["citations"]] == list(range(1, len(sources) + 1))
    return [(source["section_id"], source["passage_id"]) for source in opened["citations"]]


def test_of_two_passages_with_the_same_text_the_one_in_the_same_section_is_linked(
    client: TestClient, filing_ids: list[int], db: Session
) -> None:
    _, empty = filing_ids  # a filing without sections, which this test gives its own
    token = new_user(client)
    twice = "See the notes to the financial statements."
    first = add_section(db, empty, "Item 2", "Results", twice)
    other_title = add_section(db, empty, "Item 7", "Something else", twice)
    second = add_section(db, empty, "Item 7", "Discussion", "Other words.", twice, twice)

    links = links_of(
        client,
        db,
        token,
        empty,
        ("Item 7", "Discussion", twice),
        ("Item 7", "Something else", twice),
        ("Item 9", "No longer there", twice),
        ("Item 7", "Discussion", "Words that are nowhere."),
        ("Item 7", "No longer there", "Words that are nowhere."),
    )

    assert links == [
        (second.id, second.passages[1].id),
        (other_title.id, other_title.passages[0].id),
        (first.id, first.passages[0].id),  # moved to another section: the text decides
        (second.id, None),
        (None, None),
    ]


def test_a_passage_of_another_filing_is_never_linked(
    client: TestClient, filing_ids: list[int], db: Session
) -> None:
    ready, empty = filing_ids
    token = new_user(client)
    add_section(db, ready, "Item 7", "Discussion", "The same words.")

    assert links_of(client, db, token, empty, ("Item 7", "Discussion", "The same words.")) == [
        (None, None)
    ]


def test_the_list_of_risk_headings_links_to_the_start_of_risk_factors(
    client: TestClient, filing_id: int, db: Session
) -> None:
    use(CitesItsLastSource())
    token = new_user(client)

    before = ask_and_open(client, token, filing_id, ABOUT_RISKS)

    [source] = before["citations"]
    assert source["section_title"].endswith(f": {OUTLINE_TITLE}")
    assert "- Trouble with fuel could reduce our profit." in source["text"]
    old = sections_by_item(client, filing_id)["Item 1A"]
    assert (source["section_id"], source["passage_id"]) == (old, None)

    process_again(db)
    after = open_answer(client, token, before["id"]).json()

    assert without_links(after) == without_links(before)
    new = sections_by_item(client, filing_id)["Item 1A"]
    assert new != old
    assert [(s["section_id"], s["passage_id"]) for s in after["citations"]] == [(new, None)]


def test_the_list_of_risk_headings_is_never_taken_for_a_passage(
    client: TestClient, filing_ids: list[int], db: Session
) -> None:
    _, empty = filing_ids
    token = new_user(client)
    headings = "- Fuel could cost more.\n- Steel could cost more."
    add_section(db, empty, "Item 1", "Business", headings)
    risks = add_section(db, empty, "Item 1A", "Risk Factors", "Intro.", headings)

    [link] = links_of(
        client, db, token, empty, ("Item 1A", f"Risk Factors: {OUTLINE_TITLE}", headings)
    )

    assert link == (risks.id, None)


def test_an_answer_with_many_sources_takes_no_more_queries_than_one_with_a_single_source(
    client: TestClient, filing_id: int, db: Session
) -> None:
    token = new_user(client)
    one = ask(client, filing_id, token=token).json()
    use(ScriptedAnswerer(Draft(answered=True, text="All of them [1][2][3][4][5][6].")))
    six = ask(client, filing_id, token=token).json()
    assert (len(one["citations"]), len(six["citations"])) == (1, 6)

    with statements_sent() as for_one:
        assert open_answer(client, token, one["saved_id"]).json()["citations"] == one["citations"]
    with statements_sent() as for_six:
        assert open_answer(client, token, six["saved_id"]).json()["citations"] == six["citations"]

    # One for the sign-in, one for the answer and one for all of its links.
    assert len(for_one) == len(for_six) == 3
    # Neither the megabytes of the filing nor a thousand numbers for each passage are read.
    assert not any("raw_html" in sent or "embedding" in sent for sent in for_six)


# --- The newest hundred ----------------------------------------------------------------------


def test_the_101st_answer_removes_the_oldest_of_this_reader_only(
    client: TestClient, filing_id: int, db: Session
) -> None:
    ann = new_user(client, "ann")
    new_user(client, "ben")
    new_user(client, "cleo")
    ann_id, ben_id, cleo_id = (user_id_of(db, name) for name in ("ann", "ben", "cleo"))
    # Ben's are all older than Ann's, and Cleo's are all newer.
    ben_has = already_saved(db, ben_id, filing_id, 100)
    ann_has = already_saved(db, ann_id, filing_id, 99)
    cleo_has = already_saved(db, cleo_id, filing_id, 100)

    hundredth = ask(client, filing_id, token=ann).json()["saved_id"]
    assert saved_ids(db, ann_id) == [*ann_has, hundredth]

    one_more = ask(client, filing_id, token=ann).json()["saved_id"]
    assert saved_ids(db, ann_id) == [*ann_has[1:], hundredth, one_more]
    assert [answer["id"] for answer in history(client, ann)] == saved_ids(db, ann_id)[::-1]
    assert saved_ids(db, ben_id) == ben_has
    assert saved_ids(db, cleo_id) == cleo_has


def test_of_two_answers_at_once_both_are_kept_and_a_hundred_are_left(
    client: TestClient, filing_id: int, db: Session
) -> None:
    token = new_user(client)
    user_id = user_id_of(db)
    before = already_saved(db, user_id, filing_id, 99)

    answers = all_at_once(2, lambda number: ask(client, filing_id, token=token))

    new = sorted(answer.json()["saved_id"] for answer in answers)
    assert saved_ids(db, user_id) == [*before[1:], *new]


def test_an_answer_waits_for_one_that_is_just_being_saved(
    client: TestClient, filing_id: int, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The same as above, but with the order of events fixed, so it cannot pass by luck: the
    # first answer has its row and has removed the oldest, and is held up before the commit.
    token = new_user(client)
    user_id = user_id_of(db)
    before = already_saved(db, user_id, filing_id, 99)
    is_saving, may_go_on = Event(), Event()

    def save_and_wait(*arguments: Any) -> int:
        saved_id = save_answer(*arguments)
        is_saving.set()
        assert may_go_on.wait(timeout=20)
        return saved_id

    monkeypatch.setattr(ask_route, "save_answer", save_and_wait)
    with ThreadPoolExecutor(2) as threads:
        try:
            first = threads.submit(ask, client, filing_id, "First?", token)
            assert is_saving.wait(timeout=10)
            second = threads.submit(ask, client, filing_id, "Second?", token)
            wait_until_somebody_waits_for_a_lock()
        finally:
            may_go_on.set()
        new = [asked.result(timeout=10).json()["saved_id"] for asked in (first, second)]

    assert saved_ids(db, user_id) == [*before[1:], *new]


# --- While somebody else changes the same account --------------------------------------------


@pytest.mark.parametrize("change", ["password", "deletion"])
def test_an_answer_waits_for_a_change_of_the_account_and_is_then_not_saved(
    client: TestClient, filing_id: int, db: Session, change: str
) -> None:
    token = new_user(client)

    with SessionLocal() as other, ThreadPoolExecutor(1) as threads:
        user = other.scalars(select(User).with_for_update()).one()
        if change == "password":
            other.execute(delete(UserSession))  # what a new password does to other sign-ins
        else:
            other.delete(user)
        other.flush()
        # The sign-in still looks good to this request: the change is not saved yet.
        response = threads.submit(ask, client, filing_id, SECRET_QUESTION, token)
        wait_until_somebody_waits_for_a_lock()
        other.commit()

        answered = response.result(timeout=10)
    assert answered.status_code == 200
    body = answered.json()
    assert body["answer"] == ANSWER
    assert (body["saved_id"], body["sign_in_ended"]) == (None, True)
    assert count(db, SavedAnswer) == 0
    assert not stored_anywhere(db, "Marguerite")


@pytest.mark.parametrize("deletes", [delete_account, delete_history])
def test_deleting_takes_along_an_answer_that_was_just_being_saved(
    client: TestClient,
    filing_id: int,
    db: Session,
    deletes: Callable[[TestClient, str], httpx2.Response],
) -> None:
    token = new_user(client)

    with SessionLocal() as other, ThreadPoolExecutor(1) as threads:
        user_id = other.scalars(select(User.id).with_for_update()).one()
        other.add(saved_answer(user_id, filing_id, SECRET_QUESTION))
        other.flush()
        response = threads.submit(deletes, client, token)
        wait_until_somebody_waits_for_a_lock()
        other.commit()

        assert response.result(timeout=10).status_code == 204
    assert count(db, SavedAnswer) == 0
    assert not stored_anywhere(db, "Marguerite")


def test_deleting_the_account_leaves_no_answer_and_no_word_of_a_question(
    client: TestClient, filing_id: int, db: Session
) -> None:
    ben = new_user(client, "ben")
    ask(client, filing_id, "What does Ben want to know?", ben)
    ann = new_user(client, "ann")
    ask(client, filing_id, SECRET_QUESTION, ann)
    assert stored_anywhere(db, "Marguerite")

    assert delete_account(client, ann).status_code == 204

    assert not stored_anywhere(db, "Marguerite")
    assert questions_stored(db) == 2  # they still count for the day, without words
    [left] = history(client, ben)
    assert left["question"] == "What does Ben want to know?"


# --- Deleting --------------------------------------------------------------------------------


def test_one_answer_can_be_deleted_and_the_others_stay(client: TestClient, filing_id: int) -> None:
    token = new_user(client)
    first, second, third = (
        ask(client, filing_id, token=token).json()["saved_id"] for _ in range(3)
    )

    response = delete_answer(client, token, second)

    assert (response.status_code, response.content) == (204, b"")
    assert [answer["id"] for answer in history(client, token)] == [third, first]
    for again in (delete_answer(client, token, second), open_answer(client, token, second)):
        assert again.status_code == 404
        assert again.json() == {"detail": NOT_THERE}


def test_the_whole_history_can_be_deleted_also_when_it_is_empty(
    client: TestClient, filing_id: int
) -> None:
    token = new_user(client)
    for _ in range(3):
        ask(client, filing_id, token=token)

    for _ in range(2):
        response = delete_history(client, token)

        assert (response.status_code, response.content) == (204, b"")
        assert history(client, token) == []


@pytest.mark.parametrize(
    "typed",
    [
        "abc",
        "0",
        "-1",
        "+{id}",
        " {id}",
        "{id} ",
        "{id}\n",
        "{id}\x00",
        "{id}.0",
        "{id}_0",
        "\uff11\uff12\uff13",  # 123 in full-width digits, which Python reads as 123
        "\u0661",  # an Arabic one
        "\u00b2",  # a small raised two: a digit to Python, but not a number
        "2147483647",  # the largest number the column can hold
        "2147483648",
        "9" * 30,
        "9" * 5000,  # more digits than Python agrees to read
    ],
)
def test_whatever_is_not_the_number_of_a_saved_answer_is_one_that_does_not_exist(
    client: TestClient, filing_id: int, db: Session, typed: str
) -> None:
    token = new_user(client)
    user_id = user_id_of(db)
    saved_id = ask(client, filing_id, token=token).json()["saved_id"]
    db.add_all(
        saved_answer(user_id, filing_id, "?", id=number)
        for number in {1, 123, int(f"{saved_id}0")} - {saved_id}
    )
    db.commit()
    before = saved_ids(db, user_id)
    answer_id = typed.replace("{id}", str(saved_id))

    for request in (open_answer, delete_answer):
        response = request(client, token, answer_id)

        assert response.status_code == 404
        assert response.json() == {"detail": NOT_THERE}
        assert response.headers["Cache-Control"] == "no-store"
    assert saved_ids(db, user_id) == before


@pytest.mark.parametrize("path", ["/history/", "/history//", "/history/%2F", "/history/%2F%2F"])
def test_an_address_that_lost_its_number_is_never_taken_for_the_whole_history(
    client: TestClient, filing_id: int, db: Session, path: str
) -> None:
    token = new_user(client)
    ask(client, filing_id, token=token)
    before = saved_ids(db, user_id_of(db))

    for method in ("GET", "DELETE"):
        response = client.request(method, path, headers=bearer(token), follow_redirects=True)

        assert response.status_code == 404
    assert saved_ids(db, user_id_of(db)) == before


# --- Whose history it is ---------------------------------------------------------------------


def test_nothing_of_one_reader_can_be_seen_or_deleted_by_another(
    client: TestClient, filing_id: int
) -> None:
    ann, ben = new_user(client, "ann"), new_user(client, "ben")
    of_ann = ask(client, filing_id, SECRET_QUESTION, ann).json()["saved_id"]
    before = open_answer(client, ann, of_ann).json()

    assert history(client, ben) == []
    # The same answer, word for word, as for an id that nobody has.
    for request in (open_answer, delete_answer):
        of_somebody_else, of_nobody = request(client, ben, of_ann), request(client, ben, 999_999)
        assert of_somebody_else.status_code == of_nobody.status_code == 404
        assert of_somebody_else.json() == of_nobody.json() == {"detail": NOT_THERE}
        assert of_somebody_else.headers == of_nobody.headers
    of_ben = ask(client, filing_id, "What about Ben?", ben).json()["saved_id"]
    assert [answer["id"] for answer in history(client, ben)] == [of_ben]
    assert [answer["id"] for answer in history(client, ann)] == [of_ann]

    assert delete_history(client, ben).status_code == 204

    assert history(client, ben) == []
    assert open_answer(client, ann, of_ann).json() == before


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_without_a_good_token_no_history_is_shown_or_deleted(
    client: TestClient, filing_id: int, db: Session, method: str, path: str
) -> None:
    refused = tokens_that_do_not_work(client, db)
    good = sign_in(client).json()["token"]
    db.add(saved_answer(user_id_of(db), filing_id, SECRET_QUESTION, id=1))
    db.commit()
    before = history(client, good)

    for headers in ({}, *(bearer(token) for token in refused.values())):
        response = client.request(method, path, headers=headers)

        assert response.status_code == 401
        assert response.json() == {"detail": SIGN_IN_ENDED}
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert response.headers["Cache-Control"] == "no-store"
    assert history(client, good) == before
    assert len(before) == 1


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_on_a_server_without_accounts_there_is_no_history(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    token = new_user(client)
    monkeypatch.setattr(get_settings(), "accounts_enabled", False)

    for headers in ({}, bearer(token)):
        response = client.request(method, path, headers=headers)

        assert response.status_code == 503
        assert response.json() == {"detail": "Accounts are turned off on this server."}
        assert response.headers["Cache-Control"] == "no-store"
