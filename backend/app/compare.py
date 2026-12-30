"""Comparing the Risk Factors of two annual reports of the same company.

Everything here is plain code: no language model, no embeddings, no network
and no database. The same two texts always give the same result, and it costs
nothing, so the comparison also works on the public site.

It works in four steps:

1. Put each section back into lines (one paragraph or heading per line).
2. Split the lines into risks: a heading and the paragraphs under it.
3. Pair each risk of the newer report with the risk of the older report it
   shares the most wording with, wherever that risk stands in the section.
4. Name each pair "unchanged" or "changed". A newer risk left without a
   partner is "added"; an older one left without a partner is "removed".
"""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

from app.ingest.passages import MAX_PASSAGE_CHARS

# --- Thresholds -------------------------------------------------------------
#
# These were chosen by reading the result for United Airlines' 2023 and 2025
# annual reports. Every risk's best partner there scored 0.49 or more (and was,
# on reading, the same risk rewritten), and its second-best 0.27 or less (a
# different risk that shares stock phrases such as "material adverse effect").
# 0.4 sits in that gap.

# Two risks are the same risk when their score is at least this.
MIN_MATCH_SCORE = 0.4

# A risk with no partner is not new if at least this share of its wording is
# found inside one risk of the other report: it was split off from that risk.
# The one case in the United reports had 0.9; unrelated risks share under 0.2.
SPLIT_OFF_SHARE = 0.6

# The score of two risks with the very same heading, however little else they
# share: enough to be matched, but less than any pair matched on its wording.
# Headings that are merely alike earn nothing, because many headings end in
# the same stock phrase ("... could have a material adverse effect on our
# business") above quite different risks.
SAME_HEADING_SCORE = 0.5

# Wording is compared in runs of this many words. Single words are too common
# to mean anything ("the", "company"); runs of three are rarely shared by chance.
RUN_LENGTH = 3

# A heading is short. The longest one in the reports looked at was 462
# characters, and it had two sentences.
LONGEST_HEADING_CHARS = 500
MOST_HEADING_SENTENCES = 2

# A heading for a group of risks ("Risks Related to Our Business") is a short
# title with no full stop.
LONGEST_GROUP_HEADING_CHARS = 100
# It names a risk in one of three ways:
# 1. It opens with "risk" or "risks": "Risks related to our business".
# 2. It ends with "risk", "risks" or "risk factors": "Legal and regulatory
#    risks". Only a space, a colon, a dash or a closing bracket may follow.
# 3. It has the word anywhere, and capitals like a title: "Legal and Regulatory
#    Risks Related to Our Business". "Risk" has a capital, and no word of five
#    letters or more is in small letters.
# Half of a hyphenated word ("risk-based", "at-risk") does not count. A line that
# ends with a comma or a semicolon is taken for an item of a list, never a title.
#
# Known costs. A short line with no full stop is taken for a title though it is
# not one:
# (a) when it opens or ends with the word: a risk's own heading ("Risk of war
#     may hurt us"), a lead-in to a list ("We are subject to the following
#     risks:") or an item ("• cybersecurity risks");
# (b) when it has capitals like a title and the word anywhere: a risk's own
#     heading ("Cybersecurity Risks Could Harm Our Business") or an item of a
#     list ("• Market Risk and Volatility").
# A title is not recognised:
# (c) when the word is in the middle and the title is written like a sentence
#     ("Operational risks related to our business") or has one long word in
#     small letters ("Legal Risks Arising from Litigation against Us"), or when
#     the word is only half of a hyphenated one ("Risk-related matters").
OPENS_WITH_RISK = re.compile(r"risks?(?![\w-])", re.IGNORECASE)
ENDS_WITH_RISK = re.compile(r"(?<![\w-])risks?(?: factors)?[\s:)\]–—-]*$", re.IGNORECASE)
RISK_IN_CAPITALS = re.compile(r"(?<![\w-])R(?:isks?|ISKS?)(?![\w-])")
# The look-behind passes over the second half of "ESG-related", which has no
# capital in a title either.
LONG_WORD_IN_SMALL_LETTERS = re.compile(r"(?<![\w-])[a-z]{5,}")

# Fewer headings than this in either report means the section is not written
# as headed risks, and the two are compared paragraph by paragraph.
FEWEST_HEADED_RISKS = 2

