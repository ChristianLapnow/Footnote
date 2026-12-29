"""The evaluation script: does a question lead to the right part of a filing?"""

import hashlib
import json
import re
import subprocess
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx2
import pytest

from app.evaluate import (
    KINDS,
    QUESTIONS_FILE,
    Answer,
    Check,
    Fact,
    Failed,
    Passage,
    Question,
    Result,
    answer_numbers,
    answer_summary,
    asker_in_process,
    check_mentions,
    compare_runs,
    evaluate,
    git_state,
    grounding_check,
    hits_within,
    load_questions,
    main,
    mean_reciprocal_rank,
    mentions,
    normalise,
    out_of,
    rank_of_first_hit,
    retrieval_numbers,
    run_as_json,
    save_run,
    summary_numbers,
)
from app.schemas import AskOut

# The demo companies whose annual report is split into the items the form prescribes.
# McDonald's and Hyatt are left out: the README's "Known limitations" says why.
ALLOWED_TICKERS = {"UAL", "ABT", "ABBV", "MDLZ", "MSI", "CME", "ADM", "ULTA"}
FIELDS = {"ticker", "form_type", "kind", "question", "expected_items", "answerable", "why"}
OPTIONAL_FIELDS = {"expected_facts", "expected_points", "source_quote"}

# The 18 questions the evaluation started with. They are spelled out here so that
# none of them can be reworded, by accident or to make a score look better.
ORIGINAL_QUESTIONS = [
    "How many people work for the airline, and how many of them belong to a union?",
    "What are the company's main lines of business, and what does each one sell?",
    "Which other shops and websites is the company up against for the same customers?",
    "What would it do to the airline if jet fuel suddenly became much more expensive?",
    "How could the company be hurt when patents on its best-selling medicines run out?",
    "How could bad weather or crop disease damage the company's business?",
    "Who inside the company is responsible for protecting it against hackers, "
    "and how is the board kept informed?",
    "Where are the company's main offices and factories, and does it own or rent them?",
    "Is the company being sued over anything important right now?",
    "On which stock exchange can I buy the company's shares, "
    "and has it been buying back its own shares?",
    "Did the company sell more this year than the year before, "
    "and what does it say were the reasons?",
    "Does the company have enough cash and borrowing room to pay its bills over the coming year?",
    "How much would a big swing in foreign currencies change the company's results?",
    "Did the top managers conclude that the company's checks on its own bookkeeping "
    "were working properly at the end of the year?",
    "What will the company's share price be on the last trading day of next year?",
    "What is the chief executive's favourite food?",
    "What will the weather be like at the company's head office tomorrow?",
    "How much does its privately owned rival Cargill pay each of its own employees?",
]


# --- The question set -----------------------------------------------------------


def entries() -> list[dict[str, Any]]:
    loaded: list[dict[str, Any]] = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))
    return loaded


def test_there_are_about_40_questions() -> None:
    assert 38 <= len(entries()) <= 42


def test_every_question_has_the_expected_fields_and_no_others() -> None:
    for entry in entries():
        assert FIELDS <= set(entry) <= FIELDS | OPTIONAL_FIELDS, entry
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


def test_seven_or_eight_questions_cannot_be_answered_from_a_filing() -> None:
    assert 7 <= sum(not entry["answerable"] for entry in entries()) <= 8


def test_no_question_is_asked_twice_about_the_same_company() -> None:
    # The same broad question ("What are the main risks?") may be put to two companies.
    questions = [(entry["ticker"], entry["question"].casefold()) for entry in entries()]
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


def test_the_original_18_questions_are_still_there_word_for_word() -> None:
    assert [entry["question"] for entry in entries()[:18]] == ORIGINAL_QUESTIONS


def test_every_question_has_a_kind_that_fits_it() -> None:
    for entry in entries():
        assert entry["kind"] in KINDS, entry
        assert (entry["kind"] == "unanswerable") is (not entry["answerable"]), entry


def test_every_kind_has_enough_questions() -> None:
    kinds = [entry["kind"] for entry in entries()]
    assert kinds.count("number") >= 8
    assert 6 <= kinds.count("broad") <= 8
    assert kinds.count("specific") >= 4


def test_every_new_question_with_one_answer_says_which_facts_the_answer_must_state() -> None:
    for entry in entries()[18:]:
        if entry["kind"] in ("specific", "number"):
            assert entry.get("expected_facts"), entry
            assert entry.get("source_quote", "").strip(), entry


def test_every_number_question_expects_a_figure() -> None:
    for entry in entries():
        if entry["kind"] == "number":
            wordings = [word for fact in entry["expected_facts"] for word in fact["any_of"]]
            assert any(re.search(r"\d", wording) for wording in wordings), entry


def test_every_broad_question_lists_4_to_7_points_and_no_facts() -> None:
    for entry in entries():
        if entry["kind"] == "broad":
            assert 4 <= len(entry["expected_points"]) <= 7, entry
            assert "expected_facts" not in entry, entry
        else:
            assert "expected_points" not in entry, entry


def test_unanswerable_questions_expect_no_facts_and_no_points() -> None:
    for entry in entries():
        if entry["kind"] == "unanswerable":
            assert not OPTIONAL_FIELDS & set(entry), entry


def test_facts_and_points_are_named_and_have_lower_case_wordings() -> None:
    for entry in entries():
        listed = entry.get("expected_facts", []) + entry.get("expected_points", [])
        names = [fact["name"] for fact in listed]
        assert len(set(names)) == len(names), entry
        for fact in listed:
            assert set(fact) == {"name", "any_of"}, entry
            assert fact["name"].strip() and fact["any_of"], entry
            for wording in fact["any_of"]:
                assert wording.strip() and wording == wording.lower(), (entry, wording)


def test_the_owner_s_own_example_is_in_the_set_with_fuel_among_its_points() -> None:
    [risks] = [
        entry
        for entry in entries()
        if entry["ticker"] == "UAL"
        and entry["question"] == "What are the main risks to the business?"
    ]
    assert risks["kind"] == "broad"
    assert {"name": "fuel prices", "any_of": ["fuel"]} in risks["expected_points"]


def test_facts_and_points_are_loaded_with_the_question() -> None:
    by_text = {(question.ticker, question.question): question for question in load_questions()}
    stores = by_text[
        "ULTA", "How many stores did the company operate at the end of the fiscal year?"
    ]
    assert stores.kind == "number"
    assert stores.expected_facts == (Fact("number of stores", ("1,591",)),)
    assert "1,591" in stores.source_quote
    risks = by_text["UAL", "What are the main risks to the business?"]
    assert Fact("fuel prices", ("fuel",)) in risks.expected_points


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


# --- Checking what an answer says ------------------------------------------------


def test_text_is_compared_without_case_extra_spaces_or_thousands_separators() -> None:
    assert normalise("About  103,300\nEmployees") == "about 103300 employees"
    assert normalise("$1,234,567 in total") == "$1234567 in total"
    assert normalise("the Company’s auditor") == "the company's auditor"
    # A comma that is not a thousands separator stays.
    assert normalise("In 2025, 150 countries") == "in 2025, 150 countries"


def test_percent_is_the_same_however_it_is_written() -> None:
    assert normalise("42 percent") == normalise("42 %") == normalise("42 per cent") == "42%"


def test_a_number_is_found_whether_or_not_it_has_separators() -> None:
    assert mentions("It had 103300 employees.", "103,300")
    assert mentions("It had 103,300 employees.", "103300")
    assert mentions("Revenue was $59.1 billion.", "59.1 billion")
    assert mentions("About 69 percent work abroad.", "69%")
    assert mentions("It uses 33.", "33")  # the full stop ends the sentence, not the number


def test_a_number_is_not_found_inside_a_different_number() -> None:
    assert not mentions("It has 2,033 sites.", "33")
    assert not mentions("It has 330 sites.", "33")
    assert not mentions("It has 33.5 sites on average.", "33")
    assert not mentions("It grew 1.80 percent.", "80")
    assert not mentions("It had 1,103,300 employees.", "103,300")
    assert not mentions("Sales were $159.1 billion.", "59.1 billion")


