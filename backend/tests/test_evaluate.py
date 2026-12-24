"""The evaluation script: does a question lead to the right part of a filing?"""

import json
import re
from typing import Any

import httpx2
import pytest

from app.evaluate import (
    QUESTIONS_FILE,
    Question,
    evaluate,
    hits_within,
    load_questions,
    main,
    mean_reciprocal_rank,
    out_of,
    rank_of_first_hit,
)

# The demo companies whose annual report is split into the items the form prescribes.
# McDonald's and Hyatt are left out: the README's "Known limitations" says why.
ALLOWED_TICKERS = {"UAL", "ABT", "ABBV", "MDLZ", "MSI", "CME", "ADM", "ULTA"}
FIELDS = {"ticker", "form_type", "question", "expected_items", "answerable", "why"}


# --- The question set -----------------------------------------------------------


def entries() -> list[dict[str, Any]]:
    loaded: list[dict[str, Any]] = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))
    return loaded


def test_there_are_between_15_and_20_questions() -> None:
    assert 15 <= len(entries()) <= 20


def test_every_question_has_exactly_the_expected_fields() -> None:
    for entry in entries():
        assert set(entry) == FIELDS, entry
        assert entry["question"].strip() and entry["why"].strip(), entry


def test_every_question_is_about_the_annual_report_of_an_allowed_demo_company() -> None:
    for entry in entries():
        assert entry["ticker"] in ALLOWED_TICKERS, entry
        assert entry["form_type"] == "10-K", entry


def test_expected_items_are_written_the_way_the_api_writes_them() -> None:
    for entry in entries():
        for item in entry["expected_items"]:
            assert re.fullmatch(r"Item \d{1,2}[A-C]?", item), entry


def test_exactly_the_unanswerable_questions_expect_no_item() -> None:
    for entry in entries():
        assert entry["answerable"] is bool(entry["expected_items"]), entry


def test_four_questions_cannot_be_answered_from_a_filing() -> None:
    assert sum(not entry["answerable"] for entry in entries()) == 4


def test_no_question_is_asked_twice() -> None:
    questions = [entry["question"].casefold() for entry in entries()]
    assert len(set(questions)) == len(questions)


def test_every_question_is_short_enough_for_the_api_to_accept() -> None:
    for entry in entries():
        assert len(entry["question"]) <= 500, entry


def test_no_question_gives_the_answer_away_by_naming_the_item() -> None:
    # A question that says "risk factors" would find Item 1A by its title alone.
    giveaways = ("risk factor", "legal proceeding", "properties", "market risk", "item ")
    for entry in entries():
        assert not any(words in entry["question"].casefold() for words in giveaways), entry


def test_the_questions_cover_many_different_items() -> None:
    items = {item for entry in entries() for item in entry["expected_items"]}
    assert {"Item 1", "Item 1A", "Item 2", "Item 3", "Item 7", "Item 7A", "Item 9A"} <= items


def test_the_file_loads_into_questions() -> None:
    questions = load_questions()
    assert len(questions) == len(entries())
    assert all(isinstance(question, Question) for question in questions)


# --- Scoring ----------------------------------------------------------------------


def test_the_rank_is_the_position_of_the_first_passage_from_an_expected_item() -> None:
    assert rank_of_first_hit(["Item 7", "Item 1A", "Item 1A"], ["Item 1A"]) == 2
    assert rank_of_first_hit(["Item 1A"], ["Item 1A"]) == 1


def test_any_of_the_expected_items_counts_as_a_hit() -> None:
    assert rank_of_first_hit(["Item 8", "Item 7", "Item 7A"], ["Item 7A", "Item 7"]) == 2


def test_there_is_no_rank_when_no_passage_comes_from_an_expected_item() -> None:
    assert rank_of_first_hit(["Item 7", "Item 8"], ["Item 1A"]) is None
    assert rank_of_first_hit([], ["Item 1A"]) is None
    # A filing that could not be split has one section without an item.
    assert rank_of_first_hit(["", ""], ["Item 1A"]) is None


