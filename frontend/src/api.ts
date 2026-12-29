// Every call to the backend goes through this file, so the rest of the app
// never builds URLs or parses responses itself.

import type {
  AskResponse,
  Company,
  Filing,
  FilingDetail,
  Health,
  ReadyCompany,
  SearchResponse,
  Section,
} from './types'

// Set at build time. Vite only exposes variables whose names start with VITE_.
const API_URL: string = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

/** An error response from the API, with its HTTP status and a readable message. */
export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, init)
  if (!response.ok) {
    // FastAPI puts the human-readable reason in a "detail" field.
    const body: { detail?: unknown } | null = await response.json().catch(() => null)
    const message =
      typeof body?.detail === 'string'
        ? body.detail
        : `The server returned an error (${response.status}).`
    throw new ApiError(message, response.status)
  }
  return (await response.json()) as T
}

/** The sentence to show when a request fails. */
export function errorMessage(error: unknown): string {
  // The API answered with an error: it wrote the explanation itself.
  if (error instanceof ApiError) return error.message
  // Anything else means no answer arrived at all.
  return 'Can’t reach the server. Check your connection and try again.'
}

export function getHealth(): Promise<Health> {
  return request<Health>('/health')
}

/** Companies with a filing ready to read, in ticker order. */
export function getReadyCompanies(): Promise<ReadyCompany[]> {
  return request<ReadyCompany[]>('/companies')
}

/** Look up a company by ticker, with its recent annual and quarterly reports. */
export function getCompany(ticker: string): Promise<Company> {
  return request<Company>(`/companies/${encodeURIComponent(ticker)}`)
}

/** A filing's details, its status, and (once it is ready) the list of its sections. */
export function getFiling(filingId: number): Promise<FilingDetail> {
  return request<FilingDetail>(`/filings/${filingId}`)
}

/** Ask the API to fetch and process a filing. It answers at once and works in the background. */
export function startIngest(filingId: number): Promise<Filing> {
  return request<Filing>(`/filings/${filingId}/ingest`, { method: 'POST' })
}

/** The text of one section of a filing. */
export function getSection(filingId: number, sectionId: number): Promise<Section> {
  return request<Section>(`/filings/${filingId}/sections/${sectionId}`)
}

/** The passages of a filing closest in meaning to a question, closest first. */
export function searchFiling(filingId: number, question: string): Promise<SearchResponse> {
  return request<SearchResponse>(`/filings/${filingId}/search?q=${encodeURIComponent(question)}`)
}

/**
 * A written answer to a question about one filing, with the passages it cites.
 *
 * A model writes the answer, which can take half a minute. The question goes
 * in the body: it is the reader's own words, and addresses get logged.
 */
export function askFiling(filingId: number, question: string): Promise<AskResponse> {
  return request<AskResponse>(`/filings/${filingId}/ask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question }),
  })
}

// ---------- Comparing Risk Factors between two annual reports ----------

import type { RiskComparison } from './types'

/**
 * The Risk Factors of two annual reports of one company, set against each other.
 *
 * The API works it out in code, with no model, so it is quick and costs nothing.
 * It answers with the earlier report as `older` whichever way round the ids are sent.
 */
export function compareRiskFactors(olderId: number, newerId: number): Promise<RiskComparison> {
  return request<RiskComparison>(`/compare/risk-factors?older=${olderId}&newer=${newerId}`)
}

import type { CompaniesComparison } from './types'

/** Which risks the annual reports of two companies both describe, and which only one of them does. */
export function compareCompanies(firstId: number, secondId: number): Promise<CompaniesComparison> {
  return request<CompaniesComparison>(
    `/compare/risk-factors/companies?first=${firstId}&second=${secondId}`,
  )
}
