"""The migrations are written by hand, so check they build exactly what the models describe."""

from collections.abc import Iterator
from datetime import date

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, create_engine, inspect, make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import engine
from app.models import (
    EMBEDDING_DIMENSIONS,
    Base,
    Company,
    Filing,
    FilingStatus,
    Passage,
    Question,
    Section,
)
from tests.conftest import TEST_DATABASE_URL, create_database_if_missing

ACCOUNT_TABLES = {"users", "sessions", "account_attempts"}
TABLES_BEFORE_ACCOUNTS = ("companies", "filings", "sections", "passages", "questions")
TABLES_BEFORE_THE_WATCHLIST = (*TABLES_BEFORE_ACCOUNTS, "users", "sessions", "account_attempts")
TABLES_BEFORE_THE_HISTORY = (*TABLES_BEFORE_THE_WATCHLIST, "watched_companies")


def test_migrated_database_matches_the_models() -> None:
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        differences = compare_metadata(context, Base.metadata)

    assert differences == []


@pytest.fixture
def own_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    """An empty database for this test alone, which the migrations are pointed at."""
    url = make_url(TEST_DATABASE_URL).set(database="footnote_test_migrations")
    address = url.render_as_string(hide_password=False)
    create_database_if_missing(address)
    monkeypatch.setattr(get_settings(), "database_url", address)
    own_engine = create_engine(url)
    yield own_engine
    own_engine.dispose()
    server = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server.connect() as connection:
        connection.execute(text("DROP DATABASE footnote_test_migrations WITH (FORCE)"))
    server.dispose()


def store_a_filing(own_engine: Engine) -> None:
    """One row in every table that existed before accounts."""
    with Session(own_engine) as db:
        company = Company(cik=1234567, name="Example Corp", tickers=["EXMP"])
        db.add(company)
        db.flush()
        filing = Filing(
            company_id=company.id,
            accession_number="0001234567-25-000001",
            form_type="10-K",
            filing_date=date(2025, 2, 1),
            source_url="https://www.sec.gov/example.htm",
            status=FilingStatus.READY,
            raw_html="<p>Revenue grew.</p>",
        )
        db.add(filing)
        db.flush()
        passage = Passage(
            filing_id=filing.id,
            position=0,
            text="Revenue grew.",
            embedding=[0.5] * EMBEDDING_DIMENSIONS,
            embedding_model="fake",
        )
        section = Section(
            filing_id=filing.id, position=0, item="Item 7", title="Discussion", passages=[passage]
        )
        db.add_all([section, Question(filing_id=filing.id, text="Did revenue grow?")])
        db.commit()


def store_a_reader(own_engine: Engine) -> None:
    """One row in each of the three tables for accounts."""
    with own_engine.begin() as connection:
        user_id = connection.scalar(
            text("INSERT INTO users (username, password_hash) VALUES ('ann', 'x') RETURNING id")
        )
        connection.execute(
            text("INSERT INTO sessions (user_id, token_hash, expires_at) VALUES (:id, 'x', now())"),
            {"id": user_id},
        )
        connection.execute(text("INSERT INTO account_attempts (kind) VALUES ('sign_up')"))


def watch_the_stored_company(own_engine: Engine) -> None:
    with own_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO watched_companies (user_id, company_id) "
                "SELECT users.id, companies.id FROM users, companies"
            )
        )


def save_an_answer(own_engine: Engine) -> None:
    """The stored reader asked about the stored filing."""
    with own_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO saved_answers (user_id, filing_id, question, answered, answer, "
                "citations, company_name, form_type, filing_date) "
                "SELECT users.id, filings.id, 'Did revenue grow?', true, 'Yes [1].', "
                "'[]', 'Example Corp', form_type, filing_date FROM users, filings"
            )
        )


def stored_rows(
    own_engine: Engine, tables: tuple[str, ...] = TABLES_BEFORE_ACCOUNTS
) -> dict[str, list[str]]:
    """Everything in these tables, as PostgreSQL writes it out."""
    with own_engine.connect() as connection:
        return {
            table: list(connection.scalars(text(f"SELECT t::text FROM {table} t ORDER BY 1")))
            for table in tables
        }


