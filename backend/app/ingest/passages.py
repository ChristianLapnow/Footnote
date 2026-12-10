"""Step 3 of ingesting: cut a section's paragraphs into passages.

A passage is the unit the app stores, embeds and (in phase 2) cites. It needs
to be small enough to point at precisely, and large enough to make sense on
its own. About 1,500 characters is a few short paragraphs or one long one.
"""

import re
import textwrap
from collections.abc import Iterable

MAX_PASSAGE_CHARS = 1500

# A sentence ends at ". ", "! " or "? ". The split keeps the punctuation.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def split_into_passages(paragraphs: list[str], max_chars: int = MAX_PASSAGE_CHARS) -> list[str]:
    pieces: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph) <= max_chars:
            pieces.append(paragraph)
        else:
            pieces.extend(_split_long_paragraph(paragraph, max_chars))
    # Paragraphs that share a passage keep their line breaks.
    return _pack(pieces, max_chars, joiner="\n")


def _split_long_paragraph(paragraph: str, max_chars: int) -> list[str]:
    """Split between sentences, and between words only if one sentence is still too long."""
    parts: list[str] = []
    for sentence in SENTENCE_END.split(paragraph):
        if len(sentence) <= max_chars:
            parts.append(sentence)
        else:
            parts.extend(textwrap.wrap(sentence, max_chars))
    return _pack(parts, max_chars, joiner=" ")


def _pack(parts: Iterable[str], max_chars: int, joiner: str) -> list[str]:
    """Join neighbouring parts into chunks, each as full as it can be without passing the limit."""
    chunks: list[str] = []
    current = ""
    for part in parts:
        if not current:
            current = part
        elif len(current) + len(joiner) + len(part) <= max_chars:
            current = f"{current}{joiner}{part}"
        else:
            chunks.append(current)
            current = part
    if current:
        chunks.append(current)
    return chunks
