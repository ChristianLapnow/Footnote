// "Your watchlist" on the home page.
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { forgetSignIn, getSignIn, rememberSignIn } from '../account'
import { AppRoutes } from '../App'
import { ACCOUNTS_ON, ANN, BOB } from '../test/accounts'
import { APPLE, WATCHED } from '../test/data'
import { jsonResponse, mockApi, noContent, renderApp, requestsMade, slowly } from '../test/helpers'

const NOTE = 'Footnote looks for new reports when you open a company, so a newer one may exist.'
const EMPTY = 'You are not watching any companies yet. Open a company and press Watch.'

afterEach(() => {
  vi.useRealTimers()
})

/** A fake API with accounts on and three watched companies, plus whatever a test adds. */
function mockHomeApi(routes: Parameters<typeof mockApi>[0] = {}) {
  return mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /account': { username: 'ann', created_at: '2026-12-30T12:00:00Z' },
    'GET /companies': [{ ticker: 'MCD', name: 'MCDONALDS CORP' }],
    'GET /watchlist': WATCHED,
    ...routes,
  })
}

/** The part of the page headed "Your watchlist". */
function part() {
  return within(screen.getByRole('region', { name: 'Your watchlist' }))
}

/** Its companies, once it is there. */
async function findRows() {
  await screen.findByRole('region', { name: 'Your watchlist' })
  return part().findAllByRole('listitem')
}

function expectNoWatchlist() {
  expect(screen.queryByText(/watch/i)).not.toBeInTheDocument()
  expect(screen.queryByText('Apple Inc.')).not.toBeInTheDocument()
}

function timesAsked(fetchMock: ReturnType<typeof mockApi>) {
  return requestsMade(fetchMock).filter((request) => request === 'GET /watchlist').length
}

test('each watched company is shown with its newest report, and links to its page', async () => {
  mockHomeApi()
  rememberSignIn(ANN)
  renderApp('/')

  expect(await screen.findByRole('heading', { name: 'Your watchlist', level: 2 })).toBeVisible()
  const rows = await findRows()
  expect(rows.map((row) => row.textContent)).toEqual([
    'Acme Rockets Corp No reports yet',
    'Apple Inc. Newest report: Annual report (10-K), filed October 30, 2026',
    'United Airlines Holdings, Inc. Newest report: Quarterly report (10-Q), filed October 16, 2026',
  ])
  const links = part().getAllByRole('link')
  expect(links.map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
    ['Acme Rockets Corp', '/company/ACME'],
    ['Apple Inc.', '/company/AAPL'],
    ['United Airlines Holdings, Inc.', '/company/UAL'],
  ])
  expect(part().getByText(NOTE)).toBeInTheDocument()
  expect(part().queryByRole('status')).not.toBeInTheDocument()
})

