"""Step 2 of ingesting: split a filing's paragraphs into sections.

The SEC's forms prescribe numbered "items" that every report must contain, in
a fixed order: Item 1A of a 10-K is always Risk Factors. Companies style the
headings however they like, but the wording "Item 1A" is reliable, so that is
what this module looks for.
"""

import re
from dataclasses import dataclass

from app.ingest.html_text import RunInParagraph


@dataclass
class SectionText:
    item: str  # "Item 1A", "Part II, Item 1A", or "" for text that is not under any item
    title: str
    paragraphs: list[str]


MDA = "Management's Discussion and Analysis of Financial Condition and Results of Operations"
MARKET_RISK = "Quantitative and Qualitative Disclosures About Market Risk"
# The one section, in both forms, whose run-in headings are put on lines of their own.
RISK_FACTORS_TITLE = "Risk Factors"

# The items of each form, in the order the form prescribes. (Dicts keep their order.)
TEN_K_TITLES = {
    "Item 1": "Business",
    "Item 1A": RISK_FACTORS_TITLE,
    "Item 1B": "Unresolved Staff Comments",
    "Item 1C": "Cybersecurity",
    "Item 2": "Properties",
    "Item 3": "Legal Proceedings",
    "Item 4": "Mine Safety Disclosures",
    "Item 5": "Market for Registrant's Common Equity, Related Stockholder Matters "
    "and Issuer Purchases of Equity Securities",
    "Item 6": "Reserved",
    "Item 7": MDA,
    "Item 7A": MARKET_RISK,
    "Item 8": "Financial Statements and Supplementary Data",
    "Item 9": "Changes in and Disagreements With Accountants on Accounting "
    "and Financial Disclosure",
    "Item 9A": "Controls and Procedures",
    "Item 9B": "Other Information",
    "Item 9C": "Disclosure Regarding Foreign Jurisdictions that Prevent Inspections",
    "Item 10": "Directors, Executive Officers and Corporate Governance",
    "Item 11": "Executive Compensation",
    "Item 12": "Security Ownership of Certain Beneficial Owners and Management "
    "and Related Stockholder Matters",
    "Item 13": "Certain Relationships and Related Transactions, and Director Independence",
    "Item 14": "Principal Accountant Fees and Services",
    "Item 15": "Exhibits and Financial Statement Schedules",
    "Item 16": "Form 10-K Summary",
}


# A 10-Q has two parts, and both have an Item 1, so the part is in the label.
TEN_Q_TITLES = {
    "Part I, Item 1": "Financial Statements",
    "Part I, Item 2": MDA,
    "Part I, Item 3": MARKET_RISK,
    "Part I, Item 4": "Controls and Procedures",
    "Part II, Item 1": "Legal Proceedings",
    "Part II, Item 1A": RISK_FACTORS_TITLE,
    "Part II, Item 2": "Unregistered Sales of Equity Securities and Use of Proceeds",
    "Part II, Item 3": "Defaults Upon Senior Securities",
    "Part II, Item 4": "Mine Safety Disclosures",
    "Part II, Item 5": "Other Information",
    "Part II, Item 6": "Exhibits",
}

SEPARATORS = r"[\s.,:|\-–—]*"  # the punctuation companies put between heading parts
ROMAN = r"(i{1,3}|iv)"

# "Item 1A. Risk Factors", "ITEM 1A — RISK FACTORS", "Part I, Item 1A. Risk Factors", ...
# Groups: (1) the part, if written; (2) the item number; (3) the rest of the line.
# [il] also accepts "ltem" spelled with a lowercase L. It looks right on screen,
# and one of the first real annual reports this was tried on has that typo.
ITEM_LINE = re.compile(
    rf"^(?:part\s+{ROMAN}{SEPARATORS})?[il]tems?\s+(\d{{1,2}}[a-c]?)\b{SEPARATORS}(.*)$",
    re.IGNORECASE,
)
# "PART II", "Part II — Other Information". Groups: (1) the part; (2) the rest of the line.
PART_LINE = re.compile(rf"^part\s+{ROMAN}\b{SEPARATORS}(.*)$", re.IGNORECASE)