def test_words_are_found_whatever_their_case_and_inside_longer_words() -> None:
    assert mentions("Audited by PricewaterhouseCoopers LLP", "pricewaterhousecoopers")
    assert mentions("its labor unions", "union")
    assert not mentions("its pilots", "union")
    assert not mentions("anything at all", "")


def test_a_wording_must_start_where_a_word_starts() -> None:
    # Otherwise an answer passes on words that have nothing to do with the point.
    assert not mentions("in collaboration with partners", "labor")
    assert not mentions("on our websites", "ebs")
    assert not mentions("free coffee", "fee")
    # The start of a word is enough, so a stem still finds every ending.
    assert mentions("strong competitors", "compet")
    assert mentions("the BrokerTec and EBS platforms", "ebs")
    assert mentions("non-union staff", "union")


def fact(name: str, *wordings: str) -> Fact:
    return Fact(name, wordings)


def test_every_fact_must_be_in_the_answer_in_one_of_its_wordings() -> None:
    facts = [fact("revenue", "59,070", "59.1 billion"), fact("growth", "3.5%")]

    assert check_mentions("Revenue was $59.1 billion, up 3.5 percent [1].", facts) == Check(
        met=("revenue", "growth"), missing=()
    )
    assert check_mentions("Revenue was $59,070 million [1].", facts) == Check(
        met=("revenue",), missing=("growth",)
    )
    assert check_mentions("Revenue rose [1].", facts) == Check(
        met=(), missing=("revenue", "growth")
    )


def test_a_check_counts_what_was_met_and_names_what_was_missing() -> None:
    assert str(Check(met=("a", "b"), missing=())) == "2 of 2"
    assert str(Check(met=("a",), missing=("b", "c"))) == "1 of 3, missing: b, c"
    assert Check(met=("a",), missing=("b", "c", "d")).share == 0.25
    assert Check(met=(), missing=()).share == 0.0


def cited(text: str, item: str = "Item 1", passage_id: int = 1) -> Passage:
    return Passage(passage_id, item, text)


def test_a_fact_is_grounded_when_a_cited_passage_contains_it_too() -> None:
    facts = [fact("stores", "1,591")]
    answer = Answer(True, "It ran 1,591 stores [1].", (cited("we operated 1,591 retail stores"),))

    assert grounding_check(answer, facts) == Check(met=("stores",), missing=())


def test_a_right_fact_whose_citation_does_not_contain_it_is_not_grounded() -> None:
    facts = [fact("stores", "1,591")]
    answer = Answer(True, "It ran 1,591 stores [1].", (cited("Stores are leased."),))

    assert grounding_check(answer, facts) == Check(met=(), missing=("stores",))


def test_any_cited_passage_and_any_wording_can_ground_a_fact() -> None:
    facts = [fact("revenue", "59,070", "59.1 billion")]
    # The answer rounds; the table it cites, second, has the exact figure.
    citations = (cited("Fuel was cheaper."), cited("Total operating revenue | $59,070 | $57,063"))
    answer = Answer(True, "Revenue was $59.1 billion [1][2].", citations)

    assert grounding_check(answer, facts) == Check(met=("revenue",), missing=())


def test_grounding_only_looks_at_facts_the_answer_states() -> None:
    facts = [fact("stores", "1,591"), fact("states", "50")]
    answer = Answer(True, "It ran 1,591 stores [1].", (cited("1,591 stores in 50 states"),))

    assert grounding_check(answer, facts) == Check(met=("stores",), missing=())


def result_of(
    asked: Question,
    answer: Answer | None = None,
    found: list[Passage] | None = None,
    ask_error: str | None = None,
) -> Result:
    return Result(asked, passages=found, answer=answer, ask_error=ask_error)


def test_an_answer_with_every_fact_grounded_in_the_right_part_passes() -> None:
    asked = question(facts=(fact("stores", "1,591"),), kind="number")
    answer = Answer(True, "1,591 stores [1].", (cited("operated 1,591 stores", "Item 1A"),))

    result = result_of(asked, answer)

    assert result.facts == Check(met=("stores",), missing=())
    assert result.failures == []
    assert result.passed is True


def test_each_thing_wrong_with_an_answer_is_named() -> None:
    asked = question(facts=(fact("stores", "1,591"), fact("states", "50")), kind="number")
    answer = Answer(True, "1,591 stores [1].", (cited("Stores are leased.", "Item 7"),))

    result = result_of(asked, answer)

    assert result.failures == [
        "cites Item 7, not Item 1A",
        "facts 1 of 2, missing: states",
        "right but not supported by its citation: stores",
    ]
    assert result.passed is False


def test_an_answerable_question_that_is_turned_down_fails() -> None:
    result = result_of(question(), Answer(False, "Not found in this filing.", ()))

    assert result.failures == ["not answered, though the filing can answer this"]
    assert result.facts is None and result.points is None


def test_an_unanswerable_question_passes_only_when_it_is_turned_down() -> None:
    nowhere = question(expected=())

    assert result_of(nowhere, Answer(False, "Not found in this filing.", ())).passed is True
    made_up = result_of(nowhere, Answer(True, "It is $5 [1].", (cited("Anything."),)))
    assert made_up.failures == ["answered, though no filing can answer this"]


def test_a_question_that_was_not_asked_neither_passes_nor_fails() -> None:
    assert result_of(question()).passed is None


def test_a_question_that_could_not_be_asked_is_an_error_not_a_wrong_answer() -> None:
    errored = result_of(question(), ask_error="The model is not running.")

    assert errored.passed is None
    assert errored.failures == []


BROAD_POINTS = (
    fact("fuel prices", "fuel"),
    fact("unions", "union", "labor"),
    fact("competition", "compet"),
    fact("regulation", "regulat"),
)


def test_a_broad_answer_is_scored_by_the_share_of_points_it_mentions() -> None:
    asked = question(points=BROAD_POINTS, kind="broad")
    answer = Answer(
        True, "Fuel costs, labor disputes and competitors [1].", (cited("x", "Item 1A"),)
    )

    result = result_of(asked, answer)

    assert result.points == Check(
        met=("fuel prices", "unions", "competition"), missing=("regulation",)
    )
    assert result.points.share == 0.75
    assert result.passed is True  # most of the points are there, and the miss is still shown


def test_a_broad_answer_that_covers_under_half_its_points_fails_and_says_what_is_missing() -> None:
    asked = question(points=BROAD_POINTS, kind="broad")
    answer = Answer(True, "Competition is fierce [1].", (cited("x", "Item 1A"),))

    result = result_of(asked, answer)

    assert result.failures == ["points 1 of 4, missing: fuel prices, unions, regulation"]


def test_the_points_in_the_passages_found_show_what_the_search_gave_the_model() -> None:
    asked = question(points=BROAD_POINTS, kind="broad")
    found = [
        cited("Competition is intense.", "Item 1A"),
        cited("Our unions may strike.", "Item 1A"),
    ]

    result = result_of(asked, found=found)

    assert result.points_in_passages == Check(
        met=("unions", "competition"), missing=("fuel prices", "regulation")
    )
    assert result_of(question(), found=found).points_in_passages is None


def answers_of_every_kind() -> list[Result]:
    right_part = (cited("operated 1,591 stores", "Item 1A"),)
    return [
        # number: right and supported
        result_of(
            question("A", facts=(fact("stores", "1,591"),), kind="number"),
            Answer(True, "1,591 stores [1].", right_part),
            found=[cited("x", "Item 1A")],
        ),
        # number: right, but its citation does not have the figure
        result_of(
            question("B", facts=(fact("stores", "1,591"),), kind="number"),
            Answer(True, "1,591 stores [1].", (cited("Stores are leased.", "Item 1A"),)),
            found=[cited("x", "Item 7"), cited("x", "Item 1A")],
        ),
        # number: the wrong figure
        result_of(
            question("C", facts=(fact("stores", "1,591"),), kind="number"),
            Answer(True, "1,400 stores [1].", right_part),
            found=[cited("x", "Item 7")],
        ),
        # specific, with no facts to check
        result_of(
            question("D"), Answer(True, "Yes [1].", right_part), found=[cited("x", "Item 1A")]
        ),
        # broad: one point of four, and the search only found two
        result_of(
            question("E", points=BROAD_POINTS, kind="broad"),
            Answer(True, "Competition [1].", right_part),
            found=[cited("Competition and fuel.", "Item 1A")],
        ),
        # broad: not answered at all
        result_of(
            question("F", points=BROAD_POINTS, kind="broad"),
            Answer(False, "Not found in this filing.", ()),
            found=[cited("Fuel, unions, competitors, regulators.", "Item 1A")],
        ),
        result_of(question("G", expected=()), Answer(False, "Not found in this filing.", ())),
        result_of(question("H", expected=()), Answer(True, "It is $5 [1].", right_part)),
    ]


