// "Watch" and "Stop watching" on the page of a company, and what is there without a sign-in.
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode } from 'react'
import { Link, MemoryRouter } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { forgetSignIn, getSignIn, rememberSignIn } from '../account'
import { AppRoutes } from '../App'
import { ACCOUNTS_ON, ANN, ANNS_SESSION, BOB } from '../test/accounts'
import { APPLE, UNITED, WATCHED } from '../test/data'
import {
  jsonResponse,
  mockApi,
  noContent,
  renderApp,
  renderAt,
  requestsMade,
  slowly,
} from '../test/helpers'

const ENDED = 'Your sign-in has ended. Sign in again.'
const SIGN_IN_TO_WATCH = 'Sign in to watch this company'
const APPLE_ONLY = WATCHED.filter((company) => company.name === 'Apple Inc.')

const refused = () => jsonResponse({ detail: ENDED }, 401)

afterEach(() => {
  vi.useRealTimers()
})

/** A fake API with accounts on, two companies and an empty watchlist, plus whatever a test adds. */
function mockWatchApi(routes: Parameters<typeof mockApi>[0] = {}) {
  return mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /account': { username: 'ann', created_at: '2026-12-30T12:00:00Z' },
    'GET /companies/AAPL': APPLE,
    'GET /companies/UAL': UNITED,
    'GET /watchlist': [],
    'PUT /watchlist/320193': noContent,
    'DELETE /watchlist/320193': noContent,
    ...routes,
  })
}

function main() {
  return within(screen.getByRole('main'))
}

function button() {
  return main().queryByRole('button', { name: /watch/i })
}

/** What was asked of the API about the watchlist. */
function watchlistRequests(fetchMock: ReturnType<typeof mockApi>) {
  return requestsMade(fetchMock).filter((request) => request.includes('/watchlist'))
}

/** No button, no link and no sentence that has to do with watching. */
function expectNothingAboutWatching() {
  expect(main().queryByText(/watch|sign-in|sign in/i)).not.toBeInTheDocument()
}

test('there is no button until the server has said whether the company is watched', async () => {
  const { route, answer } = slowly()
  mockWatchApi({ 'GET /watchlist': route })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')
  await main().findByRole('heading', { name: 'Apple Inc.' })
  await screen.findByText('Server ready')

  expectNothingAboutWatching()

  await answer(jsonResponse([]))
  expect(button()).toHaveAccessibleName('Watch')
})

test('the button says what the server has confirmed, not what was asked of it', async () => {
  const adding = slowly()
  const removing = slowly()
  const fetchMock = mockWatchApi({
    'PUT /watchlist/320193': adding.route,
    'DELETE /watchlist/320193': removing.route,
  })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')

  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))
  expect(button()).toHaveAccessibleName('Watch')
  expect(main().getByRole('status')).toHaveTextContent('Adding…')

  await adding.answer(noContent())
  expect(button()).toHaveAccessibleName('Stop watching')
  expect(button()).not.toHaveAttribute('aria-disabled')
  expect(main().queryByRole('status')).not.toBeInTheDocument()

  await userEvent.click(button()!)
  expect(button()).toHaveAccessibleName('Stop watching')
  expect(main().getByRole('status')).toHaveTextContent('Removing…')

  await removing.answer(noContent())
  expect(button()).toHaveAccessibleName('Watch')
  expect(watchlistRequests(fetchMock)).toEqual([
    'GET /watchlist',
    'PUT /watchlist/320193',
    'DELETE /watchlist/320193',
  ])
})

test('a slow server gets one request, however often the reader presses', async () => {
  const { route, answer } = slowly()
  const fetchMock = mockWatchApi({ 'PUT /watchlist/320193': route })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')
  const watch = await main().findByRole('button', { name: 'Watch' })

  await userEvent.dblClick(watch)
  await userEvent.keyboard('{Enter}')
  await userEvent.keyboard(' ')

  expect(watchlistRequests(fetchMock)).toEqual(['GET /watchlist', 'PUT /watchlist/320193'])
  expect(watch).toHaveAttribute('aria-disabled', 'true')
  expect(watch).toHaveFocus() // the keyboard keeps its place while it waits

  await answer(noContent())
  expect(button()).toHaveFocus() // and after it
})

test('the button works with the keyboard alone', async () => {
  mockWatchApi()
  rememberSignIn(ANN)
  renderApp('/company/AAPL')
  const watch = await main().findByRole('button', { name: 'Watch' })

  while (document.activeElement !== watch) await userEvent.tab()
  await userEvent.keyboard('{Enter}')

  expect(await main().findByRole('button', { name: 'Stop watching' })).toHaveFocus()
})

