"""A question about risks in general: the model is also given the list of every risk's heading.

Six passages show the model six corners of a Risk Factors section that has
dozens of risks. The headings of that section are one-sentence summaries of
every risk, so the whole list fits in the prompt as one more source.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.answering import Draft, Source
from app.asking import (
    LONGEST_HEADING_CHARS,
    LONGEST_OUTLINE_CHARS,
    PASSAGES_PER_QUESTION,
    outline_text,
    risk_outline,
)
from app.deps import get_embedder
from app.main import app
from app.retrieval import FoundPassage
from tests.fake_sec import FakeSec, filing_row
from tests.sample_filing import RUN_IN_10K_HTML, RUN_IN_RISKS
from tests.test_ask import ARCHIVE, ScriptedAnswerer, ask, use
from tests.test_compare_route import report_with
from tests.test_search import WordEmbedder

# Eight risks, which fill a few passages between them. Every body says
# "danger" often, so a question about danger finds passages of this section.
SUBJECTS = ["steel", "retailers", "floods", "hackers", "tariffs", "strikes", "lawsuits", "fuel"]
RISKS = [
    (
        f"Trouble with {subject} could reduce our profit.",
        f"There is danger in {subject}. "
        + f"The danger from {subject} is real and may grow. " * 12,
    )
    for subject in SUBJECTS
]
ABOUT_RISKS = "What danger is there?"


class CitesItsLastSource(ScriptedAnswerer):
    def answer(self, question: str, sources: list[Source]) -> Draft:
        return Draft(answered=True, text=f"Fuel is one of the dangers [{sources[-1].number}].")


@pytest.fixture
def filing_id(client: TestClient, sec: FakeSec) -> int:
    app.dependency_overrides[get_embedder] = WordEmbedder
    row = filing_row("10-K", "0001234567-25-000001", "2025-02-01", "2024-12-31", "exmp.htm")
    sec.add_company("EXMP", 1234567, "Example Corp", [row])
    sec.add_document(f"{ARCHIVE}/000123456725000001/exmp.htm", report_with(RISKS))
    [filing] = client.get("/companies/EXMP").json()["filings"]
    client.post(f"/filings/{filing['id']}/ingest")
    return int(filing["id"])


def test_a_question_that_lands_in_risk_factors_also_gets_the_list_of_every_heading(
    client: TestClient, filing_id: int
) -> None:
    answerer = use(ScriptedAnswerer(Draft(answered=True, text="There is danger in steel [1].")))

    ask(client, filing_id, ABOUT_RISKS)

    [(_, sources)] = answerer.asked
    *passages, outline = sources
    assert 0 < len(passages) <= PASSAGES_PER_QUESTION
    assert outline.number == len(passages) + 1
    assert "list of the headings" in outline.section
    # Every risk is named, including the ones no passage was found for.
    assert outline.text.splitlines() == [f"- {heading}" for heading, _ in RISKS]


def test_an_answer_that_cites_the_list_links_to_the_start_of_the_section(
    client: TestClient, filing_id: int
) -> None:
    use(CitesItsLastSource())

    body = ask(client, filing_id, ABOUT_RISKS).json()

    assert body["answer"] == "Fuel is one of the dangers [1]."
    [citation] = body["citations"]
    assert citation["section_item"] == "Item 1A"
    assert "list of the headings" in citation["section_title"]
    assert "- Trouble with fuel could reduce our profit." in citation["text"]
    assert "fuel" in citation["excerpt"]
    section = client.get(f"/filings/{filing_id}/sections/{citation['section_id']}").json()
    assert citation["passage_id"] == section["passages"][0]["id"]


def passage(number: int, item: str) -> FoundPassage:
    return FoundPassage(number, 7 if item == "Item 1A" else 8, item, "A section", "Text.", 0.5)


def test_a_question_that_lands_mostly_elsewhere_gets_no_list(db: Session) -> None:
    # Two of six passages are from Risk Factors: the question is about something else.
    found = [
        passage(1, "Item 1A"),
        passage(2, "Item 1A"),
        *[passage(n, "Item 7") for n in (3, 4, 5, 6)],
    ]

    assert risk_outline(db, found) is None


def test_a_section_with_only_a_few_risks_gets_no_list(client: TestClient, sec: FakeSec) -> None:
    # Three headings add nothing to the passages, which already hold all three risks.
    app.dependency_overrides[get_embedder] = WordEmbedder
    row = filing_row("10-K", "0001234567-25-000002", "2025-02-01", "2024-12-31", "few.htm")
    sec.add_company("EXMP", 1234567, "Example Corp", [row])
    sec.add_document(f"{ARCHIVE}/000123456725000002/few.htm", report_with(RISKS[:3]))
    [filing] = client.get("/companies/EXMP").json()["filings"]
    client.post(f"/filings/{filing['id']}/ingest")
    answerer = use(ScriptedAnswerer())

    ask(client, filing["id"], ABOUT_RISKS)

    [(_, sources)] = answerer.asked
    assert any(source.section.startswith("Item 1A") for source in sources)
    assert all("list of the headings" not in source.section for source in sources)


def test_headings_that_run_into_the_text_are_listed_too(
    client: TestClient, sec: FakeSec, db: Session
) -> None:
    row = filing_row("10-K", "0001234567-25-000003", "2025-02-01", "2024-12-31", "run-in.htm")
    sec.add_company("EXMP", 1234567, "Example Corp", [row])
    sec.add_document(f"{ARCHIVE}/000123456725000003/run-in.htm", RUN_IN_10K_HTML)
    [filing] = client.get("/companies/EXMP").json()["filings"]
    client.post(f"/filings/{filing['id']}/ingest")
    sections = client.get(f"/filings/{filing['id']}").json()["sections"]
    [section_id] = [section["id"] for section in sections if section["item"] == "Item 1A"]

    found = FoundPassage(1, section_id, "Item 1A", "Risk Factors", "Text.", 0.5)
    outline = risk_outline(db, [found])

    assert outline is not None
    assert outline.text.splitlines() == [f"- {heading}" for heading, _ in RUN_IN_RISKS]


def test_the_list_names_every_risk_however_many_there_are() -> None:
    # Sixty long headings do not fit as they are. Each is cut shorter; none is dropped.
    headings = [
        f"Risk {n}: " + "trouble of this kind could reduce our profit " * 6 for n in range(60)
    ]

    lines = outline_text(headings).splitlines()

    assert len(lines) == 60
    assert all(line.startswith(f"- Risk {n}: ") for n, line in enumerate(lines))
    assert len(outline_text(headings)) <= LONGEST_OUTLINE_CHARS


def test_a_heading_that_is_cut_says_so() -> None:
    long = "Our business could suffer. " * 20  # 540 characters
    short = "Fuel prices could rise."

    cut, whole = outline_text([long, short]).splitlines()

    assert cut.endswith("…")
    assert len(cut) <= LONGEST_HEADING_CHARS + len("- …")
    assert whole == "- Fuel prices could rise."
