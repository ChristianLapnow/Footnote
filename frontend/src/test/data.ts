// Example API responses shared by the page tests.

import type {
  AskResponse,
  Company,
  FilingDetail,
  SavedAnswer,
  SavedAnswerSummary,
  SearchResponse,
  Section,
  WatchedCompany,
} from '../types'

export const APPLE: Company = {
  cik: 320193,
  name: 'Apple Inc.',
  tickers: ['AAPL'],
  filings: [
    {
      id: 8,
      accession_number: '0000320193-25-000008',
      form_type: '10-Q',
      filing_date: '2025-01-31',
      period_end: '2024-12-28',
      source_url: 'https://www.sec.gov/Archives/edgar/data/320193/000032019325000008/q.htm',
      status: 'listed',
    },
    {
      id: 7,
      accession_number: '0000320193-24-000123',
      form_type: '10-K',
      filing_date: '2024-11-01',
      period_end: '2024-09-28',
      source_url: 'https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/k.htm',
      status: 'ready',
    },
  ],
}

export const READY_FILING: FilingDetail = {
  ...APPLE.filings[1],
  error: null,
  company_name: 'Apple Inc.',
  company_tickers: ['AAPL'],
  sections: [
    { id: 11, position: 0, item: '', title: 'Cover page' },
    { id: 12, position: 1, item: 'Item 1', title: 'Business' },
    { id: 13, position: 2, item: 'Item 1A', title: 'Risk Factors' },
  ],
  can_ask: true,
}

export const LISTED_FILING: FilingDetail = { ...READY_FILING, status: 'listed', sections: [] }
export const INGESTING_FILING: FilingDetail = { ...LISTED_FILING, status: 'ingesting' }
export const FAILED_FILING: FilingDetail = {
  ...LISTED_FILING,
  status: 'failed',
  error: 'The filing could not be downloaded from the SEC.',
}

export const BUSINESS: Section = {
  ...READY_FILING.sections[1],
  passages: [
    { id: 101, position: 0, text: 'The Company designs phones.\nIt also sells services.' },
    { id: 102, position: 1, text: 'Fiscal 2024 | Fiscal 2023\nProducts | 294,866 | 298,085' },
  ],
}

export const RISK_FACTORS: Section = {
  ...READY_FILING.sections[2],
  passages: [{ id: 103, position: 0, text: 'Demand for phones may fall.' }],
}

/** What the API finds for "Will demand fall?": one passage in each of two sections. */
export const FOUND_PASSAGES: SearchResponse = {
  question: 'Will demand fall?',
  results: [
    {
      passage_id: 103,
      section_id: 13,
      section_item: 'Item 1A',
      section_title: 'Risk Factors',
      text: 'Demand for phones may fall.',
      excerpt: 'Demand for phones may fall.',
      score: 0.71,
    },
    {
      passage_id: 101,
      section_id: 12,
      section_item: 'Item 1',
      section_title: 'Business',
      text: 'The Company designs phones.\nIt also sells services.',
      excerpt: '…It also sells services.',
      score: 0.42,
    },
  ],
}

/** A written answer to "Will demand fall?". Its last marker, [3], has no citation behind it. */
export const ANSWER: AskResponse = {
  question: 'Will demand fall?',
  answered: true,
  answer: 'Demand for phones may fall [1]. Services are sold as well [2]. Nothing says when [3].',
  citations: [
    {
      number: 1,
      passage_id: 103,
      section_id: 13,
      section_item: 'Item 1A',
      section_title: 'Risk Factors',
      text: 'Demand for phones may fall.',
      excerpt: 'Demand for phones may fall.',
    },
    {
      number: 2,
      passage_id: 101,
      section_id: 12,
      section_item: 'Item 1',
      section_title: 'Business',
      text: 'The Company designs phones.\nIt also sells services.',
      excerpt: '…It also sells services.',
    },
  ],
  saved_id: null,
  sign_in_ended: false,
}

/** What the API sends when the filing does not answer the question. */
export const NO_ANSWER: AskResponse = {
  question: 'Will demand fall?',
  answered: false,
  answer: 'This filing does not appear to answer that question.',
  citations: [],
  saved_id: null,
  sign_in_ended: false,
}

// ---------- Comparing Risk Factors between two annual reports ----------

import type { RiskComparison } from '../types'

function unitedReport(id: number, year: number, status: Company['filings'][number]['status']) {
  return {
    id,
    accession_number: `0000100517-${year + 1}-0000${id}`,
    form_type: '10-K',
    filing_date: `${year + 1}-02-15`,
    period_end: `${year}-12-31`,
    source_url: `https://www.sec.gov/Archives/edgar/data/100517/${id}/k.htm`,
    status,
  }
}

