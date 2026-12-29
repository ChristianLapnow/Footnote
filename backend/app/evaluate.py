"""Measure how well questions about a filing are found and answered.

eval_questions.json holds questions about the demo companies' annual reports.
Each one names the item where the form itself says the answer belongs ("Item
1A" for what could hurt the company, and so on), and is of one of four kinds:

    specific      one passage answers it (who audits the company)
    number        the answer is a figure the filing states (how many stores)
    broad         the answer is spread over a section (the main risks)
    unanswerable  no filing can answer it; the right response is to say so

This script searches for every question and counts how often a passage from
the right item is among the passages found. With --ask it also has every
question answered and checks the answers:

    facts       does the answer state every expected fact?
    grounding   is each fact it states also in a passage it cites? An answer
                with the right number and a citation that does not contain it
                is "right but not supported by its citation".
    points      for a broad question, how many of the themes a good answer
                should mention does it mention?
    refusals    is a question no filing can answer turned down?

Like the seed script, this is a visitor that uses the same public API as the
web app. It only reads: it never has a filing processed, so preload the demo
companies first (`python -m app.seed`).

--local is the one exception to "uses the public API". It still looks filings
up and searches through the API, but it has the questions answered by calling
the app's own answering code in this process. Answering in-process does not go
through the site, so development runs do not use up the public daily limit on
questions, and stores nothing. (--ask does go through the site: each question
it asks is recorded there and counts towards the day's limit.)

    python -m app.evaluate                    score the search
    python -m app.evaluate --limit 10         look at the first 10 passages, not 5
    python -m app.evaluate --ask              also have every question answered (slow)
    python -m app.evaluate --local            the same, answered in this process
    python -m app.evaluate --only broad,unanswerable    just those kinds
    python -m app.evaluate --local --json run.json      also save every result
    python -m app.evaluate --local --json run.json --commit 1af2db8 --uncommitted-changes no
                                              ... and say which code produced it
    python -m app.evaluate --compare old.json new.json  what changed between two runs
    python -m app.evaluate --questions other.json       read the questions from another file
    python -m app.evaluate --local --without-risk-headings
                                              answer without the list of risk headings
    python -m app.evaluate --api-url http://...   an API somewhere else

A question that got no answer because the model server or the API failed is
an error, not a wrong answer: it is listed apart and left out of every answer
score, in the printed report and in the saved file alike. (The search is still
scored for it where the search itself worked.) Every question is then one of
three things: asked, an error, or skipped because its report is not processed.

With --json the file is written again after every question, so a run that is
cut short keeps what it had. Such a file says "complete": false, and --compare
refuses it. The file also records what produced the run: the commit, whether
files differed from it, the models, and a hash of the questions. The commit is
read from git where git can be asked. Inside the container it cannot, so pass
--commit there; a commit nobody supplied is recorded as unknown, never guessed.

--without-risk-headings measures what the list of risk headings adds: the
answering code is left as it is, and the list it asks for is withheld. The
file records the setting, and for every answer whether there was a list to
give. There is none, either way, when the risks of a filing cannot be told
apart, or when fewer than half the passages found are from Risk Factors.
"""

import argparse
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import textwrap
from collections.abc import Callable, Collection, Iterable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx2

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.ai import Embedder
    from app.answering import Answerer
    from app.schemas import AskOut

QUESTIONS_FILE = Path(__file__).with_name("eval_questions.json")
# The folder that holds the `app` package.
BACKEND_FOLDER = Path(__file__).resolve().parent.parent

SEED_HINT = "Run `python -m app.seed` first."
UNEXPECTED = "the API answered in a form this script does not understand"

# What goes wrong when an answer lacks a field this script reads, or is not the kind of
# thing it expects (a list where there should be an object, say).
WRONG_SHAPE = (KeyError, TypeError, AttributeError)

KINDS = ("specific", "number", "broad", "unanswerable")

# A broad answer passes when it mentions at least this share of the expected points.
# No answer written from a handful of passages covers a whole section, so asking for
# every point would fail them all and say nothing. The points missed are always shown.
BROAD_PASS_SHARE = 0.5


@dataclass(frozen=True)
class Fact:
    """Something an answer should say, and the wordings that count as saying it.

    Also used for the points of a broad question, which have the same shape.
    """

    name: str
    any_of: tuple[str, ...]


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
    kind: str = "specific"
    # Every one of these must be in the answer.
    expected_facts: tuple[Fact, ...] = ()
    # Themes a good answer to a broad question mentions. Scored as a share, not all-or-nothing.
    expected_points: tuple[Fact, ...] = ()
    # The filing's own words, so a person can check the expected facts against it.
    source_quote: str = ""


@dataclass(frozen=True)
class Passage:
    """A passage the search found or an answer cited."""

    passage_id: int
    item: str  # "Item 1A", or "" for the cover page
    text: str


@dataclass(frozen=True)
class Answer:
    """What asking a question gave back."""

    answered: bool
    text: str
    citations: tuple[Passage, ...]
    # Whether the filing had a list of risk headings to go with this question's
    # passages. Only an asker in this process knows; otherwise None.
    headings_available: bool | None = None


# Has one question about one filing answered. Raises Failed with the reason when it
# cannot. The scoring does not care whether the answer came over HTTP or from this process.
Asker = Callable[[int, str], Answer]

# What a commit looks like: its hexadecimal name, or the first seven or more digits of it.
COMMIT = re.compile(r"[0-9a-f]{7,40}")


