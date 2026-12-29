"""Splitting a filing's paragraphs into the sections the SEC's forms require."""

import pytest

from app.ingest.html_text import RunInParagraph
from app.ingest.sections import SectionText, split_into_sections

MDA = "Management's Discussion and Analysis of Financial Condition and Results of Operations"

TEN_K = [
    "UNITED STATES SECURITIES AND EXCHANGE COMMISSION",
    "FORM 10-K",
    "Example Corp",
    "TABLE OF CONTENTS",
    "PART I",
    "Item 1. | Business | 1",
    "Item 1A. | Risk Factors | 5",
    f"Item 7. | {MDA} | 20",
    "PART I",
    "Item 1. Business",
    "Example Corp designs widgets.",
    "It sells them worldwide.",
    "ITEM 1A. RISK FACTORS",
    "Demand for widgets may fall.",
    "PART II",
    f"Item 7. {MDA}",
    "Revenue grew 10%.",
]


def labels(sections: list[SectionText]) -> list[str]:
    return [section.item for section in sections]


def test_a_10k_is_split_at_its_item_headings() -> None:
    sections = split_into_sections(TEN_K, "10-K")

    assert [(section.item, section.title) for section in sections] == [
        ("", "Cover page"),
        ("Item 1", "Business"),
        ("Item 1A", "Risk Factors"),
        ("Item 7", MDA),
    ]
    assert sections[1].paragraphs == ["Example Corp designs widgets.", "It sells them worldwide."]
    assert sections[2].paragraphs == ["Demand for widgets may fall."]
    assert sections[3].paragraphs == ["Revenue grew 10%."]


def test_table_of_contents_entries_stay_on_the_cover_page() -> None:
    cover = split_into_sections(TEN_K, "10-K")[0]

    assert cover.paragraphs == [
        "UNITED STATES SECURITIES AND EXCHANGE COMMISSION",
        "FORM 10-K",
        "Example Corp",
        "TABLE OF CONTENTS",
        "Item 1. | Business | 1",
        "Item 1A. | Risk Factors | 5",
        f"Item 7. | {MDA} | 20",
    ]


@pytest.mark.parametrize(
    "heading",
    [
        "Item 1A. Risk Factors",
        "ITEM 1A — RISK FACTORS",
        "Item 1A: Risk Factors",
        "Item 1A.Risk Factors",
        "Item 1A Risk Factors",
        "Item 1A.",
        "Part I, Item 1A. Risk Factors",
        "ltem 1A. Risk Factors",  # a lowercase L for the capital I: seen in a real annual report
    ],
)
def test_headings_are_recognised_however_they_are_punctuated(heading: str) -> None:
    paragraphs = ["Item 1. Business", "About us.", heading, "A risk.", "Another risk."]

    sections = split_into_sections(paragraphs, "10-K")

    assert labels(sections) == ["Item 1", "Item 1A"]
    assert sections[1].paragraphs == ["A risk.", "Another risk."]


def test_a_sentence_that_mentions_an_item_is_not_a_heading() -> None:
    paragraphs = [
        "Item 1. Business",
        "About us.",
        "Item 1A of this report describes the risks we face.",
        "Item 1A. Risk Factors",
        "A risk.",
        "Another risk.",
    ]

    sections = split_into_sections(paragraphs, "10-K")

    assert labels(sections) == ["Item 1", "Item 1A"]
    assert sections[0].paragraphs == [
        "About us.",
        "Item 1A of this report describes the risks we face.",
    ]


def test_text_between_the_table_of_contents_and_the_first_item_stays_on_the_cover() -> None:
    # The last table-of-contents entry ("Item 16") is followed by more text
    # than the real Item 16 is, but it must not be mistaken for the real one.
    note = "This report contains forward-looking statements that involve risks."
    paragraphs = [
        "Example Corp",
        "Item 1. | Business | 1",
        "Item 1A. | Risk Factors | 5",
        "Item 16. | Form 10-K Summary | 90",
        note,
        "Item 1. Business",
        "We make widgets and sell them in forty countries.",
        "Item 1A. Risk Factors",
        "Widgets may go out of fashion, which would reduce our sales.",
        "Item 16. Form 10-K Summary",
        "None.",
    ]

    sections = split_into_sections(paragraphs, "10-K")

    assert labels(sections) == ["", "Item 1", "Item 1A", "Item 16"]
    assert note in sections[0].paragraphs
    assert sections[3].paragraphs == ["None."]


