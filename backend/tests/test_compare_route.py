"""Comparing the Risk Factors of two annual reports through the API."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from tests.fake_sec import FakeSec, filing_row
from tests.sample_filing import RISKS, SAMPLE_10K_HTML

ARCHIVE = "https://www.sec.gov/Archives/edgar/data"
URL = "/compare/risk-factors"

Written = tuple[str, str]  # a risk as written: its heading, then its body

STEEL: Written = (
    "The price of steel could rise and reduce our profit.",
    "Steel is the main material in every widget we make. We buy it from four mills under "
    "contracts that last one year. When the price rises we cannot always pass the increase "
    "on to retailers, and our profit falls.",
)
RETAILERS: Written = (
    "We depend on a small number of large retailers.",
    "Three retailers account for most of our sales. None of them is bound to keep buying "
    "from us. Losing one of them would leave a factory idle for months.",
)
FACTORY: Written = (
    "A fire or flood at our only factory would stop production.",
    "All widgets are made in one building beside a river. The building has flooded twice "
    "before. Insurance would not cover the sales lost while it was rebuilt.",
)
CYBER: Written = (
    "An attack on our computer systems could expose customer data.",
    "We keep the names and addresses of two million customers. Criminals try to break into "
    "systems like ours every day. A breach would bring fines, lawsuits and lost trust.",
)
RETAILERS_EDITED: Written = (
    RETAILERS[0],
    RETAILERS[1].replace("for months", "for at least a year"),
)
INTRO = "Read these risks with care. Any of them could harm us. There may be others."

RISKS_2023 = [STEEL, RETAILERS, FACTORY]
# Two years on: one risk reworded, one dropped, one new, and the order changed.
RISKS_2025 = [CYBER, RETAILERS_EDITED, STEEL]

SAMPLE_RISKS_HTML = "".join(f"<div>{risk}</div>" for risk in RISKS)
ITEM_1A_HEADING = "<table><tr><td>Item 1A.</td><td>Risk Factors</td></tr></table>"


def report_with(risks: list[Written]) -> str:
    """The sample annual report with these risks as its Risk Factors."""
    paragraphs = [INTRO, *[paragraph for risk in risks for paragraph in risk]]
    assert SAMPLE_RISKS_HTML in SAMPLE_10K_HTML
    return SAMPLE_10K_HTML.replace(
        SAMPLE_RISKS_HTML, "".join(f"<div>{paragraph}</div>" for paragraph in paragraphs)
    )


def report_without_risk_factors() -> str:
    """The sample report with no "Item 1A" heading, so its risks are not a section apart."""
    assert ITEM_1A_HEADING in SAMPLE_10K_HTML
    return SAMPLE_10K_HTML.replace(ITEM_1A_HEADING, "").replace(
        "<tr><td>Item 1A.</td><td>Risk Factors</td><td>2</td></tr>", ""
    )


@pytest.fixture
def filings(client: TestClient, sec: FakeSec) -> dict[str, int]:
    """One company's reports by a short name, plus one report of another company.

    "2025" and "2023" are ready and differ; "2023-again" is ready with the same
    text as "2023"; "2022" is only listed; "2021" is ready but has no Risk
    Factors section; "quarterly" is a ready 10-Q.
    """
    documents = {
        "2025": ("10-K", "0001234567-26-000001", "2026-02-01", "2025-12-31", RISKS_2025),
        "2023": ("10-K", "0001234567-24-000001", "2024-02-01", "2023-12-31", RISKS_2023),
        "2023-again": ("10-K", "0001234567-24-000009", "2024-03-01", "2023-12-31", RISKS_2023),
        "2022": ("10-K", "0001234567-23-000001", "2023-02-01", "2022-12-31", RISKS_2023),
        "2021": ("10-K", "0001234567-22-000001", "2022-02-01", "2021-12-31", None),
        "quarterly": ("10-Q", "0001234567-25-000005", "2025-05-01", "2025-03-31", RISKS_2023),
    }
    sec.add_company(
        "EXMP",
        1234567,
        "EXAMPLE CORP /DE/",
        [
            filing_row(form, accession, filed, period, f"{name}.htm")
            for name, (form, accession, filed, period, _) in documents.items()
        ],
    )
    for name, (_, accession, _, _, risks) in documents.items():
        html = report_without_risk_factors() if risks is None else report_with(risks)
        sec.add_document(f"{ARCHIVE}/1234567/{accession.replace('-', '')}/{name}.htm", html)
    sec.add_company(
        "OTHR",
        7654321,
        "Other Corp",
        [filing_row("10-K", "0007654321-26-000001", "2026-02-01", "2025-12-31", "other.htm")],
    )
    sec.add_document(f"{ARCHIVE}/7654321/000765432126000001/other.htm", report_with(RISKS_2025))

    by_accession = {
        filing["accession_number"]: filing["id"]
        for ticker in ("EXMP", "OTHR")
        for filing in client.get(f"/companies/{ticker}").json()["filings"]
    }
    ids = {name: by_accession[accession] for name, (_, accession, *_) in documents.items()}
    ids["other-company"] = by_accession["0007654321-26-000001"]
    for name, filing_id in ids.items():
        if name != "2022":
            assert client.post(f"/filings/{filing_id}/ingest").status_code == 202
    return ids


def compare(client: TestClient, first: int, second: int) -> dict[str, Any]:
    response = client.get(URL, params={"older": first, "newer": second})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def test_two_reports_are_compared_risk_by_risk(client: TestClient, filings: dict[str, int]) -> None:
    body = compare(client, filings["2023"], filings["2025"])

    assert body["company_name"] == "Example Corp"
    assert body["company_tickers"] == ["EXMP"]
    assert body["summary"] == {"added": 1, "removed": 1, "changed": 1, "minor": 0, "unchanged": 1}
    # Biggest change first: a risk that came or went, then the reworded one.
    assert [(risk["status"], risk["heading"]) for risk in body["risks"]] == [
        ("added", CYBER[0]),
        ("removed", FACTORY[0]),
        ("changed", RETAILERS[0]),
        ("unchanged", STEEL[0]),
    ]


def test_the_report_for_the_earlier_year_is_the_older_one_whichever_way_round_it_is_asked(
    client: TestClient, filings: dict[str, int]
) -> None:
    one_way = compare(client, filings["2023"], filings["2025"])
    other_way = compare(client, filings["2025"], filings["2023"])

    assert other_way == one_way
    assert one_way["older"]["filing_id"] == filings["2023"]
    assert one_way["older"]["period_end"] == "2023-12-31"
    assert one_way["older"]["filing_date"] == "2024-02-01"
    assert one_way["newer"]["filing_id"] == filings["2025"]
    assert one_way["newer"]["period_end"] == "2025-12-31"


def test_each_kind_of_risk_has_the_texts_and_changes_that_belong_to_it(
    client: TestClient, filings: dict[str, int]
) -> None:
    added, removed, changed, unchanged = compare(client, filings["2023"], filings["2025"])["risks"]

    assert added["older"] is None
    assert added["newer"]["text"] == "\n".join(CYBER)
    assert (added["similarity"], added["changes"]) == (0.0, [])

    assert removed["newer"] is None
    assert removed["older"]["text"] == "\n".join(FACTORY)
    assert (removed["similarity"], removed["changes"]) == (0.0, [])

    assert unchanged["older"]["text"] == unchanged["newer"]["text"] == "\n".join(STEEL)
    assert (unchanged["similarity"], unchanged["changes"]) == (1.0, [])

    assert 0.0 < changed["similarity"] < 1.0
    assert {"op": "removed", "text": "months."} in changed["changes"]
    assert {"op": "added", "text": "at least a year."} in changed["changes"]
    assert {change["op"] for change in changed["changes"]} == {"same", "removed", "added"}
    kept_or_removed = [c["text"] for c in changed["changes"] if c["op"] != "added"]
    kept_or_added = [c["text"] for c in changed["changes"] if c["op"] != "removed"]
    assert "".join(kept_or_removed) == changed["older"]["text"] == "\n".join(RETAILERS)
    assert "".join(kept_or_added) == changed["newer"]["text"] == "\n".join(RETAILERS_EDITED)


def test_each_text_links_to_the_passage_of_its_own_report_that_the_risk_starts_in(
    client: TestClient, filings: dict[str, int]
) -> None:
    body = compare(client, filings["2023"], filings["2025"])

    for side in ("older", "newer"):
        filing_id, section_id = body[side]["filing_id"], body[side]["section_id"]
        section = client.get(f"/filings/{filing_id}/sections/{section_id}").json()
        assert section["item"] == "Item 1A"
        passages = {passage["id"]: passage["text"] for passage in section["passages"]}
        texts = [risk[side] for risk in body["risks"] if risk[side] is not None]
        assert len(texts) == 3
        for text in texts:
            assert text["section_id"] == section_id
            heading = text["text"].split("\n")[0]
            assert heading in passages[text["passage_id"]]


def test_two_reports_with_the_same_risk_factors_have_only_unchanged_risks(
    client: TestClient, filings: dict[str, int]
) -> None:
    body = compare(client, filings["2023"], filings["2023-again"])

    assert body["summary"] == {"added": 0, "removed": 0, "changed": 0, "minor": 0, "unchanged": 3}
    assert {risk["status"] for risk in body["risks"]} == {"unchanged"}
    # The same period, so the one filed first is the older.
    assert body["older"]["filing_id"] == filings["2023"]


def test_it_works_where_answering_questions_is_turned_off(
    client: TestClient, filings: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No model and no embedding is used, so the public site can offer it."""
    monkeypatch.setattr(get_settings(), "answer_provider", "off")

    body = compare(client, filings["2023"], filings["2025"])

    assert body["summary"]["added"] == 1


