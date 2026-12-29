"""Comparing the Risk Factors of two reports: the logic alone, with no database."""

import pytest

from app.compare import (
    MINOR_SHARE,
    MINOR_WORDS,
    ComparedRisk,
    Line,
    by_size,
    compare_risks,
    section_lines,
    split_into_risks,
    word_changes,
)
from app.ingest.passages import MAX_PASSAGE_CHARS

INTRO = (
    "You should read the following risks with care. Any of them could harm our business. "
    "They are not the only risks we face."
)

# Each risk is a one-sentence heading and a body of several sentences, as in a real report.
STEEL = (
    "The price of steel could rise and reduce our profit.",
    "Steel is the main material in every widget we make. We buy it from four mills under "
    "contracts that last one year. When the price rises we cannot always pass the increase "
    "on to retailers, and our profit falls.",
)
RETAILERS = (
    "We depend on a small number of large retailers.",
    "Three retailers account for most of our sales. None of them is bound to keep buying "
    "from us. Losing one of them would leave a factory idle for months.",
)
FACTORY = (
    "A fire or flood at our only factory would stop production.",
    "All widgets are made in one building beside a river. The building has flooded twice "
    "before. Insurance would not cover the sales lost while it was rebuilt.",
)
CYBER = (
    "An attack on our computer systems could expose customer data.",
    "We keep the names and addresses of two million customers. Criminals try to break into "
    "systems like ours every day. A breach would bring fines, lawsuits and lost trust.",
)
TARIFFS = (
    "New tariffs on imported parts would raise our costs.",
    "Half of the parts in a widget cross a border before they reach us. Governments have "
    "begun to tax such imports heavily. We have no other source for most of these parts.",
)

Written = tuple[str, str]


def lines(*paragraphs: str) -> list[Line]:
    """Each paragraph as a line in a passage of its own, numbered from 1."""
    return [Line(number, text) for number, text in enumerate(paragraphs, start=1)]


def section(*risks: Written, intro: str = INTRO) -> list[Line]:
    return lines(intro, *[paragraph for risk in risks for paragraph in risk])


def statuses(compared: list[ComparedRisk]) -> list[str]:
    return [risk.status for risk in compared]


def test_two_identical_sections_have_only_unchanged_risks() -> None:
    older = section(STEEL, RETAILERS, FACTORY)

    compared = compare_risks(older, section(STEEL, RETAILERS, FACTORY))

    assert statuses(compared) == ["unchanged", "unchanged", "unchanged"]
    assert [risk.heading for risk in compared] == [STEEL[0], RETAILERS[0], FACTORY[0]]
    assert all(risk.similarity == 1.0 and risk.changes == [] for risk in compared)


def test_a_small_wording_edit_is_a_change_and_not_a_new_risk() -> None:
    edited = (RETAILERS[0], RETAILERS[1].replace("for months", "for at least a year"))

    compared = compare_risks(section(STEEL, RETAILERS), section(STEEL, edited))

    assert statuses(compared) == ["unchanged", "changed"]
    changed = compared[1]
    assert 0.5 < changed.similarity < 1.0
    assert changed.older is not None and "for months" in changed.older.text
    assert changed.newer is not None and "for at least a year" in changed.newer.text


def test_a_risk_moved_to_another_place_is_unchanged() -> None:
    compared = compare_risks(section(STEEL, RETAILERS, FACTORY), section(FACTORY, STEEL, RETAILERS))

    assert statuses(compared) == ["unchanged", "unchanged", "unchanged"]
    # The list follows the newer report.
    assert [risk.heading for risk in compared] == [FACTORY[0], STEEL[0], RETAILERS[0]]


def test_an_updated_year_or_amount_is_not_a_new_risk() -> None:
    older = ("We owe a great deal of money.", "As of December 31, 2023 we owed $1,200 million.")
    newer = ("We owe a great deal of money.", "As of December 31, 2025 we owed $1,450.5 million.")
    body = "Most of it falls due within five years. We may not be able to borrow again."

    compared = compare_risks(
        section(STEEL, (older[0], f"{older[1]} {body}")),
        section(STEEL, (newer[0], f"{newer[1]} {body}")),
    )

    assert statuses(compared) == ["unchanged", "unchanged"]