# After the last item come the signatures. They are not part of that item.
SIGNATURES_LINE = re.compile(r"^signatures?$", re.IGNORECASE)

MAX_HEADING_CHARS = 200  # the longest real heading is about 120 characters
MAX_PART_LINE_CHARS = 60

# When judging which headings are real, the text after one heading counts for
# at most this many characters (a little more than one passage).
MAX_TEXT_COUNTED = 2_000

# If one section holds nearly all the text, the headings we found were not real ones.
LARGEST_SECTION_LIMIT = 0.9


@dataclass
class _Heading:
    line: int  # index into the list of paragraphs
    label: str  # a key of TEN_K_TITLES or TEN_Q_TITLES


def split_into_sections(paragraphs: list[str], form_type: str) -> list[SectionText]:
    if not paragraphs:
        return []
    titles = TEN_Q_TITLES if form_type == "10-Q" else TEN_K_TITLES
    candidates, structure_lines = _find_headings(paragraphs, titles, by_part=form_type == "10-Q")
    headings = _choose_real_headings(candidates, paragraphs, titles)
    if headings:
        sections = _cut(paragraphs, headings, titles, structure_lines)
        total = sum(len(text) for text in paragraphs)
        largest = max(sum(len(text) for text in section.paragraphs) for section in sections)
        if largest <= LARGEST_SECTION_LIMIT * total:
            for section in sections:
                if section.title == RISK_FACTORS_TITLE:
                    section.paragraphs = _with_headings_apart(section.paragraphs)
            return sections
    # No usable headings: better one honest section than several wrong ones.
    return [SectionText(item="", title="Full document", paragraphs=paragraphs)]


def _with_headings_apart(paragraphs: list[str]) -> list[str]:
    """Give every heading that is printed at the start of its paragraph a line of its own.

    Only done for Risk Factors, because that is the section the app splits at
    its headings. The text of every other section stays as it is on screen.
    """
    lines: list[str] = []
    for paragraph in paragraphs:
        if isinstance(paragraph, RunInParagraph):
            lines += [paragraph.heading, paragraph.body]
        else:
            lines.append(paragraph)
    return lines


def _find_headings(
    paragraphs: list[str], titles: dict[str, str], by_part: bool
) -> tuple[list[_Heading], set[int]]:
    """Find every line that looks like an item heading.

    Also returns the lines that are structure and not text to read: "PART II"
    lines, and a heading printed again at the top of each page of its section.
    """
    candidates: list[_Heading] = []
    structure_lines: set[int] = set()
    part = "I"
    for line, text in enumerate(paragraphs):
        if len(text) > MAX_HEADING_CHARS:
            continue  # too long to be a heading: a sentence that starts with "Item 7 ..."
        match = ITEM_LINE.match(text)
        if match is None:
            part_match = PART_LINE.match(text)
            if (
                part_match
                and len(text) <= MAX_PART_LINE_CHARS
                and not _starts_lowercase(part_match.group(2))
            ):
                part = part_match.group(1).upper()
                structure_lines.add(line)
            continue
        written_part, number, rest = match.group(1), match.group(2).upper(), match.group(3)
        if _starts_lowercase(rest):
            continue  # "Item 1A of this report describes ..." is a sentence, not a heading
        if written_part:
            part = written_part.upper()
        if by_part:
            label = _ten_q_label(part, number, rest, titles)
            if label is not None:
                part = "II" if label.startswith("Part II") else "I"
        else:
            label = f"Item {number}"
        if label not in titles:
            continue
        if candidates and candidates[-1].label == label:
            structure_lines.add(line)  # the same heading again: a page header
        else:
            candidates.append(_Heading(line, label))
    return candidates, structure_lines


def _starts_lowercase(text: str) -> bool:
    return text[:1].islower()


def _first_word(text: str) -> str:
    return re.split(r"\W+", text.strip().lower(), maxsplit=1)[0]


