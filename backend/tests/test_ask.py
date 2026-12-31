"""Asking a question about one filing and getting an answer that cites its passages."""

import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.answering import ANSWERS_OFF_MESSAGE, NOT_FOUND_ANSWER, AnswerError, Draft, Source
from app.config import get_settings
from app.deps import get_answerer, get_embedder
from app.excerpts import best_excerpt
from app.main import app
from app.models import Passage, Question
from tests.fake_sec import FakeSec, filing_row
from tests.sample_filing import SAMPLE_10K_HTML
from tests.test_account import new_user
from tests.test_search import EmbedderThatFailsOnQuestions, WordEmbedder

ARCHIVE = "https://www.sec.gov/Archives/edgar/data/1234567"
QUESTION = "Did the company sell more widgets at higher prices?"


class ScriptedAnswerer:
    """Stands in for the language model: says what the test tells it to, and records what it saw."""

    model = "scripted"

    def __init__(self, draft: Draft | None = None, error: Exception | None = None) -> None:
        self.draft = draft or Draft(answered=True, text="Revenue grew 10% [1].")
        self.error = error
        self.asked: list[tuple[str, list[Source]]] = []

    def answer(self, question: str, sources: list[Source]) -> Draft:
        self.asked.append((question, sources))
        if self.error:
            raise self.error
        return self.draft


def use(answerer: ScriptedAnswerer) -> ScriptedAnswerer:
    app.dependency_overrides[get_answerer] = lambda: answerer
    return answerer


@pytest.fixture
def filing_ids(client: TestClient, sec: FakeSec) -> list[int]:
    """Two annual reports with the same text. The first is ready to read; the second is listed."""
    app.dependency_overrides[get_embedder] = WordEmbedder
    rows = [
        filing_row("10-K", "0001234567-25-000001", "2025-02-01", "2024-12-31", "exmp-20241231.htm"),
        filing_row("10-K", "0001234567-24-000001", "2024-02-01", "2023-12-31", "exmp-20231231.htm"),
    ]
    sec.add_company("EXMP", 1234567, "Example Corp", rows)
    sec.add_document(f"{ARCHIVE}/000123456725000001/exmp-20241231.htm", SAMPLE_10K_HTML)
    ids = [filing["id"] for filing in client.get("/companies/EXMP").json()["filings"]]
    client.post(f"/filings/{ids[0]}/ingest")
    return ids


@pytest.fixture
def filing_id(filing_ids: list[int]) -> int:
    return filing_ids[0]


def ask(
    client: TestClient, filing_id: int, question: str = QUESTION, token: str | None = None
) -> httpx2.Response:
    headers = {} if token is None else {"Authorization": f"Bearer {token}"}
    return client.post(f"/filings/{filing_id}/ask", json={"question": question}, headers=headers)


def questions_stored(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Question)) or 0


# --- An answer with its sources ------------------------------------------------


def test_an_answer_comes_back_with_the_passage_it_cites(client: TestClient, filing_id: int) -> None:
    use(ScriptedAnswerer(Draft(answered=True, text="Revenue grew 10% [1].")))
    closest = client.get(f"/filings/{filing_id}/search", params={"q": QUESTION}).json()["results"]

    response = ask(client, filing_id)

    assert response.status_code == 200
    body = response.json()
    assert body["question"] == QUESTION
    assert body["answered"] is True
    assert body["answer"] == "Revenue grew 10% [1]."
    [citation] = body["citations"]
    assert citation == {
        "number": 1,
        "passage_id": closest[0]["passage_id"],
        "section_id": closest[0]["section_id"],
        "section_item": "Item 7",
        "section_title": closest[0]["section_title"],
        "text": closest[0]["text"],
        "excerpt": best_excerpt(closest[0]["text"], QUESTION, also="Revenue grew 10% [1]."),
    }


def test_a_citation_previews_the_part_of_its_passage_the_answer_rests_on(
    client: TestClient, filing_id: int, db: Session
) -> None:
    # Make the cited passage long, with the sentence that matters at its end.
    closest = client.get(f"/filings/{filing_id}/search", params={"q": QUESTION}).json()["results"]
    filler = "Nothing in this sentence has anything to do with it at all. " * 12
    ending = "Pelicans migrate in winter."
    db.execute(
        update(Passage).where(Passage.id == closest[0]["passage_id"]).values(text=filler + ending)
    )
    db.commit()
    use(ScriptedAnswerer(Draft(answered=True, text="Pelicans migrate in winter [1].")))

    [citation] = ask(client, filing_id).json()["citations"]

    assert citation["excerpt"] == "…" + ending
    assert citation["text"] == filler + ending