test('the watchlist stands between the search box and the companies ready to read', async () => {
  mockHomeApi()
  rememberSignIn(ANN)
  renderApp('/')
  const ready = await screen.findByText('Ready to read now:')
  const heading = await screen.findByRole('heading', { name: 'Your watchlist' })

  const search = screen.getByRole('button', { name: 'Find filings' })
  expect(search.compareDocumentPosition(heading)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
  expect(heading.compareDocumentPosition(ready)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
})

test.each([
  ['several tickers', ['BRK/B', 'BRK.A'], '/company/BRK%2FB'],
  ['no ticker', [], null],
])('a company with %s', async (_what, tickers, address) => {
  mockHomeApi({ 'GET /watchlist': [{ ...WATCHED[1], name: 'Berkshire Hathaway Inc', tickers }] })
  rememberSignIn(ANN)
  renderApp('/')

  const row = within((await findRows())[0])
  expect(row.getByText('Berkshire Hathaway Inc')).toBeInTheDocument()
  expect(row.queryByRole('link')?.getAttribute('href') ?? null).toBe(address)
})

test('an empty watchlist says how to fill it', async () => {
  mockHomeApi({ 'GET /watchlist': [] })
  rememberSignIn(ANN)
  renderApp('/')

  expect(await screen.findByText(EMPTY)).toBeInTheDocument()
  expect(part().queryByRole('list')).not.toBeInTheDocument()
  expect(part().queryByText(NOTE)).not.toBeInTheDocument()
})

test('while the watchlist is on its way the page says so, and not that it is empty', async () => {
  const { route, answer } = slowly()
  mockHomeApi({ 'GET /watchlist': route })
  rememberSignIn(ANN)
  renderApp('/')

  expect(await screen.findByText('Loading your watchlist…')).toHaveAttribute('role', 'status')
  expect(part().queryByText(EMPTY)).not.toBeInTheDocument()

  await answer(jsonResponse(WATCHED))
  expect(screen.queryByText('Loading your watchlist…')).not.toBeInTheDocument()
  expect(part().getAllByRole('listitem')).toHaveLength(3)
})

test('a watchlist that cannot be loaded is explained, and the rest of the page works', async () => {
  const detail = 'The server is busy. Try again in a moment.'
  mockHomeApi({
    'GET /watchlist': () => jsonResponse({ detail }, 503),
    'GET /companies/AAPL': APPLE,
  })
  rememberSignIn(ANN)
  renderApp('/')

  expect(await screen.findByRole('alert')).toHaveTextContent(detail)
  expect(part().getByRole('alert')).toBeInTheDocument()
  expect(part().queryByText(EMPTY)).not.toBeInTheDocument()
  expect(part().queryByRole('status')).not.toBeInTheDocument()
  expect(await screen.findByRole('link', { name: 'MCD, MCDONALDS CORP' })).toBeInTheDocument()

  await userEvent.type(screen.getByLabelText('Ticker'), 'AAPL{Enter}')
  expect(await screen.findByRole('heading', { name: 'Apple Inc.' })).toBeInTheDocument()
})

test('a company taken off the list on its own page is gone from the home page', async () => {
  let list = WATCHED
  mockHomeApi({
    'GET /watchlist': () => jsonResponse(list),
    'GET /companies/AAPL': APPLE,
    'DELETE /watchlist/320193': () => {
      list = WATCHED.filter((company) => company.cik !== 320193)
      return noContent()
    },
  })
  rememberSignIn(ANN)
  renderApp('/')
  await userEvent.click(await screen.findByRole('link', { name: 'Apple Inc.' }))
  await userEvent.click(await screen.findByRole('button', { name: 'Stop watching' }))
  await screen.findByRole('button', { name: 'Watch' })

  await userEvent.click(screen.getByRole('link', { name: /^Footnote/ }))

  await waitFor(() => expect(part().getAllByRole('listitem')).toHaveLength(2))
  expect(part().queryByText('Apple Inc.')).not.toBeInTheDocument()
})

// ---------- Nobody signed in, or accounts off ----------

test('somebody signed out sees no watchlist, and none is asked for', async () => {
  const fetchMock = mockHomeApi()
  renderApp('/')
  await screen.findByText('Server ready')

  expectNoWatchlist()
  expect(timesAsked(fetchMock)).toBe(0)
})

test('a server with accounts off shows no watchlist, also to somebody signed in', async () => {
  const fetchMock = mockHomeApi({ 'GET /health': { ...ACCOUNTS_ON, accounts: 'off' } })
  rememberSignIn(ANN)
  renderApp('/')
  await screen.findByText('Server ready')

  expectNoWatchlist()
  expect(timesAsked(fetchMock)).toBe(0)
})

test('nothing is asked for before accounts are known to be on', async () => {
  const { route, answer } = slowly()
  const fetchMock = mockHomeApi({ 'GET /health': route })
  rememberSignIn(ANN)
  renderApp('/')
  await screen.findByText('Ready to read now:')

  expectNoWatchlist()
  expect(timesAsked(fetchMock)).toBe(0)

  await answer(jsonResponse(ACCOUNTS_ON))
  expect(await findRows()).toHaveLength(3)
})

// ---------- The reader goes, or another one comes ----------

test('the watchlist goes at once when the reader signs out', async () => {
  mockHomeApi()
  rememberSignIn(ANN)
  renderApp('/')
  await findRows()

  act(() => forgetSignIn())

  expectNoWatchlist()
})

test('the watchlist goes when the sign-in runs out while the page is open', async () => {
  vi.useFakeTimers({ now: new Date('2026-12-30T12:00:00Z'), shouldAdvanceTime: true })
  mockHomeApi()
  rememberSignIn({ ...ANN, expiresAt: '2026-12-31T12:00:00Z' })
  renderApp('/')
  await findRows()

  act(() => vi.advanceTimersByTime(24 * 60 * 60 * 1000))

  expectNoWatchlist()
})

test('a sign-in that the server has ended takes the watchlist with it', async () => {
  const refused = () => jsonResponse({ detail: 'Your sign-in has ended. Sign in again.' }, 401)
  mockHomeApi({ 'GET /watchlist': refused, 'GET /account': refused })
  rememberSignIn(ANN)
  renderApp('/')

  await waitFor(() => expect(getSignIn()).toBeNull())
  await waitFor(expectNoWatchlist)
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test('a list that arrives after the reader signed out is not shown', async () => {
  const { route, answer } = slowly()
  const fetchMock = mockHomeApi({ 'GET /watchlist': route })
  rememberSignIn(ANN)
  renderApp('/')
  await waitFor(() => expect(timesAsked(fetchMock)).toBe(1))

  act(() => forgetSignIn())
  await answer(jsonResponse(WATCHED))

  expectNoWatchlist()
})

test('the list of the reader before is gone while that of the next one is on its way', async () => {
  const bobs = slowly()
  let asked = 0
  mockHomeApi({
    'GET /watchlist': () => (++asked === 1 ? jsonResponse(WATCHED) : bobs.route()),
  })
  rememberSignIn(ANN)
  renderApp('/')
  await findRows()

  act(() => rememberSignIn({ ...BOB, username: 'ann' })) // the same name, another sign-in
  expect(part().queryByRole('listitem')).not.toBeInTheDocument()
  expect(part().getByRole('status')).toBeInTheDocument()

  await waitFor(() => expect(asked).toBe(2))
  await bobs.answer(jsonResponse([WATCHED[2]]))
  expect(part().getAllByRole('listitem')).toHaveLength(1)
})

test.each([
  ['before', [0, 1]],
  ['after', [1, 0]],
])('the list of the reader before is never shown, answered %s that of the next one', async (_when, order) => {
  const lists = [slowly(), slowly()]
  let asked = 0
  mockHomeApi({ 'GET /watchlist': () => lists[asked++].route() })
  rememberSignIn(ANN)
  renderApp('/')
  await waitFor(() => expect(asked).toBe(1))
  act(() => rememberSignIn(BOB))
  await waitFor(() => expect(asked).toBe(2))

  const answers = [jsonResponse([WATCHED[1]]), jsonResponse([WATCHED[2]])] // Ann's, then Bob's
  for (const number of order) {
    await lists[number].answer(answers[number])
    expect(screen.queryByText('Apple Inc.')).not.toBeInTheDocument()
  }

  expect(part().getByText('United Airlines Holdings, Inc.')).toBeInTheDocument()
})

test('the watchlist also loads in development, where React mounts every component twice', async () => {
  mockHomeApi()
  rememberSignIn(ANN)
  render(
    <StrictMode>
      <MemoryRouter initialEntries={['/']}>
        <AppRoutes />
      </MemoryRouter>
    </StrictMode>,
  )

  expect(await findRows()).toHaveLength(3)
})
