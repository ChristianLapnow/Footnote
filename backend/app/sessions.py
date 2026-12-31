"""Sign-ins: who a token belongs to, and until when.

Signing in gives the browser a long random token, which it sends back with
every private request and with every question. None of these functions commits. The
route does, so that everything one request changes is saved together or not at all.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import User, UserSession

# Counted from signing in. Using the site does not make it longer.
SESSION_LIFETIME = timedelta(hours=24)


@dataclass(frozen=True)
class SignedInUser:
    id: int
    username: str
    created_at: datetime
    session_id: int  # which of the user's sign-ins this request came with


def _token_hash(token: str) -> str:
    """What is stored instead of the token.

    A fast hash is enough here. A password needs a slow one because people pick
    passwords that can be guessed; nobody can guess 32 random bytes.
    """
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, user_id: int) -> tuple[str, datetime]:
    """Sign the user in. Returns the token, which is not kept anywhere, and when it ends."""
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(UTC) + SESSION_LIFETIME
    db.add(UserSession(user_id=user_id, token_hash=_token_hash(token), expires_at=expires_at))
    return token, expires_at


def find_session(db: Session, token: str) -> SignedInUser | None:
    """Whose token this is, or None if it is unknown, signed out or expired."""
    found = db.execute(
        select(User.id, User.username, User.created_at, UserSession.id.label("session_id"))
        .join(UserSession, UserSession.user_id == User.id)
        .where(
            UserSession.token_hash == _token_hash(token),
            UserSession.expires_at > datetime.now(UTC),
        )
    ).first()
    if found is None:
        return None
    return SignedInUser(found.id, found.username, found.created_at, found.session_id)


def end_session(db: Session, user: SignedInUser) -> None:
    db.execute(delete(UserSession).where(UserSession.id == user.session_id))


def end_other_sessions(db: Session, user: SignedInUser) -> None:
    """Sign the user out everywhere except where this request came from."""
    db.execute(
        delete(UserSession).where(UserSession.user_id == user.id, UserSession.id != user.session_id)
    )


def delete_expired_sessions(db: Session) -> None:
    """Remove every sign-in that has ended by itself, whoever it belongs to.

    Rows that another request is deleting at this moment are skipped. Waiting
    for them could leave two requests each waiting for the other.
    """
    expired = (
        select(UserSession.id)
        .where(UserSession.expires_at <= datetime.now(UTC))
        .with_for_update(skip_locked=True)
    )
    db.execute(delete(UserSession).where(UserSession.id.in_(expired)))