def test_the_model_is_given_the_closest_passages_numbered_from_one(
    client: TestClient, filing_id: int
) -> None:
    answerer = use(ScriptedAnswerer())
    closest = client.get(f"/filings/{filing_id}/search", params={"q": QUESTION, "limit": 6}).json()[
        "results"
    ]

    ask(client, filing_id)

    [(question, sources)] = answerer.asked
    assert question == QUESTION
    assert [source.number for source in sources] == list(range(1, len(closest) + 1))
    assert [source.text for source in sources] == [result["text"] for result in closest]
    assert sources[0].section.startswith("Item 7")


def test_a_citation_to_a_passage_that_was_not_retrieved_is_removed(
    client: TestClient, filing_id: int
) -> None:
    use(ScriptedAnswerer(Draft(answered=True, text="Revenue grew [1]. Profit doubled [99].")))

    body = ask(client, filing_id).json()

    assert "[99]" not in body["answer"]
    assert "[1]" in body["answer"]
    assert [citation["number"] for citation in body["citations"]] == [1]


def test_an_answer_whose_citations_are_all_invented_is_not_shown(
    client: TestClient, filing_id: int
) -> None:
    use(ScriptedAnswerer(Draft(answered=True, text="The share price will triple [42].")))

    body = ask(client, filing_id).json()

    assert body == {
        "question": QUESTION,
        "answered": False,
        "answer": NOT_FOUND_ANSWER,
        "citations": [],
        "saved_id": None,
        "sign_in_ended": False,
    }


def test_an_answer_without_any_citation_is_not_shown(client: TestClient, filing_id: int) -> None:
    use(ScriptedAnswerer(Draft(answered=True, text="Trust me, revenue grew.")))

    body = ask(client, filing_id).json()

    assert body["answered"] is False
    assert body["answer"] == NOT_FOUND_ANSWER


def test_when_the_filing_does_not_answer_the_question_it_says_so(
    client: TestClient, filing_id: int
) -> None:
    use(ScriptedAnswerer(Draft(answered=False, text="")))

    response = ask(client, filing_id)

    assert response.status_code == 200
    assert response.json()["answered"] is False
    assert response.json()["answer"] == NOT_FOUND_ANSWER
    assert response.json()["citations"] == []


def test_citations_are_numbered_in_the_order_the_answer_uses_them(
    client: TestClient, filing_id: int
) -> None:
    answerer = use(ScriptedAnswerer(Draft(answered=True, text="First [3]. Then [1], again [3].")))

    body = ask(client, filing_id).json()

    sources = answerer.asked[0][1]
    assert body["answer"] == "First [1]. Then [2], again [1]."
    assert [citation["number"] for citation in body["citations"]] == [1, 2]
    assert [citation["text"] for citation in body["citations"]] == [
        sources[2].text,
        sources[0].text,
    ]


# --- Questions that are refused ------------------------------------------------


def test_an_unknown_filing_is_not_found(client: TestClient) -> None:
    use(ScriptedAnswerer())

    assert ask(client, 999).status_code == 404


def test_an_empty_question_is_rejected(client: TestClient, filing_id: int) -> None:
    answerer = use(ScriptedAnswerer())

    response = ask(client, filing_id, "   ")

    assert response.status_code == 400
    assert answerer.asked == []


def test_a_very_long_question_is_rejected(client: TestClient, filing_id: int) -> None:
    use(ScriptedAnswerer())

    response = ask(client, filing_id, "why " * 200)

    assert response.status_code == 400
    assert "500 characters" in response.json()["detail"]


def test_a_filing_that_is_not_processed_cannot_be_asked_about(
    client: TestClient, filing_ids: list[int]
) -> None:
    use(ScriptedAnswerer())

    response = ask(client, filing_ids[1])

    assert response.status_code == 409


def test_a_filing_embedded_by_another_model_cannot_be_asked_about(
    client: TestClient, filing_id: int, db: Session
) -> None:
    answerer = use(ScriptedAnswerer())
    db.execute(update(Passage).values(embedding_model="another-model"))
    db.commit()

    response = ask(client, filing_id)

    assert response.status_code == 409
    assert "different embedding model" in response.json()["detail"]
    assert answerer.asked == []


# --- When a model fails ---------------------------------------------------------


def test_a_failing_answering_model_is_reported_with_what_to_do_about_it(
    client: TestClient, filing_id: int
) -> None:
    # AnswerError messages are written for readers: they say what to check, and
    # the provider's own words go to the log instead.
    use(ScriptedAnswerer(error=AnswerError("Ollama could not be reached.")))

    response = ask(client, filing_id)

    assert response.status_code == 502
    assert response.json()["detail"] == "Ollama could not be reached."