def test_item_1_is_not_mistaken_for_item_1a() -> None:
    assert rank_of_first_hit(["Item 1A", "Item 1"], ["Item 1"]) == 2


def test_hits_are_counted_up_to_a_rank() -> None:
    ranks = [1, 3, None, 5, 1]
    assert hits_within(ranks, 1) == 2
    assert hits_within(ranks, 3) == 3
    assert hits_within(ranks, 5) == 4


def test_mean_reciprocal_rank_rewards_finding_the_right_part_early() -> None:
    assert mean_reciprocal_rank([1, 1]) == 1.0
    assert mean_reciprocal_rank([2, None]) == 0.25  # (1/2 + 0) / 2
    assert mean_reciprocal_rank([None]) == 0.0


def test_scoring_nothing_does_not_divide_by_zero() -> None:
    assert mean_reciprocal_rank([]) == 0.0
    assert hits_within([], 3) == 0
    assert out_of(0, 0) == "0 of 0"


def test_a_count_is_shown_with_its_percentage() -> None:
    assert out_of(2, 3) == "2 of 3 (67%)"
    assert out_of(14, 14) == "14 of 14 (100%)"


# --- Against a scripted API -------------------------------------------------------


class FakeApi:
    """Stands in for the Footnote API. A test says what each filing's search and answer return."""

    def __init__(self) -> None:
        self.filings: dict[str, list[dict[str, Any]]] = {}  # ticker -> its filings, newest first
        # filing id -> the items of the passages found, closest first, or an error status
        self.found: dict[int, list[str] | int] = {}
        # filing id -> (answered, the items of the passages cited), or an error status
        self.answers: dict[int, tuple[bool, list[str]] | int] = {}
        self.requests: list[httpx2.Request] = []

    def add_filing(
        self, ticker: str, filing_id: int, status: str = "ready", form_type: str = "10-K"
    ) -> None:
        filing = {
            "id": filing_id,
            "form_type": form_type,
            "filing_date": "2025-02-01",
            "status": status,
        }
        self.filings.setdefault(ticker, []).append(filing)

    def client(self) -> httpx2.Client:
        return httpx2.Client(
            base_url="http://api.test", transport=httpx2.MockTransport(self.handle)
        )

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        path = request.url.path
        if match := re.fullmatch(r"/companies/(\w+)", path):
            ticker = match[1]
            if ticker not in self.filings:
                detail = f"No company found for ticker {ticker}."
                return httpx2.Response(404, json={"detail": detail})
            company = {"cik": 1, "name": f"{ticker} Corp", "tickers": [ticker]}
            return httpx2.Response(200, json={**company, "filings": self.filings[ticker]})
        if (match := re.fullmatch(r"/filings/(\d+)/search", path)) and request.method == "GET":
            found = self.found.get(int(match[1]), [])
            if isinstance(found, int):
                return httpx2.Response(found, json={"detail": "Search is unavailable."})
            limit = int(request.url.params["limit"])
            results = [passage(number, item) for number, item in enumerate(found[:limit], 1)]
            question = request.url.params["q"]
            return httpx2.Response(200, json={"question": question, "results": results})
        if (match := re.fullmatch(r"/filings/(\d+)/ask", path)) and request.method == "POST":
            answer = self.answers.get(int(match[1]), (False, []))
            if isinstance(answer, int):
                return httpx2.Response(answer, json={"detail": "Asking is unavailable."})
            answered, cited = answer
            citations = [
                {"number": number, **passage(number, item)} for number, item in enumerate(cited, 1)
            ]
            body = {
                "question": json.loads(request.content)["question"],
                "answered": answered,
                "answer": "An answer [1]." if answered else "Not found in this filing.",
                "citations": citations,
            }
            return httpx2.Response(200, json=body)
        return httpx2.Response(404, json={"detail": "Not Found"})

    def paths(self) -> list[str]:
        return [f"{request.method} {request.url.path}" for request in self.requests]


