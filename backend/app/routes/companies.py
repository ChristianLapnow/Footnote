"""Ticker search."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path

from app.companies import (
    find_company,
    normalize_ticker,
    readable_name,
    ready_companies,
    recent_filings,
)
from app.db import DbSession
from app.deps import Edgar
from app.schemas import CompanyOut, FilingOut, ReadyCompanyOut

router = APIRouter()

# Tickers are short and made of letters, digits, dots and dashes (BRK.B, BF-B).
# Anything else is rejected here, before it reaches the database or the SEC.
Ticker = Annotated[str, Path(pattern=r"^[A-Za-z0-9.\-]{1,10}$")]


@router.get("/companies")
def list_ready_companies(db: DbSession) -> list[ReadyCompanyOut]:
    """Companies with a filing that is ready to read, for the home page to suggest."""
    return [
        ReadyCompanyOut(ticker=company.tickers[0], name=readable_name(company.name))
        for company in ready_companies(db)
        if company.tickers
    ]


@router.get("/companies/{ticker}")
def get_company(ticker: Ticker, db: DbSession, edgar: Edgar) -> CompanyOut:
    """Resolve a ticker to a company and list its recent 10-K and 10-Q filings."""
    company = find_company(db, edgar, ticker)
    if company is None:
        raise HTTPException(404, f"No company found for ticker {normalize_ticker(ticker)}.")
    return CompanyOut(
        cik=company.cik,
        name=readable_name(company.name),
        tickers=company.tickers,
        filings=[FilingOut.model_validate(filing) for filing in recent_filings(db, company)],
    )
