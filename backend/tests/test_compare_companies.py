"""Comparing the Risk Factors of two companies: the logic alone, with no database."""

import time

import pytest

from app.compare import Line, Risk
from app.compare_companies import (
    MIN_SHARED_SCORE,
    MOST_SHARED_WORDS,
    CompanyComparison,
    compare_companies,
    distinctive_words,
)

Written = tuple[str, str]  # a risk as written: its heading, then its body

# Two companies on the same three subjects, with no sentence in common.
CYBER_A: Written = (
    "A cybersecurity breach could expose the data of our patients.",
    "Hackers attack our networks every day. A breach of our information systems could expose "
    "patient records. We could then face lawsuits under privacy laws.",
)
CYBER_B: Written = (
    "Our networks may not withstand hackers.",
    "We store the records of millions of shoppers. If hackers got into our information systems, "
    "the breach would cost us their trust. Cybersecurity insurance may not pay for it. Privacy "
    "regulators could fine us.",
)
TARIFFS_A: Written = (
    "Tariffs could raise what we pay for imported steel.",
    "Much of our steel is imported from Canada. Governments have placed tariffs on steel. "
    "Trade disputes could bring more of them.",
)
TARIFFS_B: Written = (
    "We are exposed to trade disputes.",
    "Our shoes are imported from Vietnam. A tariff on shoes would raise our prices. Trade "
    "disputes between governments are hard to predict.",
)
RATES_A: Written = (
    "Rising interest rates would make our debt more expensive.",
    "We owe two billion dollars to banks. The loans carry variable interest rates. Refinancing "
    "this debt could cost more than it does today.",
)
RATES_B: Written = (
    "We have a large amount of debt.",
    "Our bonds and loans must be refinanced within five years. Interest rates have risen since "
    "we borrowed. Lenders may refuse us.",
)
# Subjects that only one of the two writes about.
PATENTS: Written = (
    "Our medicines lose their patent protection one after another.",
    "Generic versions appear as soon as a patent expires. Sales of the original medicine then "
    "collapse. Two of our patents expire next year.",
)
FASHION: Written = (
    "Tastes in footwear change quickly.",
    "Athletes and teenagers decide which sneakers are fashionable. We design a season ahead. "
    "A design nobody wants ends up in outlet stores.",
)
DROUGHT: Written = (
    "Drought could ruin the harvest.",
    "Corn and wheat need rain. Farmers in the plains have had three dry summers. Our silos "
    "would stand empty.",
)

INTRO = "Read these risks with care. Any of them could harm us. There may be others."


def section(*risks: Written, first_id: int = 1) -> list[Line]:
    """A section as lines, each in a passage of its own, numbered from `first_id`."""
    paragraphs = [INTRO, *[paragraph for risk in risks for paragraph in risk]]
    return [Line(number, text) for number, text in enumerate(paragraphs, start=first_id)]


def headings(risks: list[Risk]) -> list[str]:
    return [risk.heading for risk in risks]


def pairs(comparison: CompanyComparison) -> list[tuple[str, str]]:
    return [(pair.first.heading, pair.second.heading) for pair in comparison.shared]


def test_two_risks_about_the_same_thing_in_different_sentences_are_paired() -> None:
    compared = compare_companies(
        section(PATENTS, CYBER_A, TARIFFS_A, RATES_A),
        section(RATES_B, FASHION, CYBER_B, TARIFFS_B),
    )

    assert sorted(pairs(compared)) == sorted(
        [
            (CYBER_A[0], CYBER_B[0]),
            (TARIFFS_A[0], TARIFFS_B[0]),
            (RATES_A[0], RATES_B[0]),
        ]
    )
    assert headings(compared.only_first) == [PATENTS[0]]
    assert headings(compared.only_second) == [FASHION[0]]


def test_unrelated_risks_are_not_paired() -> None:
    compared = compare_companies(section(PATENTS, CYBER_A), section(FASHION, DROUGHT))

    assert compared.shared == []
    # What only one company has keeps the order of its filing.
    assert headings(compared.only_first) == [PATENTS[0], CYBER_A[0]]
    assert headings(compared.only_second) == [FASHION[0], DROUGHT[0]]


def test_stock_phrases_alone_do_not_pair_two_risks() -> None:
    stock = (
        " Any of these factors could have a material adverse effect on our business, financial "
        "condition, results of operations and cash flows."
    )
    patents = (PATENTS[0], PATENTS[1] + stock)
    drought = (DROUGHT[0], DROUGHT[1] + stock)

    compared = compare_companies(section(patents, CYBER_A), section(drought, FASHION))

    assert compared.shared == []


