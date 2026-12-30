// Accounts are extra: reading, asking and comparing must work as they did without them.

import { screen, waitFor } from '@testing-library/react'
import { expect, test } from 'vitest'
import { rememberSignIn } from '../account'
import { ANN } from '../test/accounts'
import { APPLE, BUSINESS, READY_FILING, UNITED } from '../test/data'
import { mockApi, renderApp, requestsMade } from '../test/helpers'

/** Each page from before accounts, and every request it makes when it opens. */
const PAGES: [path: string, requests: string[]][] = [
  ['/', ['GET /companies', 'GET /health']],
  ['/company/AAPL', ['GET /companies/AAPL', 'GET /health']],
  ['/company/UAL/compare', ['GET /companies/UAL', 'GET /health']],
  ['/company/UAL/compare-companies', ['GET /companies/UAL', 'GET /health']],
  ['/filings/7', ['GET /filings/7', 'GET /filings/7/sections/12', 'GET /health']],
  ['/no/such/page', ['GET /health']],
]

function mockEveryPage() {
  return mockApi({
    'GET /companies': [],
    'GET /companies/AAPL': APPLE,
    'GET /companies/UAL': UNITED,
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
  })
}

test.each(PAGES)('%s makes the same requests as before accounts', async (path, requests) => {
  const fetchMock = mockEveryPage()
  renderApp(path)

  await screen.findByText('Server ready')
  await waitFor(() => expect(requestsMade(fetchMock).toSorted()).toEqual(requests))
})

test.each(PAGES)('%s makes no other request for somebody signed in', async (path, requests) => {
  rememberSignIn(ANN)
  const fetchMock = mockEveryPage()
  renderApp(path)

  await screen.findByText('Server ready')
  await waitFor(() => expect(requestsMade(fetchMock).toSorted()).toEqual(requests))
  expect(JSON.stringify(fetchMock.mock.calls)).not.toContain(ANN.token)
})
