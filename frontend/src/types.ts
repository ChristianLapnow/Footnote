// Shapes of the JSON the API returns. They mirror backend/app/schemas.py.

export interface Health {
  status: string
  database: string
  accounts?: 'on' | 'off' // missing from an API older than accounts, which counts as off
}

/** What signing in or creating an account gives: the only answer that holds the token. */
export interface NewSession {
  username: string
  token: string
  expires_at: string // a moment such as "2026-12-31T16:12:00Z"
}

export interface Account {
  username: string
  created_at: string
}

/** A company on the reader’s watchlist, with the newest report Footnote knows of. */
export interface WatchedCompany {
  cik: number
  name: string
  tickers: string[] // can be empty: such a company has no page here
  latest_filing: { form_type: string; filing_date: string } | null // null when there is none yet
  added_at: string
}

/** How far a filing has come from "the SEC has it" to "we can show it". */
export type FilingStatus = 'listed' | 'ingesting' | 'ready' | 'failed'

export interface Filing {
  id: number
  accession_number: string
  form_type: string // "10-K" (annual) or "10-Q" (quarterly)
  filing_date: string // a date such as "2024-11-01"
  period_end: string | null
  source_url: string
  status: FilingStatus
}

export interface Company {
  cik: number
  name: string
  tickers: string[]
  filings: Filing[]
}

/** A company with a filing ready to read: a place to start. */
export interface ReadyCompany {
  ticker: string
  name: string
}

export interface SectionSummary {
  id: number
  position: number
  item: string // "Item 1A", or "" for a part without a number such as the cover page
  title: string
}

/** A filing with what the reader page needs around the text. */
export interface FilingDetail extends Filing {
  error: string | null // why processing failed, when status is "failed"
  company_name: string
  company_tickers: string[]
  sections: SectionSummary[]
  can_ask: boolean // false on the public site, where no model is there to write answers
}

export interface Passage {
  id: number
  position: number
  text: string // a few paragraphs, one per line
}

export interface Section extends SectionSummary {
  passages: Passage[]
}

/** A passage found for a question, with what is needed to open it in the reader. */
export interface SearchResult {
  passage_id: number
  section_id: number
  section_item: string
  section_title: string
  text: string
  excerpt: string // the few lines of `text` closest to the question, chosen by the API
  score: number // how close it is to the question: 1 is the same meaning, 0 unrelated
}

export interface SearchResponse {
  question: string
  results: SearchResult[]
}

/** A passage an answer rests on. `number` is the n of the [n] markers in the answer. */
export interface Source {
  number: number
  section_item: string
  section_title: string
  text: string
  excerpt: string // the few lines of `text` closest to the question and the answer
}

/** A source of an answer that was just written: the passage is in the filing. */
export interface Citation extends Source {
  passage_id: number
  section_id: number
}

/** A source of a saved answer, and where its words are in the filing today. */
export interface SavedCitation extends Source {
  passage_id: number | null // null when no passage has exactly these words any more
  section_id: number | null // null when the section is gone as well
}

/** A written answer to a question about one filing, with the passages it cites. */
export interface AskResponse {
  question: string
  answered: boolean // false when the filing does not answer the question
  answer: string // text with [n] markers; when not answered, a sentence saying so
  citations: Citation[]
  saved_id: number | null // its number in the reader’s history, or null when it was not saved
  sign_in_ended: boolean // true when it was asked with a sign-in that no longer works
}

/** A line of the reader’s history: a question they asked, and the report it was about. */
export interface SavedAnswerSummary {
  id: number
  question: string
  answered: boolean
  asked_at: string // a moment such as "2026-12-30T16:12:00Z"
  filing: {
    id: number
    form_type: string
    period_end: string | null
    filing_date: string
    company_name: string
    ticker: string | null
  }
}

/** A saved answer, opened. The words are those of the day it was asked. */
export interface SavedAnswer extends SavedAnswerSummary {
  answer: string
  citations: SavedCitation[]
}

/**
 * How one risk differs between two annual reports of the same company.
 * "minor" is a changed risk whose edit is tiny: under 5% of its wording and at most 40 words.
 */
export type RiskStatus = 'added' | 'removed' | 'changed' | 'minor' | 'unchanged'

/** One of the two reports in a comparison, and where its Risk Factors section is. */
export interface ComparedReport {
  filing_id: number
  period_end: string | null
  filing_date: string
  section_id: number
}

/** A risk as one report words it, with what is needed to open it in the reader. */
export interface RiskSide {
  passage_id: number
  section_id: number
  text: string // lines joined by "\n"; the first is usually the risk's heading
}

/** A run of words that stayed, left or arrived between the older and the newer wording. */
export interface RiskChange {
  op: 'same' | 'removed' | 'added'
  text: string
}

export interface ComparedRisk {
  status: RiskStatus
  heading: string
  similarity: number | null // how alike the two wordings are: 1 is word for word
  older: RiskSide | null // null for a risk that was added
  newer: RiskSide | null // null for a risk that was removed
  changes: RiskChange[] // older to newer, word by word; filled for "changed" and "minor"
  change_share: number // 0 to 1: the share of the wording added or removed; 1 for added and removed
  words_added: number // for an added risk, its whole length in words
  words_removed: number // for a removed risk, its whole length in words
}

/** The Risk Factors of two annual reports, set against each other. */
export interface RiskComparison {
  company_name: string
  company_tickers: string[]
  older: ComparedReport
  newer: ComparedReport
  summary: Record<RiskStatus, number>
  // In the order to show them: the biggest changes first, then minor edits, then unchanged.
  risks: ComparedRisk[]
}

/** One of two companies in a comparison, and the annual report it is compared by. */
export interface ComparedCompany extends ComparedReport {
  company_name: string
  company_tickers: string[]
  risks: number // how many risks its section was split into
  has_headings: boolean // false when no headings were found: every paragraph then counts as a risk
}

export interface CompanyRisk extends RiskSide {
  heading: string
}

/** A risk that both companies describe, in the words of each. */
export interface SharedRisk {
  first: CompanyRisk
  second: CompanyRisk
  score: number // how alike the two are, from 0 to 1
  shared_words: string[] // the words the match rests on, the most telling first
}

/** The Risk Factors of two companies, set against each other. */
export interface CompaniesComparison {
  first: ComparedCompany
  second: ComparedCompany
  summary: { shared: number; only_first: number; only_second: number }
  shared: SharedRisk[] // the strongest match first; a risk can be in more than one
  only_first: CompanyRisk[] // in the order of the report, like only_second
  only_second: CompanyRisk[]
}
