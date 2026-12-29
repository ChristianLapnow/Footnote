"""Ingesting a filing: download it once, split it up, embed it, and serve it for reading."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai import EmbeddingError
from app.compare import section_lines, split_into_risks
from app.config import get_settings
from app.deps import get_embedder
from app.main import app
from app.models import EMBEDDING_DIMENSIONS, Filing, Passage
from tests.fake_sec import FakeSec, filing_row
from tests.sample_filing import (
    MDA,
    RISKS,
    RUN_IN_10K_HTML,
    RUN_IN_MDA,
    RUN_IN_RISKS,
    SAMPLE_10K_HTML,
)

DOCUMENT_URL = (
    "https://www.sec.gov/Archives/edgar/data/1234567/000123456725000001/exmp-20241231.htm"
)
OLDER_DOCUMENT_URL = (
    "https://www.sec.gov/Archives/edgar/data/1234567/000123456724000001/exmp-20231231.htm"
)


@pytest.fixture
def filing_ids(client: TestClient, sec: FakeSec) -> list[int]:
    """A company with two annual reports that the app has listed but not yet ingested."""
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
    sec.add_document(DOCUMENT_URL, SAMPLE_10K_HTML)
    sec.add_document(OLDER_DOCUMENT_URL, SAMPLE_10K_HTML)
    return [filing["id"] for filing in client.get("/companies/EXMP").json()["filings"]]


@pytest.fixture
def filing_id(filing_ids: list[int]) -> int:
    return filing_ids[0]


def document_downloads(sec: FakeSec) -> int:
    return sum(1 for request in sec.requests if str(request.url) == DOCUMENT_URL)


class BrokenEmbedder:
    model = "broken"

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise EmbeddingError("the provider is down")

    def embed_query(self, text: str) -> list[float]:
        raise EmbeddingError("the provider is down")


def test_ingesting_a_filing_makes_it_ready_to_read(client: TestClient, filing_id: int) -> None:
    started = client.post(f"/filings/{filing_id}/ingest")

    assert started.status_code == 202
    assert started.json()["status"] == "ingesting"
    # The work runs in the background. The test client waits for background
    # work to finish before it returns, so by now the filing is done.
    filing = client.get(f"/filings/{filing_id}").json()
    assert filing["status"] == "ready"
    assert filing["error"] is None
    assert filing["company_name"] == "Example Corp"
    assert filing["company_tickers"] == ["EXMP"]
    assert filing["form_type"] == "10-K"
    assert [(section["item"], section["title"]) for section in filing["sections"]] == [
        ("", "Cover page"),
        ("Item 1", "Business"),
        ("Item 1A", "Risk Factors"),
        ("Item 7", MDA),
    ]


def test_a_section_is_served_as_its_passages_in_order(client: TestClient, filing_id: int) -> None:
    client.post(f"/filings/{filing_id}/ingest")
    sections = client.get(f"/filings/{filing_id}").json()["sections"]
    risk_factors = next(section for section in sections if section["item"] == "Item 1A")

    response = client.get(f"/filings/{filing_id}/sections/{risk_factors['id']}")

    assert response.status_code == 200
    section = response.json()
    assert (section["item"], section["title"]) == ("Item 1A", "Risk Factors")
    passages = section["passages"]
    assert len(passages) > 1  # the section is too long for one passage
    assert [passage["position"] for passage in passages] == list(range(len(passages)))
    assert "\n".join(passage["text"] for passage in passages) == "\n".join(RISKS)


def test_only_what_a_reader_would_see_is_stored(client: TestClient, filing_id: int) -> None:
    client.post(f"/filings/{filing_id}/ingest")
    filing = client.get(f"/filings/{filing_id}").json()

    text = ""
    for section in filing["sections"]:
        body = client.get(f"/filings/{filing_id}/sections/{section['id']}").json()
        text += "\n".join(passage["text"] for passage in body["passages"]) + "\n"

    assert "HIDDEN-XBRL-FACTS" not in text
    assert "Example Corp designs, makes and sells widgets to customers in forty countries." in text
    assert "Revenue | $1,100 | $1,000" in text


def test_a_risk_heading_in_bold_before_its_text_is_stored_on_a_line_of_its_own(
    client: TestClient, sec: FakeSec, filing_id: int
) -> None:
    sec.add_document(DOCUMENT_URL, RUN_IN_10K_HTML)
    client.post(f"/filings/{filing_id}/ingest")

    passages = {
        section["item"]: client.get(f"/filings/{filing_id}/sections/{section['id']}").json()[
            "passages"
        ]
        for section in client.get(f"/filings/{filing_id}").json()["sections"]
    }

    risk_factors = [(passage["id"], passage["text"]) for passage in passages["Item 1A"]]
    assert "\n".join(text for _, text in risk_factors).split("\n") == [
        "GENERAL RISK FACTORS",
        *[line for risk in RUN_IN_RISKS for line in risk],
    ]
    assert [risk.heading for risk in split_into_risks(section_lines(risk_factors))] == [
        heading for heading, _ in RUN_IN_RISKS
    ]
    # Everywhere else such a paragraph stays one line, as it is on screen.
    assert "\n".join(passage["text"] for passage in passages["Item 7"]).split("\n") == [
        " ".join(RUN_IN_MDA),
        "2024 | 2023",
        "Revenue | $1,100 | $1,000",
        "Net income | $120 | $95",
    ]


def test_every_passage_is_stored_with_its_embedding(
    client: TestClient, filing_id: int, db: Session
) -> None:
    client.post(f"/filings/{filing_id}/ingest")

    rows = db.execute(select(Passage.embedding, Passage.embedding_model)).all()

    assert len(rows) > 3
    assert all(len(row.embedding) == EMBEDDING_DIMENSIONS for row in rows)
    assert {row.embedding_model for row in rows} == {"fake"}


def test_a_failed_ingest_says_why_and_can_be_retried(
    client: TestClient, sec: FakeSec, filing_id: int
) -> None:
    del sec.pages[DOCUMENT_URL]  # the SEC answers 404 for the document

    client.post(f"/filings/{filing_id}/ingest")

    failed = client.get(f"/filings/{filing_id}").json()
    assert failed["status"] == "failed"
    assert failed["error"] == "The filing could not be downloaded from the SEC."
    assert failed["sections"] == []

    sec.add_document(DOCUMENT_URL, SAMPLE_10K_HTML)
    retried = client.post(f"/filings/{filing_id}/ingest")

    assert retried.status_code == 202
    ready = client.get(f"/filings/{filing_id}").json()
    assert ready["status"] == "ready"
    assert ready["error"] is None


def test_a_filing_is_downloaded_from_the_sec_only_once(
    client: TestClient, sec: FakeSec, filing_id: int
) -> None:
    # The first attempt downloads the filing, then fails at the embedding step.
    app.dependency_overrides[get_embedder] = BrokenEmbedder
    client.post(f"/filings/{filing_id}/ingest")
    failed = client.get(f"/filings/{filing_id}").json()
    assert failed["status"] == "failed"
    assert failed["error"] == "The text could not be embedded. Try again later."

    # The retry succeeds, using the copy saved in the database.
    del app.dependency_overrides[get_embedder]
    client.post(f"/filings/{filing_id}/ingest")

    assert client.get(f"/filings/{filing_id}").json()["status"] == "ready"
    assert document_downloads(sec) == 1


def test_a_filing_that_is_ready_is_not_ingested_again(
    client: TestClient, sec: FakeSec, filing_id: int
) -> None:
    client.post(f"/filings/{filing_id}/ingest")
    before = client.get(f"/filings/{filing_id}").json()

    again = client.post(f"/filings/{filing_id}/ingest")

    assert again.status_code == 200
    assert again.json()["status"] == "ready"
    assert client.get(f"/filings/{filing_id}").json() == before  # same sections, same ids
    assert document_downloads(sec) == 1


def test_a_filing_already_being_ingested_is_not_started_twice(
    client: TestClient, sec: FakeSec, filing_id: int, db: Session
) -> None:
    db.execute(update(Filing).where(Filing.id == filing_id).values(status="ingesting"))
    db.commit()

    response = client.post(f"/filings/{filing_id}/ingest")

    assert response.status_code == 200
    assert response.json()["status"] == "ingesting"
    assert document_downloads(sec) == 0


def test_the_daily_limit_stops_further_ingests(
    client: TestClient, filing_ids: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_ingests_per_day", 1)
    first, second = filing_ids
    client.post(f"/filings/{first}/ingest")

    refused = client.post(f"/filings/{second}/ingest")

    assert refused.status_code == 429
    assert "1 new filings a day" in refused.json()["detail"]
    assert client.get(f"/filings/{second}").json()["status"] == "listed"
    # Filings that are already processed stay readable.
    assert client.get(f"/filings/{first}").json()["status"] == "ready"


def test_a_filing_with_no_text_fails_with_a_reason(
    client: TestClient, sec: FakeSec, filing_id: int
) -> None:
    sec.add_document(DOCUMENT_URL, "<html><body><div> </div></body></html>")

    client.post(f"/filings/{filing_id}/ingest")

    filing = client.get(f"/filings/{filing_id}").json()
    assert filing["status"] == "failed"
    assert filing["error"] == "The filing has no readable text."


def test_an_ingest_cut_short_by_a_restart_is_marked_failed(
    client: TestClient, filing_id: int, db: Session
) -> None:
    db.execute(update(Filing).where(Filing.id == filing_id).values(status="ingesting"))
    db.commit()

    with TestClient(app):  # starting the app again is what a restart does
        pass

    filing = client.get(f"/filings/{filing_id}").json()
    assert filing["status"] == "failed"
    assert "restarted" in filing["error"]


def test_unknown_ids_are_404s(client: TestClient, filing_ids: list[int]) -> None:
    first, second = filing_ids
    client.post(f"/filings/{first}/ingest")
    section_of_first = client.get(f"/filings/{first}").json()["sections"][0]["id"]

    assert client.get("/filings/999999").status_code == 404
    assert client.post("/filings/999999/ingest").status_code == 404
    assert client.get(f"/filings/{first}/sections/999999").status_code == 404
    # A real section, but asked for under the wrong filing.
    assert client.get(f"/filings/{second}/sections/{section_of_first}").status_code == 404
