"""The companies a signed-in reader watches."""

from fastapi import APIRouter, HTTPException

from app.companies import readable_name
from app.db import DbSession
from app.deps import SignedIn, sign_in_ended
from app.routes.private import PrivateRoute
from app.schemas import LatestFiling, WatchedCompanyOut
from app.watchlist import (
    MOST_WATCHED,
    AccountGone,
    WatchlistFull,
    find_company_id,
    stop_watching,
    watch,
    watched_companies,
)

UNKNOWN_COMPANY = "Footnote does not know this company."
LIST_IS_FULL = f"You can watch at most {MOST_WATCHED} companies. Stop watching one to add another."

router = APIRouter(route_class=PrivateRoute)


@router.get("/watchlist")
def get_watchlist(user: SignedIn, db: DbSession) -> list[WatchedCompanyOut]:
    """The reader's companies in order of their names."""
    companies = [
        WatchedCompanyOut(
            cik=row.cik,
            name=readable_name(row.name),
            tickers=row.tickers,
            latest_filing=(
                None
                if row.filing_date is None
                else LatestFiling(form_type=row.form_type, filing_date=row.filing_date)
            ),
            added_at=row.added_at,
        )
        for row in watched_companies(db, user.id)
    ]
    # Sorted here and not by the database, which only has the names as the SEC writes them.
    return sorted(companies, key=lambda company: (company.name.casefold(), company.cik))


# In both routes below `cik` is text, so that anything typed there is a company
# Footnote does not know, and not FastAPI's own error about a number.


@router.put("/watchlist/{cik}", status_code=204)
def watch_company(cik: str, user: SignedIn, db: DbSession) -> None:
    """Watch a company. Doing it twice is fine and changes nothing."""
    company_id = find_company_id(db, cik)
    if company_id is None:
        raise HTTPException(404, UNKNOWN_COMPANY)
    try:
        watch(db, user.id, company_id)
    except AccountGone as error:
        raise sign_in_ended() from error
    except WatchlistFull as error:
        raise HTTPException(409, LIST_IS_FULL) from error
    db.commit()  # also lets go of the lock, before the answer is sent


@router.delete("/watchlist/{cik}", status_code=204)
def stop_watching_company(cik: str, user: SignedIn, db: DbSession) -> None:
    """Stop watching a company. It is fine if it was not watched, or does not exist."""
    company_id = find_company_id(db, cik)
    if company_id is not None:
        stop_watching(db, user.id, company_id)
        db.commit()