test.each([
  ['the same company under another name and ticker', 320193, 'Stop watching'],
  ['another company with the same name and ticker', 1, 'Watch'],
])('a watchlist with %s', async (_what, cik, name) => {
  const listed = cik === 320193 ? { name: 'Apple Computer', tickers: ['APPL'] } : {}
  mockWatchApi({ 'GET /watchlist': [{ ...APPLE_ONLY[0], cik, ...listed }] })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')

  await waitFor(() => expect(button()).toHaveAccessibleName(name))
})

test('a company that another tab took off the list already can be taken off here too', async () => {
  // The API answers 204 whether or not the company was there.
  mockWatchApi({ 'GET /watchlist': APPLE_ONLY })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')

  await userEvent.click(await main().findByRole('button', { name: 'Stop watching' }))

  expect(await main().findByRole('button', { name: 'Watch' })).toBeInTheDocument()
  expect(main().queryByRole('alert')).not.toBeInTheDocument()
})

test.each([
  [404, 'Footnote does not know this company.'],
  [409, 'You can watch at most 50 companies. Stop watching one to add another.'],
  [503, 'The server is busy. Try again in a moment.'],
])('a refusal (%i) shows the API’s sentence, and the button works again: %s', async (status, detail) => {
  let tries = 0
  mockWatchApi({
    'PUT /watchlist/320193': () =>
      ++tries === 1 ? jsonResponse({ detail }, status) : noContent(),
  })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')
  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))

  expect(await main().findByRole('alert')).toHaveTextContent(detail)
  expect(button()).toHaveAccessibleName('Watch')
  expect(button()).not.toHaveAttribute('aria-disabled')
  expect(button()).toHaveFocus()
  expect(button()!.parentElement).toBe(main().getByRole('alert').parentElement) // beside each other

  await userEvent.click(button()!)
  expect(await main().findByRole('button', { name: 'Stop watching' })).toBeInTheDocument()
  expect(main().queryByRole('alert')).not.toBeInTheDocument()
})

test('a company that could not be taken off the list is still shown as watched', async () => {
  mockWatchApi({
    'GET /watchlist': APPLE_ONLY,
    'DELETE /watchlist/320193': () => {
      throw new TypeError('Failed to fetch')
    },
  })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')

  await userEvent.click(await main().findByRole('button', { name: 'Stop watching' }))

  expect(await main().findByRole('alert')).toHaveTextContent(
    'Can’t reach the server. Check your connection and try again.',
  )
  expect(button()).toHaveAccessibleName('Stop watching')
})

test('without the watchlist there is no button, and the rest of the page works', async () => {
  mockWatchApi({
    'GET /watchlist': () => jsonResponse({ detail: 'The server is busy.' }, 503),
  })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')

  expect(await main().findByRole('alert')).toHaveTextContent(
    'Your watchlist could not be loaded. Reload the page to try again.',
  )
  expect(button()).not.toBeInTheDocument()
  expect(main().getByRole('link', { name: /Annual report/ })).toBeInTheDocument()
})

test.each([
  ['signed in', ANN],
  ['signed out', null],
])('nothing is shown or asked before accounts are known to be on, %s', async (_who, signIn) => {
  const { route, answer } = slowly()
  const fetchMock = mockWatchApi({ 'GET /health': route })
  if (signIn) rememberSignIn(signIn)
  renderApp('/company/AAPL')
  await main().findByRole('heading', { name: 'Apple Inc.' })

  expectNothingAboutWatching()
  expect(watchlistRequests(fetchMock)).toEqual([])

  await answer(jsonResponse(ACCOUNTS_ON))
  const name = signIn ? 'Watch' : SIGN_IN_TO_WATCH
  expect(await main().findByRole(signIn ? 'button' : 'link', { name })).toBeInTheDocument()
})

test.each([
  ['signed in', ANN],
  ['signed out', null],
])('a server with accounts off shows nothing about watching, %s', async (_who, signIn) => {
  const fetchMock = mockWatchApi({ 'GET /health': { ...ACCOUNTS_ON, accounts: 'off' } })
  if (signIn) rememberSignIn(signIn)
  renderApp('/company/AAPL')
  await main().findByRole('heading', { name: 'Apple Inc.' })
  await screen.findByText('Server ready')

  expectNothingAboutWatching()
  expect(watchlistRequests(fetchMock)).toEqual([])
})