def test_the_answer_numbers_count_each_check() -> None:
    assert answer_numbers(answers_of_every_kind()) == {
        "asked": 8,
        "errors": 0,
        "skipped": 0,
        "passed": 3,  # A, D and G
        "answerable": 6,
        "answered": 5,
        "cite_right_part": 5,
        "unanswerable": 2,
        "turned_down": 1,
        "with_facts": 3,
        "all_facts_stated": 2,
        "all_facts_supported": 1,
        "with_points": 2,
        "mean_points_covered": 0.125,  # a quarter for E, nothing for F
    }


def test_the_retrieval_numbers_include_how_many_points_the_passages_hold() -> None:
    assert retrieval_numbers(answers_of_every_kind(), limit=5) == {
        "questions": 6,
        "found_first": 4,
        "in_first_3": 5,
        "in_first_5": 5,
        "mean_reciprocal_rank": 0.75,  # (1 + 1/2 + 0 + 1 + 1 + 1) / 6
        "mean_points_in_passages": 0.75,  # half for E, all for F
    }


def test_the_summary_has_every_number_overall_and_by_kind() -> None:
    summary = summary_numbers(answers_of_every_kind(), limit=5, ask=True)

    assert list(summary["answers"]) == ["all", "specific", "number", "broad", "unanswerable"]
    assert summary["answers"]["number"]["passed"] == 1
    assert summary["answers"]["broad"]["mean_points_covered"] == 0.125
    assert summary["answers"]["unanswerable"]["turned_down"] == 1
    # Nothing is searched for a question no filing can answer.
    assert list(summary["retrieval"]) == ["all", "specific", "number", "broad"]
    assert summary["retrieval"]["number"]["found_first"] == 1
    assert "answers" not in summary_numbers(answers_of_every_kind(), limit=5, ask=False)


# --- Saving a run and comparing two ----------------------------------------------


def test_a_saved_run_has_the_summary_and_every_question_s_checks() -> None:
    run = run_as_json(answers_of_every_kind(), limit=5, ask=True, local=True)

    assert json.loads(json.dumps(run)) == run  # it is plain data that a file can hold
    assert (run["limit"], run["asked"], run["answered_in_process"]) == (5, True, True)
    assert run["summary"] == summary_numbers(answers_of_every_kind(), limit=5, ask=True)
    unsupported = run["questions"][1]
    assert unsupported == {
        "ticker": "B",
        "question": "What could go wrong at B?",
        "kind": "number",
        "answerable": True,
        "expected_items": ["Item 1A"],
        "skipped": None,
        "error": None,
        "rank": 2,
        "found": [
            {"passage_id": 1, "section_item": "Item 7"},
            {"passage_id": 1, "section_item": "Item 1A"},
        ],
        "points_in_passages": None,
        "ask_error": None,
        "answered": True,
        "answer": "1,591 stores [1].",
        "citations": [{"passage_id": 1, "section_item": "Item 1A"}],
        "cites_expected_item": True,
        "facts": {"met": ["stores"], "missing": [], "share": 1.0},
        "grounding": {"met": [], "missing": ["stores"], "share": 0.0},
        "points": None,
        "risk_headings_available": None,  # not known: nothing said whether there was a list
        "risk_headings_given": None,
        "passed": False,
        "failures": ["right but not supported by its citation: stores"],
    }
    assert run["questions"][4]["points"] == {
        "met": ["competition"],
        "missing": ["fuel prices", "unions", "regulation"],
        "share": 0.25,
    }


def test_comparing_two_runs_shows_the_numbers_and_the_questions_that_changed() -> None:
    old = run_as_json(answers_of_every_kind(), limit=5, ask=True, local=True)
    better = answers_of_every_kind()
    # B now cites a passage that has the figure, and E finds and mentions more.
    better[1] = result_of(
        question("B", facts=(fact("stores", "1,591"),), kind="number"),
        Answer(True, "1,591 stores [1].", (cited("operated 1,591 stores", "Item 1A"),)),
        found=[cited("x", "Item 1A")],
    )
    better[4] = result_of(
        question("E", points=BROAD_POINTS, kind="broad"),
        Answer(True, "Competition, fuel and unions [1].", (cited("x", "Item 1A"),)),
        found=[cited("Competition and fuel.", "Item 1A")],
    )
    new = run_as_json(better, limit=5, ask=True, local=True)

    lines = compare_runs(old, new)

    assert lines[0] == "Summary numbers that changed:"
    assert "  retrieval.all.found_first: 4 -> 5 (up)" in lines
    assert "  answers.all.passed: 3 -> 5 (up)" in lines
    assert "  answers.broad.mean_points_covered: 0.125 -> 0.375 (up)" in lines
    assert not any("answers.unanswerable" in line for line in lines)
    changed = lines[lines.index("Questions whose outcome changed:") + 1 :]
    assert changed == [
        "  B: What could go wrong at B?",
        "      right part found at: 2 -> 1",
        "      FAILED (right but not supported by its citation: stores) -> passed",
        "      grounding: 0 -> 1 of 1",
        "  E: What could go wrong at E?",
        "      FAILED (points 1 of 4, missing: fuel prices, unions, regulation) -> passed",
        "      points: 1 -> 3 of 4",
    ]


def test_comparing_a_run_with_itself_shows_no_change() -> None:
    run = run_as_json(answers_of_every_kind(), limit=5, ask=True, local=False)

    assert compare_runs(run, run) == [
        "Summary numbers that changed:",
        "  none",
        "Questions whose outcome changed:",
        "  none",
    ]


def test_comparing_runs_over_different_questions_says_which_are_in_only_one() -> None:
    results = answers_of_every_kind()
    old = run_as_json(results[:2], limit=5, ask=True, local=False)
    new = run_as_json(results[1:3], limit=5, ask=True, local=False)

    lines = compare_runs(old, new)

    assert lines[-4:] == [
        "  C: What could go wrong at C?",
        "      only in the new run",
        "  A: What could go wrong at A?",
        "      only in the old run",
    ]


# --- Against a scripted API -------------------------------------------------------


class FakeApi:
    """Stands in for the Footnote API. A test says what each filing's search and answer return."""

    def __init__(self) -> None:
        self.filings: dict[str, list[dict[str, Any]]] = {}  # ticker -> its filings, newest first
        # filing id -> the items of the passages found, closest first, or an error status
        self.found: dict[int, list[str] | int] = {}
        # filing id -> (answered, the items of the passages cited), or an error status
        self.answers: dict[int, tuple[bool, list[str]] | int] = {}
        # filing id -> what the passages found, the answer and the passages cited say,
        # for the tests that care. The others get the same few words everywhere.
        self.found_texts: dict[int, list[str]] = {}
        self.answer_texts: dict[int, str] = {}
        self.cited_texts: dict[int, list[str]] = {}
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
            texts = self.found_texts.get(int(match[1]), [])
            results = [
                passage(number, item, text_at(texts, number))
                for number, item in enumerate(found[:limit], 1)
            ]
            question = request.url.params["q"]
            return httpx2.Response(200, json={"question": question, "results": results})
        if (match := re.fullmatch(r"/filings/(\d+)/ask", path)) and request.method == "POST":
            answer = self.answers.get(int(match[1]), (False, []))
            if isinstance(answer, int):
                return httpx2.Response(answer, json={"detail": "Asking is unavailable."})
            answered, cited = answer
            texts = self.cited_texts.get(int(match[1]), [])
            citations = [
                {"number": number, **passage(number, item, text_at(texts, number))}
                for number, item in enumerate(cited, 1)
            ]
            said = "An answer [1]." if answered else "Not found in this filing."
            body = {
                "question": json.loads(request.content)["question"],
                "answered": answered,
                "answer": self.answer_texts.get(int(match[1]), said),
                "citations": citations,
            }
            return httpx2.Response(200, json=body)
        return httpx2.Response(404, json={"detail": "Not Found"})

    def paths(self) -> list[str]:
        return [f"{request.method} {request.url.path}" for request in self.requests]