# The longest "heading" shown for a paragraph that has none of its own.
LONGEST_PARAGRAPH_HEADING_CHARS = 200

# A short line that comes back this many times in one section is not part of
# the text: it is the top or bottom of a printed page.
LONGEST_PAGE_FURNITURE_CHARS = 100
PAGE_FURNITURE_REPEATS = 3

# In the list of changes, a run of unchanged words this short that stands
# between two changes is shown as changed too. "the" surviving in the middle
# of a rewritten sentence is noise, not something that was kept.
SHORTEST_KEPT_RUN_WORDS = 3


@dataclass(frozen=True)
class Line:
    """One paragraph, heading or table row, and the passage it starts in."""

    passage_id: int
    text: str


@dataclass(frozen=True)
class Risk:
    """One risk: its heading, its whole text (heading included), and where it starts."""

    heading: str
    text: str
    passage_id: int


@dataclass(frozen=True)
class Change:
    """A run of words that is the "same" in both reports, "removed" or "added"."""

    op: str
    text: str


@dataclass(frozen=True)
class ComparedRisk:
    status: str  # "added", "removed", "changed", "minor" or "unchanged"
    heading: str  # the newer heading, or the older one for a removed risk
    similarity: float  # 1.0 for unchanged, 0.0 for added and removed
    older: Risk | None
    newer: Risk | None
    changes: list[Change]  # only for "changed" and "minor"
    # How much changed. The share is the words added and removed, out of all
    # the words of the two texts together: 1.0 for a risk that is new or gone.
    words_added: int = 0
    words_removed: int = 0
    change_share: float = 0.0


# A changed risk is a "minor" edit when both hold: less than this share of its
# wording changed, and no more than this many words were added or removed.
# The share alone is not enough: in a risk of 3,000 words, 3% is a whole new
# paragraph, which is news and not a wording edit. Chosen by reading United
# Airlines' 2023 and 2025 reports: the risks under both limits had a phrase
# swapped or a clause dropped, and the ones just over had a sentence added.
MINOR_SHARE = 0.05
MINOR_WORDS = 40


# --- Step 1: lines ----------------------------------------------------------

# Where one sentence ends and the next begins: a full stop, then a capital.
SENTENCE_BREAK = re.compile(r"(?<=[.!?])[\"”’)]*\s+(?=[\"“‘(]*[A-Z])")
# Full stops that do not end a sentence.
ABBREVIATION = re.compile(r"\b(U\.S|U\.K|Inc|Corp|Co|Ltd|No|Nos|vs|Mr|Ms|Dr|St|e\.g|i\.e|etc)\.")


def _sentences(text: str) -> list[str]:
    # The stop of an abbreviation is swapped for a character that never occurs
    # in a filing, so the split does not see it, and swapped back afterwards.
    hidden = ABBREVIATION.sub(lambda match: match.group(0).replace(".", "\x00"), text)
    return [part.replace("\x00", ".") for part in SENTENCE_BREAK.split(hidden) if part]


def section_lines(passages: Iterable[tuple[int, str]]) -> list[Line]:
    """The lines of a section, given its passages in order as (id, text).

    What a printed page repeats at its top or bottom (the company's name,
    "17 | 2025 Form 10-K") is left out. It is told by being short and coming
    back again and again with only the page number different.

    Storing a filing also cuts its text in two places where the original had
    no break. Both are mended here, so that the same paragraph looks the same
    in both years:

    - A page break inside a sentence. The next line then starts with a small
      letter, which a real paragraph does not.
    - A paragraph too long for one passage. It was cut between sentences, and
      each piece was filled as full as it could be. So when a passage opens
      with a sentence that would not have fitted on the end of the line before
      it, the two were most likely one paragraph. (Unless the passage opens
      with what looks like a heading.)
    """
    pieces = [
        (passage_id, piece)
        for passage_id, text in passages
        for raw in text.split("\n")
        if (piece := raw.strip())
    ]
    times_seen = Counter(_without_figures(piece) for _, piece in pieces)

    lines: list[Line] = []
    last_piece = ""  # the last stored piece of the last line, before any mending
    last_passage_id: int | None = None
    for passage_id, piece in pieces:
        if (
            len(piece) <= LONGEST_PAGE_FURNITURE_CHARS
            and times_seen[_without_figures(piece)] >= PAGE_FURNITURE_REPEATS
        ):
            continue
        opens_passage = passage_id != last_passage_id
        if lines and _continues(last_piece, piece, opens_passage):
            lines[-1] = Line(lines[-1].passage_id, f"{lines[-1].text} {piece}")
        else:
            lines.append(Line(passage_id, piece))
        last_piece, last_passage_id = piece, passage_id
    return lines