def test_an_unknown_filing_is_a_404(client: TestClient, filings: dict[str, int]) -> None:
    for params in (
        {"older": 999999, "newer": filings["2025"]},
        {"older": filings["2023"], "newer": 999999},
    ):
        response = client.get(URL, params=params)

        assert response.status_code == 404
        assert response.json()["detail"] == "No such filing."


def test_a_report_cannot_be_compared_with_itself(
    client: TestClient, filings: dict[str, int]
) -> None:
    response = client.get(URL, params={"older": filings["2025"], "newer": filings["2025"]})

    assert response.status_code == 400
    assert response.json()["detail"] == "Pick two different reports."


@pytest.mark.parametrize("other", ["other-company", "quarterly"])
def test_only_two_annual_reports_of_the_same_company_can_be_compared(
    client: TestClient, filings: dict[str, int], other: str
) -> None:
    response = client.get(URL, params={"older": filings["2023"], "newer": filings[other]})

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Risk Factors can be compared between two annual reports (10-K) of the same company."
    )


def test_a_report_that_is_not_processed_yet_is_named_by_its_year(
    client: TestClient, filings: dict[str, int]
) -> None:
    for params in (
        {"older": filings["2022"], "newer": filings["2025"]},
        {"older": filings["2025"], "newer": filings["2022"]},
    ):
        response = client.get(URL, params=params)

        assert response.status_code == 409
        assert response.json()["detail"] == (
            "The annual report for 2022 has not been processed yet. "
            "Open it once to process it, then compare again."
        )