/** A company with three annual reports. The middle one, 2024, has never been opened. */
export const UNITED: Company = {
  cik: 100517,
  name: 'United Airlines Holdings, Inc.',
  tickers: ['UAL'],
  filings: [
    unitedReport(49, 2025, 'ready'),
    { ...unitedReport(50, 2025, 'listed'), form_type: '10-Q', period_end: '2025-09-30' },
    unitedReport(53, 2024, 'listed'),
    unitedReport(57, 2023, 'ready'),
  ],
}

/**
 * United's 2023 and 2025 Risk Factors: one risk of each kind, in the order the
 * API sends them (biggest change first, then the minor edit, then unchanged).
 * The removed risk comes before the added one on purpose: sorting by kind or
 * by heading would swap them, so a page that re-sorts is caught.
 */
export const RISK_COMPARISON: RiskComparison = {
  company_name: 'United Airlines Holdings, Inc.',
  company_tickers: ['UAL'],
  older: { filing_id: 57, period_end: '2023-12-31', filing_date: '2024-02-15', section_id: 567 },
  newer: { filing_id: 49, period_end: '2025-12-31', filing_date: '2026-02-15', section_id: 296 },
  summary: { added: 1, removed: 1, changed: 1, minor: 1, unchanged: 1 },
  risks: [
    {
      status: 'removed',
      heading: 'The pandemic reduced demand.',
      similarity: null,
      older: { passage_id: 9010, section_id: 567, text: 'COVID-19 cut demand for travel.' },
      newer: null,
      changes: [],
      change_share: 1,
      words_added: 0,
      words_removed: 5,
    },
    {
      status: 'added',
      heading: 'Artificial intelligence brings new risks.',
      similarity: null,
      older: null,
      newer: { passage_id: 3700, section_id: 296, text: 'Use of AI tools could cause harm.' },
      changes: [],
      change_share: 1,
      words_added: 7,
      words_removed: 0,
    },
    {
      status: 'changed',
      heading: 'Fuel prices affect results.',
      similarity: 0.83,
      older: { passage_id: 9001, section_id: 567, text: 'Fuel prices may hurt results.' },
      newer: { passage_id: 3692, section_id: 296, text: 'Fuel prices will hurt results.' },
      changes: [
        { op: 'same', text: 'Fuel prices ' },
        { op: 'removed', text: 'may ' },
        { op: 'added', text: 'will ' },
        { op: 'same', text: 'hurt results.' },
      ],
      change_share: 0.333,
      words_added: 1,
      words_removed: 1,
    },
    {
      // The share is made up, as if the risk ran to pages: what matters is that it is under 1%.
      status: 'minor',
      heading: 'Weather can disrupt flights.',
      similarity: 0.99,
      older: { passage_id: 9030, section_id: 567, text: 'Storms may delay many flights.' },
      newer: { passage_id: 3720, section_id: 296, text: 'Storms may delay flights.' },
      changes: [
        { op: 'same', text: 'Storms may delay ' },
        { op: 'removed', text: 'many ' },
        { op: 'same', text: 'flights.' },
      ],
      change_share: 0.004,
      words_added: 0,
      words_removed: 1,
    },
    {
      status: 'unchanged',
      heading: 'Labor disputes could disrupt operations.',
      similarity: 1,
      older: { passage_id: 9020, section_id: 567, text: 'Unions represent most employees.' },
      newer: { passage_id: 3710, section_id: 296, text: 'Unions represent most employees.' },
      changes: [],
      change_share: 0,
      words_added: 0,
      words_removed: 0,
    },
  ],
}

/** Two reports whose Risk Factors read the same, word for word. */
export const IDENTICAL_COMPARISON: RiskComparison = {
  ...RISK_COMPARISON,
  summary: { added: 0, removed: 0, changed: 0, minor: 0, unchanged: 1 },
  risks: RISK_COMPARISON.risks.filter((risk) => risk.status === 'unchanged'),
}

// ---------- Comparing the Risk Factors of two companies ----------

import type { CompaniesComparison } from '../types'

/** Another company: its 2025 report is processed, its 2024 one has never been opened. */
export const NIKE: Company = {
  cik: 320187,
  name: 'Nike, Inc.',
  tickers: ['NKE'],
  filings: [unitedReport(72, 2024, 'listed'), unitedReport(71, 2025, 'ready')],
}

/** Nike's one risk about computers, which two of United's risks match. */
const NIKE_TECHNOLOGY = {
  heading: 'We rely on information technology.',
  text: 'We rely on information technology.\nHackers attack our stores.',
  passage_id: 7101,
  section_id: 710,
}

