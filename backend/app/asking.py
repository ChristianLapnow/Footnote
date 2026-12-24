"""Answering one question about one filing: find passages, have a model write, check the citations.

This is the whole of "asking" except the web part. The route adds the daily
limit around it, and the evaluation script can call it directly.
"""

import re

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.ai import Embedder, EmbeddingError
from app.answering import Answerer, AnswerError, Source, check_citations
from app.excerpts import best_excerpt, sentences_citing
from app.retrieval import NotSearchable, find_passages
from app.schemas import AskOut, Citation

# How many passages the model is given to answer from. More would give it more
# to go on, but a small model on a laptop reads slowly and loses the thread.
PASSAGES_PER_QUESTION = 6


def answer_question(
    db: Session, embedder: Embedder, answerer: Answerer, filing_id: int, question: str
) -> AskOut:
    try:
        found = find_passages(db, embedder, filing_id, question, PASSAGES_PER_QUESTION)
    except NotSearchable as error:
        raise HTTPException(409, str(error)) from error
    except EmbeddingError as error:
        raise HTTPException(502, "The question could not be processed. Try again later.") from error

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
