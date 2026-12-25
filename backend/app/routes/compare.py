"""Comparing the Risk Factors of two annual reports of one company."""

from dataclasses import asdict
from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.companies import readable_name
from app.compare import ComparedRisk, Line, Risk, by_size, compare_risks, section_lines
from app.db import DbSession
from app.models import Company, Filing, FilingStatus, Passage, Section
from app.schemas import (
    ComparedFiling,
    ComparedRiskOut,
    ComparisonSummary,
    RiskChange,
    RiskFactorsComparison,
    RiskText,
)

router = APIRouter()

RISK_FACTORS_ITEM = "Item 1A"
ANNUAL_REPORT = "10-K"


def _reported_on(filing: Filing) -> date:
    """The day a report covers up to. A few old filings lack it; the filing date stands in."""
    return filing.period_end or filing.filing_date


def _risk_factors(db: Session, filing: Filing) -> tuple[int, list[Line]]:
    """The id of a report's Risk Factors section and its lines, or the reason there are none."""
    year = _reported_on(filing).year
    if filing.status != FilingStatus.READY:
        raise HTTPException(
            409,
            f"The annual report for {year} has not been processed yet. "
            "Open it once to process it, then compare again.",
        )
    section_ids = db.scalars(
        select(Section.id)
        .where(Section.filing_id == filing.id, Section.item == RISK_FACTORS_ITEM)
        .order_by(Section.position)
    ).all()
    # A filing whose table of contents was also taken for a section has two
    # "Item 1A"s. The real one is the one with the most text.
    best: tuple[int, list[Line]] | None = None
    most = 0
    for section_id in section_ids:
        # Only the two columns needed: a passage's vector is large and unused here.
        rows = db.execute(
            select(Passage.id, Passage.text)
            .where(Passage.section_id == section_id)
            .order_by(Passage.position)
        ).all()
        length = sum(len(text) for _, text in rows)
        if length > most:
            most = length
            best = (section_id, section_lines((passage_id, text) for passage_id, text in rows))
    if best is None:
        raise HTTPException(
            409,
            f"The annual report for {year} has no separate Risk Factors section, "
            "so it cannot be compared.",
        )
    return best


def _filing_out(filing: Filing, section_id: int) -> ComparedFiling:
    return ComparedFiling(
        filing_id=filing.id,
        period_end=filing.period_end,
        filing_date=filing.filing_date,
        section_id=section_id,
    )


def _text_out(risk: Risk | None, section_id: int) -> RiskText | None:
    if risk is None:
        return None
    return RiskText(passage_id=risk.passage_id, section_id=section_id, text=risk.text)


def _risk_out(risk: ComparedRisk, older_section: int, newer_section: int) -> ComparedRiskOut:
    return ComparedRiskOut(
        status=risk.status,
        heading=risk.heading,
        similarity=risk.similarity,
        older=_text_out(risk.older, older_section),
        newer=_text_out(risk.newer, newer_section),
        changes=[RiskChange(**asdict(change)) for change in risk.changes],
        change_share=risk.change_share,
        words_added=risk.words_added,
        words_removed=risk.words_removed,
    )


# The largest id the database's integer column can hold. A larger number is
# refused as a bad request before it reaches the database, which would fail on it.
LARGEST_ID = 2**31 - 1


@router.get("/compare/risk-factors")
def compare_risk_factors(
    db: DbSession,
    older: Annotated[int, Query(ge=1, le=LARGEST_ID, description="The id of one annual report.")],
    newer: Annotated[
        int, Query(ge=1, le=LARGEST_ID, description="The id of another, of the same company.")
    ],
) -> RiskFactorsComparison:
    """Which risks were added, removed or changed between two annual reports.

    The two ids may come in either order: the report that covers the earlier
    year is always answered as `older`. The comparison is done in code, with no
    language model, so it costs nothing and is open on a server that answers
    no questions.
    """
    first, second = db.get(Filing, older), db.get(Filing, newer)
    if first is None or second is None:
        raise HTTPException(404, "No such filing.")
    if first.id == second.id:
        raise HTTPException(400, "Pick two different reports.")
    if first.company_id != second.company_id or {first.form_type, second.form_type} != {
        ANNUAL_REPORT
    }:
        raise HTTPException(
            400,
            "Risk Factors can be compared between two annual reports (10-K) of the same company.",
        )
    # Two reports for the same period (one was amended) fall back on the day
    # they were filed, and then on their ids, so the order never varies.
    earlier, later = sorted(
        (first, second), key=lambda filing: (_reported_on(filing), filing.filing_date, filing.id)
    )
    older_section, older_lines = _risk_factors(db, earlier)
    newer_section, newer_lines = _risk_factors(db, later)

    # Biggest changes first: see by_size for why.
    risks = by_size(compare_risks(older_lines, newer_lines))
    company = db.get_one(Company, earlier.company_id)
    counts = {status: 0 for status in ("added", "removed", "changed", "minor", "unchanged")}
    for risk in risks:
        counts[risk.status] += 1
    return RiskFactorsComparison(
        company_name=readable_name(company.name),
        company_tickers=company.tickers,
        older=_filing_out(earlier, older_section),
        newer=_filing_out(later, newer_section),
        summary=ComparisonSummary(**counts),
        risks=[_risk_out(risk, older_section, newer_section) for risk in risks],
    )
