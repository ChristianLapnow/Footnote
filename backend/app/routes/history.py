"""The questions a signed-in reader asked, with their answers. They are saved in routes/ask.py."""

from fastapi import APIRouter, HTTPException

from app.companies import readable_name
from app.db import DbSession
from app.deps import SignedIn
from app.history import (
    delete_history,
    delete_saved_answer,
    find_saved_answer,
    link_citations,
    saved_answers,
)
from app.models import SavedAnswer
from app.routes.private import PrivateRoute
from app.schemas import SavedAnswerOut, SavedAnswerSummary, SavedFiling

NO_SUCH_ANSWER = "This saved answer does not exist."

router = APIRouter(route_class=PrivateRoute)


def _summary(saved: SavedAnswer) -> SavedAnswerSummary:
    return SavedAnswerSummary(
        id=saved.id,
        question=saved.question,
        answered=saved.answered,
        asked_at=saved.asked_at,
        filing=SavedFiling(
            id=saved.filing_id,
            form_type=saved.form_type,
            period_end=saved.period_end,
            filing_date=saved.filing_date,
            company_name=readable_name(saved.company_name),
            ticker=saved.ticker,
        ),
    )


@router.get("/history")
def get_history(user: SignedIn, db: DbSession) -> list[SavedAnswerSummary]:
    """The reader's questions, newest first. The answers come one at a time, from the next route."""
    return [_summary(saved) for saved in saved_answers(db, user.id)]


@router.delete("/history", status_code=204)
def delete_whole_history(user: SignedIn, db: DbSession) -> None:
    """Delete every saved answer of the reader. It is fine if there are none."""
    delete_history(db, user.id)
    db.commit()


@router.api_route("/history/", methods=["GET", "DELETE"], include_in_schema=False)
def answer_without_an_id(user: SignedIn) -> None:
    """An empty id is one that does not exist.

    Without this route FastAPI would send "DELETE /history/" on to "DELETE /history", and a
    page that lost the id of one answer would delete them all.
    """
    raise HTTPException(404, NO_SUCH_ANSWER)


# In both routes below `answer_id` is text, so that anything typed there is an answer that
# does not exist, and not FastAPI's own error about a number.


@router.get("/history/{answer_id}")
def get_saved_answer(answer_id: str, user: SignedIn, db: DbSession) -> SavedAnswerOut:
    """One answer as it was given, with links into the filing as it is stored now."""
    saved = find_saved_answer(db, user.id, answer_id)
    if saved is None:
        raise HTTPException(404, NO_SUCH_ANSWER)
    return SavedAnswerOut(
        **_summary(saved).model_dump(),
        answer=saved.answer,
        citations=link_citations(db, saved),
    )


@router.delete("/history/{answer_id}", status_code=204)
def delete_one_answer(answer_id: str, user: SignedIn, db: DbSession) -> None:
    """Delete one saved answer."""
    if not delete_saved_answer(db, user.id, answer_id):
        raise HTTPException(404, NO_SUCH_ANSWER)
    db.commit()