def text_at(texts: list[str], number: int) -> str:
    return texts[number - 1] if number <= len(texts) else "Some text."


def passage(number: int, item: str, text: str = "Some text.") -> dict[str, Any]:
    return {
        "passage_id": number,
        "section_id": number,
        "section_item": item,
        "section_title": "A title",
        "text": text,
        "score": 0.5,
    }


def question(
    ticker: str = "EXMP",
    expected: tuple[str, ...] = ("Item 1A",),
    text: str = "",
    facts: tuple[Fact, ...] = (),
    points: tuple[Fact, ...] = (),
    kind: str = "",
) -> Question:
    """A question the filing can answer, or one it cannot when nothing is expected."""
    return Question(
        ticker=ticker,
        form_type="10-K",
        question=text or f"What could go wrong at {ticker}?",
        expected_items=expected,
        answerable=bool(expected),
        why="For a test.",
        kind=kind or ("specific" if expected else "unanswerable"),
        expected_facts=facts,
        expected_points=points,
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
    answers = lines.index("Answers:")
    assert lines[answers + 1 : answers + 4] == [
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


def test_with_ask_the_facts_and_their_grounding_are_reported_for_each_answer() -> None:
    api = FakeApi()
    for filing_id, ticker in enumerate(["GOOD", "LOOSE"], 1):
        api.add_filing(ticker, filing_id)
        api.found[filing_id] = ["Item 1A"]
        api.answers[filing_id] = (True, ["Item 1A"])
        api.answer_texts[filing_id] = "It ran 1,591 stores [1]."
    api.cited_texts[1] = ["we operated 1,591 retail stores"]
    api.cited_texts[2] = ["Most stores are leased."]
    facts = (fact("stores", "1,591"), fact("states", "50"))
    questions = [
        question("GOOD", facts=facts[:1], kind="number"),
        question("LOOSE", facts=facts, kind="number"),
    ]
    lines: list[str] = []

    good, loose = evaluate(api.client(), questions, ask=True, report=lines.append)

    assert good.passed is True
    assert loose.passed is False
    assert "      facts found: 1 of 1" in lines
    assert "      facts found: 1 of 2, missing: states" in lines
    assert "      right but not supported by its citation: stores" in lines
    assert "  answers that state every expected fact:               1 of 2 (50%)" in lines
    assert "  of those, every fact is in a cited passage:           1 of 1 (100%)" in lines
    assert lines[lines.index("Passed every check, by kind:") + 1 :] == [
        "  all:            1 of 2 (50%)",
        "  number:         1 of 2 (50%)",
        "Failures:",
        "  LOOSE (number): What could go wrong at LOOSE?",
        "      facts 1 of 2, missing: states",
        "      right but not supported by its citation: stores",
    ]


def test_a_broad_question_shows_what_the_search_found_and_what_the_answer_covered() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)
    api.found[7] = ["Item 1A", "Item 1A"]
    api.found_texts[7] = ["Competition is intense.", "Our unions may strike."]
    api.answers[7] = (True, ["Item 1A"])
    api.answer_texts[7] = "Competition is the main danger [1]."
    asked = question(points=BROAD_POINTS, kind="broad")
    lines: list[str] = []

    [result] = evaluate(api.client(), [asked], ask=True, report=lines.append)

    assert result.passed is False
    assert "      passages found mention points: 2 of 4, missing: fuel prices, regulation" in lines
    assert "      points covered: 1 of 4, missing: fuel prices, unions, regulation" in lines
    assert (
        "  broad questions: 50% of the expected points appear in the passages found, on average"
        in lines
    )
    assert "  broad questions, expected points covered on average:  25% (over 1)" in lines


def test_the_search_is_also_scored_by_kind_when_there_is_more_than_one_kind() -> None:
    api = FakeApi()
    api.add_filing("ONE", 1)
    api.add_filing("TWO", 2)
    api.found[1] = ["Item 1A"]
    api.found[2] = ["Item 7", "Item 1A"]
    questions = [question("ONE"), question("TWO", facts=(fact("a", "1"),), kind="number")]
    lines: list[str] = []

    evaluate(api.client(), questions, report=lines.append)

    assert lines[lines.index("  by kind:") + 1 :] == [
        "    specific  found first 1 of 1 (100%); among the first 5 1 of 1 (100%); MRR 1.00",
        "    number    found first 0 of 1 (0%); among the first 5 1 of 1 (100%); MRR 0.50",
    ]


def test_when_every_answer_passes_the_report_says_there_are_no_failures() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)
    api.found[7] = ["Item 1A"]
    api.answers[7] = (True, ["Item 1A"])
    lines: list[str] = []

    evaluate(api.client(), [question()], ask=True, report=lines.append)

    assert lines[-1] == "Failures: none"


# --- Answering in this process, not through the site ------------------------------


def test_an_asker_can_stand_in_for_the_api_so_nothing_is_posted() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)
    api.found[7] = ["Item 1A"]
    asked: list[tuple[int, str]] = []

    def asker(filing_id: int, text: str) -> Answer:
        asked.append((filing_id, text))
        return Answer(True, "An answer [1].", (cited("Some text.", "Item 1A"),))

    [result] = evaluate(api.client(), [question()], ask=True, report=lambda line: None, asker=asker)

    assert asked == [(7, "What could go wrong at EXMP?")]
    assert result.passed is True
    assert api.paths() == ["GET /companies/EXMP", "GET /filings/7/search"]


def test_an_asker_that_fails_is_recorded_like_an_api_that_fails() -> None:
    api = FakeApi()
    api.add_filing("EXMP", 7)

    def asker(filing_id: int, text: str) -> Answer:
        raise Failed("The model is not running.")

    [result] = evaluate(api.client(), [question()], ask=True, report=lambda line: None, asker=asker)

    assert result.ask_error == "The model is not running."


AN_EMBEDDER = SimpleNamespace(model="bge-m3")
AN_ANSWERER = SimpleNamespace(model="qwen3:8b")


def test_answering_in_process_calls_the_app_s_own_code_with_its_embedder_and_answerer() -> None:
    calls: list[tuple[object, ...]] = []

    def answer_question(
        db: object, embedder: object, answerer: object, filing_id: int, text: str
    ) -> AskOut:
        calls.append((db, embedder, answerer, filing_id, text))
        # Stand-ins with only the fields the script reads, so the test does not
        # break when the app adds a field to its answers.
        citation = SimpleNamespace(
            passage_id=31, section_item="Item 2", text="we operated 1,591 retail stores"
        )
        out = SimpleNamespace(answered=True, answer="1,591 stores [1].", citations=[citation])
        return cast(AskOut, out)

    ask = asker_in_process(
        lambda: nullcontext("a session"),  # type: ignore[arg-type]
        AN_EMBEDDER,
        AN_ANSWERER,
        answer_question,
    )

    assert ask(7, "How many stores?") == Answer(
        True, "1,591 stores [1].", (Passage(31, "Item 2", "we operated 1,591 retail stores"),)
    )
    assert calls == [("a session", AN_EMBEDDER, AN_ANSWERER, 7, "How many stores?")]
    # The asker knows which models answered, for the record of the run.
    assert (ask.embedding_model, ask.answer_model) == ("bge-m3", "qwen3:8b")  # type: ignore[attr-defined]


def test_answering_in_process_turns_the_app_s_error_into_a_reason() -> None:
    from fastapi import HTTPException

    def answer_question(*arguments: object) -> AskOut:
        raise HTTPException(502, "The model that writes answers could not be reached.")

    ask = asker_in_process(
        lambda: nullcontext("a session"),  # type: ignore[arg-type]
        AN_EMBEDDER,
        AN_ANSWERER,
        answer_question,
    )

    with pytest.raises(Failed, match="could not be reached"):
        ask(7, "How many stores?")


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
    # None of the fake's filings has an answer, so every unanswerable one is turned down.
    assert "turned down:     8 of 8 (100%)" in capsys.readouterr().out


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


