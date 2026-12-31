"""FastAPI application entry point: creates the app and attaches the routes."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.ai import EmbeddingNotConfigured
from app.attempts import delete_old_attempts
from app.body_limit import BodyLimit
from app.config import get_settings
from app.db import SessionLocal
from app.ingest.pipeline import reset_interrupted_ingests
from app.routes import (
    account,
    ask,
    companies,
    compare,
    filings,
    health,
    history,
    search,
    watchlist,
)
from app.sec.client import EdgarNotConfigured, EdgarUnavailable
from app.sessions import delete_expired_sessions

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Runs once when the server starts (before `yield`) and once when it stops (after)."""
    try:
        reset_interrupted_ingests()
        with SessionLocal() as db:
            delete_expired_sessions(db)
            delete_old_attempts(db)
            db.commit()
    except SQLAlchemyError:
        # Still start: /health will then report that the database is unreachable.
        logger.warning("Could not reach the database at startup", exc_info=True)
    yield


app = FastAPI(
    title="Footnote API",
    description="Read SEC filings section by section and ask questions answered from their text.",
    lifespan=lifespan,
    # Otherwise "DELETE /history/", from a page that lost the id of one answer, would be sent on
    # to "DELETE /history", which deletes them all.
    redirect_slashes=False,
)

# A request is read into memory whole, so without a limit a few huge ones could stop the
# server. The largest a reader sends is a question of 500 characters, about 6 KB at most.
# This is added before CORS, which puts it inside: the web app may then read the refusal.
app.add_middleware(BodyLimit, max_body_size=64 * 1024)

# The web app is served from a different origin than the API, so browsers
# block its requests unless the API explicitly allows that origin (CORS).
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(companies.router)
app.include_router(filings.router)
app.include_router(search.router)
app.include_router(ask.router)
app.include_router(compare.router)
app.include_router(account.router)
app.include_router(watchlist.router)
app.include_router(history.router)


# Problems with the services we depend on can surface in any endpoint, so they
# are turned into HTTP responses here, once, instead of in every endpoint.


@app.exception_handler(EdgarNotConfigured)
@app.exception_handler(EmbeddingNotConfigured)
def not_configured(request: Request, error: Exception) -> JSONResponse:
    # 503 Service Unavailable: the server itself is not set up correctly.
    return JSONResponse(status_code=503, content={"detail": str(error)})


@app.exception_handler(EdgarUnavailable)
def edgar_unavailable(request: Request, error: EdgarUnavailable) -> JSONResponse:
    # 502 Bad Gateway: we are fine, but the server we depend on is not.
    return JSONResponse(
        status_code=502, content={"detail": "SEC EDGAR did not answer. Try again in a minute."}
    )
