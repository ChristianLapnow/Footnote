"""Asking a question about one filing and getting an answer that cites its passages."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.asking import answer_question
from app.config import get_settings
from app.db import DbSession
from app.deps import Answering, Embedding
from app.models import Question
from app.routes.search import checked_question
from app.schemas import AskIn, AskOut

router = APIRouter()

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


@router.post("/filings/{filing_id}/ask")
def ask_filing(
    filing_id: int, body: AskIn, db: DbSession, embedder: Embedding, answerer: Answering
) -> AskOut:
    """Answer a question from the filing's own passages, and say which ones.

    Three steps: find the passages closest to the question, have a language
    model write an answer from those passages only, then check in code that
    every passage the answer cites is one it was really given.
    """
    question = checked_question(db, filing_id, body.question)
    question_id = record_question(db, filing_id, question, get_settings().max_questions_per_day)
    try:
        return answer_question(db, embedder, answerer, filing_id, question)
    except HTTPException:
        # Nothing was answered, so the question is not held against the day's
        # limit. Otherwise a model that is down would use the whole day up.
        db.rollback()
        db.execute(delete(Question).where(Question.id == question_id))
        db.commit()
        raise