def turn_everything_down(filing_id: int, text: str) -> Answer:
    return Answer(False, "Not found in this filing.", ())


def test_local_answers_in_this_process_and_never_posts_a_question_to_the_site(
    capsys: pytest.CaptureFixture[str],
) -> None:
    api = api_with_every_company_ready()
    asked: list[str] = []

    def asker(filing_id: int, text: str) -> Answer:
        asked.append(text)
        return turn_everything_down(filing_id, text)

    exit_code = main(
        ["--local"], transport=httpx2.MockTransport(api.handle), build_local_asker=lambda: asker
    )

    assert exit_code == 0
    assert len(asked) == len(entries())
    assert not any(path.startswith("POST") for path in api.paths())
    assert "turned down:     8 of 8 (100%)" in capsys.readouterr().out


def test_local_says_why_when_the_app_cannot_answer_in_this_process(
    capsys: pytest.CaptureFixture[str],
) -> None:
    api = api_with_every_company_ready()

    def cannot() -> Any:
        raise Failed("Answering questions is turned off on this server.")

    exit_code = main(
        ["--local"], transport=httpx2.MockTransport(api.handle), build_local_asker=cannot
    )

    assert exit_code == 1
    assert "Answering questions is turned off" in capsys.readouterr().out
    assert api.requests == []


def test_only_keeps_the_questions_of_the_kinds_named(
    capsys: pytest.CaptureFixture[str],
) -> None:
    api = api_with_every_company_ready()
    asked: list[str] = []

    def asker(filing_id: int, text: str) -> Answer:
        asked.append(text)
        return turn_everything_down(filing_id, text)

    main(
        ["--local", "--only", "broad,unanswerable"],
        transport=httpx2.MockTransport(api.handle),
        build_local_asker=lambda: asker,
    )

    wanted = [e["question"] for e in entries() if e["kind"] in ("broad", "unanswerable")]
    assert asked == wanted
    printed = capsys.readouterr().out
    assert "  broad:" in printed and "  unanswerable:" in printed
    assert "  number:" not in printed


