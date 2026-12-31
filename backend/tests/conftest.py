"""Shared test setup.

Tests run against a real PostgreSQL database (not SQLite or mocks), because the
app depends on PostgreSQL-only features such as arrays and pgvector.
"""

import os
from collections.abc import Iterator

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://footnote:footnote@localhost:5432/footnote_test",
)
# Point the app at the test database. This must happen before any app module
# is imported, because the app reads its settings at import time.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
# Tests must never call the real SEC. Without a contact email the app cannot
# build a real client, so a test that forgets to use the fake fails loudly.
os.environ["SEC_CONTACT_EMAIL"] = ""
# The fake embedder needs no key and no network. The real keys are blanked as
# well, so a test can never spend money even if a key is set on this machine.
os.environ["EMBEDDING_PROVIDER"] = "fake"
os.environ["OPENAI_API_KEY"] = ""
os.environ["VOYAGE_API_KEY"] = ""
# The same for the model that writes answers.
os.environ["ANSWER_PROVIDER"] = "fake"
# Accounts are off by default and need a key; most tests about them need them on.
os.environ["ACCOUNTS_ENABLED"] = "true"
os.environ["IP_HASH_KEY"] = "for-tests-only"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, make_url, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.deps import get_edgar_client  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402
from tests.fake_sec import FakeSec  # noqa: E402


def create_database_if_missing(url: str) -> None:
    """Create the test database on first run so no manual setup is needed."""
    target = make_url(url)
    admin_engine = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as connection:
        exists = connection.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": target.database}
        )
        if not exists:
            connection.execute(text(f'CREATE DATABASE "{target.database}"'))
    admin_engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def prepared_database() -> None:
    """Build the schema with the real Alembic migrations, once per test run."""
    create_database_if_missing(TEST_DATABASE_URL)
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    """Empty every table after each test so tests cannot affect each other."""
    yield
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def sec(client: TestClient) -> FakeSec:
    """Replace the app's connection to the SEC with a fake the test controls."""
    fake = FakeSec()
    edgar = fake.client()
    app.dependency_overrides[get_edgar_client] = lambda: edgar
    return fake


@pytest.fixture
def db() -> Iterator[Session]:
    """A database session for tests that need to set up or inspect rows directly."""
    with SessionLocal() as session:
        yield session