/** United against Nike: two matches, and a risk that only one of them describes for each. */
export const COMPANIES_COMPARISON: CompaniesComparison = {
  first: {
    company_name: 'United Airlines Holdings, Inc.',
    company_tickers: ['UAL'],
    filing_id: 49,
    period_end: '2025-12-31',
    filing_date: '2026-02-15',
    section_id: 296,
    risks: 3,
    has_headings: true,
  },
  second: {
    company_name: 'Nike, Inc.',
    company_tickers: ['NKE'],
    filing_id: 71,
    period_end: '2025-12-31',
    filing_date: '2026-02-15',
    section_id: 710,
    risks: 2,
    has_headings: true,
  },
  summary: { shared: 2, only_first: 1, only_second: 1 },
  shared: [
    {
      first: {
        heading: 'A data breach could harm us.',
        text: 'A data breach could harm us.\nHackers want the records of our travelers.',
        passage_id: 3701,
        section_id: 296,
      },
      second: NIKE_TECHNOLOGY,
      score: 0.41,
      shared_words: ['hacker', 'breach'],
    },
    {
      first: {
        heading: 'Our systems could fail.',
        text: 'Our systems could fail.\nAn outage would ground our flights.',
        passage_id: 3702,
        section_id: 296,
      },
      second: NIKE_TECHNOLOGY,
      score: 0.2,
      shared_words: ['outage'],
    },
  ],
  only_first: [
    {
      heading: 'Fuel prices affect results.',
      text: 'Fuel prices affect results.\nJet fuel is our second largest cost.',
      passage_id: 3703,
      section_id: 296,
    },
  ],
  only_second: [
    {
      heading: 'Tastes in shoes change.',
      text: 'Tastes in shoes change.\nA shoe nobody wants ends up in an outlet.',
      passage_id: 7102,
      section_id: 710,
    },
  ],
}

/** A watchlist, in the order the API sends it: by name. The first company has no reports yet. */
export const WATCHED: WatchedCompany[] = [
  {
    cik: 2000001,
    name: 'Acme Rockets Corp',
    tickers: ['ACME'],
    latest_filing: null,
    added_at: '2026-12-30T13:00:00Z',
  },
  {
    cik: 320193,
    name: 'Apple Inc.',
    tickers: ['AAPL'],
    latest_filing: { form_type: '10-K', filing_date: '2026-10-30' },
    added_at: '2026-12-30T12:00:00Z',
  },
  {
    cik: 100517,
    name: 'United Airlines Holdings, Inc.',
    tickers: ['UAL'],
    latest_filing: { form_type: '10-Q', filing_date: '2026-10-16' },
    added_at: '2026-12-30T11:00:00Z',
  },
]

/** Two answers Ann saved, in the order the API sends them: newest first. */
export const SAVED_ANSWERS: SavedAnswerSummary[] = [
  {
    id: 12,
    question: 'Will demand fall?',
    answered: true,
    asked_at: '2026-12-30T12:00:00Z',
    filing: {
      id: 7,
      form_type: '10-K',
      period_end: '2024-09-28',
      filing_date: '2024-11-01',
      company_name: 'Apple Inc.',
      ticker: 'AAPL',
    },
  },
  {
    id: 11,
    question: 'Who is the auditor?',
    answered: false,
    asked_at: '2026-12-29T12:00:00Z',
    filing: {
      id: 50,
      form_type: '10-Q',
      period_end: '2025-09-30',
      filing_date: '2025-10-16',
      company_name: 'United Airlines Holdings, Inc.',
      ticker: 'UAL',
    },
  },
]

/** The first of them, opened: one source for each way a link can turn out, and a [9] without any. */
export const SAVED_ANSWER: SavedAnswer = {
  ...SAVED_ANSWERS[0],
  answer: 'Demand may fall [1]. Services are sold [2].\nShops may close [3]. Nothing says when [9].',
  citations: [
    {
      number: 1,
      section_item: 'Item 1A',
      section_title: 'Risk Factors',
      text: 'Demand for phones may fall.',
      excerpt: 'Demand for phones may fall.',
      section_id: 13,
      passage_id: 103,
    },
    {
      number: 2,
      section_item: 'Item 1',
      section_title: 'Business',
      text: 'The Company designs phones.\nIt also sells services.',
      excerpt: '…It also sells services.',
      section_id: 12,
      passage_id: null,
    },
    {
      number: 3,
      section_item: 'Item 2',
      section_title: 'Properties',
      text: 'Shops are rented.',
      excerpt: 'Shops are rented.',
      section_id: null,
      passage_id: null,
    },
  ],
}
