"""Searching one filing for the passages closest in meaning to a question."""

import math
import re
import zlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.ai import EmbeddingError
from app.answering import ANSWERS_OFF_MESSAGE
from app.config import get_settings
from app.deps import get_embedder
from app.main import app
from app.models import EMBEDDING_DIMENSIONS, Passage
from tests.fake_sec import FakeSec, filing_row
from tests.sample_filing import SAMPLE_10K_HTML

ARCHIVE = "https://www.sec.gov/Archives/edgar/data/1234567"


class WordEmbedder:
    """Gives texts that share words vectors that point the same way.

    The app's own fake embedder makes vectors with no meaning, so it cannot
    show that a search finds the right passage. This one counts words, which
    is meaning enough for a test: no network, and the same answer every time.
    """

    model = "words"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        counts = [0.0] * EMBEDDING_DIMENSIONS
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            counts[zlib.crc32(word.encode()) % EMBEDDING_DIMENSIONS] += 1.0
        length = math.sqrt(sum(count * count for count in counts)) or 1.0
        return [count / length for count in counts]


class EmbedderThatFailsOnQuestions(WordEmbedder):
    def embed_query(self, text: str) -> list[float]:
        raise EmbeddingError("the provider is down")


@pytest.fixture
def filing_ids(client: TestClient, sec: FakeSec) -> list[int]:
    """Two annual reports with the same text. The first is ready to read; the second is listed."""
    app.dependency_overrides[get_embedder] = WordEmbedder
    sec.add_company(
        "EXMP",
        1234567,
        "Example Corp",
        [
            filing_row(
                "10-K", "0001234567-25-000001", "2025-02-01", "2024-12-31", "exmp-20241231.htm"
            ),
            filing_row(
                "10-K", "0001234567-24-000001", "2024-02-01", "2023-12-31", "exmp-20231231.htm"
            ),
        ],
    )
    sec.add_document(f"{ARCHIVE}/000123456725000001/exmp-20241231.htm", SAMPLE_10K_HTML)
    sec.add_document(f"{ARCHIVE}/000123456724000001/exmp-20231231.htm", SAMPLE_10K_HTML)
    ids = [filing["id"] for filing in client.get("/companies/EXMP").json()["filings"]]
    client.post(f"/filings/{ids[0]}/ingest")
    return ids


@pytest.fixture
def filing_id(filing_ids: list[int]) -> int:
    return filing_ids[0]


def test_the_passage_closest_to_the_question_comes_first(
    client: TestClient, filing_id: int
) -> None:
    question = "Did the company sell more widgets at higher prices?"

    response = client.get(f"/filings/{filing_id}/search", params={"q": question})

    assert response.status_code == 200
    body = response.json()
    assert body["question"] == question
    best = body["results"][0]
    assert "Revenue grew 10% because we sold more widgets at higher prices." in best["text"]
    assert best["section_item"] == "Item 7"
    # Enough to link to the passage in the reader.
    section = client.get(f"/filings/{filing_id}/sections/{best['section_id']}").json()
    assert best["passage_id"] in [passage["id"] for passage in section["passages"]]
    assert best["section_title"] == section["title"]


def test_each_result_previews_the_part_of_the_passage_closest_to_the_question(
    client: TestClient, filing_id: int, db: Session
) -> None:
    question = "Did the company sell more widgets at higher prices?"
    found = client.get(f"/filings/{filing_id}/search", params={"q": question}).json()["results"]
    filler = "Nothing in this sentence has anything to do with it at all. " * 12
    ending = "Widgets sold at higher prices."
    db.execute(
        update(Passage).where(Passage.id == found[0]["passage_id"]).values(text=filler + ending)
    )
    db.commit()

    results = client.get(f"/filings/{filing_id}/search", params={"q": question}).json()["results"]

    changed = next(r for r in results if r["passage_id"] == found[0]["passage_id"])
    assert changed["excerpt"] == "…" + ending
    assert all(result["excerpt"] for result in results)