def test_a_report_without_a_risk_factors_section_is_named_by_its_year(
    client: TestClient, filings: dict[str, int]
) -> None:
    sections = client.get(f"/filings/{filings['2021']}").json()["sections"]
    assert sections and "Item 1A" not in [section["item"] for section in sections]

    response = client.get(URL, params={"older": filings["2021"], "newer": filings["2025"]})

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "The annual report for 2021 has no separate Risk Factors section, so it cannot be compared."
    )


@pytest.mark.parametrize("params", [{}, {"older": 1}, {"older": "one", "newer": 2}])
def test_a_missing_or_malformed_id_is_a_422(client: TestClient, params: dict[str, str]) -> None:
    assert client.get(URL, params=params).status_code == 422


def test_an_id_too_large_for_the_database_is_rejected_not_crashed_on(client: TestClient) -> None:
    response = client.get("/compare/risk-factors", params={"older": 3_000_000_000, "newer": 1})

    assert response.status_code == 422


def test_each_risk_says_how_much_it_changed_and_the_biggest_changes_come_first(
    client: TestClient, filings: dict[str, int]
) -> None:
    body = compare(client, filings["2023"], filings["2025"])

    assert set(body["summary"]) == {"added", "removed", "changed", "minor", "unchanged"}
    assert sum(body["summary"].values()) == len(body["risks"])
    group = {"added": 0, "removed": 0, "changed": 0, "minor": 1, "unchanged": 2}
    order = [(group[risk["status"]], -risk["change_share"]) for risk in body["risks"]]
    assert order == sorted(order)
    for risk in body["risks"]:
        if risk["status"] in ("added", "removed"):
            assert risk["change_share"] == 1
            assert risk["words_added"] + risk["words_removed"] > 0
        elif risk["status"] == "unchanged":
            assert (risk["change_share"], risk["words_added"], risk["words_removed"]) == (0, 0, 0)
        else:
            assert 0 < risk["change_share"] < 1


