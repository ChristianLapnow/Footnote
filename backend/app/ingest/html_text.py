"""Step 1 of ingesting: turn a filing's HTML into plain paragraphs of text.

A filing is a web page. A browser decides where lines start from the kind of
tag: <p> and <div> start a new line, while <span> and <b> flow inside one.
This module follows the same rule, so one paragraph on screen becomes one
string here.

All styling is lost on the way, with one exception. Some companies print the
heading of a risk in bold at the start of its first paragraph, and nothing in
the wording says where it ends. Such a paragraph remembers it (RunInParagraph).
"""

import re
import warnings
from collections.abc import Iterable, Iterator
from itertools import takewhile
from typing import NamedTuple, Self

from bs4 import BeautifulSoup, Tag, XMLParsedAsHTMLWarning
from bs4.element import NavigableString

# Tags whose content a reader never sees. <ix:header> holds the machine-readable
# (XBRL) data that modern filings embed at the top of the page.
SKIPPED_TAGS = {"head", "script", "style", "title", "ix:header"}

# Tags that start on a new line. Any tag not listed here is treated as inline.
BLOCK_TAGS = {
    "address", "article", "blockquote", "center", "dd", "div", "dl", "dt",
    "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li", "ol", "p", "pre", "section", "ul",
}  # fmt: skip

HIDDEN_STYLE = re.compile(r"display\s*:\s*none", re.IGNORECASE)
WHITESPACE = re.compile(r"\s+")  # also matches the non-breaking spaces filings are full of
# Characters that take up no room on screen: the zero-width space, non-joiner
# and joiner, the word joiner and the byte order mark. Some filing software
# puts one on every blank line and in every empty table cell.
ZERO_WIDTH = re.compile("[​‌‍⁠﻿]")

# Lines that only exist because the filing was laid out as printed pages:
# a page number, a "Table of Contents" link, or a footer like "Apple Inc. | 2024 Form 10-K | 23".
PAGE_FURNITURE = re.compile(
    r"^(?:\d{1,3}|[A-Z]-\d{1,3}|table of contents|.{0,80}\bform 10-[kq]\s*\|\s*\d{1,3})$",
    re.IGNORECASE,
)

# Tables that line numbers up put these symbols in cells of their own.
ATTACH_TO_NEXT_CELL = {"$", "($"}
ATTACH_TO_PREVIOUS_CELL = {")", "%", ")%"}

BOLD_TAGS = {"b", "strong"}
# The weight an inline style sets. The look-behind keeps out properties that
# only end in the same word, such as Word's "mso-bidi-font-weight".
FONT_WEIGHT = re.compile(r"(?<![\w-])font-weight\s*:\s*(bold|normal|\d+)", re.IGNORECASE)
LIGHTEST_BOLD_WEIGHT = 600  # 400 is normal and 700 is bold; 600 already looks bold

# What must follow the bold opening of a paragraph for it to be a heading: a
# space and a capital letter, the sign of a new sentence. (A full stop in normal
# type still belongs to the heading.) Without this, "The Company" in bold at the
# start of "The Company sells oil." would be taken for a heading. It is a sign
# and not proof: "Chevron" in bold before "Corporation sells oil." is split.
#
# Not found: a heading with no space or with a dash before its text, one whose
# text starts with a figure or a small letter, one that is only in italics, one
# inside a table, and bold set by a style sheet or by the "font:" shorthand.
NEW_SENTENCE = re.compile(r"(?P<stop>[.:!?]?)\s+[\"“‘'(]*[^\W\d_a-z]")


class RunInParagraph(str):
    """A paragraph that opens with its own heading, in bold, on the same line as its text.

    It is ordinary text, equal to the same words without any styling, that also
    remembers where the heading ends. Code that does not ask sees no difference.
    """

    heading_end: int  # the number of characters the heading takes up

    def __new__(cls, text: str, heading_end: int) -> Self:
        paragraph = super().__new__(cls, text)
        paragraph.heading_end = heading_end
        return paragraph

    @property
    def heading(self) -> str:
        return self[: self.heading_end]

    @property
    def body(self) -> str:
        return self[self.heading_end :].lstrip()


class _Piece(NamedTuple):
    """A bit of the page's visible text, all in one style."""

    text: str
    bold: bool = False


LINE_BREAK = _Piece("\n")


