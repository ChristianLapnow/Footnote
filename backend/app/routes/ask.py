"""Asking a question about one filing and getting an answer that cites its passages.

This works without an account. When the reader is signed in, the page sends their token
along, and the answer is saved in their history as well.
"""

import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request
from fastapi.routing import APIRoute
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from starlette.datastructures import MutableHeaders
from starlette.types import Message, Receive, Scope, Send

from app.asking import answer_question
from app.config import get_settings
from app.db import DbSession
from app.deps import Answering, Embedding, SentToken, bearer_token, get_sent_token
from app.history import SignInEnded, save_answer
from app.models import Question
from app.routes.private import NO_STORE
from app.routes.search import checked_question
from app.schemas import AskedOut, AskIn, AskOut

logger = logging.getLogger(__name__)


class AskRoute(APIRoute):
    """Tells browsers and proxies to keep no copy of any answer to a question with a token.

    Without a token the headers stay as they are. The header is added while the answer is
    being sent. PrivateRoute adds it earlier, which misses FastAPI's own 422 for input of
    the wrong type.
    """

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_privately(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(NO_STORE)
            await send(message)

        token = get_sent_token(await bearer_token(Request(scope)))
        await super().handle(scope, receive, send if token is None else send_privately)


router = APIRouter(route_class=AskRoute)

# Any number will do, as long as nothing else in the app uses the same one.
QUESTION_LIMIT_LOCK = 7_301_001


def record_question(db: Session, filing_id: int, question: str, limit: int) -> int:
    """Store the question, or refuse it when today's questions are used up.

    The lock makes questions arriving at the same moment take turns here, so
    two of them cannot both see "one left" and both go through.
    """
    db.execute(select(func.pg_advisory_xact_lock(QUESTION_LIMIT_LOCK)))
    since = datetime.now(UTC) - timedelta(hours=24)
    asked = db.scalar(select(func.count()).select_from(Question).where(Question.asked_at >= since))
    if (asked or 0) >= limit:
        db.rollback()  # lets go of the lock
        noun = "question" if limit == 1 else "questions"
        raise HTTPException(
            429,
            f"This site answers at most {limit} {noun} a day, and today's are used up. "
            "The filing can still be read.",
        )
    asked_now = Question(filing_id=filing_id, text=question)
    db.add(asked_now)
    db.commit()
    return asked_now.id


def with_history(db: Session, token: str | None, filing_id: int, answer: AskOut) -> AskedOut:
    """Save the answer for the reader whose token this is, and say whether that worked.

    Whatever goes wrong here, the reader gets the answer: it is there already, and it
    took a minute to write.
    """
    saved_id = None
    sign_in_ended = False
    if token is not None:
        try:
            with db.begin():  # commits at the end, or undoes everything after an error
                new_id = save_answer(db, token, filing_id, answer)
            saved_id = new_id  # only now, because the commit can fail as well
        except SignInEnded:
            sign_in_ended = True
        except Exception as error:
            log_failed_save(filing_id, error)
    # A browser can send half an emoji. The database refuses it, and it cannot be sent back.
    question = answer.question.encode(errors="replace").decode()
    return AskedOut(
        **answer.model_copy(update={"question": question}).model_dump(),
        saved_id=saved_id,
        sign_in_ended=sign_in_ended,
    )


def log_failed_save(filing_id: int, error: Exception) -> None:
    """Write down what kind of error it was, and never its text or a traceback.

    PostgreSQL explains some errors by repeating the row it refused, and that has the
    question, the answer and the sources in it.
    """
    kind = type(error).__name__
    sqlstate = getattr(getattr(error, "orig", None), "sqlstate", None)
    if sqlstate is not None:
        kind = f"{kind}, SQLSTATE {sqlstate}"
    logger.error("Saving an answer about filing %s failed: %s", filing_id, kind)


@router.post("/filings/{filing_id}/ask")
def ask_filing(
    filing_id: int,
    body: AskIn,
    db: DbSession,
    embedder: Embedding,
    answerer: Answering,
    token: SentToken,
) -> AskedOut:
    """Answer a question from the filing's own passages, and say which ones.

    Three steps: find the passages closest to the question, have a language
    model write an answer from those passages only, then check in code that
    every passage the answer cites is one it was really given.

    With a token there is a fourth: save the answer. A token that does not work is no
    reason to refuse the question, so the answer comes and says that the sign-in has ended.
    """
    question = checked_question(db, filing_id, body.question)
    # The words of somebody with a token belong in their history, where they can delete
    # them, or nowhere. The question still counts for the day. The token itself is only
    # looked up when the answer is there, because only then does it matter if it works.
    words = question if token is None else ""
    question_id = record_question(db, filing_id, words, get_settings().max_questions_per_day)
    try:
        answer = answer_question(db, embedder, answerer, filing_id, question)
    except HTTPException:
        # Nothing was answered, so the question is not held against the day's
        # limit. Otherwise a model that is down would use the whole day up.
        db.rollback()
        db.execute(delete(Question).where(Question.id == question_id))
        db.commit()
        raise
    return with_history(db, token, filing_id, answer)