def test_a_stray_heading_inside_a_section_does_not_cut_it_short() -> None:
    # A short line that only refers to Item 7 sits inside Item 1. The real
    # Item 7 comes later, in order, so the stray line stays part of Item 1.
    paragraphs = [
        "Item 1. Business",
        "About us.",
        f"Item 7. {MDA}",
        "See that section for our results.",
        "Item 1A. Risk Factors",
        "Several things could go wrong, and each is described at length here.",
        f"Item 7. {MDA}",
        "Revenue grew because we sold more widgets at higher prices.",
    ]

    sections = split_into_sections(paragraphs, "10-K")

    assert labels(sections) == ["Item 1", "Item 1A", "Item 7"]
    assert sections[0].paragraphs == [
        "About us.",
        f"Item 7. {MDA}",
        "See that section for our results.",
    ]


def test_a_heading_repeated_on_every_page_starts_its_section_only_once() -> None:
    paragraphs = [
        "Item 1. Business",
        "Text on the first page.",
        "Item 1. Business",
        "Text on the second page, which is the longer of the two pages.",
        "Item 1A. Risk Factors",
        "A risk that takes a few words to describe.",
    ]

    sections = split_into_sections(paragraphs, "10-K")

    assert labels(sections) == ["Item 1", "Item 1A"]
    assert sections[0].paragraphs == [
        "Text on the first page.",
        "Text on the second page, which is the longer of the two pages.",
    ]


TEN_Q = [
    "FORM 10-Q",
    "Example Corp",
    "PART I — FINANCIAL INFORMATION",
    "Item 1. Financial Statements",
    "Balance sheet and notes.",
    f"Item 2. {MDA}",
    "Quarterly discussion.",
    "PART II — OTHER INFORMATION",
    "Item 1. Legal Proceedings",
    "None.",
    "Item 1A. Risk Factors",
    "No material changes.",
    "Item 2. Unregistered Sales of Equity Securities and Use of Proceeds",
    "Share repurchases.",
]


def test_10q_items_are_labelled_with_their_part() -> None:
    sections = split_into_sections(TEN_Q, "10-Q")

    assert [(section.item, section.title) for section in sections] == [
        ("", "Cover page"),
        ("Part I, Item 1", "Financial Statements"),
        ("Part I, Item 2", MDA),
        ("Part II, Item 1", "Legal Proceedings"),
        ("Part II, Item 1A", "Risk Factors"),
        ("Part II, Item 2", "Unregistered Sales of Equity Securities and Use of Proceeds"),
    ]
    # The "PART II" line is structure, not part of the section before it.
    assert sections[2].paragraphs == ["Quarterly discussion."]


def test_a_10q_heading_title_decides_the_part_when_the_part_line_is_missing() -> None:
    without_part_lines = [line for line in TEN_Q if not line.startswith("PART")]

    sections = split_into_sections(without_part_lines, "10-Q")

    assert labels(sections) == [
        "",
        "Part I, Item 1",
        "Part I, Item 2",
        "Part II, Item 1",
        "Part II, Item 1A",
        "Part II, Item 2",
    ]


def test_statements_printed_without_a_heading_start_at_their_contents_entry() -> None:
    # Some quarterly reports list "Item 1. Financial Statements" in the table
    # of contents and then print the statements with no heading at all. The
    # statements are the longest part of the report, and they directly follow
    # the last contents entry ("Item 6. Exhibits"), which must not claim them.
    statements = [f"Line {number} of the statements and the notes to them." for number in range(80)]
    discussion = [f"Paragraph {number} of the discussion of the quarter." for number in range(50)]
    paragraphs = [
        "Example Corp",
        "Part I - Financial Information",
        "Item 1. Financial Statements",
        f"Item 2. {MDA} 27",
        "Part II - Other Information 34",
        "Item 1. Legal Proceedings 34",
        "Item 6. Exhibits 36",
        *statements,
        f"Item 2. {MDA}",
        *discussion,
        "PART II. OTHER INFORMATION",
        "Item 1. Legal Proceedings",
        "The company is involved in various claims.",
        "Item 6. Exhibits",
        "31.1 Certification of the chief executive officer.",
    ]

    sections = split_into_sections(paragraphs, "10-Q")

    assert labels(sections) == [
        "",
        "Part I, Item 1",
        "Part I, Item 2",
        "Part II, Item 1",
        "Part II, Item 6",
    ]
    assert sections[1].paragraphs[-80:] == statements
    assert sections[2].paragraphs == discussion