def test_a_risk_only_in_the_newer_report_is_added() -> None:
    compared = compare_risks(section(STEEL, RETAILERS), section(STEEL, CYBER, RETAILERS))

    assert statuses(compared) == ["unchanged", "added", "unchanged"]
    added = compared[1]
    assert added.heading == CYBER[0]
    assert added.older is None
    assert added.newer is not None and added.newer.text == "\n".join(CYBER)
    assert added.similarity == 0.0
    assert added.changes == []


def test_a_risk_only_in_the_older_report_is_removed_and_stands_where_it_stood() -> None:
    compared = compare_risks(section(STEEL, FACTORY, RETAILERS), section(STEEL, RETAILERS))

    assert statuses(compared) == ["unchanged", "removed", "unchanged"]
    removed = compared[1]
    assert removed.heading == FACTORY[0]
    assert removed.newer is None
    assert removed.older is not None and removed.older.text == "\n".join(FACTORY)
    assert removed.similarity == 0.0


def test_a_removed_risk_that_stood_first_comes_first() -> None:
    compared = compare_risks(section(FACTORY, STEEL, RETAILERS), section(STEEL, RETAILERS))

    assert statuses(compared) == ["removed", "unchanged", "unchanged"]


def test_a_reworded_heading_above_the_same_body_is_the_same_risk() -> None:
    reworded = ("Our sales are concentrated in very few customers.", RETAILERS[1])

    compared = compare_risks(section(STEEL, RETAILERS), section(STEEL, reworded))

    assert statuses(compared) == ["unchanged", "changed"]
    assert compared[1].heading == reworded[0]  # the newer heading is the one shown


def test_a_rewritten_body_under_the_same_heading_is_the_same_risk() -> None:
    rewritten = (
        FACTORY[0],
        "Our plant stands on low ground. Twice in its history water has reached the machines. "
        "A third time could close us for a season, and no policy would pay for that.",
    )

    compared = compare_risks(section(STEEL, FACTORY), section(STEEL, rewritten))

    assert statuses(compared) == ["unchanged", "changed"]


def test_two_different_risks_whose_headings_end_alike_are_not_matched() -> None:
    ending = "could have a material adverse effect on our business and financial condition."
    older = (f"A shortage of steel {ending}", STEEL[1])
    newer = (f"A breach of our computer systems {ending}", CYBER[1])

    compared = compare_risks(section(RETAILERS, older), section(RETAILERS, newer))

    assert statuses(compared) == ["unchanged", "removed", "added"]


def test_everything_can_change_at_once() -> None:
    edited = (STEEL[0], STEEL[1].replace("four mills", "two mills"))

    compared = compare_risks(
        section(STEEL, RETAILERS, FACTORY), section(TARIFFS, RETAILERS, edited, CYBER)
    )

    assert [(risk.status, risk.heading) for risk in compared] == [
        ("added", TARIFFS[0]),
        ("unchanged", RETAILERS[0]),
        ("removed", FACTORY[0]),  # it followed the risk about retailers, so it still does
        ("minor", STEEL[0]),  # two words of fifty: a wording edit
        ("added", CYBER[0]),
    ]


def test_the_introduction_and_the_headings_of_groups_are_not_risks() -> None:
    newer = lines(
        INTRO,
        "Risks Related to Our Business",
        *STEEL,
        *RETAILERS,
        "Risks Related to Our Operations",
        *FACTORY,
    )

    risks = split_into_risks(newer)

    assert [risk.heading for risk in risks] == [STEEL[0], RETAILERS[0], FACTORY[0]]
    assert risks[1].text == "\n".join(RETAILERS)  # the group's title is not in the risk before it
    # A group renamed or added in one year is therefore not a difference.
    assert statuses(compare_risks(section(STEEL, RETAILERS, FACTORY), newer)) == ["unchanged"] * 3


