"""Finding the passages of a filing that are closest in meaning to a question.

This is the "retrieval" step. Passage search shows what it finds as it is;
answering a question hands the same passages to a language model. Both call
find_passages, so both look at a filing in exactly the same way.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import Embedder
from app.models import Passage, Section


@dataclass(frozen=True)
class FoundPassage:
    """One passage that was found, with enough about its section to show and link to it."""

    passage_id: int
    section_id: int
    section_item: str  # "Item 1A", or "" for the cover page
    section_title: str
    text: str
    # 1 minus the cosine distance: 1 for the same meaning, about 0 for unrelated text.
    score: float


class NotSearchable(Exception):
    """The filing's passages were embedded by a different model than the one in use.

    str(error) is the message, and it is safe to show a reader.
    """


def find_passages(
    db: Session, embedder: Embedder, filing_id: int, question: str, limit: int
) -> list[FoundPassage]:
    """The passages of one filing closest in meaning to the question, closest first.

    The caller checks that the filing exists and is ready and that the question
    is sensible. An EmbeddingError from the embedder is passed on unchanged, so
    the caller decides what to tell the reader.
    """
    # Vectors from different models cannot be compared, so only passages
    # embedded by the model that will embed the question are searched.
    comparable = (Passage.filing_id == filing_id) & (Passage.embedding_model == embedder.model)
    # Checked before the question is embedded: embedding can cost money, and
    # there is no point paying for a search that cannot find anything.
    if db.scalar(select(Passage.id).where(comparable).limit(1)) is None:
        raise NotSearchable(
            "This filing was processed with a different embedding model than the one in use "
            "now, so it cannot be searched until it is processed again."
        )

    vector = embedder.embed_query(question)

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
        # The passage id settles ties, so the same question always gives the same order.
        .order_by(in_filing.c.distance, in_filing.c.id)
        .limit(limit)
    )
    return [
        FoundPassage(
            passage_id=row.id,
            section_id=row.section_id,
            section_item=row.item,
            section_title=row.title,
            text=row.text,
            score=1 - row.distance,
        )
        for row in rows
    ]
