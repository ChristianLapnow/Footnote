"""Finding the passages of one filing closest in meaning to a question, called directly."""

import math
import re
import zlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai import EmbeddingError
from app.deps import get_embedder
from app.main import app
from app.models import EMBEDDING_DIMENSIONS, Passage
from app.retrieval import FoundPassage, NotSearchable, find_passages
from tests.fake_sec import FakeSec, filing_row
from tests.sample_filing import SAMPLE_10K_HTML

ARCHIVE = "https://www.sec.gov/Archives/edgar/data/1234567"


class WordEmbedder:
    """Gives texts that share words vectors that point the same way.

    The app's own fake embedder makes vectors with no meaning, so it cannot
    show that the right passage is found. This one counts words, which is
    meaning enough for a test: no network, and the same answer every time.
    """

    model = "words"

    def __init__(self) -> None:
        # Every question it was asked to embed, so a test can check that none was.
        self.questions: list[str] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        self.questions.append(text)
        return self._vector(text)

    @staticmethod
    def _vector(text: str) -> list[float]:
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
    client: TestClient, filing_id: int, db: Session
) -> None:
    question = "Did the company sell more widgets at higher prices?"

    found = find_passages(db, WordEmbedder(), filing_id, question, limit=5)

    best = found[0]
    assert isinstance(best, FoundPassage)
    assert "Revenue grew 10% because we sold more widgets at higher prices." in best.text
    assert best.section_item == "Item 7"
    # Enough to link to the passage in the reader.
    section = client.get(f"/filings/{filing_id}/sections/{best.section_id}").json()
    assert best.passage_id in [passage["id"] for passage in section["passages"]]
    assert best.section_title == section["title"]


def test_passages_are_ordered_from_closest_to_furthest(filing_id: int, db: Session) -> None:
    found = find_passages(db, WordEmbedder(), filing_id, "When was the company founded?", limit=5)

    assert "founded in 1985" in found[0].text
    scores = [passage.score for passage in found]
    assert scores == sorted(scores, reverse=True)
    assert scores[0] > scores[-1]


def test_no_more_passages_come_back_than_the_limit(filing_id: int, db: Session) -> None:
    question = "What could reduce revenue?"

    five = find_passages(db, WordEmbedder(), filing_id, question, limit=5)
    two = find_passages(db, WordEmbedder(), filing_id, question, limit=2)

    assert len(five) == 5
    assert len(two) == 2
    assert two == five[:2]


def test_only_the_filing_that_was_asked_about_is_searched(
    client: TestClient, filing_ids: list[int], db: Session
) -> None:
    first, second = filing_ids
    client.post(f"/filings/{second}/ingest")  # the same text, so every passage has a twin
    own_passages = set(db.scalars(select(Passage.id).where(Passage.filing_id == second)))

    found = find_passages(db, WordEmbedder(), second, "price of steel", limit=5)

    assert len(found) == 5
    assert {passage.passage_id for passage in found} <= own_passages


def test_passages_embedded_by_another_model_are_never_returned(filing_id: int, db: Session) -> None:
    question = "Did the company sell more widgets at higher prices?"
    # As when a filing was only partly processed again after switching
    # EMBEDDING_PROVIDER: the best match still carries the old model's vector.
    best = find_passages(db, WordEmbedder(), filing_id, question, limit=1)[0]
    db.execute(
        update(Passage)
        .where(Passage.id == best.passage_id)
        .values(embedding_model="some-other-model")
    )
    db.commit()
    passages_in_filing = len(list(db.scalars(select(Passage.id))))

    found = find_passages(db, WordEmbedder(), filing_id, question, limit=passages_in_filing)

    assert len(found) == passages_in_filing - 1
    assert best.passage_id not in [passage.passage_id for passage in found]


def test_a_filing_embedded_by_another_model_is_not_searchable_and_the_question_is_not_embedded(
    filing_id: int, db: Session
) -> None:
    # As after switching EMBEDDING_PROVIDER: the stored vectors came from a
    # different model than the one that would embed the question.
    db.execute(update(Passage).values(embedding_model="some-other-model"))
    db.commit()
    embedder = WordEmbedder()

    with pytest.raises(NotSearchable) as raised:
        find_passages(db, embedder, filing_id, "anything", limit=5)

    assert str(raised.value) == (
        "This filing was processed with a different embedding model than the one in use "
        "now, so it cannot be searched until it is processed again."
    )
    # Embedding can cost money, so it must not happen for a search that cannot succeed.
    assert embedder.questions == []


def test_a_question_that_cannot_be_embedded_raises_the_embedding_error_unchanged(
    filing_id: int, db: Session
) -> None:
    with pytest.raises(EmbeddingError, match="the provider is down"):
        find_passages(db, EmbedderThatFailsOnQuestions(), filing_id, "anything", limit=5)