@pytest.mark.parametrize(
    ("form_type", "risk_factors", "next_item"),
    [
        ("10-K", "Item 1A. Risk Factors", "Item 1B. Unresolved Staff Comments"),
        ("10-Q", "Part II, Item 1A. Risk Factors", "Part II, Item 5. Other Information"),
    ],
)
def test_run_in_headings_get_a_line_of_their_own_in_risk_factors_only(
    form_type: str, risk_factors: str, next_item: str
) -> None:
    run_in = RunInParagraph("Prices may fall We sell oil.", len("Prices may fall"))

    before, risks, after = split_into_sections(
        [run_in, risk_factors, run_in, "Oil is all we sell.", next_item, run_in], form_type
    )

    assert risks.paragraphs == ["Prices may fall", "We sell oil.", "Oil is all we sell."]
    assert before.paragraphs == after.paragraphs == ["Prices may fall We sell oil."]


def test_an_item_heading_partly_in_bold_is_still_found() -> None:
    heading = RunInParagraph("Item 1A. Risk Factors", len("Item 1A."))

    sections = split_into_sections(["Item 1. Business", "About us.", heading, "A risk."], "10-K")

    assert labels(sections) == ["Item 1", "Item 1A"]
    assert sections[1].paragraphs == ["A risk."]


def test_the_signatures_are_not_part_of_the_last_item() -> None:
    paragraphs = [
        "Item 15. Exhibits and Financial Statement Schedules",
        "The exhibits are listed below.",
        "Item 16. Form 10-K Summary",
        "None.",
        "SIGNATURES",
        "Pursuant to the requirements of the Securities Exchange Act of 1934.",
        "/s/ A. Person, Chief Executive Officer",
        # A few companies print their financial statements after the signatures.
        "CONSOLIDATED BALANCE SHEETS",
    ]

    sections = split_into_sections(paragraphs, "10-K")

    assert [(section.item, section.title) for section in sections] == [
        ("Item 15", "Exhibits and Financial Statement Schedules"),
        ("Item 16", "Form 10-K Summary"),
        ("", "Closing pages"),
    ]
    assert sections[1].paragraphs == ["None."]
    assert sections[2].paragraphs == paragraphs[4:]


def test_the_word_signatures_before_the_last_item_does_not_start_the_closing_pages() -> None:
    paragraphs = [
        "Example Corp",
        "Item 1. | Business | 1",
        "Item 1A. | Risk Factors | 5",
        "Signatures",  # an entry in the table of contents
        "Item 1. Business",
        "We make widgets and sell them in forty countries.",
        "Item 1A. Risk Factors",
        "Widgets may go out of fashion, which would reduce our sales.",
    ]

    sections = split_into_sections(paragraphs, "10-K")

    assert labels(sections) == ["", "Item 1", "Item 1A"]
    assert "Signatures" in sections[0].paragraphs


def test_item_numbers_the_form_does_not_have_are_ignored() -> None:
    paragraphs = ["Item 1. Business", "About us.", "Item 99. Something Else", "More about us."]

    sections = split_into_sections(paragraphs + ["Item 1A. Risk Factors", "A risk."], "10-K")

    assert labels(sections) == ["Item 1", "Item 1A"]
    assert sections[0].paragraphs == ["About us.", "Item 99. Something Else", "More about us."]


def test_a_section_with_no_text_is_left_out() -> None:
    paragraphs = [
        "Item 5. Market for Registrant's Common Equity",
        "Our shares trade on Nasdaq.",
        "Item 6. [Reserved]",
        f"Item 7. {MDA}",
        "Revenue grew.",
    ]

    assert labels(split_into_sections(paragraphs, "10-K")) == ["Item 5", "Item 7"]


def test_a_document_without_item_headings_is_one_section() -> None:
    paragraphs = ["Some text.", "More text."]

    assert split_into_sections(paragraphs, "10-K") == [
        SectionText(item="", title="Full document", paragraphs=paragraphs)
    ]


def test_an_index_of_items_without_real_headings_is_one_section() -> None:
    # Some large banks list the items in an index but never use them as
    # headings. Splitting at the index would put the whole report in "Item 15".
    index = [
        "Item 1. | Business | 1",
        "Item 1A. | Risk Factors | 9",
        f"Item 7. | {MDA} | 40",
        "Item 15. | Exhibits and Financial Statement Schedules | 300",
    ]
    body = [f"Paragraph {number} of a long report. " * 5 for number in range(40)]

    assert split_into_sections(index + body, "10-K") == [
        SectionText(item="", title="Full document", paragraphs=index + body)
    ]


def test_an_empty_document_has_no_sections() -> None:
    assert split_into_sections([], "10-K") == []
