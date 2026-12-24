"""Measure how often a question leads to the right part of a filing.

eval_questions.json holds questions about the demo companies' annual reports.
Each one names the item where the form itself says the answer belongs ("Item
1A" for what could hurt the company, and so on). This script asks the API to
search for every question and counts how often a passage from that item is
among the passages found. A few questions cannot be answered from any filing;
they are there to check that the answering step says so instead of making
something up.

Like the seed script, this is a visitor that uses the same public API as the
web app. It only reads: it never has a filing processed, so preload the demo
companies first (`python -m app.seed`).

    python -m app.evaluate                    score the search
    python -m app.evaluate --limit 10         look at the first 10 passages, not 5
    python -m app.evaluate --ask              also have every question answered (slow)
    python -m app.evaluate --api-url http://...   an API somewhere else
"""

import argparse
import json
import sys
import textwrap
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2

QUESTIONS_FILE = Path(__file__).with_name("eval_questions.json")

SEED_HINT = "Run `python -m app.seed` first."
UNEXPECTED = "the API answered in a form this script does not understand"

# What goes wrong when an answer lacks a field this script reads, or is not the kind of
# thing it expects (a list where there should be an object, say).
WRONG_SHAPE = (KeyError, TypeError, AttributeError)


@dataclass(frozen=True)
class Question:
    """One entry of eval_questions.json."""

    ticker: str
    form_type: str
    question: str
    # The items where the answer may sit, written as the API writes them ("Item 7A").
    # Empty for a question that no filing can answer.
    expected_items: tuple[str, ...]
    answerable: bool
    why: str


@dataclass
class Result:
    """What happened to one question. Whatever was not done, or went wrong, stays None."""

    question: Question
    skipped: str | None = None  # why it was not tried
    error: str | None = None  # why the search could not be done
    found: list[str] | None = None  # the item of each passage found, closest first
    answered: bool | None = None  # whether asking produced an answer
    cited: list[str] | None = None  # the item of each passage the answer cites
    ask_error: str | None = None  # why asking failed

    @property
    def rank(self) -> int | None:
        """The position of the first passage from an expected item. None for a miss."""
        if self.found is None:
            return None
        return rank_of_first_hit(self.found, self.question.expected_items)

    @property
    def cites_an_expected_item(self) -> bool:
        return rank_of_first_hit(self.cited or [], self.question.expected_items) is not None


class Skipped(Exception):
    """The question cannot be tried yet. The message says why."""


class Failed(Exception):
    """The API could not do what was asked. The message says why."""


def load_questions(path: Path = QUESTIONS_FILE) -> list[Question]:
    entries: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return [
        Question(
            ticker=entry["ticker"],
            form_type=entry["form_type"],
            question=entry["question"],
            expected_items=tuple(entry["expected_items"]),
            answerable=entry["answerable"],
            why=entry["why"],
        )
        for entry in entries
    ]


# --- Scoring: plain arithmetic, no network and no printing ----------------------


def rank_of_first_hit(found: Sequence[str], expected: Collection[str]) -> int | None:
    """The position (1 is the closest passage) of the first item that is an expected one."""
    for rank, item in enumerate(found, start=1):
        if item in expected:
            return rank
    return None


def hits_within(ranks: Sequence[int | None], k: int) -> int:
    """How many questions had a passage from the right part among the first k found."""
    return sum(rank is not None and rank <= k for rank in ranks)


def mean_reciprocal_rank(ranks: Sequence[int | None]) -> float:
    """One number for how early the right part turns up, between 0 and 1.

    A question scores 1 when the right part comes first, 1/2 when it comes
    second, 1/3 when third, and 0 when it is missed. This is their average.
    """
    if not ranks:
        return 0.0
    return sum(1 / rank for rank in ranks if rank is not None) / len(ranks)


def out_of(count: int, total: int) -> str:
    """ "9 of 14 (64%)". The percentage is left out when there is nothing to take it of."""
    if total == 0:
        return "0 of 0"
    return f"{count} of {total} ({round(100 * count / total)}%)"


