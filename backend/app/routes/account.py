"""Accounts: sign up, sign in, sign out, change the password, delete the account.

Wherever a password is asked for, the same steps follow in the same order:

1. Count the attempt, or refuse it, before the password is looked at.
2. Read the stored hash, and let go of the database connection.
3. Check the password. This is slow on purpose, which is why step 2 lets go.
   If it is right, the count of step 1 starts again.
4. Lock the user's row and look again: the password may have been changed, or
   the account deleted, while step 3 was busy. Only then do what was asked.
"""

import re
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as AnyHTTPException

from app.attempts import (
    TooManyAttempts,
    TooManySignUps,
    clear_sign_in_attempts,
    forget_name,
    record_sign_in_attempt,
    record_sign_up,
    sign_ups_today,
    take_back_attempt,
)
from app.config import get_settings
from app.db import DbSession
from app.deps import SignedIn, VisitorAddress, require_accounts_on, sign_in_ended
from app.models import User
from app.passwords import (
    ServerBusy,
    check_new_password,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.schemas import AccountOut, Credentials, PasswordChange, PasswordIn, SignInOut
from app.sessions import (
    SignedInUser,
    delete_expired_sessions,
    end_other_sessions,
    end_session,
    start_session,
)

# ASCII only. Letters of other alphabets can look exactly like these, and
# somebody could then have a name that looks like another reader's.
USERNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{2,29}")
USERNAME_RULE = (
    "A username is 3 to 30 letters, digits, - or _, and starts with a letter or a digit."
)

NAME_TAKEN = "That username is taken."
SIGN_IN_REFUSED = "The username or password is wrong."
WRONG_PASSWORD = "That password is wrong."

NO_STORE = {"Cache-Control": "no-store"}


def _sign_ups_used_up() -> str:
    limit = get_settings().max_signups_per_day
    noun = "account" if limit == 1 else "accounts"
    return (
        f"This site takes at most {limit} new {noun} a day, and today's are used up. "
        "Reading, asking and comparing work without one."
    )


class AccountRoute(APIRoute):
    """A route whose answers are about one reader.

    It adds to every answer, errors too, that browsers and proxies must not keep
    a copy. It also turns the errors that several of these routes share into
    answers, here once.
    """

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def handle_privately(request: Request) -> Response:
            try:
                response = await handle(request)
            except RequestValidationError:
                # FastAPI's own answer repeats what was sent, and that can be a password.
                raise HTTPException(
                    400, "This request is incomplete. Every field must be sent, as text.", NO_STORE
                ) from None
            except TooManyAttempts as error:
                raise HTTPException(
                    429, "Too many wrong passwords. Try again in 15 minutes.", NO_STORE
                ) from error
            except TooManySignUps as error:
                raise HTTPException(429, _sign_ups_used_up(), NO_STORE) from error
            except ServerBusy as error:
                raise HTTPException(
                    503, "The server is busy. Try again in a moment.", NO_STORE
                ) from error
            except AnyHTTPException as error:
                error.headers = {**(error.headers or {}), **NO_STORE}
                raise
            response.headers.update(NO_STORE)
            return response

        return handle_privately


router = APIRouter(route_class=AccountRoute)


def tidy_username(typed: str) -> str:
    """The name as it is stored. Phones add a capital, password managers add spaces."""
    return typed.strip().lower()


@dataclass(frozen=True)
class CheckedPassword:
    """A password that was right, and the hash it was checked against."""

    user_id: int
    password_hash: str


def check_password(
    db: Session, username: str, password: str, address: str
) -> CheckedPassword | None:
    """Steps 1 to 3 above. None if the password is wrong or there is no such user."""
    attempt_id = record_sign_in_attempt(db, username, address)
    found = None
    # Any text can arrive here, also text that PostgreSQL cannot store and would
    # fail on. A name that breaks the rule belongs to nobody.
    if USERNAME.fullmatch(username):
        query = select(User.id, User.password_hash).where(User.username == username)
        found = db.execute(query).first()
        db.rollback()  # lets go of the database connection
    stored = found.password_hash if found else None
    try:
        is_right = verify_password(stored, password)
    except ServerBusy:
        take_back_attempt(db, attempt_id)  # nobody looked at the password, so it was not wrong
        db.commit()
        raise
    if not is_right or found is None:
        return None
    # Saved at once, not with the rest: whatever happens next, this password was right.
    clear_sign_in_attempts(db, username, address)
    db.commit()
    return CheckedPassword(found.id, found.password_hash)


def lock_user(db: Session, checked: CheckedPassword) -> User | None:
    """Step 4: the user as stored now. Nobody else can change or delete it until the next commit.

    The caller compares the hash with the one that was checked: another hash means
    another password. The exception is a hash made with older settings. A sign-in at
    the same moment may have replaced it by a new hash of the same password, and
    only checking again can tell, so the reader is asked to send it again.
    """
    user = db.get(User, checked.user_id, with_for_update=True)
    has_changed = user is not None and user.password_hash != checked.password_hash
    if has_changed and needs_rehash(checked.password_hash):
        raise HTTPException(409, "This account was changed at the same moment. Try again.")
    return user


def confirm_password(
    db: Session, user: SignedInUser, password: str, address: str
) -> CheckedPassword:
    """Steps 1 to 3 for somebody who is signed in already."""
    checked = check_password(db, user.username, password, address)
    if checked is None:
        raise HTTPException(403, WRONG_PASSWORD)
    return checked


def lock_confirmed_user(db: Session, checked: CheckedPassword) -> User:
    """Step 4 for somebody who is signed in already."""
    user = lock_user(db, checked)
    if user is None:
        raise sign_in_ended()
    if user.password_hash != checked.password_hash:
        raise HTTPException(403, WRONG_PASSWORD)
    return user


@router.post("/account", status_code=201, dependencies=[Depends(require_accounts_on)])
def sign_up(body: Credentials, db: DbSession) -> SignInOut:
    """Make an account and sign in to it."""
    # Checked before the capitals go: the lower case of the sign for kelvin is a plain k.
    if not USERNAME.fullmatch(body.username.strip()):
        raise HTTPException(400, USERNAME_RULE)
    username = tidy_username(body.username)
    try:
        check_new_password(username, body.password)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error

    # Both of these are checked again below. Here they save the slow hashing.
    if sign_ups_today(db) >= get_settings().max_signups_per_day:
        raise TooManySignUps
    if db.scalar(select(User.id).where(User.username == username)) is not None:
        raise HTTPException(409, NAME_TAKEN)
    db.rollback()  # lets go of the database connection

    user = User(username=username, password_hash=hash_password(body.password))
    record_sign_up(db)
    db.add(user)
    try:
        db.flush()  # sends the new row, and with it finds out whether the name is still free
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, NAME_TAKEN) from error
    token, expires_at = start_session(db, user.id)
    db.commit()
    return SignInOut(username=username, token=token, expires_at=expires_at)


