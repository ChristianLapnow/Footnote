"""Step 1 of ingesting: turn a filing's HTML into plain paragraphs of text.

A filing is a web page. A browser decides where lines start from the kind of
tag: <p> and <div> start a new line, while <span> and <b> flow inside one.
This module follows the same rule, so one paragraph on screen becomes one
string here.
"""

import re
import warnings
from collections.abc import Iterator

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


def html_to_paragraphs(html: str) -> list[str]:
    with warnings.catch_warnings():
        # Modern filings are XHTML: HTML written by the stricter rules of XML.
        # The HTML parser reads them correctly, but warns about every one.
        warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(html, "lxml")
    # _text_pieces emits a newline wherever a new line starts, and nowhere else.
    lines = "".join(_text_pieces(soup)).split("\n")
    paragraphs = (_clean(line) for line in lines)
    return [text for text in paragraphs if text and not PAGE_FURNITURE.match(text)]


def _clean(text: str) -> str:
    return WHITESPACE.sub(" ", ZERO_WIDTH.sub("", text)).strip()


def _is_hidden(tag: Tag) -> bool:
    return tag.name in SKIPPED_TAGS or bool(HIDDEN_STYLE.search(str(tag.get("style", ""))))


def _text_pieces(node: Tag) -> Iterator[str]:
    """Walk the page from top to bottom, yielding its visible text piece by piece."""
    for child in node.children:
        if isinstance(child, Tag):
            if _is_hidden(child):
                continue
            if child.name == "br":
                yield "\n"
            elif child.name == "table":
                yield "\n"
                yield from _table_lines(child)
            elif child.name in BLOCK_TAGS:
                yield "\n"
                yield from _text_pieces(child)
                yield "\n"
            else:
                yield from _text_pieces(child)
        elif type(child) is NavigableString:  # plain text, not a comment or a doctype
            # A line break in the HTML source is only a space on screen.
            yield WHITESPACE.sub(" ", child)


def _table_lines(table: Tag) -> Iterator[str]:
    """Yield each row of a table as one line of text."""
    rows = [_row_cells(row) for row in table.find_all("tr") if _is_own_visible_row(row, table)]
    # A row of three or more cells is data. A table made only of narrower rows
    # is usually layout (a heading number beside its title, or a bullet beside
    # its text) and reads as plain lines. In a table that does have data rows,
    # a two-cell row is data as well: column headings that each span several
    # columns, or a total printed without a label.
    has_data = any(len(cells) > 2 for cells in rows)
    for cells in rows:
        is_data = len(cells) > 2 or (has_data and len(cells) == 2)
        yield (" | " if is_data else " ").join(cells)
        yield "\n"


def _is_own_visible_row(row: Tag, table: Tag) -> bool:
    # find_all also returns the rows of tables nested inside this one. Those
    # are handled when their own cell is read, so they are skipped here.
    return row.find_parent("table") is table and not _is_hidden(row)


def _row_cells(row: Tag) -> list[str]:
    """The text of each cell of a row that has any, with stray symbols put back on their number."""
    cells: list[str] = []
    for cell in row.find_all(["td", "th"], recursive=False):
        text = "" if _is_hidden(cell) else _clean("".join(_text_pieces(cell)))
        if not text:
            continue
        if cells and (cells[-1] in ATTACH_TO_NEXT_CELL or text in ATTACH_TO_PREVIOUS_CELL):
            cells[-1] += text  # "$" + "500" -> "$500", "(1,234" + ")" -> "(1,234)"
        else:
            cells.append(text)
    return cells
