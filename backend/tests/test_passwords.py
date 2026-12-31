"""Which passwords are accepted, and how they are kept."""

import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor

import pytest
from argon2 import PasswordHasher

from app import passwords
from app.passwords import (
    DUMMY_HASH,
    ServerBusy,
    check_new_password,
    hash_password,
    needs_rehash,
    normalised,
    verify_password,
)

GOOD = "seven quiet walnut trees"


def refusal(password: str, username: str = "ann") -> str:
    """The sentence a new password is refused with, or "" if it is accepted."""
    try:
        check_new_password(username, password)
    except ValueError as error:
        return str(error)
    return ""


def letters(count: int) -> str:
    """A password of exactly this many characters that breaks no other rule."""
    return ("walnut trees grow quietly beside the river. " * 4)[:count]


# --- How a password is kept -----------------------------------------------------


def test_a_password_is_kept_only_as_an_argon2id_hash_with_the_settings_owasp_names() -> None:
    stored = hash_password(GOOD)

    assert stored.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert GOOD not in stored


def test_only_the_right_password_fits_its_hash() -> None:
    stored = hash_password(GOOD)

    assert verify_password(stored, GOOD) is True
    assert verify_password(stored, GOOD + "!") is False


def test_an_accent_typed_in_one_piece_or_in_two_is_the_same_password() -> None:
    in_one_piece = "caf\u00e9 au lait at noon"
    in_two = "cafe\u0301 au lait at noon"

    assert normalised(in_two) == in_one_piece
    assert verify_password(hash_password(in_one_piece), in_two) is True
    assert verify_password(hash_password(in_two), in_one_piece) is True


def test_only_accents_are_written_in_the_same_way_and_nothing_else_changes() -> None:
    # The form NFKC would also turn "\ufb01" into "fi" and "\u00b2" into "2". Changing to it
    # later would lock out everybody whose password has such a character.
    assert normalised("\ufb01ve m\u00b2 of \uff21") == "\ufb01ve m\u00b2 of \uff21"


def test_half_of_an_emoji_in_a_password_is_no_reason_to_fail() -> None:
    # JSON can carry half of a two-part character, which UTF-8 has no bytes for.
    password = GOOD + "\ud83d"

    assert verify_password(hash_password(password), password) is True


def test_without_a_hash_the_answer_is_no_even_for_the_password_behind_the_dummy() -> None:
    assert verify_password(None, GOOD) is False


def test_the_dummy_hash_costs_as_much_to_check_as_a_real_one() -> None:
    # Otherwise a quick "no" would tell that a username does not exist.
    assert needs_rehash(DUMMY_HASH) is False


def test_a_hash_made_with_other_settings_is_due_to_be_made_again() -> None:
    older = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(GOOD)

    assert needs_rehash(older) is True
    assert verify_password(older, GOOD) is True
    assert needs_rehash(hash_password(GOOD)) is False


# --- Two at a time ----------------------------------------------------------------


class SlowHasher(PasswordHasher):
    """Hashes for real, but waits for the test first, and notes how many were at it together."""

    def __init__(self) -> None:
        super().__init__(time_cost=1, memory_cost=8, parallelism=1)
        self.go_on = threading.Event()
        self.two_at_work = threading.Event()
        self.counting = threading.Lock()
        self.at_work = 0
        self.most_at_work = 0

    def hash(self, password: str | bytes, *, salt: bytes | None = None) -> str:
        with self.counting:
            self.at_work += 1
            self.most_at_work = max(self.most_at_work, self.at_work)
            if self.at_work == 2:
                self.two_at_work.set()
        self.go_on.wait(timeout=10)
        with self.counting:
            self.at_work -= 1
        return super().hash(password, salt=salt)


@pytest.fixture
def slow_hasher(monkeypatch: pytest.MonkeyPatch) -> SlowHasher:
    slow = SlowHasher()
    monkeypatch.setattr(passwords, "hasher", slow)
    return slow


def test_a_third_password_waits_until_one_of_two_is_done(slow_hasher: SlowHasher) -> None:
    with ThreadPoolExecutor(5) as threads:
        hashes = [threads.submit(hash_password, GOOD) for _ in range(5)]
        assert slow_hasher.two_at_work.wait(timeout=10)
        slow_hasher.go_on.set()

    assert all(done.result().startswith("$argon2id$") for done in hashes)
    assert slow_hasher.most_at_work == 2


def test_a_password_that_waits_too_long_is_told_that_the_server_is_busy(
    slow_hasher: SlowHasher, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(passwords, "LONGEST_WAIT_SECONDS", 0.05)

    with ThreadPoolExecutor(2) as threads:
        for _ in range(2):
            threads.submit(hash_password, GOOD)
        assert slow_hasher.two_at_work.wait(timeout=10)

        with pytest.raises(ServerBusy):
            hash_password(GOOD)
        with pytest.raises(ServerBusy):
            verify_password(None, GOOD)
        slow_hasher.go_on.set()

    assert hash_password(GOOD).startswith("$argon2id$")  # both places are free again


# --- Which passwords are accepted --------------------------------------------------


def test_a_password_has_15_to_128_characters() -> None:
    assert refusal(letters(14)) == (
        "A password needs at least 15 characters. A few unrelated words work well."
    )
    assert refusal(letters(15)) == ""
    assert refusal(letters(128)) == ""
    assert refusal(letters(129)) == "A password can have at most 128 characters."


def test_an_accent_typed_in_two_pieces_counts_as_one_character() -> None:
    in_two_pieces = unicodedata.normalize("NFD", "\u00e9\u00e8\u00ea\u00eb\u00e0" * 25 + "abc")

    assert len(in_two_pieces) > 128
    assert refusal(in_two_pieces) == ""
    assert "at least 15" in refusal(unicodedata.normalize("NFD", "\u00e9\u00e8\u00ea\u00eb" * 3))


@pytest.mark.parametrize(
    "password",
    ["my name is Wanda, hello", "I read FootNotes at night", "wandawandawandawanda"],
)
def test_a_password_may_not_contain_the_username_or_the_name_of_the_site(password: str) -> None:
    assert refusal(password, username="wanda") == (
        "A password must not contain the username or the name of this site."
    )


@pytest.mark.parametrize(
    "password",
    [
        "aaaaaaaaaaaaaaaaaaaa",
        "abcdabcdabcdabcdabcd",  # four different characters
        "correct horse battery staple",
        "CorrectHorseBatteryStaple",
        "123456789012345",
        "qwertyuiopasdfghjkl",
        "PasswordPassword",
    ],
)
def test_a_password_that_is_easy_to_guess_is_refused(password: str) -> None:
    assert refusal(password) == "That password is too easy to guess. Choose another."


def test_five_different_characters_are_enough() -> None:
    assert refusal("abcdeabcdeabcdeabcde") == ""
