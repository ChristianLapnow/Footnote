"""The question history: what a signed-in reader asked, and the answers they got.

An answer is saved as the last step of asking, after the model has written it. That can
take a minute, in which the reader may have signed out or deleted the account. So whether
the sign-in still works is decided here, at the moment of saving, and not before.

None of these functions commits. The route does.
"""

import re
from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, defer

from app.asking import OUTLINE_TITLE
from app.models import Company, Filing, Passage, SavedAnswer, Section, User
from app.schemas import AskOut, LinkedCitation, SavedCitation
from app.sessions import find_session

MOST_SAVED = 100

# int() alone would also read "+1", "1_0" and the digits of other alphabets as numbers.
ANSWER_ID = re.compile(r"[0-9]{1,10}")
LARGEST_ID = 2_147_483_647  # the largest number the column can hold

# How the title of a source ends that is not a passage but the list of risk headings.
OUTLINE_ENDING = f": {OUTLINE_TITLE}"


class SignInEnded(Exception):
    """The token does not work, or it stopped working while the answer was being written."""


def save_answer(db: Session, token: str, filing_id: int, answer: AskOut) -> int:
    """Put an answer in the history of the reader whose token this is. Returns its id.

    The reader's row is locked first, and then the token is looked up again. Changing the
    password and deleting the account take the same lock, so either they are finished and
    the token no longer works, or they wait until this answer is saved. The lock also makes
    two answers for the same reader take turns, so that both together leave the newest 100.
    """
    reader = find_session(db, token)
    if reader is not None:
        _lock_reader(db, reader.id)
        reader = find_session(db, token)
    if reader is None:
        raise SignInEnded

    filing = db.execute(
        select(
            Company.name,
            Company.tickers,
            Filing.form_type,
            Filing.period_end,
            Filing.filing_date,
        )
        .join(Filing, Filing.company_id == Company.id)
        .where(Filing.id == filing_id)
    ).one()
    saved = SavedAnswer(
        user_id=reader.id,
        filing_id=filing_id,
        question=answer.question,
        answered=answer.answered,
        answer=answer.answer,
        # Without the ids of the passage and its section, which processing the filing again changes.
        citations=[
            citation.model_dump(include=set(SavedCitation.model_fields))
            for citation in answer.citations
        ],
        company_name=filing.name,
        ticker=filing.tickers[0] if filing.tickers else None,
        form_type=filing.form_type,
        period_end=filing.period_end,
        filing_date=filing.filing_date,
    )
    db.add(saved)
    db.flush()  # sends the new row, which gives it its id
    _delete_all_but_the_newest(db, reader.id)
    return saved.id


def _lock_reader(db: Session, user_id: int) -> None:
    """Wait until nobody else is changing this reader, and keep others waiting until the commit.

    Always taken before any other row of the reader's: see watch() in watchlist.py.
    """
    db.execute(select(User.id).where(User.id == user_id).with_for_update())


def _delete_all_but_the_newest(db: Session, user_id: int) -> None:
    newest = (
        select(SavedAnswer.id)
        .where(SavedAnswer.user_id == user_id)
        .order_by(SavedAnswer.id.desc())
        .limit(MOST_SAVED)
    )
    db.execute(
        delete(SavedAnswer).where(SavedAnswer.user_id == user_id, SavedAnswer.id.not_in(newest))
    )


def saved_answers(db: Session, user_id: int) -> Sequence[SavedAnswer]:
    """Everything the reader has saved, newest first, without the answers and their sources."""
    query = (
        select(SavedAnswer)
        .where(SavedAnswer.user_id == user_id)
        .order_by(SavedAnswer.id.desc())
        # Not read, because the list does not show them and a hundred of them are large.
        .options(defer(SavedAnswer.answer), defer(SavedAnswer.citations))
    )
    return db.scalars(query).all()


def find_saved_answer(db: Session, user_id: int, answer_id: str) -> SavedAnswer | None:
    """One saved answer. None if there is none with this id, or if it is somebody else's."""
    number = _read_id(answer_id)
    if number is None:
        return None
    return db.scalar(
        select(SavedAnswer).where(SavedAnswer.id == number, SavedAnswer.user_id == user_id)
    )


def delete_saved_answer(db: Session, user_id: int, answer_id: str) -> bool:
    """Delete one saved answer. False if there is none with this id, or if it is somebody else's.

    This needs no lock on the reader's row: it waits for nothing while it holds the one
    row it deletes.
    """
    number = _read_id(answer_id)
    if number is None:
        return False
    deleted = db.scalar(
        delete(SavedAnswer)
        .where(SavedAnswer.id == number, SavedAnswer.user_id == user_id)
        .returning(SavedAnswer.id)
    )
    return deleted is not None


def delete_history(db: Session, user_id: int) -> None:
    """Delete everything the reader has saved, also an answer that is being saved right now."""
    _lock_reader(db, user_id)
    db.execute(delete(SavedAnswer).where(SavedAnswer.user_id == user_id))


def _read_id(typed: str) -> int | None:
    if not ANSWER_ID.fullmatch(typed) or int(typed) > LARGEST_ID:
        return None
    return int(typed)


def link_citations(db: Session, saved: SavedAnswer) -> list[LinkedCitation]:
    """The sources of a saved answer, each with where it is in the filing as stored now.

    The filing may have been processed again since, which gives every section and passage a
    new id and can change where a passage begins and ends. So for each source this looks for

    1. a passage with exactly the same text, if there are several the one in the same section;
    2. or else the section, by its item and title;
    3. or else nothing: the page then shows the source without a link.

    The list of risk headings is not a passage, so for that one it starts with step 2.
    """
    citations = [SavedCitation.model_validate(citation) for citation in saved.citations]
    # One query for all of them: every section of the filing, together with the passages in
    # it that have the text of a source, or with no passage. They are in reading order.
    places = db.execute(
        select(
            Section.id.label("section_id"),
            Section.item,
            Section.title,
            Passage.id.label("passage_id"),
            Passage.text,
        )
        .outerjoin(
            Passage,
            (Passage.section_id == Section.id)
            & Passage.text.in_([citation.text for citation in citations]),
        )
        .where(Section.filing_id == saved.filing_id)
        .order_by(Section.position, Passage.position)
    ).all()

    linked = []
    for citation in citations:
        title = citation.section_title.removesuffix(OUTLINE_ENDING)
        is_outline = title != citation.section_title
        same_section = [p for p in places if (p.item, p.title) == (citation.section_item, title)]
        # The places in the same section are looked at first, so one of them wins.
        same_text = [p for p in [*same_section, *places] if p.text == citation.text]
        section_id, passage_id = None, None
        if same_text and not is_outline:
            section_id, passage_id = same_text[0].section_id, same_text[0].passage_id
        elif same_section:
            section_id = same_section[0].section_id
        linked.append(
            LinkedCitation(**citation.model_dump(), section_id=section_id, passage_id=passage_id)
        )
    return linked
