"""The shapes of the JSON this API sends back.

These are separate from the database models on purpose: the API only exposes
the fields listed here, so adding a database column never leaks it by accident.
"""

from datetime import date

from pydantic import BaseModel, ConfigDict


class FilingOut(BaseModel):
    # from_attributes lets pydantic build this straight from a database row object.
    model_config = ConfigDict(from_attributes=True)

    id: int
    accession_number: str
    form_type: str
    filing_date: date
    period_end: date | None
    source_url: str
    status: str


class CompanyOut(BaseModel):
    cik: int
    name: str
    tickers: list[str]
    filings: list[FilingOut]
