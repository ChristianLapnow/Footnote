"""Answering one question about one filing: find passages, have a model write, check the citations.

This is the whole of "asking" except the web part. The route adds the daily
limit around it, and the evaluation script can call it directly.
"""

import re

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import Embedder, EmbeddingError
from app.answering import Answerer, AnswerError, Source, check_citations
from app.compare import section_lines, split_into_risks
from app.excerpts import best_excerpt, sentences_citing
from app.models import Passage
from app.retrieval import FoundPassage, NotSearchable, find_passages
from app.schemas import AskOut, Citation

# How many passages the model is given to answer from. More would give it more
# to go on, but a small model on a laptop reads slowly and loses the thread.
PASSAGES_PER_QUESTION = 6


# The Risk Factors section. Each risk in it opens with a heading that sums the
# risk up in a sentence, which is what makes a list of its headings useful.
RISK_FACTORS_ITEM = "Item 1A"
# A list shorter than this is not worth a place in the prompt.
FEWEST_HEADINGS = 5
# The most the list may take up: about 2,500 tokens, which fits in the model's
# context beside six passages. A long heading is cut. When there are so many
# risks that the list would still be too long, every heading is cut shorter:
# a risk is never left out.
LONGEST_HEADING_CHARS = 300
LONGEST_OUTLINE_CHARS = 10_000
OUTLINE_TITLE = "list of the headings in this section"


def outline_text(headings: list[str]) -> str:
    """The headings as a list, one to a line, each cut if it must be so that all of them fit."""
    # Each line is "- ", the heading, perhaps "…", and a line break.
    room = LONGEST_OUTLINE_CHARS // max(len(headings), 1) - len("- …\n")
    longest = max(min(LONGEST_HEADING_CHARS, room), 1)
    return "\n".join(
        f"- {heading}" if len(heading) <= longest else f"- {heading[:longest].rstrip()}…"
        for heading in headings
    )


def risk_outline(db: Session, found: list[FoundPassage]) -> FoundPassage | None:
    """The headings of every risk in the filing, as one more source for a question about risks.

    "What are the main risks?" cannot be answered from six passages: a Risk
    Factors section has dozens of risks, and the six passages closest to the
    question cover a handful of them. But every risk has a one-sentence
    heading, and all the headings together are short. So when at least half of
    the passages found are from Risk Factors, the list of headings goes to the
    model as well. Measured on the evaluation questions, this is what made
    answers to broad questions about risk name the big risks.

    It is only done for Risk Factors. Tried on every section, it made an answer
    about another part of a filing worse: headings elsewhere are titles, and
    say little.

    The list stands in for a passage: it is cited like one, and its link opens
    the start of the section.
    """
    in_risk_factors = [passage for passage in found if passage.section_item == RISK_FACTORS_ITEM]
    if not in_risk_factors or 2 * len(in_risk_factors) < len(found):
        return None
    section = in_risk_factors[0]
    passages = db.execute(
        select(Passage.id, Passage.text)
        .where(Passage.section_id == section.section_id)
        .order_by(Passage.position)
    ).all()
    risks = split_into_risks(section_lines([(row.id, row.text) for row in passages]))
    if len(risks) < FEWEST_HEADINGS:
        return None
    headings = outline_text([risk.heading for risk in risks])
    return FoundPassage(
        passage_id=passages[0].id,
        section_id=section.section_id,
        section_item=section.section_item,
        section_title=f"{section.section_title}: {OUTLINE_TITLE}",
        text=headings,
        score=0.0,
    )


def answer_question(
    db: Session, embedder: Embedder, answerer: Answerer, filing_id: int, question: str
) -> AskOut:
    try:
        found = find_passages(db, embedder, filing_id, question, PASSAGES_PER_QUESTION)
    except NotSearchable as error:
        raise HTTPException(409, str(error)) from error
    except EmbeddingError as error:
        raise HTTPException(502, "The question could not be processed. Try again later.") from error

    outline = risk_outline(db, found)
    if outline is not None:
        found = [*found, outline]
    sources = [
        Source(number, f"{passage.section_item}. {passage.section_title}".strip(". "), passage.text)
        for number, passage in enumerate(found, start=1)
    ]
    # The model can take a minute. Ending the transaction hands the database
    # connection back first, so slow answers cannot use up all the connections.
    db.rollback()
    try:
        draft = answerer.answer(question, sources)
    except AnswerError as error:
        # An AnswerError's message is written for the reader and says what to
        # check. The provider's own words were logged where the error was raised.
        raise HTTPException(502, str(error)) from error

    checked = check_citations(draft, sources)
    # The model cites by the numbers it was given, say [3] then [1]. A reader
    # expects the first source mentioned to be [1], so renumber in that order.
    shown = {given: position for position, given in enumerate(checked.cited, start=1)}
    answer = re.sub(
        r"\[(\d+)\]",
        lambda marker: f"[{shown.get(int(marker.group(1)), marker.group(1))}]",
        checked.text,
    )
    return AskOut(
        question=question,
        answered=checked.answered,
        answer=answer,
        citations=[
            Citation(
                number=shown[given],
                passage_id=found[given - 1].passage_id,
                section_id=found[given - 1].section_id,
                section_item=found[given - 1].section_item,
                section_title=found[given - 1].section_title,
                text=found[given - 1].text,
                excerpt=best_excerpt(
                    found[given - 1].text, question, also=sentences_citing(checked.text, given)
                ),
            )
            for given in checked.cited
        ],
    )