@pytest.mark.parametrize(
    "heading",
    [
        # Chevron writes its headings without a full stop, and one of them is this short.
        "Our business subjects the company to liability risks from litigation",
        # The word is only half of a longer one here.
        "Risk-based capital rules could limit our lending",
        "We may not collect on loans that are at-risk",
        "New Risk-Based Capital Rules Could Limit Lending",
        "Losses on At-Risk Loans Could Hurt Our Results",
        "Our Reliance on Risky Suppliers Could Harm Us",
    ],
)
def test_a_short_heading_about_a_risk_is_not_the_title_of_a_group(heading: str) -> None:
    risks = split_into_risks(lines(INTRO, *STEEL, heading, FACTORY[1], *RETAILERS))

    assert [risk.heading for risk in risks] == [STEEL[0], heading, RETAILERS[0]]


@pytest.mark.parametrize(
    "title",
    [
        "BUSINESS AND OPERATIONAL RISK FACTORS",
        "Legal, Regulatory and ESG-related Risks",
        "Risks related to our business",
        "General Risk Factors",
        "Legal and regulatory risks",
        "Operational risks",
        "General risk factors",
        "Business and operational risks",
        "Legal and regulatory risks:",
        "Legal and Regulatory Risks Related to Our Business",
        "LEGAL AND REGULATORY RISKS RELATED TO OUR BUSINESS",
        "Other Risks Affecting Our Business",
        "Financial Risks and Uncertainties",
        "ESG-related Risks Affecting Our Business",
    ],
)
def test_the_title_of_a_group_is_left_out_however_it_is_capitalised(title: str) -> None:
    risks = split_into_risks(lines(INTRO, *STEEL, title, FACTORY[1], *RETAILERS))

    assert [risk.heading for risk in risks] == [STEEL[0], RETAILERS[0]]
    assert risks[0].text == "\n".join([*STEEL, FACTORY[1]])  # nor is it in the risk before it


def test_a_label_inside_a_risk_is_not_a_risk_of_its_own() -> None:
    # Microsoft opens the paragraphs of one long risk with labels in bold.
    paragraphs = [*STEEL, "Trade:", TARIFFS[1], "AI:", CYBER[1]]

    [risk] = split_into_risks(lines(INTRO, *paragraphs))

    assert risk.heading == STEEL[0]
    assert risk.text == "\n".join(paragraphs)


@pytest.mark.parametrize(
    "item",
    [
        "• greater risk of uncollectible accounts; and",
        "• increased credit risk;",
        "foreign currency exchange rate risk,",
        "• risk of loss;",
        "• Credit Risk;",
        "Foreign Currency Exchange Rate Risk,",
        "• Market Risk and Volatility,",
    ],
)
def test_an_item_of_a_list_that_names_a_risk_stays_in_the_text(item: str) -> None:
    [risk] = split_into_risks(lines(INTRO, *STEEL, item))

    assert risk.text.endswith(item)


def test_a_short_sentence_closing_one_risk_is_not_the_heading_of_the_next() -> None:
    closing = "If that happened, our results would suffer."

    risks = split_into_risks(lines(INTRO, *STEEL, closing, *RETAILERS))

    assert [risk.heading for risk in risks] == [STEEL[0], RETAILERS[0]]
    assert risks[0].text.endswith(closing)


def test_a_short_first_paragraph_of_two_sentences_is_body_and_not_the_heading() -> None:
    opening = "We sell through retailers only. That has always been our policy."

    risks = split_into_risks(lines(INTRO, *STEEL, RETAILERS[0], opening, RETAILERS[1]))

    assert [risk.heading for risk in risks] == [STEEL[0], RETAILERS[0]]


def test_a_paragraph_that_carries_on_from_the_one_before_is_not_a_heading() -> None:
    carrying_on = "In addition, the mills may not renew our contracts."

    risks = split_into_risks(lines(INTRO, *STEEL, carrying_on, STEEL[1], *RETAILERS))

    assert [risk.heading for risk in risks] == [STEEL[0], RETAILERS[0]]


