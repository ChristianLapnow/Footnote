"""Finding the passages of a filing that are closest in meaning to a question."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.ai import EmbeddingError
from app.db import DbSession
from app.deps import Embedding
from app.models import Filing, FilingStatus, Passage, Section
from app.schemas import SearchOut, SearchResult

router = APIRouter()

# A question is a sentence or two. The limit also bounds what one request can
# cost, because every question is sent to the embedding provider.
MAX_QUESTION_CHARS = 500


@router.get("/filings/{filing_id}/search")
def search_filing(
    filing_id: int,
    db: DbSession,
    embedder: Embedding,
    q: Annotated[str, Query(description="The question, in plain words.")],
    limit: Annotated[int, Query(ge=1, le=20, description="How many passages to return.")] = 5,
) -> SearchOut:
    """The passages of one filing closest in meaning to the question, closest first.

    This finds where in the filing an answer is likely to be. It does not
    write an answer.
    """
    filing = db.get(Filing, filing_id)
    if filing is None:
        raise HTTPException(404, "No such filing.")
    question = q.strip()
    if not question:
        raise HTTPException(400, "Type a question first.")
    if len(question) > MAX_QUESTION_CHARS:
        raise HTTPException(400, f"A question can be at most {MAX_QUESTION_CHARS} characters.")
    if filing.status != FilingStatus.READY:
        raise HTTPException(409, "This filing has not been processed yet.")

    # Vectors from different models cannot be compared, so only passages
    # embedded by the model that will embed the question are searched.
    comparable = (Passage.filing_id == filing.id) & (Passage.embedding_model == embedder.model)
    if db.scalar(select(Passage.id).where(comparable).limit(1)) is None:
        raise HTTPException(
            409,
            "This filing was processed with a different embedding model than the one in use "
            "now, so it cannot be searched until it is processed again.",
        )

    try:
        vector = embedder.embed_query(question)
    except EmbeddingError as error:
        raise HTTPException(502, "The question could not be processed. Try again later.") from error

    # Cosine distance is 0 for vectors that point the same way and 1 for
    # unrelated ones. Every passage of this filing is measured: a filing has a
    # few hundred. MATERIALIZED makes PostgreSQL do exactly that. Left to
    # choose, it could walk the index over all filings' vectors instead, which
    # looks only at the nearest few dozen overall and would return too few
    # passages, or none, from this filing.
    distance = Passage.embedding.cosine_distance(vector)
    in_filing = (
        select(Passage.id, Passage.section_id, Passage.text, distance.label("distance"))
        .where(comparable)
        .cte("in_filing")
        .prefix_with("MATERIALIZED")
    )
    rows = db.execute(
        select(in_filing, Section.item, Section.title)
        .join(Section, Section.id == in_filing.c.section_id)
        .order_by(in_filing.c.distance, in_filing.c.id)
        .limit(limit)
    )
    return SearchOut(
        question=question,
        results=[
            SearchResult(
                passage_id=row.id,
                section_id=row.section_id,
                section_item=row.item,
                section_title=row.title,
                text=row.text,
                score=1 - row.distance,
            )
            for row in rows
        ],
    )