@dataclass(frozen=True)
class Check:
    """The names of the things looked for, split into those that were there and those not."""

    met: tuple[str, ...]
    missing: tuple[str, ...]

    @property
    def total(self) -> int:
        return len(self.met) + len(self.missing)

    @property
    def share(self) -> float:
        return len(self.met) / self.total if self.total else 0.0

    def __str__(self) -> str:
        counted = f"{len(self.met)} of {self.total}"
        return f"{counted}, missing: {', '.join(self.missing)}" if self.missing else counted


@dataclass
class Result:
    """What happened to one question. Whatever was not done, or went wrong, stays None."""

    question: Question
    skipped: str | None = None  # why it was not tried
    error: str | None = None  # why the search could not be done
    passages: list[Passage] | None = None  # the passages found, closest first
    answer: Answer | None = None  # what asking gave back
    ask_error: str | None = None  # why asking failed

    @property
    def found(self) -> list[str] | None:
        """The item of each passage found, closest first."""
        return None if self.passages is None else [passage.item for passage in self.passages]

    @property
    def rank(self) -> int | None:
        """The position of the first passage from an expected item. None for a miss."""
        if self.found is None:
            return None
        return rank_of_first_hit(self.found, self.question.expected_items)

    @property
    def answered(self) -> bool | None:
        return None if self.answer is None else self.answer.answered

    @property
    def cited(self) -> list[str] | None:
        """The item of each passage the answer cites."""
        return None if self.answer is None else [cited.item for cited in self.answer.citations]

    @property
    def cites_an_expected_item(self) -> bool:
        return rank_of_first_hit(self.cited or [], self.question.expected_items) is not None

    @property
    def facts(self) -> Check | None:
        """Which expected facts the answer states. None when there was nothing to check."""
        if not self.answer or not self.answer.answered or not self.question.expected_facts:
            return None
        return check_mentions(self.answer.text, self.question.expected_facts)

    @property
    def grounding(self) -> Check | None:
        """Of the facts the answer states, which are also in a passage it cites."""
        if self.facts is None or self.answer is None:
            return None
        return grounding_check(self.answer, self.question.expected_facts)

    @property
    def points(self) -> Check | None:
        """Which expected points a broad answer mentions."""
        if not self.answer or not self.answer.answered or not self.question.expected_points:
            return None
        return check_mentions(self.answer.text, self.question.expected_points)

    @property
    def points_in_passages(self) -> Check | None:
        """Which expected points appear anywhere in the passages the search found.

        A point missing here was most likely the search's miss, not the model's.
        It is a guide, not a bound: the model is given one passage more than the
        search shows here, and for a question about risks the list of every
        risk's heading as well.
        """
        if self.passages is None or not self.question.expected_points:
            return None
        everything = "\n".join(passage.text for passage in self.passages)
        return check_mentions(everything, self.question.expected_points)

    @property
    def not_asked_because(self) -> str | None:
        """Why a question that was to be answered got no answer. None if it got one.

        Either asking itself failed, or the question never came to be asked
        because looking up its company or filing failed. A search that failed
        is no reason: the question is asked all the same. Nor is a question
        that was skipped, which is counted as skipped.
        """
        if self.answer is not None or self.skipped is not None:
            return None
        return self.ask_error or self.error

    @property
    def failures(self) -> list[str]:
        """Everything wrong with the answer, in words. Empty for one that passed."""
        return answer_failures(self)

    @property
    def passed(self) -> bool | None:
        """Whether the answer passed every check.

        None when there is no answer to check: the question was not asked, or
        asking failed. A failure of the model server is not a wrong answer.
        """
        if self.answer is None:
            return None
        return not self.failures


class Skipped(Exception):
    """The question cannot be tried yet. The message says why."""


class Failed(Exception):
    """The API could not do what was asked. The message says why."""


def load_questions(path: Path = QUESTIONS_FILE) -> list[Question]:
    entries: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise TypeError("the file must hold a list of questions")
    return [
        Question(
            ticker=entry["ticker"],
            form_type=entry["form_type"],
            question=entry["question"],
            expected_items=tuple(entry["expected_items"]),
            answerable=entry["answerable"],
            why=entry["why"],
            kind=entry["kind"],
            expected_facts=_facts(entry.get("expected_facts", [])),
            expected_points=_facts(entry.get("expected_points", [])),
            source_quote=entry.get("source_quote", ""),
        )
        for entry in entries
    ]


def _facts(entries: Iterable[dict[str, Any]]) -> tuple[Fact, ...]:
    return tuple(Fact(entry["name"], tuple(entry["any_of"])) for entry in entries)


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


def normalise(text: str) -> str:
    """Text made comparable: "103,300 Employees" and "103300  employees" become the same.

    Lower case, single spaces, straight quotes, no thousands separators, and
    "42 percent" written as "42%".
    """
    text = text.casefold().replace("’", "'").replace("‘", "'")  # curly apostrophes
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    text = re.sub(r"\s*\b(?:percent|per cent)\b", "%", text)
    text = re.sub(r"\s+%", "%", text)
    return " ".join(text.split())