def test_a_risk_starts_in_the_passage_its_heading_is_in() -> None:
    passages = [
        (10, f"{INTRO}\n{STEEL[0]}"),
        (11, f"{STEEL[1]}\n{RETAILERS[0]}\n{RETAILERS[1]}"),
        (12, "\n".join(FACTORY)),
    ]

    risks = split_into_risks(section_lines(passages))

    assert [(risk.heading, risk.passage_id) for risk in risks] == [
        (STEEL[0], 10),
        (RETAILERS[0], 11),
        (FACTORY[0], 12),
    ]


def test_a_sentence_cut_by_a_page_break_is_put_back_together() -> None:
    passages = [(1, "Losing a retailer would leave a factory idle and our\nresults would suffer.")]

    assert section_lines(passages) == [
        Line(1, "Losing a retailer would leave a factory idle and our results would suffer.")
    ]


def test_a_paragraph_cut_to_fit_two_passages_is_put_back_together() -> None:
    # Ingesting cuts a long paragraph between sentences and fills each passage.
    sentence = "We could lose money in this way and there is little we could do about it."
    first = " ".join([sentence] * (MAX_PASSAGE_CHARS // (len(sentence) + 1)))
    rest = f"{sentence} {sentence} {sentence}"

    assert section_lines([(1, first), (2, rest)]) == [Line(1, f"{first} {rest}")]
    # But a heading that happens to open a passage is left alone.
    assert section_lines([(1, first), (2, STEEL[0])]) == [Line(1, first), Line(2, STEEL[0])]


def test_what_a_page_repeats_at_its_top_or_bottom_is_left_out() -> None:
    passages = [
        (1, f"{INTRO}\n12 | 2025 Form 10-K\n{STEEL[0]}\n{STEEL[1]}"),
        (2, f"13 | 2025 Form 10-K\n{RETAILERS[0]}\n{RETAILERS[1]}\n14 | 2025 Form 10-K"),
    ]

    texts = [line.text for line in section_lines(passages)]

    assert texts == [INTRO, *STEEL, *RETAILERS]


def test_a_section_without_headings_is_compared_paragraph_by_paragraph() -> None:
    first = (
        "Demand for widgets depends on consumer confidence. A decline could reduce our revenue. "
        "We may not be able to cut our costs quickly enough to make up for it."
    )
    second = (
        "We compete with larger companies. They can spend more than we can on advertising. "
        "Some of them also sell at a loss to win customers."
    )
    third = (
        "Our founder still runs the company. He has no successor. "
        "His departure would unsettle our staff and our lenders."
    )

    compared = compare_risks(
        lines(first, second), lines(second.replace("at a loss", "below cost"), third, first)
    )

    assert [(risk.status, risk.heading) for risk in compared] == [
        ("changed", "We compete with larger companies."),  # its first sentence stands for it
        ("added", "Our founder still runs the company."),
        ("unchanged", "Demand for widgets depends on consumer confidence."),
    ]
    assert compared[0].newer is not None and compared[0].newer.passage_id == 1


def test_a_paragraph_taken_for_a_heading_in_one_report_only_is_not_a_new_risk() -> None:
    # The same paragraph, but with one sentence in the newer report it looks
    # like a heading, and with three in the older report it does not.
    short = "Our contracts with the mills may not be renewed on terms we can afford."
    long = f"{short} That has happened before. It could happen again."
    after = "We would then have to buy steel at the market price, which changes daily."

    compared = compare_risks(
        lines(INTRO, *STEEL, long, after, *RETAILERS),
        lines(INTRO, *STEEL, short, after, *RETAILERS),
    )

    assert statuses(compared) == [
        "minor",
        "unchanged",
    ]  # eight words dropped: a small edit, and not a new risk
    assert compared[0].heading == STEEL[0]
    assert compared[0].newer is not None and after in compared[0].newer.text


def test_a_paragraph_moved_out_to_stand_as_its_own_risk_is_not_a_new_risk() -> None:
    moved = (
        "We rely on a single supplier of paint. It has raised its prices twice this year. "
        "A third rise would make our cheapest widget unprofitable."
    )
    older = section((STEEL[0], f"{STEEL[1]}\n{moved}"), RETAILERS, FACTORY)
    newer = section(STEEL, RETAILERS, FACTORY, ("Our paint comes from one supplier.", moved))

    compared = compare_risks(older, newer)

    assert statuses(compared) == ["changed", "unchanged", "unchanged", "changed"]
    split_off = compared[3]
    assert split_off.heading == "Our paint comes from one supplier."
    assert split_off.older is not None and split_off.older.heading == STEEL[0]


def test_the_word_changes_rebuild_both_texts() -> None:
    older = "The Company may lose customers.\nWe sold 40 widgets in 2023, mostly to retailers."
    newer = "The Company will lose customers.\nWe sold 55 widgets in 2025, mostly online."

    changes = word_changes(older, newer)

    assert {change.op for change in changes} == {"same", "removed", "added"}
    assert "".join(c.text for c in changes if c.op in ("same", "removed")) == older
    assert "".join(c.text for c in changes if c.op in ("same", "added")) == newer
    assert changes[0].op == "same" and changes[0].text == "The Company "
    assert (changes[1].op, changes[1].text) == ("removed", "may ")
    assert (changes[2].op, changes[2].text) == ("added", "will ")


def test_neighbouring_changes_are_joined_into_runs() -> None:
    changes = word_changes("one two three four five six", "one two 3 four 5 six")

    # "four" survived, but one kept word between two changes is not worth showing as kept.
    assert [(change.op, change.text) for change in changes] == [
        ("same", "one two "),
        ("removed", "three four five "),
        ("added", "3 four 5 "),
        ("same", "six"),
    ]


def test_a_changed_risk_carries_its_word_changes_and_they_rebuild_its_texts() -> None:
    edited = (STEEL[0], STEEL[1].replace("four mills", "two mills"))

    changed = compare_risks(section(STEEL, RETAILERS), section(edited, RETAILERS))[0]

    assert changed.status == "minor"  # small, but its changes are listed all the same
    assert changed.older is not None and changed.newer is not None
    rebuilt_older = "".join(c.text for c in changed.changes if c.op != "added")
    rebuilt_newer = "".join(c.text for c in changed.changes if c.op != "removed")
    assert rebuilt_older == changed.older.text
    assert rebuilt_newer == changed.newer.text
    assert ("removed", "four ") in [(c.op, c.text) for c in changed.changes]


def test_the_same_two_sections_always_give_the_same_result() -> None:
    older = section(STEEL, RETAILERS, FACTORY, STEEL)  # a repeated risk makes equal scores
    newer = section(STEEL, CYBER, STEEL, RETAILERS)

    first = compare_risks(older, newer)

    assert all(compare_risks(older, newer) == first for _ in range(5))
    assert statuses(first) == ["unchanged", "added", "unchanged", "unchanged", "removed"]


def test_empty_sections_compare_to_nothing() -> None:
    assert compare_risks([], []) == []
    assert set(statuses(compare_risks([], section(STEEL, RETAILERS)))) == {"added"}
    assert set(statuses(compare_risks(section(STEEL, RETAILERS), []))) == {"removed"}


# --- How much a risk changed, and the order to show risks in -----------------

LONG_BODY = " ".join(
    f"Sentence {number} of this long risk says something plain about suppliers and prices."
    for number in range(40)
)
SUPPLIERS = ("Suppliers may raise prices.", LONG_BODY)
EDITED_RETAILERS = (RETAILERS[0], RETAILERS[1].replace("for months", "for at least a year"))


def test_a_changed_risk_says_how_many_words_came_and_went() -> None:
    [_, risk] = compare_risks(section(STEEL, RETAILERS), section(STEEL, EDITED_RETAILERS))

    assert risk.words_removed == 1  # "months."
    assert risk.words_added == 4  # "at least a year."
    # 5 words touched, out of the 38 and 41 words of the two texts together.
    assert risk.change_share == pytest.approx(5 / 79, abs=0.001)


def test_added_and_removed_risks_count_as_changed_in_full() -> None:
    compared = compare_risks(section(STEEL, FACTORY), section(STEEL, CYBER))
    by_status = {risk.status: risk for risk in compared}

    assert by_status["added"].change_share == 1.0
    assert by_status["added"].words_added == len(" ".join(CYBER).split())
    assert by_status["added"].words_removed == 0
    assert by_status["removed"].change_share == 1.0
    assert by_status["removed"].words_removed == len(" ".join(FACTORY).split())
    assert by_status["unchanged"].change_share == 0.0


def test_a_few_words_edited_in_a_long_risk_is_a_minor_edit() -> None:
    edited = (SUPPLIERS[0], LONG_BODY.replace("Sentence 7 ", "Line 7 "))

    [_, risk] = compare_risks(section(RETAILERS, SUPPLIERS), section(RETAILERS, edited))

    assert risk.status == "minor"
    assert 0 < risk.change_share < MINOR_SHARE
    assert risk.changes  # a minor edit still shows what was edited


def test_a_whole_new_paragraph_is_not_a_minor_edit_however_long_the_risk() -> None:
    extra = " ".join(f"word{number}" for number in range(MINOR_WORDS + 5)) + "."
    huge = " ".join([LONG_BODY] * 4)
    older = section(RETAILERS, (SUPPLIERS[0], huge))
    newer = section(RETAILERS, (SUPPLIERS[0], f"{huge} {extra}"))

    [_, risk] = compare_risks(older, newer)

    assert risk.change_share < MINOR_SHARE  # a small share of a very long risk
    assert risk.status == "changed"  # but too many words to call a wording edit


def test_a_small_edit_to_a_short_risk_is_not_minor() -> None:
    # Five words is little, but it is over 5% of a risk this short.
    compared = compare_risks(section(STEEL, RETAILERS), section(STEEL, EDITED_RETAILERS))

    assert statuses(compared) == ["unchanged", "changed"]


def test_risks_are_shown_biggest_change_first_then_minor_edits_then_unchanged() -> None:
    slightly = (SUPPLIERS[0], LONG_BODY.replace("Sentence 7 ", "Line 7 "))
    rewritten = (TARIFFS[0], TARIFFS[1].replace("heavily", "at twice the rate of last year"))
    older = section(STEEL, SUPPLIERS, TARIFFS, FACTORY, RETAILERS)
    newer = section(STEEL, slightly, rewritten, RETAILERS, CYBER)

    shown = by_size(compare_risks(older, newer))

    assert statuses(shown)[-3:] == ["minor", "unchanged", "unchanged"]
    first = shown[:-3]
    assert {risk.status for risk in first} == {"added", "removed", "changed"}
    assert [risk.change_share for risk in first] == sorted(
        (risk.change_share for risk in first), reverse=True
    )
    assert first[-1].status == "changed"  # a rewrite is less than a whole risk coming or going


def test_risks_that_changed_equally_keep_the_order_of_the_report() -> None:
    compared = compare_risks(section(STEEL, FACTORY, RETAILERS), section(STEEL, FACTORY, RETAILERS))

    assert by_size(compared) == compared


def test_a_word_followed_by_a_line_break_in_one_text_only_is_not_a_changed_word() -> None:
    older = "We may lose business.\nA dropped paragraph about pilots stood here."
    newer = "We may lose business. "

    changes = word_changes(older, newer)

    # "business." is in both, so it is not listed as removed and added again.
    assert sum("business." in change.text for change in changes if change.op != "same") == 0
    assert "".join(c.text for c in changes if c.op != "added") == older
    assert "".join(c.text for c in changes if c.op != "removed") == newer
