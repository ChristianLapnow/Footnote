// The title of the browser tab, page by page.
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Link } from 'react-router'
import { beforeEach, expect, test } from 'vitest'
import { AppRoutes } from '../App'
import { rememberSignIn } from '../account'
import { ACCOUNTS_ON, ANN } from '../test/accounts'
import {
  APPLE,
  BUSINESS,
  LISTED_FILING,
  NIKE,
  READY_FILING,
  SAVED_ANSWER,
  SAVED_ANSWERS,
  UNITED,
} from '../test/data'
import { jsonResponse, mockApi, renderApp, renderAt } from '../test/helpers'

const API = {
  'GET /health': ACCOUNTS_ON,
  'GET /companies/ready': [],
  'GET /companies/AAPL': APPLE,
  'GET /companies/UAL': UNITED,
  'GET /companies/NKE': NIKE,
  'GET /filings/7': READY_FILING,
  'GET /sections/11': { ...BUSINESS, id: 11 },
}

// index.html has a title of its own, for the moment before a page is drawn. It stays in the
// document, and the browser shows the first title it finds, so it has to be here as well.
beforeEach(() => {
  document.head.innerHTML = '<title>Footnote</title>'
})

test.each([
  ['/', 'Footnote'],
  ['/company/AAPL', 'Apple Inc. - Footnote'],
  ['/filings/7', 'Apple Inc., Annual report (10-K), Year ended September 28, 2024 - Footnote'],
  ['/company/UAL/compare', 'Compare Risk Factors: United Airlines Holdings, Inc. - Footnote'],
  [
    '/company/UAL/compare-companies',
    'Compare Risk Factors: United Airlines Holdings, Inc. - Footnote',
  ],
  [
    '/company/UAL/compare-companies?with=NKE',
    'Compare Risk Factors: United Airlines Holdings, Inc. and Nike, Inc. - Footnote',
  ],
  ['/sign-in', 'Sign in - Footnote'],
  ['/sign-up', 'Create an account - Footnote'],
  ['/account', 'Your account - Footnote'],
  ['/history', 'Your saved answers - Footnote'],
  ['/history/12', 'Saved answer - Footnote'],
  ['/nothing/here', 'Page not found - Footnote'],
])('%s is titled "%s"', async (path, title) => {
  mockApi(API)
  renderApp(path)

  await waitFor(() => expect(document.title).toBe(title))
  await screen.findByRole('heading', { level: 1 })
  expect(document.title).toBe(title) // the page is there, and the title is still the same
})

test('a filing without an end date is titled without one', async () => {
  mockApi({ ...API, 'GET /filings/7': { ...READY_FILING, period_end: null } })
  renderApp('/filings/7')

  await waitFor(() =>
    expect(document.title).toBe('Apple Inc., Annual report (10-K) - Footnote'),
  )
})

test('a filing that is still being processed has its title already', async () => {
  mockApi({
    ...API,
    'GET /filings/7': LISTED_FILING,
    'POST /filings/7/ingest': () => new Promise<Response>(() => {}),
  })
  renderApp('/filings/7')

  await waitFor(() => expect(document.title).toMatch(/^Apple Inc\., Annual report/))
})

test.each([
  ['/account', 'Signed in as', 'Your account - Footnote'],
  ['/sign-in', 'You are already signed in as', 'Sign in - Footnote'],
  // The browser keeps the title in its own history, so the question itself is not in it.
  ['/history', 'Will demand fall?', 'Your saved answers - Footnote'],
  ['/history/12', 'Will demand fall?', 'Saved answer: Apple Inc. - Footnote'],
])('%s is titled for somebody who is signed in: "%s", "%s"', async (path, text, title) => {
  rememberSignIn(ANN)
  mockApi({
    ...API,
    'GET /account': { username: 'ann', created_at: '2026-12-30T12:00:00Z' },
    'GET /history': SAVED_ANSWERS,
    'GET /history/12': SAVED_ANSWER,
  })
  renderApp(path)

  await screen.findByText(text, { exact: false })
  expect(document.title).toBe(title)
})

test('while a page loads, and when it cannot be shown, the title is not that of the page before', async () => {
  const user = userEvent.setup()
  let answer: (response: Response) => void = () => {}
  mockApi({
    ...API,
    'GET /companies/UAL': () => new Promise<Response>((resolve) => (answer = resolve)),
  })
  renderAt(
    '/company/AAPL',
    <>
      <AppRoutes />
      <Link to="/company/UAL">Go to UAL</Link>
    </>,
  )
  await waitFor(() => expect(document.title).toBe('Apple Inc. - Footnote'))

  await user.click(screen.getByRole('link', { name: 'Go to UAL' }))
  expect(document.title).toBe('Footnote')

  await act(async () => answer(jsonResponse({ detail: 'No company has this ticker.' }, 404)))
  expect(screen.getByRole('alert')).toHaveTextContent('No company has this ticker.')
  expect(document.title).toBe('Footnote')
})

test('the title follows the reader from page to page and back', async () => {
  const user = userEvent.setup()
  mockApi(API)
  renderApp('/company/UAL')
  await waitFor(() => expect(document.title).toBe('United Airlines Holdings, Inc. - Footnote'))

  await user.click(screen.getByRole('link', { name: 'Compare Risk Factors between years' }))
  await waitFor(() => expect(document.title).toMatch(/^Compare Risk Factors: United/))

  await user.click(screen.getByRole('link', { name: 'United Airlines Holdings, Inc.' }))
  await waitFor(() => expect(document.title).toBe('United Airlines Holdings, Inc. - Footnote'))

  await user.click(screen.getByRole('link', { name: /^Footnote/ }))
  await waitFor(() => expect(document.title).toBe('Footnote'))
  expect(document.head.querySelectorAll('title')).toHaveLength(1) // nothing is left behind
})
