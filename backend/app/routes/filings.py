"""Ingesting a filing and reading it section by section."""

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.companies import readable_name
from app.config import get_settings
from app.db import DbSession
from app.deps import Edgar, Embedding
from app.ingest.pipeline import claim_for_ingest, ingests_in_the_last_day, run_ingest
from app.models import Company, Filing, FilingStatus, Section
from app.schemas import FilingDetail, FilingOut, PassageOut, SectionOut, SectionSummary

router = APIRouter()


def _filing_or_404(db: Session, filing_id: int) -> Filing:
    filing = db.get(Filing, filing_id)
    if filing is None:
        raise HTTPException(404, "No such filing.")
    return filing


@router.get("/filings/{filing_id}")
def get_filing(filing_id: int, db: DbSession) -> FilingDetail:
    """A filing's details, its status, and the list of its sections once it is ready."""
    filing = _filing_or_404(db, filing_id)
    company = db.get_one(Company, filing.company_id)
    sections = db.scalars(
        select(Section).where(Section.filing_id == filing.id).order_by(Section.position)
    )
    return FilingDetail(
        **FilingOut.model_validate(filing).model_dump(),
        error=filing.error,
        company_name=readable_name(company.name),
        company_tickers=company.tickers,
        sections=[SectionSummary.model_validate(section) for section in sections],
        can_ask=get_settings().answers_enabled,
    )


@router.post("/filings/{filing_id}/ingest", status_code=202)
def start_ingest(
    filing_id: int,
    background: BackgroundTasks,
    response: Response,
    db: DbSession,
    edgar: Edgar,
    embedder: Embedding,
) -> FilingOut:
    """Start downloading and processing a filing. Answers at once; the work continues after.

    202 Accepted means the work has started. 200 means there was nothing to
    start, because the filing is already ready or already being processed.
    Either way the web app then polls GET /filings/{id} until the status changes.
    """
    filing = _filing_or_404(db, filing_id)
    settings = get_settings()
    if filing.status in (FilingStatus.LISTED, FilingStatus.FAILED):
        if ingests_in_the_last_day(db) >= settings.max_ingests_per_day:
            raise HTTPException(
                429,
                f"This site processes at most {settings.max_ingests_per_day} new filings a day, "
                "and today's are used up. Filings that are already processed can still be read.",
            )
        if claim_for_ingest(db, filing_id):
            background.add_task(
                run_ingest, filing_id, edgar, embedder, settings.embedding_batch_size
            )
            db.refresh(filing)
            return FilingOut.model_validate(filing)
        db.refresh(filing)  # another request claimed it a moment ago
    response.status_code = 200
    return FilingOut.model_validate(filing)


@router.get("/filings/{filing_id}/sections/{section_id}")
def get_section(filing_id: int, section_id: int, db: DbSession) -> SectionOut:
    """One section of a filing: its passages, in reading order."""
    section = db.get(Section, section_id)
    if section is None or section.filing_id != filing_id:
        raise HTTPException(404, "No such section in this filing.")
    return SectionOut(
        id=section.id,
        position=section.position,
        item=section.item,
        title=section.title,
        passages=[PassageOut.model_validate(passage) for passage in section.passages],
    )
