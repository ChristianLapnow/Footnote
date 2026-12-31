"""Shared objects that endpoints ask for (FastAPI calls these "dependencies")."""

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.ai import Embedder, build_embedder
from app.answering import ANSWERS_OFF_MESSAGE, Answerer, AnswerNotConfigured, build_answerer
from app.client_address import client_address
from app.config import get_settings
from app.db import DbSession
from app.sec.client import EdgarClient
from app.sec.throttle import Throttle
from app.sessions import SignedInUser, find_session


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


ACCOUNTS_OFF_MESSAGE = "Accounts are turned off on this server."
ACCOUNTS_KEY_MISSING_MESSAGE = "Accounts are not set up on this server: IP_HASH_KEY is missing."


def require_accounts_on() -> None:
    """Stop the request with 503 Service Unavailable where there are no accounts."""
    settings = get_settings()
    if not settings.accounts_enabled:
        raise HTTPException(503, ACCOUNTS_OFF_MESSAGE)
    if not settings.ip_hash_key.get_secret_value():
        raise HTTPException(503, ACCOUNTS_KEY_MISSING_MESSAGE)


def sign_in_ended() -> HTTPException:
    """The answer for a token that is missing, unknown, signed out or expired."""
    # A 401 has to say how to sign in. "Bearer" means: with a token. Browsers do
    # not open a password window for it, as they would for "Basic".
    return HTTPException(
        401, "Your sign-in has ended. Sign in again.", headers={"WWW-Authenticate": "Bearer"}
    )


# Reads the token from an "Authorization: Bearer <token>" header. With
# auto_error off it gives None for a missing one, so the message can be ours.
bearer_token = HTTPBearer(auto_error=False)


def get_signed_in_user(
    db: DbSession,
    sent: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_token)],
) -> SignedInUser:
    """Whose token this request came with. Without a good one the request stops here."""
    require_accounts_on()
    user = find_session(db, sent.credentials) if sent else None
    if user is None:
        raise sign_in_ended()
    return user


# An endpoint that declares `user: SignedIn` is private.
SignedIn = Annotated[SignedInUser, Depends(get_signed_in_user)]

VisitorAddress = Annotated[str, Depends(client_address)]
