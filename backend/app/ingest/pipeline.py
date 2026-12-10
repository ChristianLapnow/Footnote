"""Ingesting a filing: download it, split it up, embed it, store it.

    SEC -> HTML -> paragraphs -> sections -> passages -> vectors -> PostgreSQL

Each arrow is one small function in this package. This module runs them in
order and records in the filing's `status` how far it got.
"""

import logging
from datetime import UTC, datetime, timedelta
from itertools import batched

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.ai import Embedder, EmbeddingError
from app.db import SessionLocal
from app.ingest.html_text import html_to_paragraphs
from app.ingest.passages import split_into_passages
from app.ingest.sections import SectionText, split_into_sections
from app.models import Filing, FilingStatus, Passage, Section
from app.sec.client import EdgarClient, EdgarUnavailable

logger = logging.getLogger(__name__)

# Parsing a page takes many times its size in memory, and the server is small.
# Almost every filing is far below this; a few very large banks are above it.
MAX_DOCUMENT_CHARS = 20_000_000


class IngestError(Exception):
    """A filing cannot be ingested, for a reason that is safe to show to the user."""


def claim_for_ingest(db: Session, filing_id: int) -> bool:
    """Mark a filing as being ingested. Returns False if it was not waiting to be.

    The check ("is it waiting?") and the change ("now it is ours") happen in a
    single UPDATE statement. If two requests arrive together, the database
    lets only one of them match the row, so a filing is never ingested twice
    at once.
    """
    waiting = [FilingStatus.LISTED, FilingStatus.FAILED]
    claimed = db.scalar(
        update(Filing)
        .where(Filing.id == filing_id, Filing.status.in_(waiting))
        .values(status=FilingStatus.INGESTING, error=None)
        .returning(Filing.id)
    )
    db.commit()
    return claimed is not None


def ingests_in_the_last_day(db: Session) -> int:
    """How many filings were ingested in the past 24 hours, or are being ingested now."""
    since = datetime.now(UTC) - timedelta(hours=24)
    recent_or_running = (Filing.ingested_at >= since) | (Filing.status == FilingStatus.INGESTING)
    return db.scalar(select(func.count()).select_from(Filing).where(recent_or_running)) or 0


def run_ingest(filing_id: int, edgar: EdgarClient, embedder: Embedder, batch_size: int) -> None:
    """Ingest a filing after the HTTP response has been sent.

    The request that asked for this is already over and its database session
    is closed, so the background work opens a session of its own.
    """
    with SessionLocal() as db:
        ingest_filing(db, edgar, embedder, filing_id, batch_size)


def ingest_filing(
    db: Session, edgar: EdgarClient, embedder: Embedder, filing_id: int, batch_size: int
) -> None:
    filing = db.get(Filing, filing_id)
    if filing is None:
        return
    try:
        html = _download_once(db, edgar, filing)
        if len(html) > MAX_DOCUMENT_CHARS:
            raise IngestError("The filing is too large for this server to process.")
        sections = split_into_sections(html_to_paragraphs(html), filing.form_type)
        if not sections:
            raise IngestError("The filing has no readable text.")
        _embed_and_store(db, filing, sections, embedder, batch_size)
    except Exception as error:
        # Whatever went wrong, undo the half-done work and leave a note on the
        # filing, so the reader sees a reason and a way to retry instead of a
        # filing stuck at "ingesting" forever.
        db.rollback()
        logger.exception("Ingesting filing %s failed", filing_id)
        filing.status = FilingStatus.FAILED
        filing.error = _reason(error)
        db.commit()


def reprocess_filing(db: Session, embedder: Embedder, filing: Filing, batch_size: int) -> None:
    """Split and embed a ready filing again, from the copy of its HTML saved the first time.

    For use after the code that splits filings has changed. If anything goes
    wrong the error is raised and the filing keeps the text it had.
    """
    first_ingested = filing.ingested_at
    try:
        sections = split_into_sections(html_to_paragraphs(filing.raw_html or ""), filing.form_type)
        if not sections:
            raise IngestError("The filing has no readable text.")
        _embed_and_store(db, filing, sections, embedder, batch_size)
        # The daily limit counts filings by when they were ingested. This is
        # not a new filing, so it keeps its original time.
        filing.ingested_at = first_ingested
        db.commit()
    except Exception:
        db.rollback()
        raise


def explain(error: Exception) -> str:
    """A short explanation for the reader. Details stay in the server log."""
    return _reason(error)


def reset_interrupted_ingests() -> None:
    """Called when the app starts: nothing can still be ingesting from before a restart."""
    with SessionLocal() as db:
        db.execute(
            update(Filing)
            .where(Filing.status == FilingStatus.INGESTING)
            .values(
                status=FilingStatus.FAILED,
                error="The server restarted while this filing was being processed.",
            )
        )
        db.commit()


def _download_once(db: Session, edgar: EdgarClient, filing: Filing) -> str:
    """Return the filing's HTML, asking the SEC for it only if we never have before."""
    html = filing.raw_html
    if html is None:
        html = edgar.filing_document(filing.source_url)
        filing.raw_html = html
        # Saved straight away, in its own transaction: if a later step fails,
        # the retry starts from this copy and the SEC is not asked again.
        db.commit()
    return html


def _embed_and_store(
    db: Session,
    filing: Filing,
    sections: list[SectionText],
    embedder: Embedder,
    batch_size: int,
) -> None:
    passages_by_section = [split_into_passages(section.paragraphs) for section in sections]

    # Embed everything before touching the database. The slow, failure-prone
    # network calls are then over, and the writes below happen in one short
    # transaction: readers see either no sections or all of them, never half.
    all_texts = [text for texts in passages_by_section for text in texts]
    vectors: list[list[float]] = []
    for batch in batched(all_texts, batch_size):
        vectors.extend(embedder.embed(list(batch)))
    next_vector = iter(vectors)

    # Passages go too: the database deletes them along with their section.
    db.execute(delete(Section).where(Section.filing_id == filing.id))
    for position, (section, texts) in enumerate(zip(sections, passages_by_section, strict=True)):
        db.add(
            Section(
                filing_id=filing.id,
                position=position,
                item=section.item,
                title=section.title,
                passages=[
                    Passage(
                        filing_id=filing.id,
                        position=passage_position,
                        text=text,
                        embedding=next(next_vector),
                        embedding_model=embedder.model,
                    )
                    for passage_position, text in enumerate(texts)
                ],
            )
        )
    filing.status = FilingStatus.READY
    filing.error = None
    filing.ingested_at = datetime.now(UTC)
    db.commit()


def _reason(error: Exception) -> str:
    """A short explanation for the reader. Details stay in the server log."""
    if isinstance(error, IngestError):
        return str(error)
    if isinstance(error, EdgarUnavailable):
        return "The filing could not be downloaded from the SEC."
    if isinstance(error, EmbeddingError):
        return "The text could not be embedded. Try again later."
    return "Something unexpected went wrong while processing this filing."