def _ten_q_label(part: str, number: str, rest: str, titles: dict[str, str]) -> str | None:
    """Work out which part of a 10-Q an item heading belongs to.

    Usually that is the part we are currently in. But "Item 1" exists in both
    parts, and the "PART II" line is sometimes missing or unreadable, so the
    heading's own words are checked first: "Item 1. Legal Proceedings" can
    only be Part II.
    """
    other_part = "I" if part == "II" else "II"
    possible = [
        label
        for label in (f"Part {part}, Item {number}", f"Part {other_part}, Item {number}")
        if label in titles
    ]
    for label in possible:
        if rest and _first_word(titles[label]) == _first_word(rest):
            return label
    return possible[0] if possible else None


def _choose_real_headings(
    candidates: list[_Heading], paragraphs: list[str], titles: dict[str, str]
) -> list[_Heading]:
    """Pick the candidates that really start a section.

    A filing says "Item 1A" in several places: the table of contents, the real
    heading, and sometimes a cross-reference. Two facts separate the real
    headings from the rest: they appear in the order the form prescribes, and
    they are followed by the section's text.

    So this picks the set of candidates that is in the prescribed order and
    has the most text behind it. That is the "heaviest increasing subsequence"
    problem, solved with dynamic programming: for each candidate, work out the
    best selection that ends with it, building on the answers for the
    candidates before it.

    The text behind one candidate counts only up to MAX_TEXT_COUNTED. Some
    reports print their longest part with no heading at all, straight after
    the table of contents. Without the limit, the last contents entry would
    get the credit for all of it and outweigh every real heading together.
    """
    if not candidates:
        return []
    order = {label: position for position, label in enumerate(titles)}
    next_lines = [heading.line for heading in candidates[1:]] + [len(paragraphs)]
    # A candidate's weight is the amount of text between it and the next
    # candidate, up to the limit. The +1 makes a real heading with no text
    # still worth keeping.
    text_after = [
        sum(len(text) for text in paragraphs[heading.line + 1 : next_line])
        for heading, next_line in zip(candidates, next_lines, strict=True)
    ]
    weights = [1 + min(length, MAX_TEXT_COUNTED) for length in text_after]

    best = list(weights)  # best[i]: most text of any in-order selection ending at candidate i
    previous: list[int | None] = [None] * len(candidates)  # the candidate chosen before i
    for i, heading in enumerate(candidates):
        for j in range(i):
            in_order = order[candidates[j].label] < order[heading.label]
            if in_order and best[j] + weights[i] > best[i]:
                best[i] = best[j] + weights[i]
                previous[i] = j

    # Start from the best final candidate and walk backwards through the choices.
    chosen: list[_Heading] = []
    index: int | None = max(range(len(candidates)), key=lambda i: best[i])
    while index is not None:
        chosen.append(candidates[index])
        index = previous[index]
    return chosen[::-1]


def _cut(
    paragraphs: list[str],
    headings: list[_Heading],
    titles: dict[str, str],
    structure_lines: set[int],
) -> list[SectionText]:
    """Cut the paragraphs at the chosen headings. Sections with no text are left out.

    The text before the first heading is the cover page. The signatures after
    the last item, and whatever a filing prints after those, are the closing pages.
    """

    def text_between(start: int, end: int) -> list[str]:
        return [paragraphs[line] for line in range(start, end) if line not in structure_lines]

    sections: list[SectionText] = []
    cover = text_between(0, headings[0].line)
    if cover:
        sections.append(SectionText(item="", title="Cover page", paragraphs=cover))
    closing_line = _first_closing_line(paragraphs, after=headings[-1].line)
    next_lines = [heading.line for heading in headings[1:]] + [closing_line]
    for heading, next_line in zip(headings, next_lines, strict=True):
        text = text_between(heading.line + 1, next_line)
        if text:
            sections.append(SectionText(heading.label, titles[heading.label], text))
    closing = text_between(closing_line, len(paragraphs))
    if closing:
        sections.append(SectionText(item="", title="Closing pages", paragraphs=closing))
    return sections


def _first_closing_line(paragraphs: list[str], after: int) -> int:
    """Where the signatures start, or the end of the document if there are none.

    Only lines after the last heading are looked at, because a table of
    contents has an entry called "Signatures" as well.
    """
    for line in range(after + 1, len(paragraphs)):
        if SIGNATURES_LINE.match(paragraphs[line]):
            return line
    return len(paragraphs)