def mentions(text: str, wording: str) -> bool:
    """Whether the text contains the wording, once both are normalised.

    A wording that starts or ends with a digit must not run on into more of the
    same number: "33" is not in "2,033", in "330" or in "33.5", and "80" is not
    in "1.80".

    A wording that starts with a letter must start where a word starts:
    "labor" is not in "collaboration". It may stop anywhere, so "union" is
    also in "unions", and a stem such as "compet" finds "competition" and
    "competitors".
    """
    wanted = normalise(wording)
    if not wanted:
        return False
    pattern = re.escape(wanted)
    if wanted[0].isdigit():
        pattern = r"(?<!\d)(?<!\d\.)" + pattern
    elif wanted[0].isalpha():
        pattern = r"(?<![^\W\d_])" + pattern  # not straight after another letter
    if wanted[-1].isdigit():
        pattern += r"(?!\d)(?!\.\d)"
    return re.search(pattern, normalise(text)) is not None


def mentions_fact(text: str, fact: Fact) -> bool:
    """Whether the text says the fact in any of its accepted wordings."""
    return any(mentions(text, wording) for wording in fact.any_of)


def check_mentions(text: str, facts: Sequence[Fact]) -> Check:
    """Split the facts (or points) into those the text mentions and those it does not."""
    met = tuple(fact.name for fact in facts if mentions_fact(text, fact))
    return Check(met, tuple(fact.name for fact in facts if fact.name not in met))


def grounding_check(answer: Answer, facts: Sequence[Fact]) -> Check:
    """Of the facts the answer states, which are also in at least one passage it cites.

    A fact the answer does not state is left out: there is nothing to support.
    """
    stated = [fact for fact in facts if mentions_fact(answer.text, fact)]
    cited = "\n".join(citation.text for citation in answer.citations)
    return check_mentions(cited, stated)


def answer_failures(result: Result) -> list[str]:
    """Everything wrong with how one question was answered. Empty when nothing is."""
    if result.answer is None:
        return []
    question = result.question
    if not question.answerable:
        return ["answered, though no filing can answer this"] if result.answer.answered else []
    if not result.answer.answered:
        return ["not answered, though the filing can answer this"]

    wrong = []
    if not result.cites_an_expected_item:
        cited = ", ".join(item or "(no item)" for item in result.cited or []) or "nothing"
        wrong.append(f"cites {cited}, not {' or '.join(question.expected_items)}")
    if result.facts and result.facts.missing:
        wrong.append(f"facts {result.facts}")
    if result.grounding and result.grounding.missing:
        unsupported = ", ".join(result.grounding.missing)
        wrong.append(f"right but not supported by its citation: {unsupported}")
    if result.points and result.points.share < BROAD_PASS_SHARE:
        wrong.append(f"points {result.points}")
    return wrong


def retrieval_numbers(results: Sequence[Result], limit: int) -> dict[str, float]:
    """The search's scores over the questions that were searched for."""
    searched = [result for result in results if result.found is not None]
    ranks = [result.rank for result in searched]
    numbers: dict[str, float] = {"questions": len(searched), "found_first": hits_within(ranks, 1)}
    # A hit rate for "the first 3" would be misleading if fewer than 3 were fetched.
    for k in sorted({3, limit} - {1}):
        if k <= limit:
            numbers[f"in_first_{k}"] = hits_within(ranks, k)
    numbers["mean_reciprocal_rank"] = round(mean_reciprocal_rank(ranks), 4)
    covered = [check.share for result in searched if (check := result.points_in_passages)]
    if covered:
        numbers["mean_points_in_passages"] = round(sum(covered) / len(covered), 4)
    return numbers


def answer_numbers(results: Sequence[Result]) -> dict[str, float]:
    """The answers' scores over the questions that were asked and got a reply.

    "errors" counts the questions that got none because something failed, and
    "skipped" those whose report is not processed. Neither is in any other
    number here, and with "asked" they add up to every question.
    """
    asked = [result for result in results if result.answer is not None]
    answerable = [result for result in asked if result.question.answerable]
    answered = [result for result in answerable if result.answered]
    unanswerable = [result for result in asked if not result.question.answerable]
    with_facts = [result for result in answerable if result.question.expected_facts]
    all_stated = [result for result in with_facts if result.facts and not result.facts.missing]
    with_points = [result for result in answerable if result.question.expected_points]
    numbers: dict[str, float] = {
        "asked": len(asked),
        "errors": sum(result.not_asked_because is not None for result in results),
        "skipped": sum(result.skipped is not None for result in results),
        "passed": sum(result.passed is True for result in asked),
        "answerable": len(answerable),
        "answered": len(answered),
        "cite_right_part": sum(result.cites_an_expected_item for result in answered),
        "unanswerable": len(unanswerable),
        "turned_down": sum(not result.answered for result in unanswerable),
        "with_facts": len(with_facts),
        "all_facts_stated": len(all_stated),
        "all_facts_supported": sum(
            result.grounding is not None and not result.grounding.missing for result in all_stated
        ),
        "with_points": len(with_points),
    }
    if with_points:
        # A broad question that got no answer covered none of its points.
        shares = [result.points.share if result.points else 0.0 for result in with_points]
        numbers["mean_points_covered"] = round(sum(shares) / len(shares), 4)
    return numbers


def by_kind(results: Sequence[Result]) -> dict[str, list[Result]]:
    """The results under "all" and under each kind that has any, in a fixed order."""
    groups = {"all": list(results)}
    for kind in KINDS:
        of_kind = [result for result in results if result.question.kind == kind]
        if of_kind:
            groups[kind] = of_kind
    return groups


def summary_numbers(results: Sequence[Result], limit: int, ask: bool) -> dict[str, Any]:
    """Every number of the report, overall and by kind, for saving and comparing."""
    summary: dict[str, Any] = {
        "retrieval": {
            kind: retrieval_numbers(group, limit)
            for kind, group in by_kind(results).items()
            if any(result.found is not None for result in group)
        }
    }
    if ask:
        summary["answers"] = {
            kind: answer_numbers(group) for kind, group in by_kind(results).items()
        }
    return summary


