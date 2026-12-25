"""Choosing which part of a passage to show as a preview under an answer.

A passage is around 2,000 characters and a preview is a few lines. The first
lines of a passage are often not the lines that matter: the sentence about fuel
may be the sixth one. So the preview is the stretch of the passage that shares
the most words with the question.

This is done by counting words, with no language model. It is free, it gives
the same result every time, and it is easy to explain. It can miss a sentence
that says the same thing in other words; the link beside the preview always
opens the whole passage.
"""

import re

# Long enough to judge whether a passage is worth opening.
EXCERPT_CHARS = 280

# A word from the question counts for more than a word from the answer, so the
# reader first sees what they asked about.
QUESTION_WEIGHT = 3.0
ANSWER_WEIGHT = 1.0

# Words that are in nearly every sentence and so say nothing about its subject.
_COMMON = (
    "a about after all also an and any are as at be been by can company could did do does for "
    "from had has have how in into is it its may more most much no not of on or other our over "
    "such than that the their there these they this those to was were what when where which who "
    "why will with would"
)
_COMMON_WORDS = frozenset(_COMMON.split())

_WORD = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)*")
# The end of a sentence: a full stop, question mark or exclamation mark, then
# a space, then a capital letter or an opening bracket or quotation mark.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\"“])")
_TABLE_CELLS = " | "


def best_excerpt(text: str, question: str, max_chars: int = EXCERPT_CHARS, also: str = "") -> str:
    """Return the stretch of `text` that shares the most words with `question`, on one line.

    `also` is more wording to look for, counted for less: the sentences of the
    answer that cite this passage. Where text is left out before or after the
    excerpt, an ellipsis says so. When no word matches, the start is shown.
    """
    parts = _parts(text, max_chars)
    if len(" ".join(parts)) <= max_chars:
        return " ".join(parts)

    weights: dict[str, float] = dict.fromkeys(_terms(also), ANSWER_WEIGHT) | dict.fromkeys(
        _terms(question), QUESTION_WEIGHT
    )
    found = [weights.keys() & _terms(part) for part in parts]
    # A word that is in every sentence of the passage cannot pick one of them
    # out, so each word is worth less the more parts of the passage have it.
    for term in weights:
        weights[term] /= max(1, sum(term in terms for terms in found))

    # Try a window starting at every part, each as long as fits. The best one
    # has the most (weighted) different words; then one that opens on a
    # matching part; then the earliest.
    best_start, best_end = 0, _window_end(parts, 0, max_chars)
    best_rank = (-1.0, False)
    for start in range(len(parts)):
        end = _window_end(parts, start, max_chars)
        matched = set().union(*found[start:end])
        rank = (sum(weights[term] for term in matched), bool(found[start]))
        if rank > best_rank:
            best_rank, best_start, best_end = rank, start, end

    excerpt = " ".join(parts[best_start:best_end])
    return ("…" if best_start > 0 else "") + excerpt + ("…" if best_end < len(parts) else "")


def sentences_citing(answer: str, number: int) -> str:
    """The sentences of an answer that end in the citation [number], joined by spaces.

    These say what the answer took from that passage, so their words help to
    find the part of the passage worth showing.
    """
    marker = f"[{number}]"
    return " ".join(
        sentence for sentence in _SENTENCE_END.split(answer.strip()) if marker in sentence
    )


def _parts(text: str, max_chars: int) -> list[str]:
    """Split a passage into sentences and table rows, none longer than `max_chars`."""
    parts: list[str] = []
    for line in text.split("\n"):
        line = " ".join(line.split())
        if not line:
            continue
        # A table row is one unit: half a row of figures means nothing.
        sentences = [line] if _TABLE_CELLS in line else _SENTENCE_END.split(line)
        for sentence in sentences:
            parts.extend(_pieces(sentence, max_chars))
    return parts


def _pieces(sentence: str, max_chars: int) -> list[str]:
    """Cut a sentence that is too long for one excerpt into pieces, between words."""
    if len(sentence) <= max_chars:
        return [sentence]
    pieces: list[str] = []
    piece = ""
    for word in sentence.split(" "):
        word = word[:max_chars]  # a "word" longer than a whole excerpt is cut short
        if piece and len(piece) + 1 + len(word) > max_chars:
            pieces.append(piece)
            piece = word
        else:
            piece = f"{piece} {word}".strip()
    return [*pieces, piece]


def _window_end(parts: list[str], start: int, max_chars: int) -> int:
    """How many parts fit in one excerpt from `start`: the index after the last one."""
    end = start + 1
    length = len(parts[start])
    while end < len(parts) and length + 1 + len(parts[end]) <= max_chars:
        length += 1 + len(parts[end])
        end += 1
    return end


def _terms(text: str) -> set[str]:
    """The words of a text that say something about its subject, in a comparable form.

    Lower case, without the common words, and without a plural "s", so that
    "prices" in a question finds "price" in a filing.
    """
    terms = set()
    for word in _WORD.findall(text.lower()):
        if word in _COMMON_WORDS:
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        terms.add(word)
    return terms
