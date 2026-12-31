"""The migrations are written by hand, so check they build exactly what the models describe."""

from collections.abc import Iterator
from datetime import date

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, create_engine, inspect, make_url, text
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


def stored_rows(own_engine: Engine) -> dict[str, list[str]]:
    """Everything in the tables that existed before accounts, as PostgreSQL writes it out."""
    with own_engine.connect() as connection:
        return {
            table: list(connection.scalars(text(f"SELECT t::text FROM {table} t ORDER BY id")))
            for table in TABLES_BEFORE_ACCOUNTS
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
