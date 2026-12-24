"""Asking a question about one filing and getting an answer that cites its passages."""

import re
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.ai import Embedder, EmbeddingError
from app.answering import Answerer, AnswerError, Source, check_citations
from app.config import get_settings
from app.db import DbSession
from app.deps import Answering, Embedding
from app.models import Question
from app.retrieval import NotSearchable, find_passages
from app.routes.search import checked_question
from app.schemas import AskIn, AskOut, Citation

router = APIRouter()

# How many passages the model is given to answer from. More would give it more
# to go on, but a small model on a laptop reads slowly and loses the thread.
PASSAGES_PER_QUESTION = 6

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
        return _answer(db, embedder, answerer, filing_id, question)
    except HTTPException:
        # Nothing was answered, so the question is not held against the day's
        # limit. Otherwise a model that is down would use the whole day up.
        db.rollback()
        db.execute(delete(Question).where(Question.id == question_id))
        db.commit()
        raise


def _answer(
    db: Session, embedder: Embedder, answerer: Answerer, filing_id: int, question: str
) -> AskOut:
    try:
        found = find_passages(db, embedder, filing_id, question, PASSAGES_PER_QUESTION)
    except NotSearchable as error:
        raise HTTPException(409, str(error)) from error
    except EmbeddingError as error:
        raise HTTPException(502, "The question could not be processed. Try again later.") from error

    sources = [
        Source(number, f"{passage.section_item}. {passage.section_title}".strip(". "), passage.text)
        for number, passage in enumerate(found, start=1)
    ]
    # The model can take a minute. Ending the transaction hands the database
    # connection back first, so slow answers cannot use up all the connections.
    db.rollback()
    try:
        draft = answerer.answer(question, sources)
    except AnswerError as error:
        # An AnswerError's message is written for the reader and says what to
        # check. The provider's own words were logged where the error was raised.
        raise HTTPException(502, str(error)) from error

    checked = check_citations(draft, sources)
    # The model cites by the numbers it was given, say [3] then [1]. A reader
    # expects the first source mentioned to be [1], so renumber in that order.
    shown = {given: position for position, given in enumerate(checked.cited, start=1)}
    answer = re.sub(
        r"\[(\d+)\]",
        lambda marker: f"[{shown.get(int(marker.group(1)), marker.group(1))}]",
        checked.text,
    )
    return AskOut(
        question=question,
        answered=checked.answered,
        answer=answer,
        citations=[
            Citation(
                number=shown[given],
                passage_id=found[given - 1].passage_id,
                section_id=found[given - 1].section_id,
                section_item=found[given - 1].section_item,
                section_title=found[given - 1].section_title,
                text=found[given - 1].text,
            )
            for given in checked.cited
        ],
    )