def passage(number: int, item: str) -> dict[str, Any]:
    return {
        "passage_id": number,
        "section_id": number,
        "section_item": item,
        "section_title": "A title",
        "text": "Some text.",
        "score": 0.5,
    }


def question(
    ticker: str = "EXMP", expected: tuple[str, ...] = ("Item 1A",), text: str = ""
) -> Question:
    """A question the filing can answer, or one it cannot when nothing is expected."""
    return Question(
        ticker=ticker,
        form_type="10-K",
        question=text or f"What could go wrong at {ticker}?",
        expected_items=expected,
        answerable=bool(expected),
        why="For a test.",
    )


def test_a_hit_is_reported_with_the_rank_of_the_first_right_passage() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)
    api.found[7] = ["Item 7", "Item 1A", "Item 1A"]
    lines: list[str] = []

    [result] = evaluate(api.client(), [question()], report=lines.append)

    assert result.rank == 2
    assert lines[0] == "EXMP  hit at 2  What could go wrong at EXMP?"


def test_the_question_and_the_limit_are_sent_to_the_search() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)
    api.found[7] = ["Item 7"] * 10

    [result] = evaluate(api.client(), [question()], limit=8, report=lambda line: None)

    search = api.requests[-1]
    assert search.url.params["q"] == "What could go wrong at EXMP?"
    assert search.url.params["limit"] == "8"
    assert result.found == ["Item 7"] * 8


def test_a_miss_is_listed_with_the_items_that_came_back_instead() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)
    api.found[7] = ["Item 7", "Item 8", "Item 7"]
    lines: list[str] = []

    [result] = evaluate(api.client(), [question()], report=lines.append)

    assert result.rank is None
    assert lines[0] == "EXMP  MISS      What could go wrong at EXMP?"
    missed = lines[lines.index("Missed:") + 1 :]
    assert missed[0] == "  EXMP: What could go wrong at EXMP?"
    assert missed[1] == "      expected Item 1A; found Item 7, Item 8, Item 7"


def test_the_newest_ready_filing_of_the_right_form_is_the_one_searched() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 1, form_type="10-Q")
    api.add_filing("EXMP", 2, status="ingesting")
    api.add_filing("EXMP", 3)
    api.add_filing("EXMP", 4)
    api.found[3] = ["Item 1A"]

    [result] = evaluate(api.client(), [question()], report=lambda line: None)

    assert result.rank == 1
    assert "GET /filings/3/search" in api.paths()


def test_a_company_with_no_ready_filing_is_skipped_and_nothing_is_ingested() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 1, status="listed")
    api.add_filing("EXMP", 2, form_type="10-Q")
    lines: list[str] = []

    [result] = evaluate(api.client(), [question()], ask=True, report=lines.append)

    assert result.skipped == "no 10-K of EXMP is ready. Run `python -m app.seed` first."
    assert lines[0].startswith("EXMP  skipped ")
    assert result.skipped in lines[1]
    # It only ever looked the company up: it is a reader, not something that processes filings.
    assert api.paths() == ["GET /companies/EXMP"]


def test_a_search_that_fails_is_recorded_and_the_next_question_is_still_evaluated() -> None:
    api = FakeApi()
    api.add_filing("DOWN", 1)
    api.add_filing("EXMP", 2)
    api.found[1] = 503
    api.found[2] = ["Item 1A"]
    lines: list[str] = []

    down, fine = evaluate(api.client(), [question("DOWN"), question()], report=lines.append)

    assert down.error == "Search is unavailable."
    assert lines[0].startswith("DOWN  error ")
    assert "Search is unavailable." in lines[1]
    assert fine.rank == 1
    assert "Not evaluated: 0 skipped, 1 failed (the reasons are above)." in lines


def test_an_unknown_company_is_recorded_as_an_error() -> None:
    api = FakeApi()

    [result] = evaluate(api.client(), [question("NOPE")], report=lambda line: None)

    assert result.error == "No company found for ticker NOPE."


