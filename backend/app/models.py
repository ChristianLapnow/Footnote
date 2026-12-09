"""Database tables, defined as SQLAlchemy models."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Parent class for every table. Alembic reads the schema from it."""
