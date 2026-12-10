"""Find a company by ticker and keep its list of filings in the database.

The database is a cache in front of the SEC: the first search for a ticker
asks the SEC, later searches are answered from our own tables, and the filing
list is refreshed once it is more than a day old.
"""

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Company, Filing, FilingStatus
from app.sec.client import CompanySubmissions, EdgarClient, EdgarUnavailable

REFRESH_AFTER = timedelta(hours=24)
FILINGS_SHOWN = 12  # roughly three years: 3 annual reports and 9 quarterly ones


# A note the SEC adds after some names, about the company's state or history:
# "COSTCO WHOLESALE CORP /NEW", "BANK OF AMERICA CORP /DE/".
SEC_NAME_NOTE = re.compile(r"(\s*/[A-Z]+/?)+$")

# Short words in capitals are usually abbreviations (CME, IBM) and stay in
# capitals, except these, which are ordinary words in company names.
SHORT_WORDS = {"INC", "CO", "LTD", "THE", "NEW", "ONE", "AIR", "OIL", "GAS", "BAY", "SUN"}
LOWER_WORDS = {"OF", "AND", "FOR", "ON", "IN", "AT"}  # small words inside a name


def readable_name(stored: str) -> str:
    """A company's name as people write it: "ABBOTT LABORATORIES" -> "Abbott Laboratories".

    The SEC keeps many names in capitals. A name that already has small letters
    was written that way by the company ("AbbVie Inc.") and is kept as it is.
    The stored name is not changed; this is only how it is shown.
    """
    name = SEC_NAME_NOTE.sub("", stored.strip())
    if any(char.islower() for char in name):
        return name
    words = name.split(" ")
    return " ".join(_readable_word(word, first=index == 0) for index, word in enumerate(words))


def _readable_word(word: str, first: bool) -> str:
    if word in LOWER_WORDS and not first:
        return word.lower()
    # Each part of a hyphenated name gets its own capital: Archer-Daniels-Midland.
    return "-".join(_readable_part(part) for part in word.split("-"))


def _readable_part(part: str) -> str:
    letters = re.sub(r"[^A-Z]", "", part)
    # Abbreviations (CME, IBM) and words with digits or "&" (3M, AT&T) stay in capitals.
    if not part.replace(".", "").isalpha() or (len(letters) <= 3 and letters not in SHORT_WORDS):
        return part
    # Mc names keep the capital after the prefix: McDonalds.
    return re.sub(r"^Mc([a-z])", lambda match: "Mc" + match.group(1).upper(), part.capitalize())


def normalize_ticker(raw: str) -> str:
    """Write a ticker the way the SEC does: upper case, with BRK.B as BRK-B."""
    return raw.strip().upper().replace(".", "-")


def find_company(db: Session, edgar: EdgarClient, raw_ticker: str) -> Company | None:
    """Return the company trading under a ticker, or None if the SEC knows no such ticker."""
    ticker = normalize_ticker(raw_ticker)
    company = db.scalar(select(Company).where(Company.tickers.contains([ticker])))
    if company is not None and not _is_stale(company):
        return company  # answered from the database, without calling the SEC

    cik = company.cik if company is not None else edgar.ticker_to_cik(ticker)
    if cik is None:
        return None
    try:
        submissions = edgar.company_submissions(cik)
    except EdgarUnavailable:
        if company is None:
            raise
        return company  # the SEC is down, but an older list beats an error page
    return _save(db, submissions, ticker)


def recent_filings(db: Session, company: Company) -> list[Filing]:
    """The company's latest annual and quarterly reports, newest first."""
    query = (
        select(Filing)
        .where(Filing.company_id == company.id)
        .order_by(Filing.filing_date.desc(), Filing.id.desc())
        .limit(FILINGS_SHOWN)
    )
    return list(db.scalars(query))


def ready_companies(db: Session, limit: int = 12) -> list[Company]:
    """Companies with at least one filing ready to read, in ticker order.

    These open at once, so the home page can offer them as places to start.
    """
    has_ready_filing = (
        select(Filing.id)
        .where(Filing.company_id == Company.id, Filing.status == FilingStatus.READY)
        .exists()
    )
    query = select(Company).where(has_ready_filing).order_by(Company.tickers[1]).limit(limit)
    return list(db.scalars(query))


def _is_stale(company: Company) -> bool:
    synced_at = company.filings_synced_at
    return synced_at is None or datetime.now(UTC) - synced_at > REFRESH_AFTER


def _save(db: Session, submissions: CompanySubmissions, ticker: str) -> Company:
    """Store what the SEC told us, adding only the filings we do not have yet.

    Both statements are "upserts" (INSERT ... ON CONFLICT). If two people
    search for the same new ticker at the same moment, a plain INSERT would
    fail for whichever request came second; an upsert lets both succeed.
    """
    details = {
        "name": submissions.name,
        # Include the ticker that was searched for, so the next search for it
        # is guaranteed to find this row.
        "tickers": sorted({*submissions.tickers, ticker}),
        "filings_synced_at": datetime.now(UTC),
    }
    company_id = db.scalar(
        insert(Company)
        .values(cik=submissions.cik, **details)
        .on_conflict_do_update(index_elements=[Company.cik], set_=details)
        .returning(Company.id)
    )
    if submissions.filings:
        rows = [
            {
                "company_id": company_id,
                "accession_number": filing.accession_number,
                "form_type": filing.form_type,
                "filing_date": filing.filing_date,
                "period_end": filing.period_end,
                "source_url": filing.source_url,
            }
            for filing in submissions.filings
        ]
        # Filings we already stored are skipped, so they keep their id and status.
        db.execute(
            insert(Filing).values(rows).on_conflict_do_nothing(index_elements=["accession_number"])
        )
    db.commit()
    # populate_existing re-reads the row, replacing any older copy this session holds.
    query = select(Company).where(Company.id == company_id)
    return db.execute(query.execution_options(populate_existing=True)).scalar_one()
