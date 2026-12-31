"""The watchlist: which companies a reader watches, and the newest report of each.

All of it comes from Footnote's own tables. The SEC is asked only when somebody
opens the page of a company or compares its reports, so a newer report than the one
listed may exist.

None of these functions commits. The route does.
"""

import re
from collections.abc import Sequence
from datetime import date, datetime

from sqlalchemy import Row, delete, select, true
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Company, Filing, User, WatchedCompany

MOST_WATCHED = 50

# The SEC writes a CIK with at most ten digits. int() alone would also read "+1",
# "1_0" and the digits of other alphabets as numbers.
CIK = re.compile(r"[0-9]{1,10}")
LARGEST_CIK = 2_147_483_647  # the largest number the column can hold


class WatchlistFull(Exception):
    """The reader watches as many companies as they may."""


class AccountGone(Exception):
    """The account was deleted while the request was on its way."""


def find_company_id(db: Session, cik: str) -> int | None:
    """The company with this CIK, or None if it is not stored or this is not a CIK at all."""
    if not CIK.fullmatch(cik) or int(cik) > LARGEST_CIK:
        return None
    return db.scalar(select(Company.id).where(Company.cik == int(cik)))


def watched_companies(
    db: Session, user_id: int
) -> Sequence[Row[int, str, list[str], datetime, str | None, date | None]]:
    """The reader's companies in no particular order, each with its newest filing if it has one."""
    # LATERAL runs this once for each company of the list, inside the one query.
    newest = (
        select(Filing.form_type, Filing.filing_date)
        .where(Filing.company_id == Company.id)
        .order_by(Filing.filing_date.desc(), Filing.id.desc())
        .limit(1)
        .lateral("newest")
    )
    query = (
        select(
            Company.cik,
            Company.name,
            Company.tickers,
            WatchedCompany.added_at,
            newest.c.form_type,
            newest.c.filing_date,
        )
        .join(WatchedCompany, WatchedCompany.company_id == Company.id)
        .outerjoin(newest, true())  # outer, so that a company without filings stays in the list
        .where(WatchedCompany.user_id == user_id)
    )
    return db.execute(query).all()


def watch(db: Session, user_id: int, company_id: int) -> None:
    """Put a company on the reader's list. One that is on it already stays as it is.

    The reader's row is locked first, for two reasons. Of two requests at the same
    moment, the second counts only after the first is saved, so they cannot both take
    the last place. And an account that is being deleted is gone once the lock is free,
    so nothing is added to it.

    Signing in, changing the password, deleting the account, saving an answer and deleting
    the whole history take the same lock before they change anything of the reader's. So
    all of them wait in one line, and no two can each hold what the other one needs.
    """
    locked = db.scalar(select(User.id).where(User.id == user_id).with_for_update())
    if locked is None:
        raise AccountGone
    watched = db.scalars(
        select(WatchedCompany.company_id).where(WatchedCompany.user_id == user_id)
    ).all()
    if company_id in watched:
        return
    if len(watched) >= MOST_WATCHED:
        raise WatchlistFull
    db.execute(
        insert(WatchedCompany)
        .values(user_id=user_id, company_id=company_id)
        .on_conflict_do_nothing()
    )


def stop_watching(db: Session, user_id: int, company_id: int) -> None:
    """Take a company off the reader's list, if it is on it.

    This needs no lock on the reader's row: it cannot make the list too long, and it
    waits for nothing while it holds the one row it deletes.
    """
    db.execute(
        delete(WatchedCompany).where(
            WatchedCompany.user_id == user_id, WatchedCompany.company_id == company_id
        )
    )
