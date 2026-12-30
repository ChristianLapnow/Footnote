"""Comparing the Risk Factors of two companies.

Plain code, like the comparison of two years in compare.py: no language model,
no embeddings, no network and no database. Two years of one company share
whole sentences. Two companies do not: what they share is vocabulary. So here
two risks are matched when they have enough telling words in common.

It works in three steps:

1. Split each section into risks, with the code the year comparison uses.
2. Score every risk of one company against every risk of the other.
3. Pair the risks up, best score first. A risk that nothing in the other
   section comes close to is listed as one that only its company describes.
"""

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from app.compare import (
    FEWEST_HEADED_RISKS,
    Line,
    Risk,
    normalised_words,
    split_into_paragraphs,
    split_into_risks,
)

# Two risks are about the same thing when their score is at least this.
#
# Chosen by reading the matches in four pairs of annual reports: Abbott and AbbVie,
# Mondelez and ADM, Microsoft and Nike, Chevron and Caterpillar. A match was judged by its
# two headings and shared words, and by the opening of the texts where those did not settle
# it. How many matches there are is counted by the program. Which of them are wrong was
# judged by an AI model that read them, not by a person. Nobody has marked them by hand.
#
# At 0.15 there are 65 matches. One is plainly wrong (0.163: Microsoft's data centers with
# Nike's factories, both short of labor), and more share only part of their subject. 0.12
# was tried: about half of the 40 matches it lets in were wrong, such as Chevron's accounting
# estimates with Caterpillar's pension plan (0.148). The price of 0.15 is that the right half
# is missed: both Mondelez and ADM fear not finding skilled workers, at 0.125.
#
# Expect more mistakes on other companies. In three pairs that played no part in the choice
# (Apple and Disney, United and Hyatt, Verizon and CME) a second reading of the same kind
# found 4 of 46 matches wrong, against 2 of 66 in the four pairs above. That was before "AI"
# counted as a word. Counting it removed one match from each group, among them one of those
# two.
MIN_SHARED_SCORE = 0.15

# How many of the words two risks share are shown to the reader.
MOST_SHARED_WORDS = 6

# Words that never tell one risk from another: those of grammar, and those that
# every company uses to say that a risk is a risk.
GRAMMAR_WORDS = (
    "the and for that with from this these those which who whom whose what when where while "
    "are was were been being have has had having does did done not nor but its our ours their "
    "they them his her you your any all each every both either neither other others another "
    "some such more most less least many much few than then there here also into onto upon "
    "over under above below between among within without through throughout during before "
    "after since until against about out off down per via own same only very too even well "
    "because although though however therefore whether unless could would should may might "
    "must can will cannot shall one two three four five"
)
STOCK_WORDS = (
    "risk factor business company material materially adverse adversely effect affect impact "
    "result operation operating financial condition cash flow including include example "
    "addition future significant significantly certain various ability able subject related "
    "relating resulting harm negatively negative potential potentially event million "
    "billion"
)
STOP_WORDS = frozenset(f"{GRAMMAR_WORDS} {STOCK_WORDS}".split())

# The two-letter words that mean something in a filing. Any other is dropped.
SHORT_WORDS = frozenset({"ai", "eu", "uk", "ip"})

# Words that the rules of _singular get wrong: odd plurals, and words that only look like
# one. "Securities" stays as it is: it is not the plural of the "security" in "data security".
# Most were found by listing the words of the stored reports whose singular was no word.
ODD_PLURALS = {
    "analyses": "analysis",
    "biases": "bias",
    "cookies": "cookie",
    "crises": "crisis",
    "embargoes": "embargo",
    "gases": "gas",
    "indices": "index",
    "movies": "movie",
    "tornadoes": "tornado",
    "viruses": "virus",
    "always": "always",
    "asbestos": "asbestos",
    "bias": "bias",
    "customs": "customs",
    "earnings": "earnings",
    "news": "news",
    "overseas": "overseas",
    "securities": "securities",
    "series": "series",
    "texas": "texas",
}


@dataclass(frozen=True)
class SectionRisks:
    """The risks of one section, and whether they were found by their headings."""

    risks: list[Risk]
    has_headings: bool  # False: every paragraph stands as a "risk" of its own


@dataclass(frozen=True)
class SharedRisk:
    """A risk that both companies describe, as each of them words it."""

    first: Risk
    second: Risk
    score: float  # from MIN_SHARED_SCORE to 1
    shared_words: list[str]  # what the match rests on, the most telling word first


@dataclass(frozen=True)
class CompanyComparison:
    first: SectionRisks
    second: SectionRisks
    shared: list[SharedRisk]  # the strongest match first
    only_first: list[Risk]  # in the order of the filing, like only_second
    only_second: list[Risk]


# --- Step 1: risks and their words ------------------------------------------


def _risks_of(lines: Sequence[Line]) -> SectionRisks:
    """The risks of a section, or its paragraphs when it has no headings to go by.

    The rule is the one of the year comparison, applied to each section by
    itself: that one company writes without headings is no reason to cut up
    the risks of the other.
    """
    risks = split_into_risks(lines)
    if len(risks) < FEWEST_HEADED_RISKS:
        return SectionRisks(split_into_paragraphs(lines), has_headings=False)
    return SectionRisks(risks, has_headings=True)