def _without_figures(text: str) -> str:
    return re.sub(r"\d+", "#", text)


def _continues(before: str, piece: str, opens_passage: bool) -> bool:
    if _is_table_row(before) or _is_table_row(piece):
        return False
    if piece[0].islower():
        return True
    # A single short sentence that starts afresh is more likely the heading
    # of the next risk than the last sentence of a long paragraph.
    sentences = _sentences(piece)
    if len(sentences) == 1 and _could_be_heading(piece):
        return False
    return opens_passage and len(before) + 1 + len(sentences[0]) > MAX_PASSAGE_CHARS


def _is_table_row(text: str) -> bool:
    # A table row is stored as one line with " | " between its cells.
    return " | " in text


# --- Step 2: risks ----------------------------------------------------------

# A paragraph that opens like this carries on from the one before it, so it is
# not a heading however short it is.
CARRIES_ON = re.compile(
    r"^(?:in addition|additionally|furthermore|further |further,|moreover|more broadly|however|"
    r"for example|for instance|as a result|also,|see |refer to|please see|similarly|finally|"
    r"therefore|accordingly|consequently|although|these |this |such |there (?:is|are|can|may) |"
    r"in particular|specifically|likewise|nevertheless|nonetheless|thus|hence|conversely|"
    r"otherwise|as (?:discussed|described|noted)|any of (?:the|these)|each of these|"
    r"all of these|some of these|many of these|the foregoing|any such|despite|notwithstanding|"
    # A sentence that opens by setting the scene is body text as well.
    r"in |both |as |while |because |since |when |with |under |during |for |from |among |"
    r"through |given |due to )",
    re.IGNORECASE,
)
# "Also" points back at something said earlier, which a heading's opening never does.
POINTS_BACK = re.compile(r"\b(?:also|foregoing)\b", re.IGNORECASE)
ENDS_LIKE_A_LIST_ITEM = (";", ",", ":")


def _could_be_heading(text: str) -> bool:
    """Short, one or two sentences, and not carrying on from the paragraph before."""
    return (
        len(text) <= LONGEST_HEADING_CHARS
        and (text[0].isupper() or text[0] in "\"“‘'")
        and not text.endswith(ENDS_LIKE_A_LIST_ITEM)
        and not _is_table_row(text)
        and not CARRIES_ON.match(text)
        and len(sentences := _sentences(text)) <= MOST_HEADING_SENTENCES
        and not POINTS_BACK.search(sentences[0])
    )


def _is_short_title(text: str) -> bool:
    """A few words with no full stop: "Risks Related to Our Business", or "Competition"."""
    return len(text) <= LONGEST_GROUP_HEADING_CHARS and text[-1] not in ".!?"


def _is_group_heading(text: str) -> bool:
    if not _is_short_title(text) or text.endswith((",", ";")):
        return False
    if OPENS_WITH_RISK.match(text) or ENDS_WITH_RISK.search(text):
        return True
    has_title_capitals = not LONG_WORD_IN_SMALL_LETTERS.search(text)
    return has_title_capitals and RISK_IN_CAPITALS.search(text) is not None


def split_into_risks(lines: Sequence[Line]) -> list[Risk]:
    """The risks of a section: each heading with the paragraphs under it.

    The stored text has lost the bold type that marks a heading, so a heading
    is told by its wording: a short line that stands directly above body text.
    (A bold heading printed at the start of its paragraph was given a line of
    its own when the filing was stored, so it is found in the same way.)

    Often several short lines stand in a row above the body. The last of them
    that is a single sentence is taken as the heading, because that is what is
    usual: the lines before it close the risk before ("If that happened, our
    results would suffer."), and a two-sentence line after it opens the body.

    Left out on purpose, because they are not risks: the introduction before
    the first heading, and the headings of groups of risks.
    """
    kept = [line for line in lines if not _is_group_heading(line.text)]
    heading_at: set[int] = set()
    index = 0
    while index < len(kept):
        if not _could_be_heading(kept[index].text):
            index += 1
            continue
        end = index  # one past the last short line of this row
        while end < len(kept) and _could_be_heading(kept[end].text):
            end += 1
        # A row at the very end of the section, or above a table, has no body under it.
        if end < len(kept) and not _is_table_row(kept[end].text):
            single = [i for i in range(index, end) if len(_sentences(kept[i].text)) == 1]
            heading_at.add(single[-1] if single else end - 1)
        index = end

    risks: list[Risk] = []
    start: int | None = None
    for index in [*sorted(heading_at), len(kept)]:
        if start is not None:
            text = "\n".join(line.text for line in kept[start:index])
            risks.append(Risk(kept[start].text, text, kept[start].passage_id))
        start = index
    return risks