def test_three_risks_that_the_other_company_puts_in_one_are_all_shared_with_it() -> None:
    hackers: Written = (
        "Hackers could break into our networks.",
        "Our networks hold patient records. Hackers have tried to steal the records before. "
        "A breach could go unnoticed for months.",
    )
    privacy: Written = (
        "Privacy laws are becoming stricter.",
        "Privacy regulators can fine us for a breach. The privacy laws of each state differ. "
        "Lawsuits often follow a breach.",
    )

    compared = compare_companies(
        section(CYBER_A, hackers, privacy, PATENTS, TARIFFS_A, RATES_A),
        section(CYBER_B, FASHION, DROUGHT),
    )

    assert sorted(pairs(compared)) == sorted(
        (heading, CYBER_B[0]) for heading in (CYBER_A[0], hackers[0], privacy[0])
    )
    assert headings(compared.only_first) == [PATENTS[0], TARIFFS_A[0], RATES_A[0]]
    assert headings(compared.only_second) == [FASHION[0], DROUGHT[0]]


def test_a_risk_takes_its_second_choice_when_its_first_has_a_better_partner() -> None:
    # Like CYBER_A, this one is most like CYBER_B. But CYBER_A is more like it still, and
    # there is another risk about state laws and regulators.
    privacy: Written = (
        "Privacy laws are becoming stricter.",
        "Regulators can fine us when hackers steal the records of shoppers. The privacy laws of "
        "each state differ. Lawsuits often follow a breach.",
    )
    opening_hours: Written = (
        "State laws on opening hours differ.",
        "Regulators visit our shops every month. Some states forbid us to open on Sundays. A shop "
        "that breaks the laws must close.",
    )

    alone = compare_companies(section(privacy, PATENTS), section(CYBER_B, opening_hours))
    assert pairs(alone)[0] == (privacy[0], CYBER_B[0])

    compared = compare_companies(
        section(CYBER_A, privacy, PATENTS), section(CYBER_B, opening_hours, FASHION, DROUGHT)
    )
    assert pairs(compared) == [(CYBER_A[0], CYBER_B[0]), (privacy[0], opening_hours[0])]


def test_a_word_that_almost_every_risk_uses_does_not_pair_two_risks() -> None:
    # No stop word, but every risk of these two shopkeepers except PATENTS is about stores.
    fire: Written = (
        "Fire could destroy one of our stores.",
        "Many of our stores are built of wood. Sprinklers in older stores do not always work. An "
        "insurer would pay only part of the damage.",
    )
    thieves: Written = (
        "Thieves steal from our stores.",
        "Gangs empty whole shelves. Guards in the stores may not chase them. Police arrive late.",
    )
    staff: Written = (
        "Our stores depend on seasonal staff.",
        "Every winter the stores hire thousands of students. Wages rise from year to year. Unions "
        "want our stores to offer longer contracts.",
    )
    snow: Written = (
        "Snow can keep our stores shut.",
        "Blizzards block roads in January. The stores then lose their busiest weekend. Bread goes "
        "stale.",
    )

    compared = compare_companies(section(fire, thieves, PATENTS), section(staff, snow))

    assert compared.shared == []