# ---------- Two companies ----------

COMPANIES_URL = "/compare/risk-factors/companies"


def refusal(client: TestClient, first: int, second: int) -> tuple[int, str]:
    """The status and the message with which a comparison of two companies is refused."""
    response = client.get(COMPANIES_URL, params={"first": first, "second": second})
    return response.status_code, response.json()["detail"]


def test_two_companies_are_compared_risk_by_risk(
    client: TestClient, filings: dict[str, int]
) -> None:
    params = {"first": filings["2023"], "second": filings["other-company"]}
    response = client.get(COMPANIES_URL, params=params)

    assert response.status_code == 200, response.text
    body = response.json()
    first, second = body["first"], body["second"]
    assert (first["company_name"], first["company_tickers"]) == ("Example Corp", ["EXMP"])
    assert (second["company_name"], second["company_tickers"]) == ("Other Corp", ["OTHR"])
    assert first["filing_id"] == filings["2023"]
    assert (first["period_end"], first["filing_date"]) == ("2023-12-31", "2024-02-01")
    assert (first["risks"], first["has_headings"]) == (3, True)
    assert second["filing_id"] == filings["other-company"]

    assert body["summary"] == {"shared": 2, "only_first": 1, "only_second": 1}
    # The strongest match first: word for word, then the edited one.
    same, edited = body["shared"]
    assert same["first"]["heading"] == same["second"]["heading"] == STEEL[0]
    assert same["score"] == 1.0
    assert "steel" in same["shared_words"]
    assert edited["first"]["text"] == "\n".join(RETAILERS)
    assert edited["second"]["text"] == "\n".join(RETAILERS_EDITED)
    assert [risk["heading"] for risk in body["only_first"]] == [FACTORY[0]]
    assert [risk["heading"] for risk in body["only_second"]] == [CYBER[0]]


def test_the_company_asked_for_first_is_answered_first(
    client: TestClient, filings: dict[str, int]
) -> None:
    params = {"first": filings["other-company"], "second": filings["2023"]}
    body = client.get(COMPANIES_URL, params=params).json()

    assert body["first"]["company_name"] == "Other Corp"
    assert [risk["heading"] for risk in body["only_first"]] == [CYBER[0]]


