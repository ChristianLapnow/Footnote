"""Health check, used by Docker, CI and Azure to see whether the API is usable."""

from fastapi import APIRouter, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.db import DbSession

router = APIRouter()


@router.get("/health")
def health(response: Response, db: DbSession) -> dict[str, str]:
    """Report whether the API can reach its database.

    A running process is not enough to be "healthy": without the database the
    API cannot answer anything, so we run a trivial query to prove the link.
    It also says whether this server has accounts, so the page knows whether to
    offer signing in.
    """
    accounts = "on" if get_settings().accounts_enabled else "off"
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        response.status_code = 503
        return {"status": "degraded", "database": "unavailable", "accounts": accounts}
    return {"status": "ok", "database": "ok", "accounts": accounts}
