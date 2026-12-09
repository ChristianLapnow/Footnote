"""Shared objects that endpoints ask for (FastAPI calls these "dependencies")."""

from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from app.ai import Embedder, build_embedder
from app.config import get_settings
from app.sec.client import EdgarClient
from app.sec.throttle import Throttle


@lru_cache
def get_edgar_client() -> EdgarClient:
    """Return the one EdgarClient the whole app shares.

    It has to be a single shared object: the throttle only keeps us under the
    SEC's rate limit if every request goes through the same one.
    """
    settings = get_settings()
    return EdgarClient(
        contact_email=settings.sec_contact_email,
        throttle=Throttle(rate=settings.sec_requests_per_second),
    )


# Endpoints declare `edgar: Edgar` to receive the client. Tests swap in a fake.
Edgar = Annotated[EdgarClient, Depends(get_edgar_client)]


@lru_cache
def get_embedder() -> Embedder:
    """Return the embedder chosen by the EMBEDDING_* settings."""
    return build_embedder(get_settings())


Embedding = Annotated[Embedder, Depends(get_embedder)]