test('somebody signed out can sign in from here, and comes back to the button', async () => {
  const fetchMock = mockWatchApi({ 'POST /session': ANNS_SESSION })
  renderApp('/company/AAPL')

  await userEvent.click(await main().findByRole('link', { name: SIGN_IN_TO_WATCH }))
  expect(watchlistRequests(fetchMock)).toEqual([])
  await userEvent.type(screen.getByLabelText('Username'), 'ann')
  await userEvent.type(screen.getByLabelText('Password'), 'four unrelated plain words{Enter}')

  expect(await main().findByRole('heading', { name: 'Apple Inc.' })).toBeInTheDocument()
  expect(await main().findByRole('button', { name: 'Watch' })).toBeInTheDocument()
})

test.each([
  ['adding', [], 'PUT /watchlist/320193'],
  ['removing', APPLE_ONLY, 'DELETE /watchlist/320193'],
])('a sign-in that turns out to be over while %s is said to have ended', async (_what, list, press) => {
  mockWatchApi({ 'GET /watchlist': list, [press]: refused, 'POST /session': ANNS_SESSION })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')

  await userEvent.click(await main().findByRole('button', { name: /watch/i }))

  expect(await main().findByRole('alert')).toHaveTextContent(ENDED)
  expect(button()).not.toBeInTheDocument()
  expect(getSignIn()).toBeNull()
  // The button had the focus and is gone, so the focus is on what stands in its place.
  const link = main().getByRole('link', { name: SIGN_IN_TO_WATCH })
  expect(link).toHaveFocus()

  await userEvent.click(link)
  await userEvent.type(screen.getByLabelText('Username'), 'ann')
  await userEvent.type(screen.getByLabelText('Password'), 'four unrelated plain words{Enter}')
  expect(await main().findByRole('heading', { name: 'Apple Inc.' })).toBeInTheDocument()
  expect(main().queryByText(ENDED)).not.toBeInTheDocument()
})

test('the focus is not taken from somebody who moved on before the sign-in turned out to be over', async () => {
  const { route, answer } = slowly()
  mockWatchApi({ 'PUT /watchlist/320193': route })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')
  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))
  await userEvent.tab()
  const report = main().getByRole('link', { name: /Quarterly report/ })
  expect(report).toHaveFocus()

  await answer(refused())

  expect(main().getByRole('alert')).toHaveTextContent(ENDED)
  expect(report).toHaveFocus()
})

test('a press after the time of the sign-in ran out unnoticed says that it ended', async () => {
  const fetchMock = mockWatchApi()
  rememberSignIn({ ...ANN, expiresAt: '2026-12-31T12:00:00Z' })
  vi.useFakeTimers({ now: new Date('2026-12-30T12:00:00Z'), toFake: ['Date'] })
  renderApp('/company/AAPL')
  const watch = await main().findByRole('button', { name: 'Watch' })

  // The computer slept: the clock moved on, and the page's timer did not run.
  vi.setSystemTime(new Date('2027-01-02T12:00:00Z'))
  await userEvent.click(watch)

  expect(await main().findByRole('alert')).toHaveTextContent(ENDED)
  expect(button()).not.toBeInTheDocument()
  expect(watchlistRequests(fetchMock)).toEqual(['GET /watchlist'])
})

test.each([
  ['saved', () => noContent()],
  ['refused', refused],
])('24 hours that end while a press waits are said to have ended, and nothing looks saved: %s', async (_how, late) => {
  const { route, answer } = slowly()
  mockWatchApi({ 'PUT /watchlist/320193': route })
  vi.useFakeTimers({ now: new Date('2026-12-30T12:00:00Z'), shouldAdvanceTime: true })
  rememberSignIn({ ...ANN, expiresAt: '2026-12-31T12:00:00Z' })
  renderApp('/company/AAPL')
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
  await user.click(await main().findByRole('button', { name: 'Watch' }))

  act(() => void vi.advanceTimersByTime(24 * 60 * 60 * 1000))
  expect(getSignIn()).toBeNull()
  const expectEnded = () => {
    expect(main().getByRole('alert')).toHaveTextContent(ENDED)
    expect(main().getByRole('link', { name: SIGN_IN_TO_WATCH })).toHaveFocus()
    expect(button()).not.toBeInTheDocument()
  }
  expectEnded() // at once, without waiting for the answer

  await answer(late())
  expectEnded()
})

