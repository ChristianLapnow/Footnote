"""Turning a filing's HTML into plain paragraphs."""

import warnings

from app.ingest.html_text import html_to_paragraphs


def page(body: str) -> str:
    head = "<head><title>10-K</title><style>p { margin: 0 }</style></head>"
    return f"<html>{head}<body>{body}</body></html>"


def test_each_block_element_becomes_one_paragraph() -> None:
    html = page("<p>First paragraph.</p><div>Second paragraph.</div><ul><li>A bullet.</li></ul>")

    assert html_to_paragraphs(html) == ["First paragraph.", "Second paragraph.", "A bullet."]


def test_inline_styling_does_not_break_a_sentence() -> None:
    html = page('<p>The <span style="font-weight:bold">Company</span> sells <b>products</b>.</p>')

    assert html_to_paragraphs(html) == ["The Company sells products."]


def test_line_breaks_in_the_html_source_are_just_spaces() -> None:
    html = page("<p>The Company\n   sells\tproducts.</p>")

    assert html_to_paragraphs(html) == ["The Company sells products."]


def test_non_breaking_spaces_and_entities_become_plain_text() -> None:
    html = page("<p>Item&#160;1A.&nbsp;&nbsp;Risk Factors &amp; more</p>")

    assert html_to_paragraphs(html) == ["Item 1A. Risk Factors & more"]


def test_a_br_tag_starts_a_new_paragraph() -> None:
    html = page("<p>Line one<br>Line two</p>")

    assert html_to_paragraphs(html) == ["Line one", "Line two"]


def test_nested_blocks_do_not_repeat_their_text() -> None:
    html = page("<div><div><p>Only once.</p></div></div>")

    assert html_to_paragraphs(html) == ["Only once."]


def test_head_scripts_styles_and_comments_are_dropped() -> None:
    html = page("<script>var x = 1;</script><!-- a comment --><p>Text.</p>")

    assert html_to_paragraphs(html) == ["Text."]


def test_hidden_xbrl_metadata_is_dropped() -> None:
    # Modern filings embed machine-readable data in a hidden block at the top.
    html = page(
        '<div style="display:none"><ix:header><ix:hidden>0000320193</ix:hidden></ix:header></div>'
        '<span style="display: none">also hidden</span>'
        "<p>Visible.</p>"
    )

    assert html_to_paragraphs(html) == ["Visible."]


def test_inline_xbrl_tags_keep_their_text() -> None:
    html = page(
        "<p>Revenue was "
        '<ix:nonFraction name="us-gaap:Revenues">391,035</ix:nonFraction> million.</p>'
    )

    assert html_to_paragraphs(html) == ["Revenue was 391,035 million."]


def test_a_table_row_becomes_one_line_with_its_cells_separated() -> None:
    html = page(
        "<table>"
        "<tr><td>Products</td><td>294,866</td><td></td><td>298,085</td></tr>"
        "<tr><td>Services</td><td>96,169</td><td></td><td>85,200</td></tr>"
        "</table>"
    )

    assert html_to_paragraphs(html) == [
        "Products | 294,866 | 298,085",
        "Services | 96,169 | 85,200",
    ]


def test_currency_and_bracket_cells_are_joined_to_their_number() -> None:
    # Filings put "$", ")" and "%" in cells of their own to line the numbers up.
    html = page(
        "<table><tr>"
        "<td>Net loss</td><td>$</td><td>(1,234</td><td>)</td><td>$</td><td>500</td>"
        "<td>12</td><td>%</td>"
        "</tr></table>"
    )

    assert html_to_paragraphs(html) == ["Net loss | $(1,234) | $500 | 12%"]


def test_a_two_cell_row_reads_as_one_phrase() -> None:
    # Headings and bullet lists are often laid out as small two-cell tables.
    html = page(
        "<table><tr><td>Item 1A.</td><td>Risk Factors</td></tr></table>"
        "<table><tr><td>•</td><td>supply shortages</td></tr></table>"
    )

    assert html_to_paragraphs(html) == ["Item 1A. Risk Factors", "• supply shortages"]


def test_a_two_cell_row_of_a_table_of_figures_keeps_its_cells_apart() -> None:
    # In a table that has wider rows, a two-cell row is data too: column
    # headings that each span several columns, or a total without a label.
    html = page(
        "<table>"
        "<tr><td></td><td colspan='2'>Three Months Ended</td>"
        "<td colspan='2'>Nine Months Ended</td></tr>"
        "<tr><td>Net sales</td><td>$</td><td>13,013</td><td>$</td><td>36,770</td></tr>"
        "<tr><td></td><td>$</td><td>108,247</td><td>$</td><td>86,713</td></tr>"
        "</table>"
    )

    assert html_to_paragraphs(html) == [
        "Three Months Ended | Nine Months Ended",
        "Net sales | $13,013 | $36,770",
        "$108,247 | $86,713",
    ]


def test_a_table_inside_a_table_cell_is_not_repeated() -> None:
    html = page(
        "<table><tr><td>Outer</td><td><table><tr><td>Inner</td></tr></table></td></tr></table>"
    )

    assert html_to_paragraphs(html) == ["Outer Inner"]


def test_page_numbers_and_page_furniture_are_dropped() -> None:
    html = page(
        "<p>End of one page.</p>"
        "<p>23</p>"
        '<p><a href="#toc">Table of Contents</a></p>'
        "<p>Apple Inc. | 2024 Form 10-K | 23</p>"
        "<p>F-12</p>"
        "<p>Start of the next page.</p>"
    )

    assert html_to_paragraphs(html) == ["End of one page.", "Start of the next page."]


def test_zero_width_characters_are_dropped() -> None:
    # Some filing software puts an invisible zero-width space on every blank
    # line and in every empty table cell. A reader never sees them.
    invisible = "​"
    html = page(
        f"<p>{invisible}</p>"
        f"<p>Net{invisible} sales</p>"
        "<table>"
        f"<tr><td>{invisible}</td><td>{invisible}</td><td>{invisible}</td></tr>"
        f"<tr><td>Revenue</td><td>{invisible}</td><td>$</td><td>100</td><td>{invisible}</td>"
        "<td>90</td></tr>"
        "</table>"
    )

    assert html_to_paragraphs(html) == ["Net sales", "Revenue | $100 | 90"]


def test_a_filing_written_as_xhtml_is_read_without_a_warning() -> None:
    # Modern filings are XHTML: they open with an XML declaration, and the page
    # itself can start hundreds of characters later.
    declaration = '<?xml version="1.0" encoding="utf-8"?>'
    comment = f"<!-- {'Generated by filing software. ' * 20} -->"
    html = declaration + comment + page("<p>Text.</p>")

    with warnings.catch_warnings():
        warnings.simplefilter("error")  # inside this block, any warning fails the test
        assert html_to_paragraphs(html) == ["Text."]


def test_a_document_with_no_text_gives_no_paragraphs() -> None:
    assert html_to_paragraphs("") == []
    assert html_to_paragraphs(page("<p>   </p>")) == []
