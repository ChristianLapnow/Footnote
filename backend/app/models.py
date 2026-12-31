"""Database tables, defined as SQLAlchemy models."""

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Date, DateTime, ForeignKey, Index, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# The size of every stored vector. It is fixed by the database column, so every
# embedding model the app uses must be asked for vectors of this size.
EMBEDDING_DIMENSIONS = 1024


class Base(DeclarativeBase):
    """Parent class for every table. Alembic reads the schema from it."""


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Central Index Key: the SEC's permanent number for a company. Tickers can
    # change or be shared between share classes; the CIK never changes.
    cik: Mapped[int] = mapped_column(unique=True)
    name: Mapped[str] = mapped_column(Text)
    # A company can trade under several tickers (GOOG and GOOGL), so this is a list.
    tickers: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    # When the filing list was last fetched from the SEC. Used to decide when to refresh it.
    filings_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FilingStatus(StrEnum):
    """Where a filing is on its way from 'we know it exists' to 'ready to read'."""

    LISTED = "listed"  # known from the SEC's list; its text has not been downloaded
    INGESTING = "ingesting"  # being downloaded and split up right now
    READY = "ready"  # sections and passages are stored
    FAILED = "failed"  # ingesting went wrong; `error` says why


class Filing(Base):
    __tablename__ = "filings"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    # The SEC's unique id for a filing, e.g. 0000320193-24-000123.
    accession_number: Mapped[str] = mapped_column(Text, unique=True)
    form_type: Mapped[str] = mapped_column(Text)  # "10-K" or "10-Q"
    filing_date: Mapped[date] = mapped_column(Date)
    # The last day of the year or quarter the report covers.
    period_end: Mapped[date | None] = mapped_column(Date)
    source_url: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=FilingStatus.LISTED)
    error: Mapped[str | None] = mapped_column(Text)
    # The filing exactly as downloaded. It is megabytes of HTML, so it is
    # "deferred": only loaded from the database when code asks for it by name.
    raw_html: Mapped[str | None] = mapped_column(Text, deferred=True)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Section(Base):
    """One part of a filing, such as "Item 1A. Risk Factors"."""

    __tablename__ = "sections"
    __table_args__ = (
        UniqueConstraint("filing_id", "position", name="uq_sections_filing_position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    filing_id: Mapped[int] = mapped_column(ForeignKey("filings.id", ondelete="CASCADE"))
    position: Mapped[int]  # 0 for the first section of the filing, 1 for the next, ...
    item: Mapped[str] = mapped_column(Text)  # "Item 1A", or "" for the cover page
    title: Mapped[str] = mapped_column(Text)

    # A section has no text column of its own: its text is its passages, in order.
    passages: Mapped[list["Passage"]] = relationship(
        order_by="Passage.position", cascade="all, delete-orphan"
    )


class Passage(Base):
    """A few paragraphs of a section: the unit that is embedded and, later, cited."""

    __tablename__ = "passages"
    __table_args__ = (
        UniqueConstraint("section_id", "position", name="uq_passages_section_position"),
        # HNSW is an index for finding the vectors nearest to a given vector
        # without comparing against every row. "Cosine" measures the angle
        # between two vectors, the usual way to compare text embeddings.
        Index(
            "ix_passages_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"))
    # Repeated from the section so that a search within one filing needs no join.
    filing_id: Mapped[int] = mapped_column(ForeignKey("filings.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]  # order within the section
    text: Mapped[str] = mapped_column(Text)
    # 1,024 numbers per passage. Deferred, so reading a section does not load them.
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS), deferred=True)
    # Which model made the vector. Vectors from different models cannot be compared.
    embedding_model: Mapped[str] = mapped_column(Text)


class Question(Base):
    """A question a reader asked about a filing.

    Kept so the app can count how many were asked in the last day (the daily
    limit). The answer is not here, and neither is who asked.
    """

    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    filing_id: Mapped[int] = mapped_column(ForeignKey("filings.id", ondelete="CASCADE"), index=True)
    # Empty when the request came with a token, whether it worked or not. The words are
    # then in the history of the reader (saved_answers), or nowhere.
    text: Mapped[str] = mapped_column(Text)
    # Indexed because the daily limit counts the rows newer than a day.
    asked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class User(Base):
    """A reader's account: a name they chose and a password. No email address is asked for."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(Text, unique=True)  # always in lower case
    password_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserSession(Base):
    """One sign-in. (Called UserSession because SQLAlchemy has a Session of its own.)"""

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # The reader's browser has the token. Only its hash is stored, so somebody
    # who can read this table still cannot sign in as anybody.
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AttemptKind(StrEnum):
    SIGN_IN = "sign_in"  # a password that was tried and not (yet) found to be right
    SIGN_UP = "sign_up"  # an account that was made


class AccountAttempt(Base):
    """Something that is counted to limit it: a password that was tried, or a new account.

    Rows are deleted after a day. The name and the address are keyed hashes,
    which can be counted but not read, and a sign-up has neither.
    """

    __tablename__ = "account_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    name_hash: Mapped[str | None] = mapped_column(Text)
    address_hash: Mapped[str | None] = mapped_column(Text)
    # Indexed because every count and every clean-up asks for a stretch of time.
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class WatchedCompany(Base):
    """A company that a reader watches. The two ids together are the key: one row for each pair."""

    __tablename__ = "watched_companies"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Indexed apart, because the key starts with the user and cannot be searched by company.
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SavedAnswer(Base):
    """A question that a signed-in reader asked, with the answer they got and its sources.

    Everything needed to show it is copied here and never changes again. Processing a
    filing again replaces its passages by new ones, so a saved answer that only pointed
    to them would lose its sources.
    """

    __tablename__ = "saved_answers"
    # For a reader's list, newest first, and for finding the ones beyond the newest 100.
    __table_args__ = (Index("ix_saved_answers_user_id_id", "user_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    filing_id: Mapped[int] = mapped_column(ForeignKey("filings.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    answered: Mapped[bool]  # False when the filing did not hold the answer; `answer` then says so
    answer: Mapped[str] = mapped_column(Text)
    # A list of SavedCitation (see schemas.py). One value and not a table of its own,
    # because the sources are always read and deleted together with their answer.
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Which report it was about, so that an old answer makes sense by itself.
    company_name: Mapped[str] = mapped_column(Text)  # as the SEC writes it, like companies.name
    ticker: Mapped[str | None] = mapped_column(Text)  # the first one, if the company has any
    form_type: Mapped[str] = mapped_column(Text)
    period_end: Mapped[date | None] = mapped_column(Date)
    filing_date: Mapped[date] = mapped_column(Date)
