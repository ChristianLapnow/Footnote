"""The shapes of the JSON this API sends back.

These are separate from the database models on purpose: the API only exposes
the fields listed here, so adding a database column never leaks it by accident.
"""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict


class FilingOut(BaseModel):
    # from_attributes lets pydantic build this straight from a database row object.
    model_config = ConfigDict(from_attributes=True)

    id: int
    accession_number: str
    form_type: str
    filing_date: date
    period_end: date | None
    source_url: str
    status: str


class CompanyOut(BaseModel):
    cik: int
    name: str
    tickers: list[str]
    filings: list[FilingOut]


class ReadyCompanyOut(BaseModel):
    """A company that has a filing ready to read: a place to start."""

    ticker: str
    name: str


class SectionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    position: int
    item: str
    title: str


class FilingDetail(FilingOut):
    """A filing with everything the reader page needs around the text."""

    error: str | None
    company_name: str
    company_tickers: list[str]
    sections: list[SectionSummary]
    # False on a server that answers no questions (the public site), so the
    # page can say so and not offer a box that cannot work.
    can_ask: bool


class PassageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    position: int
    text: str


class SectionOut(SectionSummary):
    passages: list[PassageOut]


class SearchResult(BaseModel):
    """A passage found for a question, with what is needed to open it in the reader."""

    passage_id: int
    section_id: int
    section_item: str
    section_title: str
    text: str
    # The few lines of `text` that share the most words with the question.
    excerpt: str
    # How close the passage is to the question: 1 means the same meaning, 0 unrelated.
    score: float


class SearchOut(BaseModel):
    question: str
    results: list[SearchResult]


class AskIn(BaseModel):
    question: str


class Citation(BaseModel):
    """A passage the answer points to. `number` is the [n] used in the answer's text."""

    number: int
    passage_id: int
    section_id: int
    section_item: str
    section_title: str
    text: str
    # The few lines of `text` closest to the question and to what the answer says.
    excerpt: str


class AskOut(BaseModel):
    question: str
    # False when the filing does not contain the answer; `answer` then says so.
    answered: bool
    # Plain text with [n] markers. Every marker has a citation with that number.
    answer: str
    citations: list[Citation]


class AskedOut(AskOut):
    """An answer as the page gets it: with what became of it in the reader's history.

    Apart from AskOut, which the evaluation uses too and which knows nothing of readers.
    """

    saved_id: int | None  # null when nobody was signed in, or when it could not be saved
    # True only when a token came with the question and it does not work, or stopped
    # working before the answer was there.
    sign_in_ended: bool


class ComparedFiling(BaseModel):
    """One of the two annual reports being compared, and its Risk Factors section."""

    filing_id: int
    period_end: date | None
    filing_date: date
    section_id: int


class ComparisonSummary(BaseModel):
    added: int
    removed: int
    changed: int
    minor: int  # changed so little that it is listed apart: see MINOR_SHARE in compare.py
    unchanged: int


class RiskText(BaseModel):
    """A risk as one report words it. `passage_id` is the passage it starts in, to link to."""

    passage_id: int
    section_id: int
    text: str


class RiskChange(BaseModel):
    """A run of words: "same" in both reports, "removed" from the older or "added" in the newer."""

    op: str
    text: str


class ComparedRiskOut(BaseModel):
    # "added", "removed", "changed", "minor" (a small wording edit) or "unchanged"
    status: str
    # The newer report's heading, or the older one's for a removed risk.
    heading: str
    # The share of wording the two texts have in common: 1 for unchanged, 0 for added or removed.
    similarity: float
    older: RiskText | None  # null for an added risk
    newer: RiskText | None  # null for a removed risk
    # From older to newer, word by word; only for "changed" and "minor".
    changes: list[RiskChange]
    # How much changed: the words added and removed as a share of the words of
    # both texts together. 1 for an added or removed risk, 0 for an unchanged one.
    change_share: float
    words_added: int
    words_removed: int


class RiskFactorsComparison(BaseModel):
    company_name: str
    company_tickers: list[str]
    older: ComparedFiling
    newer: ComparedFiling
    summary: ComparisonSummary
    risks: list[ComparedRiskOut]


class ComparedCompany(ComparedFiling):
    """One of two companies being compared, and the annual report it is compared by."""

    company_name: str
    company_tickers: list[str]
    risks: int  # how many risks its section was split into
    # False when no headings were found in the section. Each of its paragraphs
    # then counts as a risk, and the page says so.
    has_headings: bool


class CompanyRisk(RiskText):
    heading: str


class SharedRiskOut(BaseModel):
    """A risk that both companies describe, in the words of each."""

    first: CompanyRisk
    second: CompanyRisk
    # How alike the two are: 1 for the same words, and never under MIN_SHARED_SCORE.
    score: float
    # The words the match rests on, the most telling first.
    shared_words: list[str]


class CompaniesSummary(BaseModel):
    shared: int  # pairs: a risk that matches three of the other company's counts three times
    only_first: int
    only_second: int


class CompaniesComparison(BaseModel):
    first: ComparedCompany
    second: ComparedCompany
    summary: CompaniesSummary
    shared: list[SharedRiskOut]  # the strongest match first
    only_first: list[CompanyRisk]  # in the order of the filing, like only_second
    only_second: list[CompanyRisk]


class Credentials(BaseModel):
    username: str
    password: str


class PasswordIn(BaseModel):
    password: str


class PasswordChange(PasswordIn):
    new_password: str


class SignInOut(BaseModel):
    """What the page needs to stay signed in. The token is in no other answer."""

    username: str
    token: str
    expires_at: datetime


class AccountOut(BaseModel):
    username: str
    created_at: datetime


class LatestFiling(BaseModel):
    form_type: str
    filing_date: date


class WatchedCompanyOut(BaseModel):
    """A company on a reader's watchlist."""

    cik: int
    name: str
    tickers: list[str]
    # The newest report Footnote has stored, which can be older than the SEC's newest.
    latest_filing: LatestFiling | None
    added_at: datetime


class SavedFiling(BaseModel):
    """The report a saved answer is about, as it was called when the question was asked."""

    id: int
    form_type: str
    period_end: date | None
    filing_date: date
    company_name: str
    ticker: str | None


class SavedAnswerSummary(BaseModel):
    """A saved answer in the list, which shows neither the answer nor its sources."""

    id: int
    question: str
    answered: bool
    asked_at: datetime
    filing: SavedFiling


class SavedCitation(BaseModel):
    """A source as it is stored with a saved answer: the words themselves, and no ids."""

    number: int
    section_item: str
    section_title: str
    text: str
    excerpt: str


class LinkedCitation(SavedCitation):
    """A source with where to find it in the filing today. Null means: no longer there."""

    section_id: int | None
    passage_id: int | None


class SavedAnswerOut(SavedAnswerSummary):
    answer: str
    citations: list[LinkedCitation]