def test_json_saves_the_run_and_compare_reads_two_of_them(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    api = api_with_every_company_ready()
    old, new = tmp_path / "old.json", tmp_path / "new.json"

    main(["--json", str(old)], transport=httpx2.MockTransport(api.handle))
    for filing_id in range(1, len(ALLOWED_TICKERS) + 1):
        api.found[filing_id] = ["Item 8", "Item 8"]  # the search now misses most questions
    main(["--json", str(new)], transport=httpx2.MockTransport(api.handle))
    capsys.readouterr()

    saved = json.loads(old.read_text(encoding="utf-8"))
    assert saved["asked"] is False
    answerable = sum(entry["answerable"] for entry in entries())
    assert saved["summary"]["retrieval"]["all"]["questions"] == answerable
    assert len(saved["questions"]) == len(entries())

    requests_before = len(api.requests)
    assert main(["--compare", str(old), str(new)]) == 0
    printed = capsys.readouterr().out
    assert "retrieval.all.found_first:" in printed and "(down)" in printed
    assert "right part found at: 1 -> missed" in printed
    assert len(api.requests) == requests_before  # comparing asks nothing of anyone


@pytest.mark.parametrize(
    "arguments",
    [
        ["--only", "easy"],  # not a kind of question
        ["--compare", "missing-old.json", "missing-new.json"],
        ["--compare", "only-one.json"],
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


def test_a_file_that_cannot_be_written_is_reported_instead_of_crashing(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    api = api_with_every_company_ready()
    nowhere = tmp_path / "no-such-folder" / "run.json"

    exit_code = main(["--json", str(nowhere)], transport=httpx2.MockTransport(api.handle))

    assert exit_code == 1
    printed = capsys.readouterr().out
    assert "found first:" in printed  # the report itself was still printed
    assert "could not be saved" in printed


# --- Errors, unfinished runs and what produced a run ---------------------------


def with_one_error() -> list[Result]:
    """Every kind of answer, and one number question the model server failed on."""
    return [
        *answers_of_every_kind(),
        result_of(
            question("X", kind="number"),
            found=[cited("x", "Item 1A")],
            ask_error="The model is not running.",
        ),
    ]


def test_an_error_is_counted_apart_in_the_printed_table_and_the_saved_numbers_alike() -> None:
    results = with_one_error()

    lines = answer_summary(results)
    numbers = summary_numbers(results, limit=5, ask=True)["answers"]

    # Four number questions were tried; three got an answer, and one of those passed.
    assert "  number:         1 of 3 (33%)" in lines
    assert (numbers["number"]["asked"], numbers["number"]["passed"]) == (3, 1)
    assert (numbers["number"]["errors"], numbers["all"]["errors"]) == (1, 1)
    assert numbers["specific"]["errors"] == 0
    apart = lines[lines.index("Could not be asked, so not counted above: 1") :]
    assert apart[1:3] == [
        "  X (number): What could go wrong at X?",
        "      The model is not running.",
    ]
    failures = lines[lines.index("Failures:") : lines.index(apart[0])]
    assert not any("  X (number)" in line for line in failures)


def test_a_run_without_errors_says_nothing_about_them() -> None:
    assert not any("Could not be asked" in line for line in answer_summary(answers_of_every_kind()))


def test_a_saved_question_that_could_not_be_asked_neither_passed_nor_failed() -> None:
    saved = run_as_json(with_one_error(), limit=5, ask=True, local=True)["questions"][-1]

    assert saved["ask_error"] == "The model is not running."
    assert (saved["passed"], saved["failures"]) == (None, [])


def test_comparing_reads_an_error_the_same_way_in_a_run_saved_by_an_older_version() -> None:
    new = run_as_json(with_one_error(), limit=5, ask=True, local=True)
    old = json.loads(json.dumps(new))
    # Before errors were counted apart, one was saved as a failed answer.
    old["questions"][-1].update(passed=False, failures=["asking failed: The model is not running."])
    old.pop("complete")
    old.pop("run")
    for numbers in old["summary"]["answers"].values():
        numbers.pop("errors")

    lines = compare_runs(old, new)

    assert lines[lines.index("Questions whose outcome changed:") + 1 :] == ["  none"]

    answered = with_one_error()
    answered[-1] = result_of(
        question("X", kind="number"),
        Answer(True, "Yes [1].", (cited("x", "Item 1A"),)),
        found=[cited("x", "Item 1A")],
    )
    lines = compare_runs(old, run_as_json(answered, limit=5, ask=True, local=True))
    assert "      could not be asked (The model is not running.) -> passed" in lines


def test_a_run_says_whether_it_finished_and_what_produced_it() -> None:
    details = {"commit": "abc1234", "uncommitted_changes": False}

    run = run_as_json([], limit=5, ask=False, local=False, complete=False, details=details)

    assert run["complete"] is False
    assert run["run"] == details
    assert run_as_json([], limit=5, ask=False, local=False)["complete"] is True


def test_the_run_is_saved_after_every_question_so_a_crash_keeps_what_was_done(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_with_every_company_ready()
    saved_to = tmp_path / "run.json"
    asked: list[str] = []

    def asker(filing_id: int, text: str) -> Answer:
        if len(asked) == 3:
            raise RuntimeError("the computer restarted")  # nothing the script expects
        asked.append(text)
        return turn_everything_down(filing_id, text)

    with pytest.raises(RuntimeError):
        main(
            ["--local", "--json", str(saved_to)],
            transport=httpx2.MockTransport(api.handle),
            build_local_asker=lambda: asker,
        )

    run = json.loads(saved_to.read_text(encoding="utf-8"))
    assert run["complete"] is False
    assert [entry["question"] for entry in run["questions"]] == asked
    assert [path.name for path in tmp_path.iterdir()] == ["run.json"]  # no half-written file

    capsys.readouterr()
    with pytest.raises(SystemExit):
        main(["--compare", str(saved_to), str(saved_to)])
    assert "did not finish" in capsys.readouterr().err


def test_a_run_that_finishes_is_marked_complete(tmp_path: Path) -> None:
    api = api_with_every_company_ready()
    saved_to = tmp_path / "run.json"

    main(["--json", str(saved_to)], transport=httpx2.MockTransport(api.handle))

    run = json.loads(saved_to.read_text(encoding="utf-8"))
    assert run["complete"] is True
    assert len(run["questions"]) == len(entries())


class AskerWithModels:
    embedding_model = "bge-m3"
    answer_model = "qwen3:8b"

    def __call__(self, filing_id: int, text: str) -> Answer:
        return turn_everything_down(filing_id, text)


def test_a_saved_run_records_the_commit_the_models_and_the_questions_it_used(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_with_every_company_ready()
    saved_to = tmp_path / "run.json"

    main(
        ["--local", "--json", str(saved_to), "--commit", "1af2db8", "--uncommitted-changes", "no"],
        transport=httpx2.MockTransport(api.handle),
        build_local_asker=AskerWithModels,
        read_git=lambda: ("0000000", True),  # what was passed in wins
    )

    assert json.loads(saved_to.read_text(encoding="utf-8"))["run"] == {
        "commit": "1af2db8",
        "uncommitted_changes": False,
        "api_url": "http://localhost:8000",  # where the filings were looked up and searched
        "embedding_model": "bge-m3",
        "answer_model": "qwen3:8b",
        "questions_file": "app/eval_questions.json",
        "questions_sha256": hashlib.sha256(QUESTIONS_FILE.read_bytes()).hexdigest(),
        "risk_headings": None,  # this asker did not say
    }
    printed = capsys.readouterr().out
    assert "commit 1af2db8, no uncommitted changes" in printed
    assert "bge-m3" in printed and "qwen3:8b" in printed


def test_the_commit_is_read_from_git_when_it_is_not_passed_in(tmp_path: Path) -> None:
    api = api_with_every_company_ready()
    saved_to = tmp_path / "run.json"

    main(
        ["--json", str(saved_to)],
        transport=httpx2.MockTransport(api.handle),
        read_git=lambda: ("769291c59fd3efdcf7465152fbb2d53e9c5b9873", True),
    )

    run = json.loads(saved_to.read_text(encoding="utf-8"))["run"]
    assert run["commit"] == "769291c59fd3efdcf7465152fbb2d53e9c5b9873"
    assert run["uncommitted_changes"] is True
    # The search is the site's; this script cannot know which models it runs.
    assert (run["embedding_model"], run["answer_model"]) == (None, None)


def test_a_commit_nobody_knows_is_recorded_as_unknown_never_guessed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_with_every_company_ready()
    saved_to = tmp_path / "run.json"

    main(
        ["--json", str(saved_to)],
        transport=httpx2.MockTransport(api.handle),
        read_git=lambda: (None, None),
    )

    run = json.loads(saved_to.read_text(encoding="utf-8"))["run"]
    assert (run["commit"], run["uncommitted_changes"]) == (None, None)
    assert "commit not recorded" in capsys.readouterr().out


def git_that_answers(*answers: str | Exception) -> Any:
    """A stand-in for subprocess.run that gives these answers, one for each command."""
    left = list(answers)

    def run(command: list[str], **options: Any) -> Any:
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(stdout=answer)

    return run


A_COMMIT = "769291c59fd3efdcf7465152fbb2d53e9c5b9873"


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        ((A_COMMIT + "\n", "evaluate.py\n", ""), (A_COMMIT, False)),
        ((A_COMMIT + "\n", "evaluate.py\n", " M app/asking.py\n"), (A_COMMIT, True)),
        ((FileNotFoundError("git"),), (None, None)),  # git is not installed
        ((subprocess.CalledProcessError(128, "git"),), (None, None)),  # not in a repository
        (("HEAD\n", "evaluate.py\n", ""), (None, None)),  # not a commit's name
        # A repository further up that does not hold this code says nothing about it.
        ((A_COMMIT + "\n", subprocess.CalledProcessError(1, "git")), (None, None)),
    ],
)
def test_git_names_the_commit_only_when_it_really_can(
    monkeypatch: pytest.MonkeyPatch,
    answers: tuple[str | Exception, ...],
    expected: tuple[str | None, bool | None],
) -> None:
    monkeypatch.setattr(subprocess, "run", git_that_answers(*answers))

    assert git_state() == expected


def test_a_finished_run_that_cannot_replace_the_file_says_where_it_is(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    api = api_with_every_company_ready()
    saved_to = tmp_path / "run.json"

    def locked(source: Any, target: Any) -> None:
        raise PermissionError("the file is open in another program")

    monkeypatch.setattr("app.evaluate.os.replace", locked)

    exit_code = main(["--json", str(saved_to)], transport=httpx2.MockTransport(api.handle))

    assert exit_code == 1
    printed = capsys.readouterr().out
    assert "could not be saved" in printed
    assert f"The whole run is in {saved_to}.partial" in printed
    kept = json.loads((tmp_path / "run.json.partial").read_text(encoding="utf-8"))
    assert kept["complete"] is True


def test_a_path_that_names_no_file_is_reported_instead_of_crashing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    api = api_with_every_company_ready()

    exit_code = main(["--json", ""], transport=httpx2.MockTransport(api.handle))

    assert exit_code == 1
    assert "could not be saved" in capsys.readouterr().out


@pytest.mark.parametrize(
    "arguments",
    [
        ["--commit", "HEAD"],  # a name, not a commit
        ["--commit", "abc"],  # too short to name one
        ["--uncommitted-changes", "no"],  # of which commit?
        ["--commit", "1af2db8", "--uncommitted-changes", "maybe"],
    ],
)
def test_the_command_refuses_a_commit_that_is_not_one(arguments: list[str]) -> None:
    with pytest.raises(SystemExit):
        main(arguments)


# --- Found in review: every question is asked, an error or skipped ---------------


def test_a_question_never_asked_because_its_company_lookup_failed_is_an_error_too() -> None:
    lookup_failed = Result(question("L"), error="No company found for ticker L.")
    # The search failed here, but the question was still answered: that is no answer error.
    search_failed = Result(
        question("S"),
        error="Search is unavailable.",
        answer=Answer(True, "Yes [1].", (cited("x", "Item 1A"),)),
    )
    not_ready = Result(question("N"), skipped="its report is not processed")
    results = [*with_one_error(), lookup_failed, search_failed, not_ready]

    numbers = answer_numbers(results)
    lines = answer_summary(results)

    assert (numbers["asked"], numbers["errors"], numbers["skipped"]) == (9, 2, 1)
    assert numbers["asked"] + numbers["errors"] + numbers["skipped"] == len(results)
    apart = lines[lines.index("Could not be asked, so not counted above: 2") + 1 :]
    assert apart == [
        "  X (number): What could go wrong at X?",
        "      The model is not running.",
        "  L (specific): What could go wrong at L?",
        "      No company found for ticker L.",
    ]


def test_every_question_of_a_real_run_is_asked_an_error_or_skipped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_with_every_company_ready()
    del api.filings["UAL"]  # the lookup of one company fails
    saved_to = tmp_path / "run.json"

    main(
        ["--local", "--json", str(saved_to)],
        transport=httpx2.MockTransport(api.handle),
        build_local_asker=lambda: turn_everything_down,
    )

    numbers = json.loads(saved_to.read_text(encoding="utf-8"))["summary"]["answers"]["all"]
    about_united = sum(entry["ticker"] == "UAL" for entry in entries())
    assert about_united > 0
    assert numbers["errors"] == about_united
    assert numbers["asked"] + numbers["errors"] + numbers["skipped"] == len(entries())
    assert f"Could not be asked, so not counted above: {about_united}" in capsys.readouterr().out


def test_saving_tells_a_file_that_could_not_be_moved_from_one_that_could_not_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.evaluate import NotMoved

    target = tmp_path / "run.json"

    def cut_off(self: Path, text: str, **options: Any) -> int:
        self.write_bytes(text.encode()[:10])
        raise OSError("No space left on device")

    with monkeypatch.context() as patched:
        patched.setattr(Path, "write_text", cut_off)
        with pytest.raises(OSError) as problem:
            save_run(target, {"complete": True})
    assert not isinstance(problem.value, NotMoved)
    assert list(tmp_path.iterdir()) == []  # the half-written file is not left behind

    def locked(source: Any, destination: Any) -> None:
        raise PermissionError("the file is open in another program")

    monkeypatch.setattr("app.evaluate.os.replace", locked)
    with pytest.raises(NotMoved):
        save_run(target, {"complete": True})
    assert json.loads((tmp_path / "run.json.partial").read_text(encoding="utf-8")) == {
        "complete": True
    }


def test_a_last_save_that_could_not_be_written_does_not_claim_the_whole_run_is_kept(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    api = api_with_every_company_ready()
    saved_to = tmp_path / "run.json"
    write_text = Path.write_text
    writes = 0

    def full_after_two(self: Path, text: str, **options: Any) -> int:
        nonlocal writes
        writes += 1
        if writes > 2:
            self.write_bytes(text.encode()[:10])
            raise OSError("No space left on device")
        return write_text(self, text, **options)

    monkeypatch.setattr(Path, "write_text", full_after_two)

    exit_code = main(["--json", str(saved_to)], transport=httpx2.MockTransport(api.handle))

    assert exit_code == 1
    printed = capsys.readouterr().out
    assert "could not be saved" in printed
    assert "The whole run is in" not in printed
    assert f"{saved_to} holds an unfinished run, the last that could be saved" in printed
    kept = json.loads(saved_to.read_text(encoding="utf-8"))
    assert (kept["complete"], len(kept["questions"])) == (False, 2)


def test_the_command_fails_when_asking_was_on_and_no_question_got_an_answer(
    capsys: pytest.CaptureFixture[str],
) -> None:
    api = api_with_every_company_ready()

    def model_is_down(filing_id: int, text: str) -> Answer:
        raise Failed("The model is not running.")

    exit_code = main(
        ["--local"],
        transport=httpx2.MockTransport(api.handle),
        build_local_asker=lambda: model_is_down,
    )

    assert exit_code == 1
    printed = capsys.readouterr().out
    assert "found first:" in printed  # the search was still scored
    assert "No question got an answer" in printed


def test_comparing_warns_when_the_two_runs_used_different_questions() -> None:
    def run_with(questions_hash: str | None) -> dict[str, Any]:
        details = None if questions_hash is None else {"questions_sha256": questions_hash}
        return run_as_json(answers_of_every_kind(), limit=5, ask=True, local=True, details=details)

    warning = "The two runs did not use the same questions file, so their numbers may not compare."
    assert compare_runs(run_with("aaa"), run_with("bbb"))[0] == warning
    assert warning not in compare_runs(run_with("aaa"), run_with("aaa"))
    assert warning not in compare_runs(run_with(None), run_with("bbb"))  # an older run says nothing


# --- Another questions file, and the list of risk headings switched off ----------


def a_questions_file(folder: Path) -> Path:
    path = folder / "other_questions.json"
    entry = {
        "ticker": "ZZZ",
        "form_type": "10-K",
        "kind": "broad",
        "question": "What are the main risks to the business?",
        "expected_items": ["Item 1A"],
        "answerable": True,
        "why": "A test.",
        "expected_points": [{"name": "fuel", "any_of": ["fuel"]}],
        "source_quote": "",
    }
    path.write_text(json.dumps([entry]), encoding="utf-8")
    return path


def api_with_zzz_ready() -> FakeApi:
    api = FakeApi()
    api.add_filing("ZZZ", 1)
    api.found[1] = ["Item 1A"]
    return api


def test_the_questions_can_come_from_another_file_which_the_run_records(tmp_path: Path) -> None:
    questions = a_questions_file(tmp_path)
    saved_to = tmp_path / "run.json"
    api = api_with_zzz_ready()

    exit_code = main(
        ["--questions", str(questions), "--json", str(saved_to)],
        transport=httpx2.MockTransport(api.handle),
    )

    run = json.loads(saved_to.read_text(encoding="utf-8"))
    assert exit_code == 0
    assert [entry["ticker"] for entry in run["questions"]] == ["ZZZ"]
    assert run["run"]["questions_file"] == "other_questions.json"
    assert run["run"]["questions_sha256"] == hashlib.sha256(questions.read_bytes()).hexdigest()


# Saved runs are committed to a public repository, so no folder of the machine may be in one.


@pytest.mark.parametrize("name", ["eval_questions.json", "eval_questions_unseen.json"])
def test_a_questions_file_of_this_project_is_recorded_by_its_path_inside_the_backend(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.evaluate import run_details

    in_full = QUESTIONS_FILE.with_name(name)
    monkeypatch.chdir(QUESTIONS_FILE.parent)

    # However the path was typed, the record is the same.
    for path in (in_full, Path(name)):
        details = run_details(None, None, "http://api.test", None, path)
        assert details["questions_file"] == f"app/{name}"


def test_a_questions_file_from_elsewhere_is_recorded_by_its_name_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.evaluate import run_details

    in_full = a_questions_file(tmp_path)
    monkeypatch.chdir(tmp_path)

    for path in (in_full, Path(in_full.name)):
        details = run_details(None, None, "http://api.test", None, path)
        assert details["questions_file"] == "other_questions.json"


def test_the_switch_for_risk_headings_withholds_the_list_and_says_whether_there_was_one() -> None:
    from app.evaluate import RiskHeadingsSwitch

    def a_list(db: Any, found: Any) -> str:
        return "the list"

    def no_list(db: Any, found: Any) -> None:
        return None

    on = RiskHeadingsSwitch(a_list, on=True)
    assert (on(None, []), on.available) == ("the list", True)
    off = RiskHeadingsSwitch(a_list, on=False)
    assert (off(None, []), off.available) == (None, True)
    nothing = RiskHeadingsSwitch(no_list, on=True)
    assert (nothing(None, []), nothing.available) == (None, False)


def test_an_answer_made_in_this_process_says_whether_the_filing_had_a_list_of_headings() -> None:
    from app.evaluate import RiskHeadingsSwitch

    switch = RiskHeadingsSwitch(lambda db, found: "the list", on=False)

    def answer_question(db: Any, embedder: Any, answerer: Any, filing_id: int, text: str) -> Any:
        switch(db, [])  # as the answering code does when it looks for the list
        return SimpleNamespace(answered=True, answer="Fuel [1].", citations=[])

    ask = asker_in_process(
        lambda: nullcontext("a session"),  # type: ignore[arg-type]
        AN_EMBEDDER,
        AN_ANSWERER,
        answer_question,
        switch,
    )

    assert ask(1, "What could go wrong?").headings_available is True
    assert ask.risk_headings is False  # type: ignore[attr-defined]


def a_local_asker_that_knows_about_headings(risk_headings: bool = True) -> Any:
    from app.evaluate import InProcessAsker

    def ask(filing_id: int, text: str) -> Answer:
        return Answer(True, "Fuel prices [1].", (cited("fuel", "Item 1A"),), True)

    return InProcessAsker(ask, "an-embedder", "an-answerer", risk_headings)


def test_a_run_without_risk_headings_says_so_in_print_and_in_the_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    questions = a_questions_file(tmp_path)
    saved_to = tmp_path / "run.json"
    api = api_with_zzz_ready()

    main(
        ["--local", "--without-risk-headings", "--questions", str(questions)]
        + ["--json", str(saved_to)],
        transport=httpx2.MockTransport(api.handle),
        build_local_asker=a_local_asker_that_knows_about_headings,
    )

    run = json.loads(saved_to.read_text(encoding="utf-8"))
    assert run["run"]["risk_headings"] == "off"
    entry = run["questions"][0]
    assert (entry["risk_headings_available"], entry["risk_headings_given"]) == (True, False)
    printed = capsys.readouterr().out
    assert "list of risk headings: off" in printed
    assert "Answers for which a list of risk headings was available: 1 of 1" in printed


def test_a_run_with_risk_headings_records_that_they_were_given(tmp_path: Path) -> None:
    questions = a_questions_file(tmp_path)
    saved_to = tmp_path / "run.json"
    api = api_with_zzz_ready()

    main(
        ["--local", "--questions", str(questions), "--json", str(saved_to)],
        transport=httpx2.MockTransport(api.handle),
        build_local_asker=a_local_asker_that_knows_about_headings,
    )

    run = json.loads(saved_to.read_text(encoding="utf-8"))
    assert run["run"]["risk_headings"] == "on"
    entry = run["questions"][0]
    assert (entry["risk_headings_available"], entry["risk_headings_given"]) == (True, True)


def test_a_run_through_the_site_does_not_know_about_the_headings(tmp_path: Path) -> None:
    questions = a_questions_file(tmp_path)
    saved_to = tmp_path / "run.json"
    api = api_with_zzz_ready()
    api.answers[1] = (True, ["Item 1A"])

    main(
        ["--ask", "--questions", str(questions), "--json", str(saved_to)],
        transport=httpx2.MockTransport(api.handle),
    )

    run = json.loads(saved_to.read_text(encoding="utf-8"))
    assert run["run"]["risk_headings"] is None
    entry = run["questions"][0]
    assert (entry["risk_headings_available"], entry["risk_headings_given"]) == (None, None)


def test_risk_headings_can_only_be_switched_off_for_answers_made_in_this_process() -> None:
    with pytest.raises(SystemExit):
        main(["--ask", "--without-risk-headings"])


def test_comparing_says_when_one_run_had_risk_headings_and_the_other_did_not() -> None:
    def run_with(setting: str | None) -> dict[str, Any]:
        return run_as_json(
            answers_of_every_kind(),
            limit=5,
            ask=True,
            local=True,
            details={"risk_headings": setting},
        )

    said = "The list of risk headings was off in the first run and on in the second."
    assert said in compare_runs(run_with("off"), run_with("on"))
    assert not any("risk headings" in line for line in compare_runs(run_with("on"), run_with("on")))
    assert not any("risk headings" in line for line in compare_runs(run_with(None), run_with("on")))


def test_the_questions_about_unseen_companies_are_well_formed() -> None:
    path = QUESTIONS_FILE.with_name("eval_questions_unseen.json")
    entries: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    load_questions(path)  # they load as questions

    assert len(entries) == 6
    assert len({entry["ticker"] for entry in entries}) == 6
    for entry in entries:
        assert entry["ticker"] not in ALLOWED_TICKERS, "a company the 42 questions use"
        assert entry["question"] == "What are the main risks to the business?"
        assert (entry["kind"], entry["answerable"]) == ("broad", True)
        assert entry["expected_items"] == ["Item 1A"]
        assert 4 <= len(entry["expected_points"]) <= 7
        wordings = [w for point in entry["expected_points"] for w in point["any_of"]]
        assert len(wordings) == len(set(wordings)), "a wording counts for one theme only"
        assert all(wording == wording.lower() and wording.strip() for wording in wordings)


@pytest.mark.parametrize(
    ("ticker", "theme", "sentence", "counts"),
    [
        # Ordinary sentences must count, not only the filing's own phrases: the list of
        # risk headings hands the model those phrases, and would be favoured otherwise.
        ("MSFT", "intense competition", "Strong competition could reduce revenue.", True),
        ("MSFT", "laws and regulation", "Changes in regulation could raise costs.", True),
        ("VZ", "regulation and licences", "Changes in regulation could raise costs.", True),
        ("NKE", "intense competition", "The footwear industry is highly competitive.", True),
        ("NKE", "reliance on contract", "Supply chain problems could delay products.", True),
        ("CVX", "the Hess acquisition", "Chevron is an integrated energy company.", False),
    ],
)
def test_the_unseen_themes_count_ordinary_sentences_and_not_unrelated_ones(
    ticker: str, theme: str, sentence: str, counts: bool
) -> None:
    from app.evaluate import mentions_fact

    questions = load_questions(QUESTIONS_FILE.with_name("eval_questions_unseen.json"))
    about = next(question for question in questions if question.ticker == ticker)
    point = next(point for point in about.expected_points if point.name.startswith(theme))

    assert mentions_fact(sentence, point) is counts


# --- Found in review of the switch -----------------------------------------------


def found_passage(text: str, title: str = "Risk Factors") -> Any:
    from app.retrieval import FoundPassage

    return FoundPassage(1, 1, "Item 1A", title, text, 0.5)


class AnswererThatKeepsItsSources:
    model = "an-answerer"

    def __init__(self) -> None:
        self.given: list[str] = []

    def answer(self, question: str, sources: list[Any]) -> Any:
        from app.answering import Draft

        self.given = [source.text for source in sources]
        return Draft(answered=False, text="")


@pytest.mark.parametrize("on", [True, False])
def test_the_real_answering_code_gets_the_list_only_while_the_switch_is_on(
    monkeypatch: pytest.MonkeyPatch, on: bool
) -> None:
    from app import asking
    from app.evaluate import install_risk_headings_switch

    monkeypatch.setattr(asking, "find_passages", lambda *_: [found_passage("a passage")])
    monkeypatch.setattr(asking, "risk_outline", lambda db, found: found_passage("THE LIST"))
    switch = install_risk_headings_switch(asking, on=on)
    answerer = AnswererThatKeepsItsSources()
    db: Any = SimpleNamespace(rollback=lambda: None)

    asking.answer_question(db, AN_EMBEDDER, answerer, 1, "What are the main risks?")

    assert ("THE LIST" in answerer.given) is on
    assert switch.available is True


def test_installing_the_switch_twice_does_not_put_one_switch_inside_another() -> None:
    from app.evaluate import install_risk_headings_switch

    def the_real_one(db: Any, found: Any) -> str:
        return "the list"

    module = SimpleNamespace(risk_outline=the_real_one)
    install_risk_headings_switch(module, on=False)
    second = install_risk_headings_switch(module, on=True)

    assert second.find_list is the_real_one
    assert module.risk_outline(None, []) == "the list"  # on again, and really given


def test_an_answer_that_never_asked_for_the_list_is_an_error_not_a_quiet_wrong_record() -> None:
    from app.evaluate import RiskHeadingsSwitch

    switch = RiskHeadingsSwitch(lambda db, found: "the list", on=False)

    def answers_without_looking(*_: Any) -> Any:  # as if the answering code had changed
        return SimpleNamespace(answered=True, answer="Fuel [1].", citations=[])

    ask = asker_in_process(
        lambda: nullcontext("a session"),  # type: ignore[arg-type]
        AN_EMBEDDER,
        AN_ANSWERER,
        answers_without_looking,
        switch,
    )

    with pytest.raises(Failed, match="list of risk headings"):
        ask(1, "What could go wrong?")


def test_what_was_known_about_one_question_is_not_carried_over_to_the_next() -> None:
    from fastapi import HTTPException

    from app.evaluate import RiskHeadingsSwitch

    switch = RiskHeadingsSwitch(lambda db, found: "the list", on=True)
    calls = 0

    def answer_question(db: Any, embedder: Any, answerer: Any, filing_id: int, text: str) -> Any:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise HTTPException(409, "This filing has not been processed.")  # before the list
        switch(db, [])
        return SimpleNamespace(answered=True, answer="Fuel [1].", citations=[])

    ask = asker_in_process(
        lambda: nullcontext("a session"),  # type: ignore[arg-type]
        AN_EMBEDDER,
        AN_ANSWERER,
        answer_question,
        switch,
    )

    assert ask(1, "What could go wrong?").headings_available is True
    with pytest.raises(Failed):
        ask(2, "What could go wrong?")
    assert switch.available is None


def test_a_questions_file_that_cannot_be_read_is_refused_in_plain_words(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "nowhere.json"
    broken = tmp_path / "broken.json"
    broken.write_text("[{", encoding="utf-8")

    for path in (missing, broken):
        with pytest.raises(SystemExit):
            main(["--questions", str(path)])
        assert "questions could not be read" in capsys.readouterr().err


@pytest.mark.parametrize(
    "contents",
    [
        "[1, 2, 3]",  # numbers, not questions
        '[{"ticker": "ZZZ"}]',  # a question without its other fields
        "{}",  # not a list
        "42",
    ],
)
def test_a_questions_file_of_the_wrong_shape_is_refused_in_the_same_words(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], contents: str
) -> None:
    path = tmp_path / "wrong.json"
    path.write_text(contents, encoding="utf-8")
    api = FakeApi()

    with pytest.raises(SystemExit):
        main(["--questions", str(path)], transport=httpx2.MockTransport(api.handle))

    assert "questions could not be read" in capsys.readouterr().err
    assert api.requests == []