@router.post("/session", dependencies=[Depends(require_accounts_on)])
def sign_in(body: Credentials, db: DbSession, address: VisitorAddress) -> SignInOut:
    """Exchange a username and a password for a token.

    An unknown name and a wrong password get the same answer after the same
    amount of work, so that nobody can find out here who has an account.
    """
    username = tidy_username(body.username)
    checked = check_password(db, username, body.password, address)
    if checked is None:
        raise HTTPException(401, SIGN_IN_REFUSED)
    new_hash = checked.password_hash
    if needs_rehash(new_hash):
        # The settings have been made stronger since. This is the only moment to
        # follow, because it is the only one at which the password is known.
        new_hash = hash_password(body.password)

    user = lock_user(db, checked)
    if user is None or user.password_hash != checked.password_hash:
        raise HTTPException(401, SIGN_IN_REFUSED)
    user.password_hash = new_hash
    delete_expired_sessions(db)
    token, expires_at = start_session(db, user.id)
    db.commit()
    return SignInOut(username=username, token=token, expires_at=expires_at)


@router.delete("/session", status_code=204)
def sign_out(user: SignedIn, db: DbSession) -> None:
    """End the sign-in that this request came with. Others of the same reader go on."""
    end_session(db, user)
    db.commit()


@router.get("/account")
def get_account(user: SignedIn) -> AccountOut:
    return AccountOut(username=user.username, created_at=user.created_at)


@router.post("/account/password", status_code=204)
def change_password(
    body: PasswordChange, user: SignedIn, db: DbSession, address: VisitorAddress
) -> None:
    """Set a new password, and end every other sign-in of this reader.

    Somebody who changes a password often does so because another person knows
    the old one, and that person must not stay signed in.
    """
    try:
        check_new_password(user.username, body.new_password)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    checked = confirm_password(db, user, body.password, address)
    new_hash = hash_password(body.new_password)

    lock_confirmed_user(db, checked).password_hash = new_hash
    end_other_sessions(db, user)
    db.commit()


@router.post("/account/delete", status_code=204)
def delete_account(
    body: PasswordIn, user: SignedIn, db: DbSession, address: VisitorAddress
) -> None:
    """Delete the reader and everything that belongs to them.

    The database deletes the rows of every table that refers to the user along
    with it (ON DELETE CASCADE). Attempts do not refer to a user, so they go here.
    """
    checked = confirm_password(db, user, body.password, address)

    db.delete(lock_confirmed_user(db, checked))
    forget_name(db, user.username)
    db.commit()
