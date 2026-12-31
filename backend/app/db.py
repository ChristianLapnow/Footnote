"""Database engine and session setup."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

# pool_pre_ping checks a pooled connection before using it, so a connection the
# database closed while the app sat idle is replaced instead of causing an error.
# hide_parameters keeps the values out of the error when a statement fails, and so out of
# the log: they can be the hash of a password, or a question somebody asked.
engine = create_engine(get_settings().database_url, pool_pre_ping=True, hide_parameters=True)

# expire_on_commit=False keeps loaded objects readable after a commit, which is
# what we want when returning them from an API endpoint.
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one database session per request, always closed."""
    with SessionLocal() as session:
        yield session


# Endpoints declare `db: DbSession` to receive a session.
DbSession = Annotated[Session, Depends(get_db)]