def retrieval_summary(results: Sequence[Result], limit: int) -> list[str]:
    """The lines of the report about the search."""
    lines = ["Retrieval: how often a passage from the right part of the filing was found"]
    searched = [result for result in results if result.found is not None]
    ranks = [result.rank for result in searched]
    if not searched:
        lines.append("  no question could be evaluated.")
    else:
        lines.append(_row("found first:", out_of(hits_within(ranks, 1), len(ranks)), 23))
        # A hit rate for "the first 3" would be misleading if fewer than 3 were fetched.
        for k in sorted({3, limit} - {1}):
            if k <= limit:
                value = out_of(hits_within(ranks, k), len(ranks))
                lines.append(_row(f"among the first {k}:", value, 23))
        mrr = f"{mean_reciprocal_rank(ranks):.2f}"
        note = "(1.00 would mean the right part always came first)"
        lines.append(_row("mean reciprocal rank:", f"{mrr} {note}", 23))

    misses = [result for result in searched if result.rank is None]
    if misses:
        # Showing what came back instead lets a person judge each miss: a search that
        # went somewhere unrelated, or a question whose answer sits in two places?
        lines.append("Missed:")
        for miss in misses:
            expected = " or ".join(miss.question.expected_items)
            found = ", ".join(item or "(no item)" for item in miss.found or []) or "nothing"
            lines.append(f"  {miss.question.ticker}: {_shorten(miss.question.question)}")
            lines.append(f"      expected {expected}; found {found}")

    skipped = sum(result.skipped is not None for result in results)
    failed = sum(result.error is not None for result in results)
    if skipped or failed:
        lines.append(f"Not evaluated: {skipped} skipped, {failed} failed (the reasons are above).")
    return lines


def answer_summary(results: Sequence[Result]) -> list[str]:
    """The lines of the report about the answers. Only questions that were asked count."""
    asked = [result for result in results if result.answered is not None]
    answerable = [result for result in asked if result.question.answerable]
    answered = [result for result in answerable if result.answered]
    well_cited = [result for result in answered if result.cites_an_expected_item]
    unanswerable = [result for result in asked if not result.question.answerable]
    turned_down = [result for result in unanswerable if not result.answered]
    rows = [
        ("questions the filing can answer that got an answer:", answered, answerable),
        ("of those, answers that cite the right part:", well_cited, answered),
        ("questions it cannot answer that were turned down:", turned_down, unanswerable),
    ]
    return ["Answers:"] + [
        _row(label, out_of(len(part), len(whole)), 54) for label, part, whole in rows
    ]


def anything_evaluated(results: Sequence[Result]) -> bool:
    return any(result.found is not None or result.answered is not None for result in results)


def _row(label: str, value: str, width: int) -> str:
    return f"  {label:<{width}}{value}"


def _shorten(question: str) -> str:
    return textwrap.shorten(question, width=70, placeholder="...")


# --- Talking to the API --------------------------------------------------------


def evaluate(
    api: httpx2.Client,
    questions: Sequence[Question],
    limit: int = 5,
    ask: bool = False,
    report: Callable[[str], None] = print,
) -> list[Result]:
    """Try every question, reporting a line for each and a summary at the end."""
    # Several questions are about the same company, which is looked up only once.
    companies: dict[str, list[dict[str, Any]]] = {}
    results = []
    for question in questions:
        result = _evaluate_question(api, question, companies, limit, ask)
        for line in _lines_about(result):
            report(line)
        results.append(result)

    report("")
    for line in retrieval_summary(results, limit):
        report(line)
    if ask:
        report("")
        for line in answer_summary(results):
            report(line)
    return results


def _evaluate_question(
    api: httpx2.Client,
    question: Question,
    companies: dict[str, list[dict[str, Any]]],
    limit: int,
    ask: bool,
) -> Result:
    """Search for one question and, if wanted, have it answered. Problems end up in the result."""
    result = Result(question)
    if not question.answerable and not ask:
        return result  # there is no right passage to look for

    try:
        filing_id = _ready_filing(api, question, companies)
    except Skipped as skipped:
        result.skipped = str(skipped)
        return result
    except (Failed, *WRONG_SHAPE) as problem:
        result.error = _reason(problem)
        return result

    if question.answerable:
        try:
            result.found = _search(api, filing_id, question.question, limit)
        except (Failed, *WRONG_SHAPE) as problem:
            result.error = _reason(problem)
    if ask:
        # Asked even when the search above failed: the two are separate endpoints,
        # and one being switched off says nothing about the other.
        try:
            result.answered, result.cited = _ask(api, filing_id, question.question)
        except (Failed, *WRONG_SHAPE) as problem:
            result.ask_error = _reason(problem)
    return result


def _ready_filing(
    api: httpx2.Client, question: Question, companies: dict[str, list[dict[str, Any]]]
) -> int:
    """The id of the company's newest filing of the wanted form that is ready to search."""
    if question.ticker not in companies:
        company = _json(api, "GET", f"/companies/{question.ticker}")
        companies[question.ticker] = company["filings"]
    # The API lists filings newest first, so the first match is the newest.
    for filing in companies[question.ticker]:
        if filing["form_type"] == question.form_type and filing["status"] == "ready":
            filing_id: int = filing["id"]
            return filing_id
    raise Skipped(f"no {question.form_type} of {question.ticker} is ready. {SEED_HINT}")


