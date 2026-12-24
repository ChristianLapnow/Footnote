// Shapes of the JSON the API returns. They mirror backend/app/schemas.py.

export interface Health {
  status: string
  database: string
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
export interface Citation {
  number: number
  passage_id: number
  section_id: number
  section_item: string
  section_title: string
  text: string
  excerpt: string // the few lines of `text` closest to the question and the answer
}

/** A written answer to a question about one filing, with the passages it cites. */
export interface AskResponse {
  question: string
  answered: boolean // false when the filing does not answer the question
  answer: string // text with [n] markers; when not answered, a sentence saying so
  citations: Citation[]
}
