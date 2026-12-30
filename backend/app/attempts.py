"""Counting wrong passwords and new accounts, to limit both.

The counts are in the database and not in memory, because the public server is
stopped when nobody uses it and would forget them.
"""

import hashlib
import hmac
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AccountAttempt, AttemptKind

# How long a wrong password counts, and how many are allowed in that time. The
# limit for a name only holds for one address, so nobody can lock a reader out
# from somewhere else. There is no limit for the whole site, because one script
# could then lock everybody out.
WINDOW = timedelta(minutes=15)
MOST_FOR_ONE_NAME = 10
MOST_FROM_ONE_ADDRESS = 50

KEPT_FOR = timedelta(hours=24)

# Any number will do, as long as nothing else in the app uses the same one.
ATTEMPTS_LOCK = 7_301_002


class TooManyAttempts(Exception):
    """Too many wrong passwords for this name or from this address."""


class TooManySignUps(Exception):
    """The new accounts of the day are used up."""


def _keyed_hash(value: str) -> str:
    """A name or an address in a form that can be counted but not read.

    A plain hash would not hide an address: there are few enough of them to hash
    them all and compare. That takes the key, which is not in the database.
    """
    key = get_settings().ip_hash_key.get_secret_value().encode()
    # "surrogatepass" because the name is whatever somebody typed: see passwords.py.
    return hmac.new(key, value.encode("utf-8", "surrogatepass"), hashlib.sha256).hexdigest()


def _take_turns(db: Session) -> None:
    """Let requests that count something do so one after the other, until the next commit.

    Otherwise many at the same moment would all see "one left" and all go through.
    """
    db.execute(select(func.pg_advisory_xact_lock(ATTEMPTS_LOCK)))


def record_sign_in_attempt(db: Session, username: str, address: str) -> int:
    """Write down that a password is about to be checked, or raise TooManyAttempts.

    This comes before the check, so an attempt counts as wrong until the
    password turns out to be right. An attempt that is refused is not written
    down: trying again too early does not make the wait longer. Returns the id of
    the attempt, for take_back_attempt.
    """
    name_hash, address_hash = _keyed_hash(username), _keyed_hash(address)
    _take_turns(db)
    delete_old_attempts(db)
    counts = select(
        func.count().label("from_address"),
        func.count().filter(AccountAttempt.name_hash == name_hash).label("for_name"),
    ).where(
        AccountAttempt.kind == AttemptKind.SIGN_IN,
        AccountAttempt.address_hash == address_hash,
        AccountAttempt.at > datetime.now(UTC) - WINDOW,
    )
    earlier = db.execute(counts).one()
    too_many = (
        earlier.for_name >= MOST_FOR_ONE_NAME or earlier.from_address >= MOST_FROM_ONE_ADDRESS
    )
    if too_many:
        db.commit()  # keeps what was tidied up, and lets go of the lock
        raise TooManyAttempts
    attempt = AccountAttempt(
        kind=AttemptKind.SIGN_IN, name_hash=name_hash, address_hash=address_hash
    )
    db.add(attempt)
    db.flush()  # sends the new row, which gives it its id
    attempt_id = attempt.id
    db.commit()  # lets go of the lock and of the database connection
    return attempt_id


def take_back_attempt(db: Session, attempt_id: int) -> None:
    """The password was not checked after all, so this attempt counts for nothing."""
    db.execute(delete(AccountAttempt).where(AccountAttempt.id == attempt_id))


def clear_sign_in_attempts(db: Session, username: str, address: str) -> None:
    """The password was right: the count for this name from this address starts again."""
    db.execute(
        delete(AccountAttempt).where(
            AccountAttempt.name_hash == _keyed_hash(username),
            AccountAttempt.address_hash == _keyed_hash(address),
        )
    )


def forget_name(db: Session, username: str) -> None:
    """Remove every attempt for this name, from any address."""
    db.execute(delete(AccountAttempt).where(AccountAttempt.name_hash == _keyed_hash(username)))


def sign_ups_today(db: Session) -> int:
    """How many accounts were made in the past 24 hours, deleted ones included."""
    since = datetime.now(UTC) - KEPT_FOR
    made = select(func.count()).where(
        AccountAttempt.kind == AttemptKind.SIGN_UP, AccountAttempt.at > since
    )
    return db.scalar(made) or 0


def record_sign_up(db: Session) -> None:
    """Count one new account, or raise TooManySignUps if the day's are used up.

    The caller commits, together with the account itself. If that fails, the
    account does not count either.
    """
    _take_turns(db)
    if sign_ups_today(db) >= get_settings().max_signups_per_day:
        raise TooManySignUps
    db.add(AccountAttempt(kind=AttemptKind.SIGN_UP))


def delete_old_attempts(db: Session) -> None:
    """Remove what is too old to count for anything. Skips locked rows: see sessions.py."""
    old = (
        select(AccountAttempt.id)
        .where(AccountAttempt.at <= datetime.now(UTC) - KEPT_FOR)
        .with_for_update(skip_locked=True)
    )
    db.execute(delete(AccountAttempt).where(AccountAttempt.id.in_(old)))
