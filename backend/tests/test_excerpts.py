"""The preview shown under an answer: the part of a passage that matters to the question."""

from app.excerpts import best_excerpt, sentences_citing

LONG_OPENING = (
    "The Company is a holding company and its principal subsidiary is the airline. "
    "This report covers the fiscal year and should be read with the financial statements. "
    "Certain statements are forward-looking and involve risks and uncertainties. "
)
FUEL = "Aircraft fuel was the second largest operating expense, and its price rose sharply."
CLOSING = " The Company also leases gates and hangars at several airports under long agreements."


def test_a_short_passage_is_shown_whole_on_one_line() -> None:
    assert best_excerpt("Demand may fall.\nPrices may rise.", "anything") == (
        "Demand may fall. Prices may rise."
    )


def test_the_part_that_shares_words_with_the_question_is_chosen_over_the_opening() -> None:
    excerpt = best_excerpt(LONG_OPENING + FUEL + CLOSING, "How did fuel prices change?", 120)

    assert "Aircraft fuel was the second largest" in excerpt
    assert not excerpt.startswith("The Company is a holding")


def test_text_cut_off_before_or_after_is_marked_with_an_ellipsis() -> None:
    excerpt = best_excerpt(LONG_OPENING + FUEL + CLOSING, "How did fuel prices change?", 120)

    assert excerpt.startswith("…")
    assert excerpt.endswith("…")


def test_an_excerpt_from_the_start_has_no_leading_ellipsis() -> None:
    excerpt = best_excerpt(FUEL + " " + LONG_OPENING, "fuel price", 120)

    assert excerpt.startswith("Aircraft fuel")
    assert excerpt.endswith("…")


def test_with_no_shared_words_the_start_of_the_passage_is_shown() -> None:
    excerpt = best_excerpt(LONG_OPENING + FUEL, "zebra giraffe", 100)

    assert excerpt.startswith("The Company is a holding company")


def test_words_match_whatever_their_ending_or_capitals() -> None:
    # "prices" in the question finds "price" in the text, and "Fuel" finds "fuel".
    excerpt = best_excerpt(LONG_OPENING + FUEL + CLOSING, "FUEL PRICES", 120)

    assert "price rose sharply" in excerpt


def test_common_words_do_not_decide_which_part_is_shown() -> None:
    # "the", "is" and "of" are everywhere; only "pilots" tells the parts apart.
    text = LONG_OPENING + "Most pilots are represented by a union." + CLOSING

    assert "pilots" in best_excerpt(text, "What is the status of the pilots?", 90)


def test_words_from_the_question_count_for_more_than_words_from_the_answer() -> None:
    about_fuel = "Fuel cost more this year than last year because of supply shortages worldwide."
    about_labor = "Labor agreements with pilots and mechanics were renewed at higher rates overall."
    text = about_labor + " " + LONG_OPENING + about_fuel

    excerpt = best_excerpt(text, "fuel", 100, also="labor agreements")

    assert "Fuel cost more" in excerpt


def test_words_from_the_answer_help_when_the_question_matches_nothing() -> None:
    excerpt = best_excerpt(LONG_OPENING + FUEL + CLOSING, "zebra", 120, also="fuel expense")

    assert "Aircraft fuel" in excerpt


def test_an_excerpt_is_never_much_longer_than_asked_for() -> None:
    one_long_sentence = "fuel " + "word " * 400

    excerpt = best_excerpt(one_long_sentence, "fuel", 100)

    assert len(excerpt) <= 102  # the limit, plus an ellipsis at each end


def test_a_table_row_is_treated_as_a_part_of_its_own() -> None:
    text = LONG_OPENING + "\nTotal operating revenue | 57,063 | 53,717\n" + CLOSING.strip()

    assert "Total operating revenue | 57,063" in best_excerpt(text, "operating revenue", 80)


def test_the_same_inputs_always_give_the_same_excerpt() -> None:
    text = LONG_OPENING + FUEL + CLOSING

    assert best_excerpt(text, "fuel", 120) == best_excerpt(text, "fuel", 120)


def test_the_sentences_of_an_answer_that_cite_a_source_are_picked_out() -> None:
    answer = "Fuel cost rose [1]. Pilots got a new contract [2]. Demand was strong [1][3]."

    assert sentences_citing(answer, 1) == "Fuel cost rose [1]. Demand was strong [1][3]."
    assert sentences_citing(answer, 2) == "Pilots got a new contract [2]."
    assert sentences_citing(answer, 4) == ""


def test_a_citation_number_is_not_confused_with_a_longer_one() -> None:
    assert sentences_citing("Sales grew [12]. Costs fell [1].", 1) == "Costs fell [1]."


def test_a_word_found_all_over_the_passage_counts_for_less_than_a_rare_one() -> None:
    # "cost" is in every sentence, so it cannot pick one. "fuel" is in one only.
    text = (
        "Salaries and related costs increased because of higher pay rates across the workforce. "
        "Landing fees and other rent costs increased with the number of flights in the period. "
        "Aircraft fuel expense decreased because the average price per gallon was lower. "
        "Maintenance costs increased as more engines were overhauled than in the prior year."
    )

    assert best_excerpt(text, "How much did fuel cost?", 100).startswith("…Aircraft fuel expense")