def retrieval_summary(results: Sequence[Result], limit: int) -> list[str]:
    """The lines of the report about the search."""
    lines = ["Retrieval: how often a passage from the right part of the filing was found"]
    searched = [result for result in results if result.found is not None]
    if not searched:
        lines.append("  no question could be evaluated.")
    else:
        numbers = retrieval_numbers(searched, limit)
        total = len(searched)
        lines.append(_row("found first:", out_of(int(numbers["found_first"]), total), 23))
        for k in sorted({3, limit} - {1}):
            if k <= limit:
                value = out_of(int(numbers[f"in_first_{k}"]), total)
                lines.append(_row(f"among the first {k}:", value, 23))
        mrr = f"{numbers['mean_reciprocal_rank']:.2f}"
        note = "(1.00 would mean the right part always came first)"
        lines.append(_row("mean reciprocal rank:", f"{mrr} {note}", 23))
        lines.extend(_retrieval_by_kind(searched, limit))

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


def _retrieval_by_kind(searched: Sequence[Result], limit: int) -> list[str]:
    """The search's scores for each kind of question, when there is more than one kind."""
    groups = by_kind(searched)
    del groups["all"]
    lines = []
    if len(groups) > 1:
        lines.append("  by kind:")
        for kind, group in groups.items():
            numbers = retrieval_numbers(group, limit)
            first = out_of(int(numbers["found_first"]), len(group))
            within = out_of(
                int(numbers.get(f"in_first_{limit}", numbers["found_first"])), len(group)
            )
            mrr = f"{numbers['mean_reciprocal_rank']:.2f}"
            lines.append(
                f"    {kind:<10}found first {first}; among the first {limit} {within}; MRR {mrr}"
            )
    covered = retrieval_numbers(searched, limit).get("mean_points_in_passages")
    if covered is not None:
        # This separates the search's misses from the model's: a point that is in none
        # of the passages found cannot be in an answer written from them.
        lines.append(
            f"  broad questions: {_percent(covered)} of the expected points appear "
            "in the passages found, on average"
        )
    return lines


def answer_summary(results: Sequence[Result]) -> list[str]:
    """The lines of the report about the answers. Only questions that were asked count."""
    numbers = {key: int(value) for key, value in answer_numbers(results).items()}
    rows = [
        ("questions the filing can answer that got an answer:", "answered", "answerable"),
        ("of those, answers that cite the right part:", "cite_right_part", "answered"),
        ("questions it cannot answer that were turned down:", "turned_down", "unanswerable"),
        ("answers that state every expected fact:", "all_facts_stated", "with_facts"),
        ("of those, every fact is in a cited passage:", "all_facts_supported", "all_facts_stated"),
    ]
    lines = ["Answers:"] + [
        _row(label, out_of(numbers[part], numbers[whole]), 54) for label, part, whole in rows
    ]
    covered = answer_numbers(results).get("mean_points_covered")
    if covered is not None:
        value = f"{_percent(covered)} (over {numbers['with_points']})"
        lines.append(_row("broad questions, expected points covered on average:", value, 54))

    lines.append("Passed every check, by kind:")
    for kind, group in by_kind(results).items():
        asked = [result for result in group if result.passed is not None]
        if asked:
            passed = sum(result.passed is True for result in asked)
            lines.append(_row(f"{kind}:", out_of(passed, len(asked)), 16))

    failed = [result for result in results if result.passed is False]
    lines.append("Failures:" if failed else "Failures: none")
    for result in failed:
        question = result.question
        lines.append(f"  {question.ticker} ({question.kind}): {_shorten(question.question)}")
        lines.extend(f"      {failure}" for failure in result.failures)

    errors = [result for result in results if result.not_asked_because is not None]
    if errors:
        lines.append(f"Could not be asked, so not counted above: {len(errors)}")
        for result in errors:
            question = result.question
            lines.append(f"  {question.ticker} ({question.kind}): {_shorten(question.question)}")
            lines.append(f"      {result.not_asked_because}")
    return lines


def anything_evaluated(results: Sequence[Result]) -> bool:
    return any(result.found is not None or result.answered is not None for result in results)


def _row(label: str, value: str, width: int) -> str:
    return f"  {label:<{width}}{value}"


def _percent(share: float) -> str:
    return f"{round(100 * share)}%"


def _shorten(question: str) -> str:
    return textwrap.shorten(question, width=70, placeholder="...")


# --- Saving a run and comparing two ---------------------------------------------


