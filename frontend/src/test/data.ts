// Example API responses shared by the page tests.

import type { AskResponse, Company, FilingDetail, SearchResponse, Section } from '../types'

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
}

/** What the API sends when the filing does not answer the question. */
export const NO_ANSWER: AskResponse = {
  question: 'Will demand fall?',
  answered: false,
  answer: 'This filing does not appear to answer that question.',
  citations: [],
}
