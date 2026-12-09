"""Database tables, defined as SQLAlchemy models."""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import Date, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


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