def test_a_company_is_looked_up_once_however_many_questions_are_about_it() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)
    questions = [question(text="First?"), question(text="Second?")]

    evaluate(api.client(), questions, report=lambda line: None)

    assert api.paths().count("GET /companies/EXMP") == 1


def test_without_ask_an_unanswerable_question_is_not_sent_anywhere_or_scored() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)
    lines: list[str] = []

    [result] = evaluate(api.client(), [question(expected=())], report=lines.append)

    assert api.requests == []
    assert result.found is None
    assert lines[0].startswith("EXMP  no score ")
    assert "  no question could be evaluated." in lines


def test_without_ask_nothing_is_ever_asked() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)
    lines: list[str] = []

    evaluate(api.client(), [question()], report=lines.append)

    assert not any(path.endswith("/ask") for path in api.paths())
    assert "Answers:" not in lines


def test_the_summary_counts_hits_at_1_at_3_and_at_the_limit() -> None:
    api = FakeApi()
    for filing_id, ticker in enumerate(["ONE", "TWO", "FOUR", "NONE"], 1):
        api.add_filing(ticker, filing_id)
    api.found[1] = ["Item 1A"]
    api.found[2] = ["Item 7", "Item 1A"]
    api.found[3] = ["Item 7", "Item 7", "Item 7", "Item 1A"]
    api.found[4] = ["Item 7"] * 5
    questions = [question(ticker) for ticker in ["ONE", "TWO", "FOUR", "NONE"]]
    lines: list[str] = []

    evaluate(api.client(), questions, limit=5, report=lines.append)

    summary = lines[lines.index("") + 1 :]
    assert summary[:5] == [
        "Retrieval: how often a passage from the right part of the filing was found",
        "  found first:           1 of 4 (25%)",
        "  among the first 3:     2 of 4 (50%)",
        "  among the first 5:     3 of 4 (75%)",
        # (1 + 1/2 + 1/4 + 0) / 4
        "  mean reciprocal rank:  0.44 (1.00 would mean the right part always came first)",
    ]


def test_a_limit_below_3_does_not_claim_a_hit_rate_for_the_first_3() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)
    api.found[7] = ["Item 1A"]
    lines: list[str] = []

    evaluate(api.client(), [question()], limit=2, report=lines.append)

    assert "  among the first 2:     1 of 1 (100%)" in lines
    assert not any("first 3" in line for line in lines)


def test_with_ask_answers_and_refusals_are_counted() -> None:
    api = FakeApi()
    tickers = ["GOOD", "WRONG", "SILENT", "REFUSED", "MADEUP"]
    for filing_id, ticker in enumerate(tickers, 1):
        api.add_filing(ticker, filing_id)
        api.found[filing_id] = ["Item 1A"]
    api.answers[1] = (True, ["Item 7", "Item 1A"])  # answered, citing the right part
    api.answers[2] = (True, ["Item 7"])  # answered, but from somewhere else
    api.answers[3] = (False, [])  # could have been answered, was not
    api.answers[4] = (False, [])  # cannot be answered, and was turned down: right
    api.answers[5] = (True, ["Item 1"])  # cannot be answered, but an answer was made up
    questions = [
        question("GOOD"),
        question("WRONG"),
        question("SILENT"),
        question("REFUSED", expected=()),
        question("MADEUP", expected=()),
    ]
    lines: list[str] = []

    results = evaluate(api.client(), questions, ask=True, report=lines.append)

    assert [result.answered for result in results] == [True, True, False, False, True]
    assert "      asked: answered, citing Item 7, Item 1A" in lines
    assert "      asked: not found in this filing" in lines
    assert lines[lines.index("Answers:") + 1 :] == [
        "  questions the filing can answer that got an answer:   2 of 3 (67%)",
        "  of those, answers that cite the right part:           1 of 2 (50%)",
        "  questions it cannot answer that were turned down:     1 of 2 (50%)",
    ]