def _singular(word: str) -> str:
    """The word without its plural ending, so that "tariffs" and "tariff" are one word."""
    if word in ODD_PLURALS:
        return ODD_PLURALS[word]
    if len(word) <= 3 or word.endswith(("ss", "us", "is")):
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("ches", "shes", "sses", "xes")):
        return word[:-2]
    return word.removesuffix("s")


def distinctive_words(text: str) -> list[str]:
    """The words of a risk that can tell it from another, in reading order.

    Dropped are figures, stop words, and words of one or two letters, such as
    what remains of "U.S." and "company's". Kept are four words of two letters,
    those in SHORT_WORDS, but only as written without full stops: "U.K." is
    read as two single letters.
    """
    words = [
        word
        for word in normalised_words(text)
        if (len(word) > 2 or word in SHORT_WORDS) and word not in STOP_WORDS
    ]
    return [single for word in words if (single := _singular(word)) not in STOP_WORDS]


# --- Step 2: scores ---------------------------------------------------------

Weights = dict[str, float]


def _weigh(bags: Sequence[Counter[str]]) -> list[Weights]:
    """For each risk, how much each of its words says about it.

    A word weighs more the fewer risks use it: one that is in every risk
    weighs almost nothing. This is the usual "tf-idf" weight.
    """
    risks_with = Counter(word for bag in bags for word in bag)
    return [
        {
            word: (1 + math.log(times)) * math.log((len(bags) + 1) / risks_with[word])
            for word, times in bag.items()
        }
        for bag in bags
    ]


def _length(weights: Weights) -> float:
    return math.sqrt(math.fsum(weight * weight for weight in weights.values()))


def _score(first: Weights, second: Weights) -> float:
    """How alike two risks are: the cosine of their weights, 0 for no word in common, 1 for all."""
    # fsum adds up exactly, so the order of the words cannot change the result.
    common = math.fsum(first[word] * second[word] for word in first.keys() & second.keys())
    return round(common / (_length(first) * _length(second)), 3) if common else 0.0


def _shared_words(first: Weights, second: Weights) -> list[str]:
    """The words that did most for the score of two risks."""
    common = first.keys() & second.keys()
    # Equal weights are settled by the alphabet, so the result never varies.
    return sorted(common, key=lambda word: (-first[word] * second[word], word))[:MOST_SHARED_WORDS]


# --- Step 3: pairs ----------------------------------------------------------


def _pair_up(scores: list[list[float]]) -> set[tuple[int, int]]:
    """Which risk of the first company goes with which of the second, as positions.

    Pairs are taken from the best score down, each risk at most once. A risk
    that is then still alone goes with the risk it is most like, although that
    one has a partner already: one company often spends three risks on what
    another says in one.
    """
    candidates = [
        (first, second)
        for first, row in enumerate(scores)
        for second, score in enumerate(row)
        if score >= MIN_SHARED_SCORE
    ]

    def best_first(pair: tuple[int, int]) -> tuple[float, int, int]:
        first, second = pair
        # Equal scores are settled by position, in a way that comes out the
        # same when the two companies are swapped.
        return -scores[first][second], first + second, abs(first - second)

    pairs: set[tuple[int, int]] = set()
    taken_first: set[int] = set()
    taken_second: set[int] = set()
    candidates.sort(key=best_first)
    for first, second in candidates:
        if first not in taken_first and second not in taken_second:
            pairs.add((first, second))
            taken_first.add(first)
            taken_second.add(second)
    # In a second pass, so that a risk is only ever added to a finished pair.
    for first, second in candidates:
        if first not in taken_first or second not in taken_second:
            pairs.add((first, second))
            taken_first.add(first)
            taken_second.add(second)
    return pairs


def compare_companies(
    first_lines: Sequence[Line], second_lines: Sequence[Line]
) -> CompanyComparison:
    """Which risks two companies both describe, and which only one of them does."""
    first, second = _risks_of(first_lines), _risks_of(second_lines)
    bags = [Counter(distinctive_words(risk.text)) for risk in [*first.risks, *second.risks]]
    # Weighed together: how rare a word is depends on both sections.
    weights = _weigh(bags)
    first_weights, second_weights = weights[: len(first.risks)], weights[len(first.risks) :]
    scores = [[_score(one, other) for other in second_weights] for one in first_weights]

    pairs = _pair_up(scores)
    shared = [
        SharedRisk(
            first.risks[one],
            second.risks[other],
            scores[one][other],
            _shared_words(first_weights[one], second_weights[other]),
        )
        for one, other in sorted(pairs, key=lambda pair: (-scores[pair[0]][pair[1]], pair))
    ]
    in_first = {one for one, _ in pairs}
    in_second = {other for _, other in pairs}
    return CompanyComparison(
        first,
        second,
        shared,
        only_first=[risk for at, risk in enumerate(first.risks) if at not in in_first],
        only_second=[risk for at, risk in enumerate(second.risks) if at not in in_second],
    )
