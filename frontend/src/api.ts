// Every call to the backend goes through this file, so the rest of the app
// never builds URLs or parses responses itself.

import {
  forgetSignIn,
  forgetSignInWith,
  getSignIn,
  ignoreEarlierForms,
  SIGN_IN_ENDED,
} from './account'
import type {
  Account,
  AskResponse,
  Company,
  Filing,
  FilingDetail,
  Health,
  NewSession,
  ReadyCompany,
  SearchResponse,
  Section,
  WatchedCompany,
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

/**
 * The sign-in the reader still had on this page is over, so the page has to say so.
 * A refusal that arrives after they signed out themselves is a plain ApiError.
 */
export class SignInEnded extends ApiError {
  constructor() {
    super(SIGN_IN_ENDED, 401)
    this.name = 'SignInEnded'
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
  // 204 means "done, nothing to say": there is no JSON to read.
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

/** What a POST needs to send `body` as JSON. */
function post(body: object): RequestInit {
  return {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }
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
  return request<AskResponse>(`/filings/${filingId}/ask`, post({ question }))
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

// ---------- Accounts ----------

/**
 * A request only a signed-in reader can make. It carries the token, which no
 * other request does: a route that does not need it should never see it.
 */
async function privateRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const current = getSignIn()
  if (current === null) throw new SignInEnded() // the answer is known already
  const headers = new Headers(init?.headers)
  headers.set('Authorization', `Bearer ${current.token}`)
  try {
    return await request<T>(path, { ...init, headers })
  } catch (error) {
    // 401 means this token no longer works, so the page must not go on claiming it does.
    if (error instanceof ApiError && error.status === 401 && forgetSignInWith(current.token)) {
      throw new SignInEnded()
    }
    throw error
  }
}

/** Create an account. It signs the reader in as well. */
export function signUp(username: string, password: string): Promise<NewSession> {
  return request<NewSession>('/account', post({ username, password }))
}

export function signIn(username: string, password: string): Promise<NewSession> {
  return request<NewSession>('/session', post({ username, password }))
}

/**
 * Forget the token here and have the server end it. It fails only when the
 * server did not confirm; the page is signed out either way.
 */
export async function signOut(): Promise<void> {
  ignoreEarlierForms()
  const ended = privateRequest<void>('/session', { method: 'DELETE' })
  // The request has the token by now. A sleeping server can take half a minute
  // to answer, and the reader should not stay signed in for that long.
  forgetSignIn()
  try {
    await ended
  } catch (error) {
    // 401: the server had ended it already, which is what was asked for.
    if (!(error instanceof ApiError && error.status === 401)) throw error
  }
}

/** The account the token belongs to. */
export function getAccount(): Promise<Account> {
  return privateRequest<Account>('/account')
}

/** Change the password. The server ends every other sign-in of this account; this one stays. */
export function changePassword(password: string, newPassword: string): Promise<void> {
  ignoreEarlierForms()
  return privateRequest<void>('/account/password', post({ password, new_password: newPassword }))
}

/** Delete the account and everything in it. The password is asked for because it is for good. */
export function deleteAccount(password: string): Promise<void> {
  ignoreEarlierForms()
  return privateRequest<void>('/account/delete', post({ password }))
}

// ---------- The watchlist of whoever is signed in ----------

/** The companies the reader watches, by name. The server looks in its own database, not at the SEC. */
export function getWatchlist(): Promise<WatchedCompany[]> {
  return privateRequest<WatchedCompany[]>('/watchlist')
}

/** Put a company on the watchlist. It succeeds too when it was there already. */
export function watchCompany(cik: number): Promise<void> {
  return privateRequest<void>(`/watchlist/${cik}`, { method: 'PUT' })
}

/** Take a company off the watchlist. It succeeds too when another tab took it off already. */
export function unwatchCompany(cik: number): Promise<void> {
  return privateRequest<void>(`/watchlist/${cik}`, { method: 'DELETE' })
}
