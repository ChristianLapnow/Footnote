"""Passwords: which ones are accepted, and how they are kept.

A password is never stored. What is stored is an Argon2id hash of it: a value
that is slow to compute and cannot be turned back into the password. Somebody
who stole the database would have to guess, and pay that cost for every guess.
"""

import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from threading import BoundedSemaphore

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

# NIST SP 800-63B-4 asks for at least 15 characters where a password is all
# there is, and for no rules about capitals, digits or symbols.
SHORTEST_PASSWORD = 15
LONGEST_PASSWORD = 128
FEWEST_DIFFERENT_CHARS = 5

SITE_NAME = "footnote"

# Long passwords that many people pick, in lower case and without spaces. This
# is a short list written by hand, not a list of leaked passwords.
COMMON_PASSWORDS = frozenset(
    {
        "0123456789abcdef",
        "1234567890123456",
        "12345678901234567890",
        "123456789012345",
        "123456789123456789",
        "1q2w3e4r5t6y7u8i",
        "1q2w3e4r5t6y7u8i9o0p",
        "1qaz2wsx3edc4rfv",
        "1qaz2wsx3edc4rfv5tgb",
        "abcdefghijklmno",
        "abcdefghijklmnop",
        "abcdefghijklmnopqrstuvwxyz",
        "changemechangeme",
        "correcthorsebatterystaple",
        "iloveyouiloveyou",
        "letmeinletmeinletmein",
        "mypasswordismypassword",
        "password12345678",
        "password123456789",
        "password123password123",
        "passwordpassword",
        "passwordpassword123",
        "qwerty1234567890",
        "qwertyqwertyqwerty",
        "qwertyuiop123456",
        "qwertyuiop1234567890",
        "qwertyuiopasdfgh",
        "qwertyuiopasdfghjkl",
        "qwertyuiopasdfghjklzxcvbnm",
        "thisisapassword",
        "thisismypassword",
    }
)

# Argon2id with 19 MiB of memory, 2 passes and 1 lane: the least that OWASP's
# Password Storage Cheat Sheet recommends. More would be stronger, but the
# public server has half a processor and 1 GB of memory.
hasher = PasswordHasher(time_cost=2, memory_cost=19_456, parallelism=1)

# The hash of a random password that nobody knows, made with the settings above.
# It is checked when a username does not exist: see verify_password.
DUMMY_HASH = (
    "$argon2id$v=19$m=19456,t=2,p=1"
    "$wAuWP4qs8rtnRAuoIVHdgQ$jWrbyV6zuVINXJTye/OUebb6pMuUwEEMkerbj8iyBwo"
)

# Every hash needs 19 MiB while it is made, so only two are made at a time. The
# others wait for a place, and are told that the server is busy if none comes free.
places = BoundedSemaphore(2)
LONGEST_WAIT_SECONDS = 10.0


class ServerBusy(Exception):
    """Too many passwords are being hashed at this moment."""


def normalised(password: str) -> str:
    """The password with every accent written in the same way.

    An é can be one character or an e followed by an accent, depending on the
    keyboard. They look the same, so they have to be the same password. This
    must never change: every stored hash was made from its result.
    """
    return unicodedata.normalize("NFC", password)


def check_new_password(username: str, password: str) -> None:
    """Refuse a password that is too short, too long or easy to guess.

    Raises ValueError with a sentence for the reader.
    """
    password = normalised(password)
    if len(password) < SHORTEST_PASSWORD:
        raise ValueError(
            f"A password needs at least {SHORTEST_PASSWORD} characters. "
            "A few unrelated words work well."
        )
    if len(password) > LONGEST_PASSWORD:
        raise ValueError(f"A password can have at most {LONGEST_PASSWORD} characters.")
    in_lower_case = password.lower()
    if username.lower() in in_lower_case or SITE_NAME in in_lower_case:
        raise ValueError("A password must not contain the username or the name of this site.")
    is_common = in_lower_case.replace(" ", "") in COMMON_PASSWORDS
    if is_common or len(set(password)) < FEWEST_DIFFERENT_CHARS:
        raise ValueError("That password is too easy to guess. Choose another.")


@contextmanager
def _a_place() -> Iterator[None]:
    """Wait for one of the two places, and give it back afterwards."""
    if not places.acquire(timeout=LONGEST_WAIT_SECONDS):
        raise ServerBusy
    try:
        yield
    finally:
        places.release()


def _as_bytes(password: str) -> bytes:
    # "surrogatepass" also accepts half of a two-part character such as an emoji.
    # JSON can carry one, and without this it would be a crash instead of a password.
    return normalised(password).encode("utf-8", "surrogatepass")


def hash_password(password: str) -> str:
    """The hash to store. It holds its own settings and a random salt."""
    with _a_place():
        return hasher.hash(_as_bytes(password))


def verify_password(stored: str | None, password: str) -> bool:
    """Whether this is the password that `stored` was made from.

    `stored` is None when there is no such user. A hash is then checked all the
    same, because an answer that comes back sooner would tell that the username
    does not exist.
    """
    with _a_place():
        try:
            hasher.verify(stored or DUMMY_HASH, _as_bytes(password))
        except VerifyMismatchError:
            return False
    return stored is not None


def needs_rehash(stored: str) -> bool:
    """Whether the hash was made with other settings than the ones above."""
    return hasher.check_needs_rehash(stored)