def split_into_paragraphs(lines: Sequence[Line]) -> list[Risk]:
    """Every paragraph as a "risk" of its own, for a section without headings.

    Its first sentence stands in for a heading. Titles of groups are left out.
    """
    risks: list[Risk] = []
    for line in lines:
        if _is_group_heading(line.text):
            continue
        heading = _sentences(line.text)[0]
        if len(heading) > LONGEST_PARAGRAPH_HEADING_CHARS:
            heading = heading[:LONGEST_PARAGRAPH_HEADING_CHARS].rsplit(" ", 1)[0] + "…"
        risks.append(Risk(heading, line.text, line.passage_id))
    return risks


# --- Step 3: matching -------------------------------------------------------

WORD_OR_FIGURE = re.compile(r"[a-z]+|\d[\d,.]*")

Runs = frozenset[tuple[str, ...]]


def normalised_words(text: str) -> list[str]:
    """The words of a text with everything that does not change its meaning removed.

    Capital letters, punctuation and line breaks are dropped. Every figure
    becomes "#", because years, dates and amounts are updated in every report
    ("as of December 31, 2023") without the risk being any different.
    """
    return ["#" if word[0].isdigit() else word for word in WORD_OR_FIGURE.findall(text.lower())]


def _runs(words: list[str]) -> Runs:
    """Every run of three words in a row. A text shorter than that is one run."""
    if len(words) <= RUN_LENGTH:
        return frozenset({tuple(words)}) if words else frozenset()
    return frozenset(tuple(words[i : i + RUN_LENGTH]) for i in range(len(words) - RUN_LENGTH + 1))


def _overlap(a: Runs, b: Runs) -> float:
    """How much of two texts' wording is shared: 1 for all of it, 0 for none.

    Counting shared runs, and not comparing word by word in order, is what
    lets a paragraph move within a risk without the risk looking different.
    """
    if not a or not b:
        return 0.0
    return 2 * len(a & b) / (len(a) + len(b))


def _share_found_in(part: Runs, whole: Runs) -> float:
    """How much of `part`'s wording is somewhere in `whole`, however much else `whole` has."""
    return len(part & whole) / len(part) if part else 0.0


@dataclass(frozen=True)
class _Prepared:
    """A risk with the things every comparison of it needs, worked out once."""

    risk: Risk
    words: list[str]
    text_runs: Runs
    heading_words: list[str]


def _prepare(risk: Risk) -> _Prepared:
    words = normalised_words(risk.text)
    return _Prepared(risk, words, _runs(words), normalised_words(risk.heading))


def _score(older: _Prepared, newer: _Prepared) -> float:
    """How surely two risks are the same risk, from 0 to 1.

    The share of wording they have in common decides. A risk whose heading was
    reworded above the same body needs no special care, because the body is
    most of the text. A risk whose body was rewritten under the same heading
    does: its wording says "different", so the heading is what matches it.
    """
    text = _overlap(older.text_runs, newer.text_runs)
    if older.heading_words and older.heading_words == newer.heading_words:
        return max(text, SAME_HEADING_SCORE)
    return text


def _pair_up(older: list[_Prepared], newer: list[_Prepared]) -> dict[int, int]:
    """For each newer risk that has a partner: the index of that older risk.

    Every possible pair is scored, then pairs are taken from the best score
    down, skipping any whose older or newer risk is already taken. So each
    risk gets at most one partner, and where it stands in the section plays no
    part. Equal scores are settled by position, so the result never varies.
    """
    candidates = [
        (-score, new_index, old_index)
        for new_index, new in enumerate(newer)
        for old_index, old in enumerate(older)
        if (score := _score(old, new)) >= MIN_MATCH_SCORE
    ]
    pairs: dict[int, int] = {}
    taken: set[int] = set()
    for _, new_index, old_index in sorted(candidates):
        if new_index not in pairs and old_index not in taken:
            pairs[new_index] = old_index
            taken.add(old_index)
    return pairs