def test_results_are_ordered_from_closest_to_furthest(client: TestClient, filing_id: int) -> None:
    response = client.get(
        f"/filings/{filing_id}/search", params={"q": "When was the company founded?"}
    )

    results = response.json()["results"]
    assert "founded in 1985" in results[0]["text"]
    scores = [result["score"] for result in results]
    assert scores == sorted(scores, reverse=True)
    assert scores[0] > scores[-1]


def test_at_most_five_passages_come_back_unless_another_number_is_asked_for(
    client: TestClient, filing_id: int
) -> None:
    question = {"q": "What could reduce revenue?"}

    by_default = client.get(f"/filings/{filing_id}/search", params=question)
    two = client.get(f"/filings/{filing_id}/search", params={**question, "limit": 2})

    assert len(by_default.json()["results"]) == 5
    assert len(two.json()["results"]) == 2


def test_only_the_filing_that_was_asked_about_is_searched(
    client: TestClient, filing_ids: list[int]
) -> None:
    first, second = filing_ids
    client.post(f"/filings/{second}/ingest")  # the same text, so every passage has a twin
    own_sections = {
        section["id"] for section in client.get(f"/filings/{second}").json()["sections"]
    }

    response = client.get(f"/filings/{second}/search", params={"q": "price of steel"})

    results = response.json()["results"]
    assert len(results) == 5
    assert {result["section_id"] for result in results} <= own_sections


def test_a_filing_that_is_not_ready_cannot_be_searched(
    client: TestClient, filing_ids: list[int]
) -> None:
    listed = filing_ids[1]

    response = client.get(f"/filings/{listed}/search", params={"q": "anything"})

    assert response.status_code == 409
    assert response.json()["detail"] == "This filing has not been processed yet."


def test_an_unknown_filing_is_a_404(client: TestClient) -> None:
    assert client.get("/filings/999999/search", params={"q": "anything"}).status_code == 404


def test_a_blank_question_is_refused(client: TestClient, filing_id: int) -> None:
    response = client.get(f"/filings/{filing_id}/search", params={"q": "   "})

    assert response.status_code == 400
    assert response.json()["detail"] == "Type a question first."


def test_a_question_that_is_too_long_is_refused(client: TestClient, filing_id: int) -> None:
    response = client.get(f"/filings/{filing_id}/search", params={"q": "why " * 200})

    assert response.status_code == 400
    assert "500 characters" in response.json()["detail"]


def test_a_question_that_cannot_be_embedded_is_a_502(client: TestClient, filing_id: int) -> None:
    app.dependency_overrides[get_embedder] = EmbedderThatFailsOnQuestions

    response = client.get(f"/filings/{filing_id}/search", params={"q": "anything"})

    assert response.status_code == 502
    assert response.json()["detail"] == "The question could not be processed. Try again later."


def test_passages_embedded_by_another_model_are_not_compared(
    client: TestClient, filing_id: int, db: Session
) -> None:
    # As after switching EMBEDDING_PROVIDER: the stored vectors came from a
    # different model than the one that would embed the question.
    db.execute(update(Passage).values(embedding_model="some-other-model"))
    db.commit()

    response = client.get(f"/filings/{filing_id}/search", params={"q": "anything"})

    assert response.status_code == 409
    assert "different embedding model" in response.json()["detail"]


def test_where_answering_is_off_searching_is_off_too_and_embeds_nothing(
    client: TestClient, filing_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On the public site a search would be a paid embedding call, so there is none."""
    asked: list[str] = []

    class Recording(WordEmbedder):
        def embed_query(self, text: str) -> list[float]:
            asked.append(text)
            return super().embed_query(text)

    app.dependency_overrides[get_embedder] = Recording
    monkeypatch.setattr(get_settings(), "answer_provider", "off")

    response = client.get(f"/filings/{filing_id}/search", params={"q": "Who are the suppliers?"})

    assert response.status_code == 503
    assert response.json()["detail"] == ANSWERS_OFF_MESSAGE
    assert asked == []