def test_two_risks_with_only_a_little_in_common_are_not_paired(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Both speak of trucks, diesel and months, but one fears its price and one a lack of drivers.
    fuel: Written = (
        "Diesel prices swing widely.",
        "Our trucks burn diesel all day. A gallon can double in price within months. We buy no "
        "hedges.",
    )
    drivers: Written = (
        "Too few people want to drive trucks.",
        "Young drivers prefer other work. Our trucks stand idle when a driver retires. Training "
        "takes months and costs more than diesel.",
    )
    first, second = section(fuel, PATENTS, CYBER_A), section(drivers, FASHION, DROUGHT)

    assert compare_companies(first, second).shared == []

    # How close it is: 0.131, where 0.15 is needed. Only a lower threshold shows the score.
    monkeypatch.setattr("app.compare_companies.MIN_SHARED_SCORE", 0.1)
    assert [pair.score for pair in compare_companies(first, second).shared] == [0.131]


def test_the_strongest_match_comes_first_and_no_match_is_under_the_threshold() -> None:
    compared = compare_companies(
        section(RATES_A, TARIFFS_A, CYBER_A, PATENTS), section(TARIFFS_B, CYBER_B, CYBER_A)
    )

    scores = [pair.score for pair in compared.shared]
    assert pairs(compared)[0] == (CYBER_A[0], CYBER_A[0])
    assert scores[0] == 1.0
    assert scores == sorted(scores, reverse=True)
    assert min(scores) >= MIN_SHARED_SCORE


def test_the_shared_words_are_the_ones_that_tell_the_risk_from_others() -> None:
    compared = compare_companies(section(CYBER_A, PATENTS), section(CYBER_B, FASHION))

    [pair] = compared.shared
    assert {"breach", "hacker"} <= set(pair.shared_words)
    assert len(pair.shared_words) <= MOST_SHARED_WORDS
    assert len(set(pair.shared_words)) == len(pair.shared_words)
    assert not {"our", "could", "the", "we"} & set(pair.shared_words)


def test_figures_stock_words_and_single_letters_are_not_distinctive() -> None:
    text = "In 2024, the Company's U.S. tariffs could adversely affect our business by $3.5 million"

    assert distinctive_words(text) == ["tariff"]
    # Stop words are left out in the form they are written in, too.
    assert distinctive_words("does two results") == []


def test_two_letter_words_that_mean_something_in_a_filing_are_kept() -> None:
    assert distinctive_words("AI rules of the EU and UK, and our IP") == [
        "ai",
        "rule",
        "eu",
        "uk",
        "ip",
    ]
    # Other short words are what is left of "U.S." and "company's", or say nothing.
    assert distinctive_words("U.S. company's go x") == []


def test_a_word_counts_as_the_same_in_the_singular_and_the_plural() -> None:
    assert distinctive_words("tariffs breaches policies") == distinctive_words(
        "tariff breach policy"
    )
    assert distinctive_words("crises gases") == ["crisis", "gas"]
    assert distinctive_words("viruses analyses indices") == ["virus", "analysis", "index"]
    assert distinctive_words("cookies movies embargoes") == ["cookie", "movie", "embargo"]
    # Shares and bonds are not the same thing as being safe.
    assert distinctive_words("securities security") == ["securities", "security"]
    # Words that merely end in s are left whole.
    assert distinctive_words("virus gas crisis illness") == ["virus", "gas", "crisis", "illness"]
    assert distinctive_words("news bias customs always") == ["news", "bias", "customs", "always"]
    assert distinctive_words("biases bias texas") == ["bias", "bias", "texas"]


def test_an_empty_section_shares_nothing() -> None:
    compared = compare_companies([], section(CYBER_B, FASHION))

    assert (compared.shared, compared.only_first) == ([], [])
    assert headings(compared.only_second) == [CYBER_B[0], FASHION[0]]

    neither = compare_companies([], [])
    assert (neither.shared, neither.only_first, neither.only_second) == ([], [], [])


def test_the_result_never_varies_and_swapping_the_companies_mirrors_it() -> None:
    first = section(PATENTS, CYBER_A, TARIFFS_A, RATES_A, CYBER_A)
    second = section(RATES_B, CYBER_B, FASHION, TARIFFS_B, CYBER_B, first_id=100)

    compared = compare_companies(first, second)
    swapped = compare_companies(second, first)

    assert compare_companies(first, second) == compared
    assert {(p.first.passage_id, p.second.passage_id, p.score) for p in compared.shared} == {
        (p.second.passage_id, p.first.passage_id, p.score) for p in swapped.shared
    }
    assert swapped.only_first == compared.only_second
    assert swapped.only_second == compared.only_first


def test_a_section_without_headings_is_compared_by_paragraph_and_says_so() -> None:
    def opening(body: str) -> str:
        return body.split(". ")[0] + "."

    # Bodies only: nothing in this section stands above its text as a heading.
    unheaded = [Line(number, risk[1]) for number, risk in enumerate([CYBER_B, FASHION, DROUGHT])]

    compared = compare_companies(section(CYBER_A, PATENTS), unheaded)

    # Only the side without headings falls back; the other keeps its risks whole.
    assert compared.first.has_headings
    assert headings(compared.first.risks) == [CYBER_A[0], PATENTS[0]]
    assert not compared.second.has_headings
    assert len(compared.second.risks) == 3
    assert pairs(compared) == [(CYBER_A[0], opening(CYBER_B[1]))]
    assert headings(compared.only_second) == [opening(FASHION[1]), opening(DROUGHT[1])]


def made_up_word(number: int) -> str:
    """A different word for every number: letters only, since figures are left out."""
    return "topic" + "".join(chr(ord("a") + int(digit)) for digit in str(number))


def made_up_risk(subject: int, telling: int) -> Written:
    """A long risk about a subject. Another telling of it shares half of its words."""
    shared = [made_up_word(subject * 100 + n) for n in range(30)]
    own = [made_up_word(100_000 + telling * 100 + n) for n in range(30)]
    words = [word for pair in zip(shared, own, strict=True) for word in pair] * 5
    sentences = [" ".join(words[at : at + 20]).capitalize() + "." for at in range(0, 300, 20)]
    return f"Heading {made_up_word(subject * 100)} {own[0]}.", " ".join(sentences)


def test_twenty_risks_against_ninety_is_quick_and_lists_every_risk_in_one_place() -> None:
    # Twenty subjects. The second company tells the first ten in three risks
    # each, and has sixty subjects of its own.
    first = section(*[made_up_risk(subject, telling=subject) for subject in range(20)])
    second = section(
        *[made_up_risk(subject, telling=100 + n) for n, subject in enumerate([*range(10)] * 3)],
        *[made_up_risk(subject, telling=subject) for subject in range(200, 260)],
        first_id=1000,
    )

    started = time.perf_counter()
    compared = compare_companies(first, second)
    seconds = time.perf_counter() - started

    assert (len(compared.first.risks), len(compared.second.risks)) == (20, 90)
    assert seconds < 1
    assert len(compared.shared) == 30
    only = [risk.passage_id for risk in [*compared.only_first, *compared.only_second]]
    shared = {p.first.passage_id for p in compared.shared} | {
        p.second.passage_id for p in compared.shared
    }
    assert len(only) == len(set(only)) == 10 + 60
    assert shared.isdisjoint(only)
    assert len(shared) + len(only) == 20 + 90