def _rejoin_split_risks(risks: list[_Prepared], others: list[_Prepared]) -> list[_Prepared]:
    """Join a risk to the one before it when the other report has the two as one.

    Headings are guessed from wording, and now and then a paragraph is taken
    for a heading in one report and not in the other. The second half then has
    no partner and would be reported as a new risk (or a removed one). It is
    recognised by standing right after a risk that has a partner, with most of
    its wording inside that partner.
    """
    risks = list(risks)
    while True:
        # `others` is passed as the older side whichever it really is: pairing
        # treats both sides alike, apart from which wins a tie.
        partner = _pair_up(others, risks)
        for index in range(1, len(risks)):
            before = partner.get(index - 1)
            if index in partner or before is None:
                continue
            if _share_found_in(risks[index].text_runs, others[before].text_runs) >= SPLIT_OFF_SHARE:
                first, second = risks[index - 1].risk, risks[index].risk
                joined = Risk(first.heading, f"{first.text}\n{second.text}", first.passage_id)
                risks[index - 1 : index + 1] = [_prepare(joined)]
                break
        else:
            return risks


# --- Step 4: the result -----------------------------------------------------


def compare_risks(older_lines: Sequence[Line], newer_lines: Sequence[Line]) -> list[ComparedRisk]:
    """Every risk of the two sections, as added, removed, changed or unchanged.

    The list is in the newer report's order. A removed risk stands after the
    risk that came before it in the older report (after that risk's place in
    the newer report, if it is still there).

    A pair is "unchanged" when the two texts are the same once capitals,
    punctuation and figures are set aside, and "changed" otherwise.

    A risk with no partner is still not called added or removed when most of
    its wording is inside one risk of the other report, as when a paragraph
    was moved out to stand as a risk of its own. It is then "changed", set
    against the risk its wording is in, which so appears twice in the list.
    Two risks merged into one are handled the same way.
    """
    older_risks = split_into_risks(older_lines)
    newer_risks = split_into_risks(newer_lines)
    if min(len(older_risks), len(newer_risks)) < FEWEST_HEADED_RISKS:
        older_risks = split_into_paragraphs(older_lines)
        newer_risks = split_into_paragraphs(newer_lines)
    older = [_prepare(risk) for risk in older_risks]
    newer = [_prepare(risk) for risk in newer_risks]
    newer = _rejoin_split_risks(newer, older)
    older = _rejoin_split_risks(older, newer)
    partner_of_newer = _pair_up(older, newer)
    partner_of_older = {old_index: new_index for new_index, old_index in partner_of_newer.items()}

    # Older risks without a partner, filed under the newer risk they should
    # stand after: the partner of the nearest older risk before them that has
    # one (-1 when there is none).
    left_over: dict[int, list[ComparedRisk]] = {}
    stands_after = -1
    for old_index, old in enumerate(older):
        if old_index in partner_of_older:
            stands_after = partner_of_older[old_index]
            continue
        holder = _holder_of(old, newer)
        left_over.setdefault(stands_after, []).append(
            _alone("removed", old.risk) if holder is None else _matched(old, holder)
        )

    compared = list(left_over.get(-1, []))
    for new_index, new in enumerate(newer):
        if new_index in partner_of_newer:
            compared.append(_matched(older[partner_of_newer[new_index]], new))
        elif (holder := _holder_of(new, older)) is not None:
            compared.append(_matched(holder, new))
        else:
            compared.append(_alone("added", new.risk))
        compared.extend(left_over.get(new_index, []))
    return compared


def _holder_of(lone: _Prepared, others: list[_Prepared]) -> _Prepared | None:
    """The risk of the other report that holds most of this risk's wording, if one does."""
    best = max(
        others, key=lambda other: _share_found_in(lone.text_runs, other.text_runs), default=None
    )
    if best is None or _share_found_in(lone.text_runs, best.text_runs) < SPLIT_OFF_SHARE:
        return None
    return best