test.each([
  ['saved', () => noContent()],
  ['failed', () => jsonResponse({ detail: 'The server is busy.' }, 503)],
  ['refused', refused],
  ['never arrived', () => Promise.reject(new TypeError('Failed to fetch'))],
])('24 hours that ended unnoticed are said to have ended when the answer comes: %s', async (_how, late) => {
  let answer: (response: Response | Promise<Response>) => void = () => {}
  mockWatchApi({
    'PUT /watchlist/320193': () => new Promise<Response>((resolve) => (answer = resolve)),
  })
  vi.useFakeTimers({ now: new Date('2026-12-30T12:00:00Z'), toFake: ['Date'] })
  rememberSignIn({ ...ANN, expiresAt: '2026-12-31T12:00:00Z' })
  renderApp('/company/AAPL')
  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))

  // The computer slept: the clock moved on, and the page's timer did not run.
  vi.setSystemTime(new Date('2027-01-02T12:00:00Z'))
  await act(async () => answer(late()))

  expect(await main().findByText(ENDED)).toBeInTheDocument()
  expect(main().getAllByRole('alert')).toHaveLength(1)
  expect(button()).not.toBeInTheDocument()
  expect(main().getByRole('link', { name: SIGN_IN_TO_WATCH })).toHaveFocus()
})

test('a sign-in that another request finds to be over while a press waits is said to have ended', async () => {
  const account = slowly()
  const press = slowly()
  mockWatchApi({ 'GET /account': account.route, 'PUT /watchlist/320193': press.route })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')
  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))

  await account.answer(refused())
  expect(main().getByRole('alert')).toHaveTextContent(ENDED)

  await press.answer(refused())
  expect(main().getByRole('alert')).toHaveTextContent(ENDED)
  expect(button()).not.toBeInTheDocument()
})

test('a sign-in that ends when nothing was pressed only leaves the way to sign in', async () => {
  mockWatchApi()
  rememberSignIn(ANN)
  renderApp('/company/AAPL')
  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))
  await main().findByRole('button', { name: 'Stop watching' }) // answered, so over and done with

  act(() => forgetSignIn())

  expect(main().getByRole('link', { name: SIGN_IN_TO_WATCH })).toBeInTheDocument()
  expect(main().queryByRole('alert')).not.toBeInTheDocument()
})

test('a watchlist refused because the sign-in is over leaves the way to sign in', async () => {
  mockWatchApi({ 'GET /watchlist': refused, 'GET /account': refused })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')

  expect(await main().findByRole('link', { name: SIGN_IN_TO_WATCH })).toBeInTheDocument()
  expect(button()).not.toBeInTheDocument()
  expect(main().queryByRole('alert')).not.toBeInTheDocument()
})

// ---------- Late answers ----------

test.each([
  ['saved', () => noContent()],
  ['refused', refused],
])('somebody who went to sign out and came back sees nothing of a press answered later: %s', async (_how, late) => {
  const { route, answer } = slowly()
  mockWatchApi({ 'PUT /watchlist/320193': route, 'DELETE /session': noContent })
  rememberSignIn(ANN)
  renderAt(
    '/company/AAPL',
    <>
      <AppRoutes />
      <Link to="/company/AAPL">Back to AAPL</Link>
    </>,
  )
  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))
  await userEvent.click(screen.getByRole('link', { name: 'ann' }))
  await userEvent.click(await main().findByRole('button', { name: 'Sign out' }))
  await waitFor(() => expect(getSignIn()).toBeNull())
  await userEvent.click(screen.getByRole('link', { name: 'Back to AAPL' }))
  await main().findByRole('link', { name: SIGN_IN_TO_WATCH })

  await answer(late())

  expect(button()).not.toBeInTheDocument()
  expect(main().queryByText(ENDED)).not.toBeInTheDocument()
  expect(main().getByRole('link', { name: SIGN_IN_TO_WATCH })).toBeInTheDocument()
})

test.each([
  ['saved', () => noContent()],
  ['failed', () => jsonResponse({ detail: 'The server is busy.' }, 503)],
  ['refused', refused],
])('a press of the reader before changes nothing for the next one: %s', async (_how, late) => {
  const { route, answer } = slowly()
  mockWatchApi({ 'PUT /watchlist/320193': route })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')
  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))

  act(() => rememberSignIn(BOB))
  await main().findByRole('button', { name: 'Watch' })
  expect(button()).not.toHaveAttribute('aria-disabled') // Bob is not waiting for anything
  await answer(late())

  expect(button()).toHaveAccessibleName('Watch')
  expect(main().queryByRole('alert')).not.toBeInTheDocument()
  expect(getSignIn()).toEqual(BOB)
})