def test_with_ask_the_question_is_posted_as_json() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)

    evaluate(api.client(), [question()], ask=True, report=lambda line: None)

    asked = api.requests[-1]
    assert (asked.method, asked.url.path) == ("POST", "/filings/7/ask")
    assert json.loads(asked.content) == {"question": "What could go wrong at EXMP?"}


def test_asking_that_is_switched_off_is_recorded_and_retrieval_is_still_scored() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)
    api.found[7] = ["Item 1A"]
    api.answers[7] = 503
    lines: list[str] = []

    [result] = evaluate(api.client(), [question()], ask=True, report=lines.append)

    assert result.rank == 1
    assert result.answered is None
    assert result.ask_error == "Asking is unavailable."
    assert "      asked: failed. Asking is unavailable." in lines
    assert "  questions the filing can answer that got an answer:   0 of 0" in lines


def test_an_api_that_cannot_be_reached_is_reported_instead_of_crashing() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    api = httpx2.Client(base_url="http://api.test", transport=httpx2.MockTransport(refuse))

    [result] = evaluate(api, [question()], report=lambda line: None)

    assert result.error is not None
    assert "http://api.test" in result.error


def test_an_answer_in_an_unexpected_shape_is_reported_instead_of_crashing() -> None:
    def odd(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"something": "else"})

    api = httpx2.Client(base_url="http://api.test", transport=httpx2.MockTransport(odd))

    [result] = evaluate(api, [question()], report=lambda line: None)

    assert result.error == "the API answered in a form this script does not understand"


# --- The command line -----------------------------------------------------------


def api_with_every_company_ready() -> FakeApi:
    api = FakeApi()
    for filing_id, ticker in enumerate(sorted(ALLOWED_TICKERS), 1):
        api.add_filing(ticker, filing_id)
        api.found[filing_id] = ["Item 1A", "Item 7"]
    return api


def test_the_command_evaluates_the_whole_question_set(
    capsys: pytest.CaptureFixture[str],
) -> None:
    api = api_with_every_company_ready()

    exit_code = main([], transport=httpx2.MockTransport(api.handle))

    assert exit_code == 0
    printed = capsys.readouterr().out
    assert "found first:" in printed
    assert "Answers:" not in printed
    assert not any(path.startswith("POST") for path in api.paths())


def test_the_command_asks_every_question_when_told_to(
    capsys: pytest.CaptureFixture[str],
) -> None:
    api = api_with_every_company_ready()

    exit_code = main(["--ask", "--limit", "3"], transport=httpx2.MockTransport(api.handle))

    assert exit_code == 0
    assert sum(path.endswith("/ask") for path in api.paths()) == len(entries())
    # None of the fake's filings has an answer, so all four unanswerable ones are turned down.
    assert "turned down:     4 of 4 (100%)" in capsys.readouterr().out


def test_the_command_fails_only_when_nothing_could_be_evaluated(
    capsys: pytest.CaptureFixture[str],
) -> None:
    nothing_ready = FakeApi()
    for filing_id, ticker in enumerate(sorted(ALLOWED_TICKERS), 1):
        nothing_ready.add_filing(ticker, filing_id, status="listed")

    exit_code = main([], transport=httpx2.MockTransport(nothing_ready.handle))

    assert exit_code == 1
    assert "python -m app.seed" in capsys.readouterr().out
    assert not any("ingest" in path for path in nothing_ready.paths())

    # One company ready is enough for a (partial) report, so that is not a failure.
    one_ready = FakeApi()
    one_ready.add_filing("UAL", 1)
    assert main([], transport=httpx2.MockTransport(one_ready.handle)) == 0


@pytest.mark.parametrize(
    "arguments",
    [
        ["--api-url", "localhost:8000"],  # no http:// or https://
        ["--limit", "0"],  # the API returns between 1 and 20 passages
        ["--limit", "21"],
        ["--limit", "five"],
    ],
)
def test_the_command_refuses_arguments_that_are_not_what_they_should_be(
    arguments: list[str],
) -> None:
    with pytest.raises(SystemExit):
        main(arguments)