def test_each_risk_of_two_companies_links_to_the_passage_it_starts_in(
    client: TestClient, filings: dict[str, int]
) -> None:
    params = {"first": filings["2023"], "second": filings["other-company"]}
    body = client.get(COMPANIES_URL, params=params).json()

    for side in ("first", "second"):
        filing_id, section_id = body[side]["filing_id"], body[side]["section_id"]
        section = client.get(f"/filings/{filing_id}/sections/{section_id}").json()
        passages = {passage["id"]: passage["text"] for passage in section["passages"]}
        for risk in [*[pair[side] for pair in body["shared"]], *body[f"only_{side}"]]:
            assert risk["section_id"] == section_id
            assert risk["heading"] in passages[risk["passage_id"]]


def test_a_company_that_writes_without_headings_is_marked(client: TestClient, sec: FakeSec) -> None:
    with_headings = report_with([STEEL, CYBER])
    without = with_headings.replace(STEEL[0], "").replace(CYBER[0], "")
    ids = []
    companies = {"HEAD": (1111111, with_headings), "PLAIN": (5555555, without)}
    for ticker, (cik, _) in companies.items():
        row = filing_row("10-K", f"000{cik}-26-000001", "2026-02-01", "2025-12-31", "k.htm")
        sec.add_company(ticker, cik, f"{ticker} Corp", [row])
    for ticker, (cik, html) in companies.items():
        sec.add_document(f"{ARCHIVE}/{cik}/000{cik}26000001/k.htm", html)
        [filing] = client.get(f"/companies/{ticker}").json()["filings"]
        assert client.post(f"/filings/{filing['id']}/ingest").status_code == 202
        ids.append(filing["id"])

    body = client.get(COMPANIES_URL, params={"first": ids[0], "second": ids[1]}).json()

    assert body["first"]["has_headings"] is True
    assert body["second"]["has_headings"] is False


def test_comparing_companies_with_an_unknown_filing_is_a_404(
    client: TestClient, filings: dict[str, int]
) -> None:
    assert refusal(client, 999999, filings["2023"]) == (404, "No such filing.")
    assert refusal(client, filings["2023"], 999999) == (404, "No such filing.")


def test_a_report_is_not_compared_with_itself_as_two_companies(
    client: TestClient, filings: dict[str, int]
) -> None:
    refused = refusal(client, filings["2023"], filings["2023"])

    assert refused == (400, "Pick two different reports.")


def test_a_quarterly_report_is_not_compared_with_another_company(
    client: TestClient, filings: dict[str, int]
) -> None:
    refused = refusal(client, filings["quarterly"], filings["other-company"])

    assert refused == (400, "Risk Factors can only be compared between annual reports (10-K).")


def test_two_reports_of_one_company_are_sent_to_the_comparison_of_years(
    client: TestClient, filings: dict[str, int]
) -> None:
    status, message = refusal(client, filings["2023"], filings["2025"])

    assert status == 400
    assert message == (
        "Both reports are Example Corp’s. To compare two years of one company, "
        "use “Compare Risk Factors between years” on its page."
    )


def test_a_report_that_cannot_be_compared_is_named_by_its_company_and_year(
    client: TestClient, filings: dict[str, int]
) -> None:
    """Two companies often have a report for the same year, so the year alone would not do."""
    not_processed = (
        409,
        "Example Corp: The annual report for 2022 has not been processed yet. "
        "Open it once to process it, then compare again.",
    )
    assert refusal(client, filings["2022"], filings["other-company"]) == not_processed
    assert refusal(client, filings["other-company"], filings["2022"]) == not_processed

    assert refusal(client, filings["other-company"], filings["2021"]) == (
        409,
        "Example Corp: The annual report for 2021 has no separate Risk Factors section, "
        "so it cannot be compared.",
    )


@pytest.mark.parametrize("first", ["3000000000", "0", "one"])
def test_a_filing_id_that_cannot_exist_is_a_422(client: TestClient, first: str) -> None:
    response = client.get(COMPANIES_URL, params={"first": first, "second": 1})

    assert response.status_code == 422