test('the answer to the reader before does not free the button that the next one pressed', async () => {
  const presses = [slowly(), slowly()]
  let pressed = 0
  mockWatchApi({ 'PUT /watchlist/320193': () => presses[pressed++].route() })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')
  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))
  act(() => rememberSignIn(BOB))
  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))

  await presses[0].answer(noContent())
  expect(button()).toHaveAttribute('aria-disabled', 'true')
  expect(button()).toHaveAccessibleName('Watch')

  await presses[1].answer(noContent())
  expect(button()).not.toHaveAttribute('aria-disabled')
  expect(button()).toHaveAccessibleName('Stop watching')
})

test.each([
  ['before', [0, 1]],
  ['after', [1, 0]],
])('the list of the reader before is not used, answered %s that of the next one', async (_when, order) => {
  const lists = [slowly(), slowly()]
  let asked = 0
  const fetchMock = mockWatchApi({ 'GET /watchlist': () => lists[asked++].route() })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')
  await waitFor(() => expect(asked).toBe(1))

  act(() => rememberSignIn({ ...BOB, username: 'ann' })) // the same name, another sign-in
  await waitFor(() => expect(asked).toBe(2))
  const answers = [jsonResponse(APPLE_ONLY), jsonResponse([])]
  for (const number of order) {
    await lists[number].answer(answers[number])
    if (number === 0) expect(main().queryByRole('button', { name: 'Stop watching' })).toBeNull()
  }

  expect(button()).toHaveAccessibleName('Watch')
  const tokens = fetchMock.mock.calls
    .filter(([url]) => url.endsWith('/watchlist'))
    .map(([, init]) => new Headers(init?.headers).get('Authorization'))
  expect(tokens).toEqual(['Bearer token-of-ann', 'Bearer token-of-bob'])
})

test('a press on the page of one company changes nothing on the page of the next one', async () => {
  const { route, answer } = slowly()
  mockWatchApi({ 'PUT /watchlist/320193': route })
  rememberSignIn(ANN)
  renderAt(
    '/company/AAPL',
    <>
      <AppRoutes />
      <Link to="/company/UAL">Go to UAL</Link>
    </>,
  )
  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))
  await userEvent.click(screen.getByRole('link', { name: 'Go to UAL' }))
  await main().findByRole('heading', { name: 'United Airlines Holdings, Inc.' })
  await main().findByRole('button', { name: 'Watch' })
  expect(button()).not.toHaveAttribute('aria-disabled')

  await answer(noContent())

  expect(button()).toHaveAccessibleName('Watch')
})

test('the list asked for on one page does not decide the button of the next page', async () => {
  const lists = [slowly(), slowly()]
  let asked = 0
  mockWatchApi({ 'GET /watchlist': () => lists[asked++].route() })
  rememberSignIn(ANN)
  renderAt(
    '/company/AAPL',
    <>
      <AppRoutes />
      <Link to="/company/UAL">Go to UAL</Link>
    </>,
  )
  await waitFor(() => expect(asked).toBe(1))
  await userEvent.click(screen.getByRole('link', { name: 'Go to UAL' }))
  await waitFor(() => expect(asked).toBe(2))

  await lists[0].answer(jsonResponse(WATCHED))
  expect(button()).not.toBeInTheDocument()

  await lists[1].answer(jsonResponse([]))
  expect(button()).toHaveAccessibleName('Watch')
})

test('“Your sign-in has ended” is not said to the reader who comes after', async () => {
  mockWatchApi({ 'PUT /watchlist/320193': refused })
  rememberSignIn(ANN)
  renderApp('/company/AAPL')
  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))
  await main().findByText(ENDED)

  act(() => rememberSignIn(BOB))
  await main().findByRole('button', { name: 'Watch' })
  act(() => forgetSignIn())

  expect(main().getByRole('link', { name: SIGN_IN_TO_WATCH })).toBeInTheDocument()
  expect(main().queryByText(ENDED)).not.toBeInTheDocument()
})

test('watching also works in development, where React mounts every component twice', async () => {
  mockWatchApi()
  rememberSignIn(ANN)
  render(
    <StrictMode>
      <MemoryRouter initialEntries={['/company/AAPL']}>
        <AppRoutes />
      </MemoryRouter>
    </StrictMode>,
  )

  await userEvent.click(await main().findByRole('button', { name: 'Watch' }))

  expect(await main().findByRole('button', { name: 'Stop watching' })).toBeInTheDocument()
})