def html_to_paragraphs(html: str) -> list[str]:
    with warnings.catch_warnings():
        # Modern filings are XHTML: HTML written by the stricter rules of XML.
        # The HTML parser reads them correctly, but warns about every one.
        warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(html, "lxml")
    paragraphs = (_paragraph(line) for line in _lines(_text_pieces(soup)))
    return [text for text in paragraphs if text and not PAGE_FURNITURE.match(text)]


def _lines(pieces: Iterable[_Piece]) -> Iterator[list[_Piece]]:
    """Group the pieces by line. A line break is always a piece of its own."""
    line: list[_Piece] = []
    for piece in pieces:
        if piece == LINE_BREAK:
            yield line
            line = []
        else:
            line.append(piece)
    yield line


def _paragraph(line: list[_Piece]) -> str:
    """The text of one line, which remembers its heading if it opens with one in bold."""
    text = _plain_text(line)
    # A space between two bold words is often in normal type. It does not end the heading.
    opening = takewhile(lambda piece: piece.bold or not _clean(piece.text), line)
    heading = _plain_text(opening)
    body = NEW_SENTENCE.match(text, len(heading))
    if body and any(character.isalpha() for character in heading):
        return RunInParagraph(text, body.end("stop"))
    return text


def _clean(text: str) -> str:
    return WHITESPACE.sub(" ", ZERO_WIDTH.sub("", text)).strip()


def _plain_text(pieces: Iterable[_Piece]) -> str:
    return _clean("".join(piece.text for piece in pieces))


def _is_hidden(tag: Tag) -> bool:
    return tag.name in SKIPPED_TAGS or bool(HIDDEN_STYLE.search(str(tag.get("style", ""))))


def _is_bold(tag: Tag, inherited: bool) -> bool:
    """Whether text inside this tag is bold, given whether the text around the tag is."""
    weight = FONT_WEIGHT.search(str(tag.get("style", "")))
    if weight is None:
        return inherited or tag.name in BOLD_TAGS
    value = weight.group(1).lower()
    return value == "bold" or (value.isdigit() and int(value) >= LIGHTEST_BOLD_WEIGHT)


def _text_pieces(node: Tag, bold: bool = False) -> Iterator[_Piece]:
    """Walk the page from top to bottom, yielding its visible text piece by piece.

    LINE_BREAK is yielded wherever a new line starts, and nowhere else.
    """
    for child in node.children:
        if isinstance(child, Tag):
            if _is_hidden(child):
                continue
            if child.name == "br":
                yield LINE_BREAK
            elif child.name == "table":
                yield LINE_BREAK
                yield from _table_lines(child)
            elif child.name in BLOCK_TAGS:
                yield LINE_BREAK
                yield from _text_pieces(child, _is_bold(child, bold))
                yield LINE_BREAK
            else:
                yield from _text_pieces(child, _is_bold(child, bold))
        elif type(child) is NavigableString:  # plain text, not a comment or a doctype
            # A line break in the HTML source is only a space on screen.
            yield _Piece(WHITESPACE.sub(" ", child), bold)


def _table_lines(table: Tag) -> Iterator[_Piece]:
    """Yield each row of a table as one line of text. Bold type in a table is not kept."""
    rows = [_row_cells(row) for row in table.find_all("tr") if _is_own_visible_row(row, table)]
    # A row of three or more cells is data. A table made only of narrower rows
    # is usually layout (a heading number beside its title, or a bullet beside
    # its text) and reads as plain lines. In a table that does have data rows,
    # a two-cell row is data as well: column headings that each span several
    # columns, or a total printed without a label.
    has_data = any(len(cells) > 2 for cells in rows)
    for cells in rows:
        is_data = len(cells) > 2 or (has_data and len(cells) == 2)
        yield _Piece((" | " if is_data else " ").join(cells))
        yield LINE_BREAK


def _is_own_visible_row(row: Tag, table: Tag) -> bool:
    # find_all also returns the rows of tables nested inside this one. Those
    # are handled when their own cell is read, so they are skipped here.
    return row.find_parent("table") is table and not _is_hidden(row)


def _row_cells(row: Tag) -> list[str]:
    """The text of each cell of a row that has any, with stray symbols put back on their number."""
    cells: list[str] = []
    for cell in row.find_all(["td", "th"], recursive=False):
        text = "" if _is_hidden(cell) else _plain_text(_text_pieces(cell))
        if not text:
            continue
        if cells and (cells[-1] in ATTACH_TO_NEXT_CELL or text in ATTACH_TO_PREVIOUS_CELL):
            cells[-1] += text  # "$" + "500" -> "$500", "(1,234" + ")" -> "(1,234)"
        else:
            cells.append(text)
    return cells
