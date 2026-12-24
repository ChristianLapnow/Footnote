"""Finding the passages of a filing that are closest in meaning to a question."""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.ai import EmbeddingError
from app.db import DbSession
from app.deps import Embedding, require_questions_on
from app.excerpts import best_excerpt
from app.models import Filing, FilingStatus
from app.retrieval import NotSearchable, find_passages
from app.schemas import SearchOut, SearchResult

router = APIRouter()

# A question is a sentence or two. The limit also bounds what one request can
# cost, because every question is sent to the embedding provider.
MAX_QUESTION_CHARS = 500


def checked_question(db: Session, filing_id: int, raw: str) -> str:
    """The question, tidied, once it is known that it can be put to this filing.

    Shared by searching and asking, so both refuse the same things the same way.
    """
    filing = db.get(Filing, filing_id)
    if filing is None:
        raise HTTPException(404, "No such filing.")
    question = raw.strip()
    if not question:
        raise HTTPException(400, "Type a question first.")
    if len(question) > MAX_QUESTION_CHARS:
        raise HTTPException(400, f"A question can be at most {MAX_QUESTION_CHARS} characters.")
    if filing.status != FilingStatus.READY:
        raise HTTPException(409, "This filing has not been processed yet.")
    return question


@router.get("/filings/{filing_id}/search", dependencies=[Depends(require_questions_on)])
def search_filing(
    filing_id: int,
    db: DbSession,
    embedder: Embedding,
    q: Annotated[str, Query(description="The question, in plain words.")],
    limit: Annotated[int, Query(ge=1, le=20, description="How many passages to return.")] = 5,
) -> SearchOut:
    """The passages of one filing closest in meaning to the question, closest first.

    This finds where in the filing an answer is likely to be. It does not
    write an answer. It is refused on a server where questions are turned off.
    """
    question = checked_question(db, filing_id, q)
    try:
        found = find_passages(db, embedder, filing_id, question, limit)
    except NotSearchable as error:
        raise HTTPException(409, str(error)) from error
    except EmbeddingError as error:
        raise HTTPException(502, "The question could not be processed. Try again later.") from error
    return SearchOut(
        question=question,
        results=[SearchResult(**asdict(p), excerpt=best_excerpt(p.text, question)) for p in found],
    )