def test_a_failing_embedding_model_is_reported(client: TestClient, filing_id: int) -> None:
    answerer = use(ScriptedAnswerer())
    app.dependency_overrides[get_embedder] = EmbedderThatFailsOnQuestions

    response = ask(client, filing_id)

    assert response.status_code == 502
    assert answerer.asked == []


# --- A server where asking is turned off ----------------------------------------


def test_a_server_with_answers_turned_off_answers_no_question(
    client: TestClient, filing_id: int, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "answer_provider", "off")

    response = ask(client, filing_id)

    assert response.status_code == 503
    assert response.json()["detail"] == ANSWERS_OFF_MESSAGE
    assert questions_stored(db) == 0


def test_answers_are_off_unless_a_provider_is_chosen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANSWER_PROVIDER")  # the test setup chooses "fake"; undo that here

    from app.config import Settings

    assert Settings(_env_file=None).answers_enabled is False


def test_a_filing_says_whether_questions_can_be_asked(
    client: TestClient, filing_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.get(f"/filings/{filing_id}").json()["can_ask"] is True

    monkeypatch.setattr(get_settings(), "answer_provider", "off")

    assert client.get(f"/filings/{filing_id}").json()["can_ask"] is False


def test_with_the_fake_provider_the_whole_path_works_without_a_model(
    client: TestClient, filing_id: int
) -> None:
    body = ask(client, filing_id).json()

    assert body["answered"] is True
    assert body["citations"][0]["number"] == 1


# --- The daily limit -------------------------------------------------------------


def test_each_question_is_recorded(client: TestClient, filing_id: int, db: Session) -> None:
    use(ScriptedAnswerer())

    ask(client, filing_id)

    stored = db.scalars(select(Question)).one()
    assert stored.text == QUESTION
    assert stored.filing_id == filing_id


def test_questions_beyond_the_daily_limit_are_refused_before_any_model_is_used(
    client: TestClient, filing_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    answerer = use(ScriptedAnswerer())
    monkeypatch.setattr(get_settings(), "max_questions_per_day", 1)

    first = ask(client, filing_id)
    second = ask(client, filing_id)

    assert first.status_code == 200
    assert second.status_code == 429
    assert "at most 1 question" in second.json()["detail"]
    assert len(answerer.asked) == 1


def test_a_question_that_was_refused_does_not_count_towards_the_limit(
    client: TestClient, filing_id: int, db: Session
) -> None:
    use(ScriptedAnswerer())

    ask(client, filing_id, "   ")

    assert questions_stored(db) == 0


def test_questions_older_than_a_day_do_not_count(
    client: TestClient, filing_id: int, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(ScriptedAnswerer())
    monkeypatch.setattr(get_settings(), "max_questions_per_day", 1)
    ask(client, filing_id)
    db.execute(update(Question).values(asked_at=func.now() - func.make_interval(0, 0, 0, 2)))
    db.commit()

    assert ask(client, filing_id).status_code == 200


def test_a_question_that_could_not_be_answered_is_given_back_to_the_daily_limit(
    client: TestClient, filing_id: int, db: Session
) -> None:
    use(ScriptedAnswerer(error=AnswerError("Ollama could not be reached.")))

    assert ask(client, filing_id).status_code == 502

    assert questions_stored(db) == 0


def test_a_filing_that_cannot_be_searched_does_not_use_up_a_question(
    client: TestClient, filing_id: int, db: Session
) -> None:
    use(ScriptedAnswerer())
    db.execute(update(Passage).values(embedding_model="another-model"))
    db.commit()

    assert ask(client, filing_id).status_code == 409

    assert questions_stored(db) == 0


@pytest.mark.parametrize("signed_in", [False, True])
def test_the_database_is_let_go_of_while_the_model_writes(
    client: TestClient, filing_id: int, signed_in: bool
) -> None:
    """A model can take a minute. Holding a database connection that long would starve the site."""
    from app.db import engine

    held: list[int] = []

    class Watching(ScriptedAnswerer):
        def answer(self, question: str, sources: list[Source]) -> Draft:
            held.append(engine.pool.checkedout())  # type: ignore[attr-defined]
            return super().answer(question, sources)

    use(Watching())
    token = new_user(client) if signed_in else None

    response = ask(client, filing_id, token=token)

    assert response.status_code == 200
    assert held == [0]


def test_a_mistyped_provider_counts_as_off(
    client: TestClient, filing_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "answer_provider", "of")

    assert client.get(f"/filings/{filing_id}").json()["can_ask"] is False
    assert ask(client, filing_id).json()["detail"] == ANSWERS_OFF_MESSAGE
