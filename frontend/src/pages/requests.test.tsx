// Accounts are extra: reading, asking and comparing must work as they did without them.

import { act, screen, waitFor } from '@testing-library/react'
import { expect, test } from 'vitest'
import { rememberSignIn } from '../account'
import { ACCOUNTS_ON, ANN } from '../test/accounts'
import { APPLE, BUSINESS, READY_FILING, UNITED } from '../test/data'
import { mockApi, renderApp, requestsMade } from '../test/helpers'
import type { Health } from '../types'

/** Each page from before accounts, and every request it makes when it opens. */
const PAGES: [path: string, requests: string[]][] = [
  ['/', ['GET /companies', 'GET /health']],
  ['/company/AAPL', ['GET /companies/AAPL', 'GET /health']],
  ['/company/UAL/compare', ['GET /companies/UAL', 'GET /health']],
  ['/company/UAL/compare-companies', ['GET /companies/UAL', 'GET /health']],
  ['/filings/7', ['GET /filings/7', 'GET /filings/7/sections/12', 'GET /health']],
  ['/no/such/page', ['GET /health']],
]

/** The pages that show something about the reader's watchlist. */
const PAGES_WITH_WATCHLIST = ['/', '/company/AAPL']

function mockEveryPage(health: Health) {
  return mockApi({
    'GET /health': health,
    'GET /account': { username: 'ann', created_at: '2026-12-30T12:00:00Z' },
    'GET /watchlist': [],
    'GET /companies': [],
    'GET /companies/AAPL': APPLE,
    'GET /companies/UAL': UNITED,
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
  })
}

/** The page asks for all of this, and goes on to ask for nothing more. */
async function expectRequests(fetchMock: ReturnType<typeof mockApi>, requests: string[]) {
  await screen.findByText('Server ready')
  await waitFor(() => expect(requestsMade(fetchMock).toSorted()).toEqual(requests))
  await act(() => new Promise((resolve) => setTimeout(resolve, 50))) // time for one request more
  expect(requestsMade(fetchMock).toSorted()).toEqual(requests)
}

test.each(PAGES)('%s makes the same requests as before accounts', async (path, requests) => {
  const fetchMock = mockEveryPage(ACCOUNTS_ON)
  renderApp(path)

  await expectRequests(fetchMock, requests)
})

test.each(PAGES)('%s asks for what is private with the token, and for the rest without', async (path, requests) => {
  rememberSignIn(ANN)
  const fetchMock = mockEveryPage(ACCOUNTS_ON)
  renderApp(path)

  // Whether the sign-in still counts, because the name is shown at the top of every page.
  const own = ['GET /account']
  if (PAGES_WITH_WATCHLIST.includes(path)) own.push('GET /watchlist')
  await expectRequests(fetchMock, [...own, ...requests].toSorted())
  const made = requestsMade(fetchMock)
  const others = fetchMock.mock.calls.filter((_call, number) => !own.includes(made[number]))
  expect(others).toHaveLength(requests.length)
  expect(JSON.stringify(others)).not.toContain(ANN.token)
})

test.each(PAGES)('%s asks nothing more where accounts are off', async (path, requests) => {
  rememberSignIn(ANN)
  const fetchMock = mockEveryPage({ ...ACCOUNTS_ON, accounts: 'off' })
  renderApp(path)

  await expectRequests(fetchMock, requests)
})
