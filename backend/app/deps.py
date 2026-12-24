"""Shared objects that endpoints ask for (FastAPI calls these "dependencies")."""

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException

from app.ai import Embedder, build_embedder
from app.answering import ANSWERS_OFF_MESSAGE, Answerer, AnswerNotConfigured, build_answerer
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


@lru_cache
def _built_answerer() -> Answerer:
    return build_answerer(get_settings())


def require_questions_on() -> None:
    """Stop the request with 503 Service Unavailable where questions are turned off.

    Both asking and searching start by embedding the question, which is a paid
    request on a server that uses a paid embedding provider. So the off switch
    covers both, and it is checked before anything else is done.
    """
    if not get_settings().answers_enabled:
        raise HTTPException(503, ANSWERS_OFF_MESSAGE)


def get_answerer() -> Answerer:
    """Return the model that writes answers, chosen by the ANSWER_* settings.

    On a server where answering is turned off, or set up wrongly, the request
    stops here with 503 Service Unavailable and a message that says why.
    """
    require_questions_on()
    try:
        return _built_answerer()
    except AnswerNotConfigured as error:
        raise HTTPException(503, str(error)) from error


Answering = Annotated[Answerer, Depends(get_answerer)]