def run_as_json(
    results: Sequence[Result],
    limit: int,
    ask: bool,
    local: bool,
    complete: bool = True,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Everything about a run, in a form that can be written to a file and compared later.

    `complete` is False while questions are still to come. `details` is what
    produced the run (see run_details).
    """
    setting = (details or {}).get("risk_headings")
    questions = [_result_as_json(result) for result in results]
    for entry in questions:
        available = entry["risk_headings_available"]
        # Given means: the filing had a list, and the run did not withhold it.
        entry["risk_headings_given"] = (
            None if available is None or setting is None else available and setting == "on"
        )
    return {
        "complete": complete,
        "run": details,
        "limit": limit,
        "asked": ask,
        "answered_in_process": local,
        "summary": summary_numbers(results, limit, ask),
        "questions": questions,
    }


def save_run(path: Path, run: dict[str, Any]) -> None:
    """Write a run to a file, so that the file is a whole run at every moment.

    It is written beside the file first and then moved over it. A run that is
    cut short while writing therefore leaves the last whole file in place.
    Raises NotMoved if it was written but could not be moved, and another
    OSError if it could not be written, in which case nothing is left beside.
    """
    beside = path.with_name(f"{path.name}.partial")
    try:
        beside.write_text(json.dumps(run, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        with contextlib.suppress(OSError):
            beside.unlink(missing_ok=True)  # half a file is worse than none
        raise
    try:
        os.replace(beside, path)
    except OSError as error:
        raise NotMoved(str(error)) from error


class NotMoved(OSError):
    """A run was written whole beside its file, but could not be moved over it."""


def _is_unfinished_run(path: Path) -> bool:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("complete") is False
    except (OSError, ValueError, AttributeError):
        return False


def run_details(
    commit: str | None,
    uncommitted: bool | None,
    api_url: str,
    asker: object,
    questions_file: Path = QUESTIONS_FILE,
) -> dict[str, Any]:
    """What produced a run. Anything that is not known is None, never a guess.

    The commit is that of the code in this folder. Filings are looked up and
    searched through the API at `api_url`, which runs that same code only if
    it is the one started from this folder; the address is kept so a reader
    can tell.
    """
    return {
        "commit": commit,
        "uncommitted_changes": uncommitted,
        "api_url": api_url,
        # Only an asker in this process knows its models. The site does not say which it runs.
        "embedding_model": getattr(asker, "embedding_model", None),
        "answer_model": getattr(asker, "answer_model", None),
        "questions_file": _recorded_path(questions_file),
        "questions_sha256": hashlib.sha256(questions_file.read_bytes()).hexdigest(),
        # Whether answers were given the list of risk headings: "on", "off", or
        # None where this script cannot know, as for answers from the site.
        "risk_headings": _on_or_off(getattr(asker, "risk_headings", None)),
    }


def _recorded_path(questions_file: Path) -> str:
    """How a saved run names its questions file.

    Saved runs are committed to a public repository, so a folder of the
    machine that made the run must not be in one. A file inside the backend
    folder is named by its path from there, and any other by its name alone.
    """
    in_full = questions_file.resolve()
    if in_full.is_relative_to(BACKEND_FOLDER):
        return in_full.relative_to(BACKEND_FOLDER).as_posix()
    return in_full.name


def _on_or_off(setting: object) -> str | None:
    if setting is None:
        return None
    return "on" if setting else "off"


def git_state() -> tuple[str | None, bool | None]:
    """The commit of the code that is running, and whether any file differs from it.

    (None, None) where git cannot say: it is not installed, or the code is not
    in a repository, as inside the container. A repository further up that does
    not hold this file says nothing about this code, so it is not believed. A
    file git does not know counts as a difference, a saved run among them.
    """
    commands = (
        ["git", "rev-parse", "HEAD"],
        ["git", "ls-files", "--error-unmatch", "--", Path(__file__).name],
        ["git", "status", "--porcelain"],
    )
    answers = []
    for command in commands:
        try:
            done = subprocess.run(
                command,
                cwd=Path(__file__).parent,
                capture_output=True,
                text=True,
                check=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            return None, None
        answers.append(done.stdout.strip())
    commit, _, changed = answers
    return (commit, bool(changed)) if COMMIT.fullmatch(commit) else (None, None)


def _details_in_words(details: dict[str, Any]) -> str:
    if details["commit"] is None:
        code = "commit not recorded (pass --commit to record it)"
    else:
        changes = {True: "with uncommitted changes", False: "no uncommitted changes"}
        state = changes.get(details["uncommitted_changes"], "uncommitted changes not known")
        code = f"commit {details['commit']}, {state}"
    if details["answer_model"] is None:
        return f"Run: {code}"
    said = f"Run: {code}; models {details['embedding_model']} and {details['answer_model']}"
    if details["risk_headings"] is not None:
        said += f"; list of risk headings: {details['risk_headings']}"
    return said


def _result_as_json(result: Result) -> dict[str, Any]:
    question = result.question
    answer = result.answer
    return {
        "ticker": question.ticker,
        "question": question.question,
        "kind": question.kind,
        "answerable": question.answerable,
        "expected_items": list(question.expected_items),
        "skipped": result.skipped,
        "error": result.error,
        "rank": result.rank,
        "found": _passages_as_json(result.passages),
        "points_in_passages": _check_as_json(result.points_in_passages),
        "ask_error": result.ask_error,
        "answered": result.answered,
        "answer": None if answer is None else answer.text,
        "citations": _passages_as_json(None if answer is None else answer.citations),
        "cites_expected_item": None if answer is None else result.cites_an_expected_item,
        "facts": _check_as_json(result.facts),
        "grounding": _check_as_json(result.grounding),
        "points": _check_as_json(result.points),
        "risk_headings_available": None if answer is None else answer.headings_available,
        "passed": result.passed,
        "failures": result.failures,
    }


def _passages_as_json(passages: Sequence[Passage] | None) -> list[dict[str, Any]] | None:
    if passages is None:
        return None
    return [{"passage_id": each.passage_id, "section_item": each.item} for each in passages]


def _check_as_json(check: Check | None) -> dict[str, Any] | None:
    if check is None:
        return None
    return {"met": list(check.met), "missing": list(check.missing), "share": round(check.share, 4)}


def compare_runs(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """What differs between two saved runs: the summary numbers, then question by question."""
    lines = []
    hashes = [(run.get("run") or {}).get("questions_sha256") for run in (old, new)]
    if all(hashes) and hashes[0] != hashes[1]:
        lines.append(
            "The two runs did not use the same questions file, so their numbers may not compare."
        )
    headings = [(run.get("run") or {}).get("risk_headings") for run in (old, new)]
    if all(headings) and headings[0] != headings[1]:
        lines.append(
            f"The list of risk headings was {headings[0]} in the first run "
            f"and {headings[1]} in the second."
        )
    lines.append("Summary numbers that changed:")
    before, after = _flatten(old["summary"]), _flatten(new["summary"])
    changed = [key for key in before if key in after and before[key] != after[key]]
    for key in changed:
        direction = "up" if after[key] > before[key] else "down"
        lines.append(f"  {key}: {before[key]:g} -> {after[key]:g} ({direction})")
    if not changed:
        lines.append("  none")
    only_one = sorted(set(before) ^ set(after))
    if only_one:
        lines.append(f"  in only one of the runs: {', '.join(only_one)}")

    lines.append("Questions whose outcome changed:")
    earlier = {(entry["ticker"], entry["question"]): entry for entry in old["questions"]}
    different = 0
    for entry in new["questions"]:
        was = earlier.pop((entry["ticker"], entry["question"]), None)
        changes = ["only in the new run"] if was is None else _changes(was, entry)
        if changes:
            different += 1
            lines.append(f"  {entry['ticker']}: {_shorten(entry['question'])}")
            lines.extend(f"      {change}" for change in changes)
    for ticker, question in earlier:
        different += 1
        lines.append(f"  {ticker}: {_shorten(question)}")
        lines.append("      only in the old run")
    if not different:
        lines.append("  none")
    return lines


def _flatten(numbers: dict[str, Any], prefix: str = "") -> dict[str, float]:
    """{"answers": {"broad": {"passed": 3}}} as {"answers.broad.passed": 3}."""
    flat: dict[str, float] = {}
    for key, value in numbers.items():
        if isinstance(value, dict):
            flat.update(_flatten(value, f"{prefix}{key}."))
        else:
            flat[f"{prefix}{key}"] = value
    return flat


def _changes(was: dict[str, Any], now: dict[str, Any]) -> list[str]:
    """What is different about one question between two runs, in words."""
    changes = []
    if was["rank"] != now["rank"]:
        changes.append(f"right part found at: {_rank(was['rank'])} -> {_rank(now['rank'])}")
    if _state(was) != _state(now):
        changes.append(f"{_outcome(was)} -> {_outcome(now)}")
    for check in ("facts", "grounding", "points", "points_in_passages"):
        before, after = was.get(check), now.get(check)
        if before and after and before["met"] != after["met"]:
            total = len(after["met"]) + len(after["missing"])
            changes.append(f"{check}: {len(before['met'])} -> {len(after['met'])} of {total}")
    return changes


def _rank(rank: int | None) -> str:
    return "missed" if rank is None else str(rank)


def _state(entry: dict[str, Any]) -> bool | str | None:
    """Passed, failed, not asked, or an error. Older runs saved an error as a failure."""
    return "error" if entry.get("ask_error") else entry["passed"]


def _outcome(entry: dict[str, Any]) -> str:
    if entry.get("ask_error"):
        return f"could not be asked ({entry['ask_error']})"
    if entry["passed"] is None:
        return "not asked"
    if entry["passed"]:
        return "passed"
    return f"FAILED ({'; '.join(entry['failures'])})"


# --- Talking to the API --------------------------------------------------------


def evaluate(
    api: httpx2.Client,
    questions: Sequence[Question],
    limit: int = 5,
    ask: bool = False,
    report: Callable[[str], None] = print,
    asker: Asker | None = None,
    after_each: Callable[[Sequence[Result]], None] | None = None,
) -> list[Result]:
    """Try every question, reporting a line for each and a summary at the end.

    Questions are answered by `asker` when one is given, and by the API if not.
    `after_each` is given the results so far once each question is done.
    """
    if ask and asker is None:
        asker = api_asker(api)
    # Several questions are about the same company, which is looked up only once.
    companies: dict[str, list[dict[str, Any]]] = {}
    results = []
    for question in questions:
        result = _evaluate_question(api, question, companies, limit, asker if ask else None)
        for line in _lines_about(result):
            report(line)
        results.append(result)
        if after_each is not None:
            after_each(results)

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
    asker: Asker | None,
) -> Result:
    """Search for one question and, if wanted, have it answered. Problems end up in the result."""
    result = Result(question)
    if not question.answerable and asker is None:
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
            result.passages = _search(api, filing_id, question.question, limit)
        except (Failed, *WRONG_SHAPE) as problem:
            result.error = _reason(problem)
    if asker is not None:
        # Asked even when the search above failed: the two are separate endpoints,
        # and one being switched off says nothing about the other.
        try:
            result.answer = asker(filing_id, question.question)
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


def _search(api: httpx2.Client, filing_id: int, question: str, limit: int) -> list[Passage]:
    """The passages the search finds, closest first."""
    found = _json(
        api, "GET", f"/filings/{filing_id}/search", params={"q": question, "limit": limit}
    )
    return [_passage(each) for each in found["results"]]


def api_asker(api: httpx2.Client) -> Asker:
    """Has questions answered by the API, as a visitor to the site would."""

    def ask(filing_id: int, question: str) -> Answer:
        answer = _json(api, "POST", f"/filings/{filing_id}/ask", json={"question": question})
        answered: bool = answer["answered"]
        text: str = answer["answer"]
        return Answer(answered, text, tuple(_passage(cited) for cited in answer["citations"]))

    return ask


def asker_in_process(
    sessions: Callable[[], AbstractContextManager["Session"]],
    embedder: "Embedder",
    answerer: "Answerer",
    answer_question: Callable[["Session", "Embedder", "Answerer", int, str], "AskOut"],
    headings: "RiskHeadingsSwitch | None" = None,
) -> Asker:
    """Has questions answered by the app's own code, without going through the site.

    That keeps a development run from using up the site's daily limit on
    questions. Nothing is stored: the answering code only reads.

    The asker carries the names of the two models, for the record of the run.
    """
    from fastapi import HTTPException

    def ask(filing_id: int, question: str) -> Answer:
        if headings is not None:
            headings.available = None  # nothing is known about this question yet
        with sessions() as db:
            try:
                out = answer_question(db, embedder, answerer, filing_id, question)
            except HTTPException as error:
                raise Failed(str(error.detail)) from error
        citations = tuple(
            Passage(cited.passage_id, cited.section_item, cited.text) for cited in out.citations
        )
        available = None if headings is None else headings.available
        if headings is not None and available is None:
            # The run would be recorded as made with or without the list, and nothing
            # would show that the setting had no effect.
            raise Failed(
                "The answering code did not ask for its list of risk headings, so this "
                "script cannot tell whether the answer was given one."
            )
        return Answer(out.answered, out.answer, citations, available)

    return InProcessAsker(
        ask, embedder.model, answerer.model, None if headings is None else headings.on
    )


class RiskHeadingsSwitch:
    """Stands where the answering code looks up its list of risk headings.

    It asks the real function, notes whether the filing had a list for this
    question, and hands the list on only if the switch is on. That is how a run
    can be made without the list while the answering code stays as it is.
    """

    def __init__(self, find_list: Callable[[Any, Any], Any], on: bool) -> None:
        self.find_list = find_list
        self.on = on
        self.available: bool | None = None  # for the question asked last

    def __call__(self, db: Any, found: Any) -> Any:
        the_list = self.find_list(db, found)
        self.available = the_list is not None
        return the_list if self.on else None


def install_risk_headings_switch(asking: Any, on: bool) -> RiskHeadingsSwitch:
    """Put a switch where the answering code (the module `asking`) looks up its list.

    answer_question looks risk_outline up each time it is called, so what is
    put in its place is what it finds. Installing again replaces the switch;
    it never puts one switch inside another.
    """
    real = getattr(asking.risk_outline, "find_list", asking.risk_outline)
    switch = RiskHeadingsSwitch(real, on)
    asking.risk_outline = switch
    return switch


@dataclass(frozen=True)
class InProcessAsker:
    """An asker in this process, and the models it answers with."""

    ask: Asker
    embedding_model: str
    answer_model: str
    risk_headings: bool | None = None  # whether answers get the list of risk headings

    def __call__(self, filing_id: int, question: str) -> Answer:
        return self.ask(filing_id, question)


def local_asker(risk_headings: bool = True) -> Asker:
    """The in-process asker built from the app's own settings. Raises Failed if it cannot be.

    With `risk_headings` False, answers are made without the list of risk headings.
    """
    # Imported here, not at the top: without --local this script needs no database
    # and no model, only an API to talk to.
    from fastapi import HTTPException

    from app import asking
    from app.ai import EmbeddingNotConfigured
    from app.asking import answer_question
    from app.db import SessionLocal
    from app.deps import get_answerer, get_embedder

    try:
        embedder, answerer = get_embedder(), get_answerer()
    except HTTPException as error:
        raise Failed(str(error.detail)) from error
    except EmbeddingNotConfigured as error:
        raise Failed(str(error)) from error
    switch = install_risk_headings_switch(asking, on=risk_headings)
    return asker_in_process(SessionLocal, embedder, answerer, answer_question, switch)


def _passage(found: dict[str, Any]) -> Passage:
    return Passage(found["passage_id"], found["section_item"], found["text"])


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
    if result.points_in_passages is not None:
        notes.append(f"passages found mention points: {result.points_in_passages}")

    if result.ask_error is not None:
        notes.append(f"asked: failed. {result.ask_error}")
    elif result.answered:
        cited = ", ".join(item or "(no item)" for item in result.cited or []) or "nothing"
        notes.append(f"asked: answered, citing {cited}")
    elif result.answered is False:
        notes.append("asked: not found in this filing")
    if result.facts is not None:
        notes.append(f"facts found: {result.facts}")
    if result.grounding is not None and result.grounding.missing:
        unsupported = ", ".join(result.grounding.missing)
        notes.append(f"right but not supported by its citation: {unsupported}")
    if result.points is not None:
        notes.append(f"points covered: {result.points}")
    if result.passed is not None:
        notes.append("passed" if result.passed else "FAILED")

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


def _kinds(value: str) -> list[str]:
    kinds = [kind.strip() for kind in value.split(",")]
    if not all(kind in KINDS for kind in kinds):
        raise argparse.ArgumentTypeError(f"must be one or more of {', '.join(KINDS)}")
    return kinds


def _commit(value: str) -> str:
    if not COMMIT.fullmatch(value):
        raise argparse.ArgumentTypeError("must be a commit's hexadecimal name, 7 to 40 digits")
    return value


def _saved_run(path: str) -> dict[str, Any]:
    try:
        run: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
        if not {"summary", "questions"} <= run.keys():
            raise ValueError("not a saved run")
    except (OSError, ValueError, *WRONG_SHAPE) as error:
        raise argparse.ArgumentTypeError(f"{path} is not a run saved with --json") from error
    # A run saved before runs were marked has no "complete", and was only written whole.
    if run.get("complete") is False:
        raise argparse.ArgumentTypeError(
            f"{path} is a run that did not finish, so its numbers cannot be compared"
        )
    return run


def main(
    arguments: Sequence[str] | None = None,
    transport: httpx2.BaseTransport | None = None,  # tests pass a fake API here
    build_local_asker: Callable[..., Asker] = local_asker,  # and a fake answerer here
    read_git: Callable[[], tuple[str | None, bool | None]] = git_state,
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluate",
        description="Measure how well questions about a filing are found and answered.",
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
    parser.add_argument(
        "--local",
        action="store_true",
        help="like --ask, but answer in this process with the app's own code and settings, "
        "so nothing counts towards the site's daily limit. Needs the database and the model",
    )
    parser.add_argument(
        "--only",
        type=_kinds,
        metavar="KIND[,KIND]",
        help=f"evaluate only questions of these kinds: {', '.join(KINDS)}",
    )
    parser.add_argument(
        "--questions",
        type=Path,
        default=QUESTIONS_FILE,
        metavar="PATH",
        help="read the questions from this file instead of the usual one",
    )
    parser.add_argument(
        "--without-risk-headings",
        action="store_true",
        help="with --local: answer without the list of risk headings, to measure what it adds",
    )
    parser.add_argument(
        "--json",
        type=Path,
        metavar="PATH",
        help="also write every question's result and the summary numbers to this file. "
        "It is written again after every question, so a run cut short keeps what it had",
    )
    parser.add_argument(
        "--commit",
        type=_commit,
        metavar="COMMIT",
        help="the commit of the code being evaluated, for the record of the run. Needed where "
        "git cannot be asked, as inside the container. Left out there, it is recorded as unknown",
    )
    parser.add_argument(
        "--uncommitted-changes",
        choices=("yes", "no"),
        help="with --commit: whether any file differed from that commit",
    )
    parser.add_argument(
        "--compare",
        type=_saved_run,
        nargs=2,
        metavar=("OLD.json", "NEW.json"),
        help="evaluate nothing: print what changed between two runs saved with --json",
    )
    options = parser.parse_args(arguments)
    if options.uncommitted_changes and not options.commit:
        parser.error("--uncommitted-changes says something about --commit, which is missing")
    if options.without_risk_headings and not options.local:
        parser.error("--without-risk-headings only works with --local: the site always uses them")

    if options.compare:
        for line in compare_runs(*options.compare):
            print(line)
        return 0

    try:
        questions = load_questions(options.questions)
    except (OSError, ValueError, KeyError, TypeError) as problem:
        parser.error(f"the questions could not be read from {options.questions}: {problem!r}")
    if options.only:
        questions = [question for question in questions if question.kind in options.only]
    ask = options.ask or options.local
    asker = None
    if options.local:
        try:
            if options.without_risk_headings:
                asker = build_local_asker(risk_headings=False)
            else:
                asker = build_local_asker()
        except Failed as problem:
            print(f"Questions cannot be answered in this process: {problem}")
            return 1

    if options.commit:
        uncommitted = {"yes": True, "no": False}.get(options.uncommitted_changes)
        details = run_details(
            options.commit, uncommitted, options.api_url, asker, options.questions
        )
    else:
        details = run_details(*read_git(), options.api_url, asker, options.questions)
    not_saved: list[Exception] = []  # why the last attempt to save failed, if it did

    def save(results: Sequence[Result], complete: bool = False) -> None:
        if not options.json:
            return
        run = run_as_json(results, options.limit, ask, options.local, complete, details)
        try:
            save_run(options.json, run)
            not_saved.clear()
        except (OSError, ValueError) as error:  # ValueError: the path names no file
            # The run goes on: its report is still printed, and only the file is lost.
            not_saved[:] = [error]

    # The timeout is long because a model running on a laptop can take minutes to answer.
    with httpx2.Client(base_url=options.api_url, timeout=600.0, transport=transport) as api:
        results = evaluate(
            api, questions, limit=options.limit, ask=ask, asker=asker, after_each=save
        )
    print(f"\n{_details_in_words(details)}")
    known = [
        result.answer.headings_available
        for result in results
        if result.answer is not None and result.answer.headings_available is not None
    ]
    if known:
        had = f"{sum(known)} of {len(known)}"
        print(f"Answers for which a list of risk headings was available: {had}")
    if options.json:
        save(results, complete=True)
        if not_saved:
            print(f"The results could not be saved to {options.json}: {not_saved[0]}")
            if isinstance(not_saved[0], NotMoved):
                # Written, but not moved into place: the file was locked, say.
                print(f"The whole run is in {options.json}.partial")
            elif _is_unfinished_run(options.json):
                print(f"{options.json} holds an unfinished run, the last that could be saved")
            return 1
        print(f"Saved to {options.json}")
    if ask and not any(result.answer is not None for result in results):
        # A script that reads the exit code must not take this for a run with answers.
        print("No question got an answer. The reasons are listed above.")
        return 1
    if anything_evaluated(results):
        return 0
    print("Nothing could be evaluated. The reasons are listed above.")
    return 1  # a non-zero exit code tells a calling script that something went wrong


if __name__ == "__main__":
    sys.exit(main())