def test_accounts_are_added_and_removed_without_touching_a_stored_filing(
    own_database: Engine,
) -> None:
    alembic = Config("alembic.ini")
    command.upgrade(alembic, "0003")
    store_a_filing(own_database)
    before = stored_rows(own_database)
    assert all(len(rows) == 1 for rows in before.values())

    command.upgrade(alembic, "head")
    assert set(inspect(own_database).get_table_names()) >= ACCOUNT_TABLES
    assert stored_rows(own_database) == before

    command.downgrade(alembic, "0003")
    assert set(inspect(own_database).get_table_names()).isdisjoint(ACCOUNT_TABLES)
    assert stored_rows(own_database) == before

    command.upgrade(alembic, "head")
    assert set(inspect(own_database).get_table_names()) >= ACCOUNT_TABLES
    assert stored_rows(own_database) == before


def test_the_watchlist_is_added_and_removed_without_touching_a_filing_or_an_account(
    own_database: Engine,
) -> None:
    alembic = Config("alembic.ini")
    command.upgrade(alembic, "0004")
    store_a_filing(own_database)
    store_a_reader(own_database)
    before = stored_rows(own_database, TABLES_BEFORE_THE_WATCHLIST)
    assert all(len(rows) == 1 for rows in before.values())

    command.upgrade(alembic, "0005")
    watch_the_stored_company(own_database)
    assert stored_rows(own_database, TABLES_BEFORE_THE_WATCHLIST) == before

    command.downgrade(alembic, "0004")
    assert "watched_companies" not in inspect(own_database).get_table_names()
    assert stored_rows(own_database, TABLES_BEFORE_THE_WATCHLIST) == before

    command.upgrade(alembic, "0005")
    assert "watched_companies" in inspect(own_database).get_table_names()
    assert stored_rows(own_database, TABLES_BEFORE_THE_WATCHLIST) == before


def test_the_database_itself_keeps_one_row_for_each_reader_and_company(
    own_database: Engine,
) -> None:
    command.upgrade(Config("alembic.ini"), "head")
    store_a_filing(own_database)
    store_a_reader(own_database)
    watch_the_stored_company(own_database)

    with pytest.raises(IntegrityError):
        watch_the_stored_company(own_database)


@pytest.mark.parametrize("deleted_from", ["users", "companies"])
def test_a_watched_company_goes_with_its_reader_and_with_the_company(
    own_database: Engine, deleted_from: str
) -> None:
    command.upgrade(Config("alembic.ini"), "head")
    store_a_filing(own_database)
    store_a_reader(own_database)
    watch_the_stored_company(own_database)

    with own_database.begin() as connection:
        connection.execute(text(f"DELETE FROM {deleted_from}"))
        left = connection.scalar(text("SELECT count(*) FROM watched_companies"))

    assert left == 0


def test_the_history_is_added_and_removed_without_touching_any_other_table(
    own_database: Engine,
) -> None:
    alembic = Config("alembic.ini")
    command.upgrade(alembic, "0005")
    store_a_filing(own_database)
    store_a_reader(own_database)
    watch_the_stored_company(own_database)
    before = stored_rows(own_database, TABLES_BEFORE_THE_HISTORY)
    assert all(len(rows) == 1 for rows in before.values())

    command.upgrade(alembic, "0006")
    save_an_answer(own_database)
    assert stored_rows(own_database, TABLES_BEFORE_THE_HISTORY) == before

    command.downgrade(alembic, "0005")
    assert "saved_answers" not in inspect(own_database).get_table_names()
    assert stored_rows(own_database, TABLES_BEFORE_THE_HISTORY) == before

    command.upgrade(alembic, "0006")
    assert "saved_answers" in inspect(own_database).get_table_names()
    assert stored_rows(own_database, TABLES_BEFORE_THE_HISTORY) == before


@pytest.mark.parametrize("deleted_from", ["users", "filings"])
def test_a_saved_answer_goes_with_its_reader_and_with_the_filing(
    own_database: Engine, deleted_from: str
) -> None:
    command.upgrade(Config("alembic.ini"), "head")
    store_a_filing(own_database)
    store_a_reader(own_database)
    save_an_answer(own_database)

    with own_database.begin() as connection:
        connection.execute(text(f"DELETE FROM {deleted_from}"))
        left = connection.scalar(text("SELECT count(*) FROM saved_answers"))

    assert left == 0