def _search(api: httpx2.Client, filing_id: int, question: str, limit: int) -> list[str]:
    """The item of each passage the search finds, closest first."""
    found = _json(
        api, "GET", f"/filings/{filing_id}/search", params={"q": question, "limit": limit}
    )
    return [passage["section_item"] for passage in found["results"]]


def _ask(api: httpx2.Client, filing_id: int, question: str) -> tuple[bool, list[str]]:
    """Whether the question was answered, and the item of each passage the answer cites."""
    answer = _json(api, "POST", f"/filings/{filing_id}/ask", json={"question": question})
    answered: bool = answer["answered"]
    return answered, [citation["section_item"] for citation in answer["citations"]]


def _json(api: httpx2.Client, method: str, path: str, **kwargs: Any) -> Any:
    """Make one request and return what the API answered. Raises Failed with the reason."""
    try:
        response = api.request(method, path, **kwargs)
    except httpx2.HTTPError as error:
        raise Failed(f"trouble talking to the API at {api.base_url}: {error}") from error
    if not response.is_success:
        raise Failed(_explain(response))
    try:
        return response.json()
    except ValueError as error:
        raise Failed(UNEXPECTED) from error


def _reason(problem: Exception) -> str:
    return str(problem) if isinstance(problem, Failed) else UNEXPECTED


def _explain(response: httpx2.Response) -> str:
    """Why a request failed, in the API's own words where it gave any."""
    try:
        detail = response.json()["detail"]
    except (ValueError, KeyError, TypeError):
        detail = None  # not the API's own error format, for example a proxy's error page
    return detail if isinstance(detail, str) else f"the API answered {response.status_code}"


def _lines_about(result: Result) -> list[str]:
    """What to print for one question: a line, and under it anything that needs saying."""
    notes = []
    if result.skipped is not None:
        verdict = "skipped"
        notes.append(result.skipped)
    elif result.error is not None:
        verdict = "error"
        notes.append(result.error)
    elif result.found is None:
        verdict = "no score"  # a question no filing can answer has no right passage
    elif result.rank is None:
        verdict = "MISS"
    else:
        verdict = f"hit at {result.rank}"

    if result.ask_error is not None:
        notes.append(f"asked: failed. {result.ask_error}")
    elif result.answered:
        cited = ", ".join(item or "(no item)" for item in result.cited or []) or "nothing"
        notes.append(f"asked: answered, citing {cited}")
    elif result.answered is False:
        notes.append("asked: not found in this filing")

    question = result.question
    first = f"{question.ticker:<5} {verdict:<9} {_shorten(question.question)}"
    return [first] + [f"      {note}" for note in notes]


# --- The command line ---------------------------------------------------------


def _api_url(value: str) -> str:
    if not value.startswith(("http://", "https://")):
        raise argparse.ArgumentTypeError("must start with http:// or https://")
    return value.rstrip("/")


def _limit(value: str) -> int:
    # The search endpoint returns between 1 and 20 passages.
    if not value.isdecimal() or not 1 <= int(value) <= 20:
        raise argparse.ArgumentTypeError("must be a number from 1 to 20")
    return int(value)


def main(
    arguments: Sequence[str] | None = None,
    transport: httpx2.BaseTransport | None = None,  # tests pass a fake API here
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluate",
        description="Measure how often a question leads to the right part of a filing.",
    )
    parser.add_argument(
        "--api-url",
        type=_api_url,
        default="http://localhost:8000",
        help="where the Footnote API is (default: %(default)s)",
    )
    parser.add_argument(
        "--limit",
        type=_limit,
        default=5,
        help="how many passages to fetch for each question, 1 to 20 (default: %(default)s)",
    )
    parser.add_argument(
        "--ask",
        action="store_true",
        help="also have every question answered and check the answers. Slow on a laptop, "
        "and each question counts towards the site's daily limit on questions",
    )
    options = parser.parse_args(arguments)

    # The timeout is long because a model running on a laptop can take minutes to answer.
    with httpx2.Client(base_url=options.api_url, timeout=600.0, transport=transport) as api:
        results = evaluate(api, load_questions(), limit=options.limit, ask=options.ask)
    if anything_evaluated(results):
        return 0
    print("Nothing could be evaluated. The reasons are listed above.")
    return 1  # a non-zero exit code tells a calling script that something went wrong


if __name__ == "__main__":
    sys.exit(main())