def _matched(old: _Prepared, new: _Prepared) -> ComparedRisk:
    if old.words == new.words:
        return ComparedRisk("unchanged", new.risk.heading, 1.0, old.risk, new.risk, [])
    # The share of wording the two texts have in common. Two texts with the
    # same runs of words in another order would get 1.0, which is kept for
    # unchanged. Three decimals is as much as means anything.
    similarity = min(round(_overlap(old.text_runs, new.text_runs), 3), 0.999)
    changes = word_changes(old.risk.text, new.risk.text)
    added = sum(len(change.text.split()) for change in changes if change.op == "added")
    removed = sum(len(change.text.split()) for change in changes if change.op == "removed")
    both_texts = len(old.risk.text.split()) + len(new.risk.text.split())
    share = round((added + removed) / both_texts, 3)
    minor = share < MINOR_SHARE and added + removed <= MINOR_WORDS
    return ComparedRisk(
        "minor" if minor else "changed",
        new.risk.heading,
        similarity,
        old.risk,
        new.risk,
        changes,
        words_added=added,
        words_removed=removed,
        change_share=share,
    )


def _alone(status: str, risk: Risk) -> ComparedRisk:
    """A risk that only one report has: "added" (newer only) or "removed" (older only)."""
    words = len(risk.text.split())
    if status == "added":
        return ComparedRisk(
            "added", risk.heading, 0.0, None, risk, [], words_added=words, change_share=1.0
        )
    return ComparedRisk(
        "removed", risk.heading, 0.0, risk, None, [], words_removed=words, change_share=1.0
    )


# The order risks are shown in: what changed, then minor edits, then the rest.
_GROUP = {"added": 0, "removed": 0, "changed": 0, "minor": 1, "unchanged": 2}


def by_size(compared: Sequence[ComparedRisk]) -> list[ComparedRisk]:
    """The compared risks with the biggest changes first.

    Most risks change a little every year, so "changed" alone tells a reader
    little. Sorted by how much of the wording changed, the risks that were
    rewritten, added or dropped come first; small wording edits follow as a
    group of their own, and unchanged risks come last. Risks that changed
    equally stay in the order of the report.
    """
    return sorted(compared, key=lambda risk: (_GROUP[risk.status], -risk.change_share))


# A word together with the space or line break after it, so that putting the
# pieces back side by side gives the text exactly as it was.
WORD_AND_SPACE = re.compile(r"\S+\s*")


def word_changes(older: str, newer: str) -> list[Change]:
    """The difference between two texts, word by word, as runs in reading order.

    The "same" and "removed" runs joined together are the older text; the
    "same" and "added" runs joined together are the newer text.
    """
    old_words = WORD_AND_SPACE.findall(older)
    new_words = WORD_AND_SPACE.findall(newer)
    # Words are compared without the space or line break after them: a word
    # that ends a paragraph in one report and not in the other is the same word.
    # autojunk is a shortcut that ignores very common words in long texts. It
    # makes the result worse here, and these texts are short enough without it.
    opcodes = SequenceMatcher(
        None,
        [word.rstrip() for word in old_words],
        [word.rstrip() for word in new_words],
        autojunk=False,
    ).get_opcodes()

    removed: list[str] = []
    added: list[str] = []
    changes: list[Change] = []

    def flush() -> None:
        if removed:
            changes.append(Change("removed", "".join(removed)))
        if added:
            changes.append(Change("added", "".join(added)))
        removed.clear()
        added.clear()

    def same(text: str) -> None:
        flush()
        if changes and changes[-1].op == "same":
            changes[-1] = Change("same", changes[-1].text + text)
        else:
            changes.append(Change("same", text))

    for position, (op, old_from, old_to, new_from, new_to) in enumerate(opcodes):
        between_changes = 0 < position < len(opcodes) - 1
        too_short_to_keep = old_to - old_from < SHORTEST_KEPT_RUN_WORDS
        if op == "equal" and not (between_changes and too_short_to_keep):
            for old_word, new_word in zip(
                old_words[old_from:old_to], new_words[new_from:new_to], strict=True
            ):
                if old_word == new_word:
                    same(old_word)
                else:
                    # The same word with other white space after it. The word
                    # is kept, and only the white space is listed as changed,
                    # so that the runs still rebuild both texts exactly.
                    word = old_word.rstrip()
                    same(word)
                    removed.append(old_word[len(word) :])
                    added.append(new_word[len(word) :])
        else:
            removed.extend(old_words[old_from:old_to])
            added.extend(new_words[new_from:new_to])
    flush()
    return changes
