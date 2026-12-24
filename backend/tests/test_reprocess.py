"""Processing stored filings again after the way they are split up has changed."""

from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai import EmbeddingError, FakeEmbedder
from app.models import Filing, Passage
from app.reprocess import reprocess
from tests.fake_sec import FakeSec, filing_row
from tests.sample_filing import SAMPLE_10K_HTML

DOCUMENT_URL = (
    "https://www.sec.gov/Archives/edgar/data/1234567/000123456725000001/exmp-20241231.htm"
)


def ingested_filing(client: TestClient, sec: FakeSec) -> int:
    """A company with one annual report that has been ingested. Returns the filing's id."""
    row = filing_row(
        "10-K", "0001234567-25-000001", "2025-02-01", "2024-12-31", "exmp-20241231.htm"
    )
    sec.add_company("EXMP", 1234567, "Example Corp", [row])
    sec.add_document(DOCUMENT_URL, SAMPLE_10K_HTML)
    filing_id: int = client.get("/companies/EXMP").json()["filings"][0]["id"]
    client.post(f"/filings/{filing_id}/ingest")
    return filing_id


def stored_text(db: Session) -> list[str]:
    db.expire_all()  # read what is in the database now, not what this session remembers
    return list(db.scalars(select(Passage.text).order_by(Passage.id)))


class BrokenEmbedder:
    model = "broken"

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise EmbeddingError("the provider is down")

    def embed_query(self, text: str) -> list[float]:
        raise EmbeddingError("the provider is down")


def test_a_ready_filing_is_split_again_from_its_saved_copy(
    client: TestClient, sec: FakeSec, db: Session
) -> None:
    filing_id = ingested_filing(client, sec)
    fresh = stored_text(db)
    first_ingested = db.scalar(select(Filing.ingested_at).where(Filing.id == filing_id))
    db.execute(update(Passage).values(text="split the old way"))
    db.commit()
    requests_before = len(sec.requests)
    lines: list[str] = []

    problems = reprocess(db, FakeEmbedder(), batch_size=8, report=lines.append)

    assert problems == 0
    assert stored_text(db) == fresh
    assert len(sec.requests) == requests_before  # the SEC is not asked again
    filing = client.get(f"/filings/{filing_id}").json()
    assert filing["status"] == "ready"
    # It still counts as ingested when it first was, so the daily limit is not used up.
    assert db.scalar(select(Filing.ingested_at).where(Filing.id == filing_id)) == first_ingested
    assert lines == ["EXMP 10-K filed 2025-02-01: done", "1 of 1 filings processed again."]


def test_a_filing_that_was_never_ingested_is_left_alone(
    client: TestClient, sec: FakeSec, db: Session
) -> None:
    sec.add_company(
        "EXMP",
        1234567,
        "Example Corp",
        [filing_row("10-K", "0001234567-25-000001", "2025-02-01", "2024-12-31", "exmp.htm")],
    )
    client.get("/companies/EXMP")
    lines: list[str] = []

    problems = reprocess(db, FakeEmbedder(), batch_size=8, report=lines.append)

    assert problems == 0
    assert lines == ["0 of 0 filings processed again."]


def test_a_filing_that_cannot_be_embedded_keeps_its_old_text(
    client: TestClient, sec: FakeSec, db: Session
) -> None:
    filing_id = ingested_filing(client, sec)
    before = stored_text(db)
    lines: list[str] = []

    problems = reprocess(db, BrokenEmbedder(), batch_size=8, report=lines.append)

    assert problems == 1
    assert stored_text(db) == before
    assert client.get(f"/filings/{filing_id}").json()["status"] == "ready"
    assert lines == [
        "EXMP 10-K filed 2025-02-01: failed. The text could not be embedded. Try again later.",
        "0 of 1 filings processed again.",
    ]
