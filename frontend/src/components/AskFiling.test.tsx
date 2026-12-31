// The question box and the history: what it says before asking, and under the answer.
// What it does for somebody signed out is in FilingPage.test.tsx.
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode } from 'react'
import { Link, MemoryRouter } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { getSignIn, rememberSignIn } from '../account'
import { AppRoutes } from '../App'
import { ACCOUNTS_ON, ANN, BOB } from '../test/accounts'
import { ANSWER, BUSINESS, FOUND_PASSAGES, NO_ANSWER, READY_FILING } from '../test/data'
import { jsonResponse, mockApi, renderApp, renderAt, requestsMade, slowly } from '../test/helpers'

const ASK = 'POST /filings/7/ask'
const NOTE =
  'Your questions and answers are saved in your history. The newest 100 are kept. To keep a question out of it, sign out first. The question is then stored without your name.'
const SAVED = 'Saved in your history.'
const ENDED = 'Your sign-in has ended, so this answer was not saved.'
const NOT_SAVED = 'This answer could not be saved.'

const refused = () => jsonResponse({ detail: 'Your sign-in has ended. Sign in again.' }, 401)

afterEach(() => {
  vi.useRealTimers()
})

/** A fake API with accounts on and a filing that can be asked about, plus whatever a test adds. */
function mockAskApi(routes: Parameters<typeof mockApi>[0] = {}) {
  return mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /account': { username: 'ann', created_at: '2026-12-30T12:00:00Z' },
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    'GET /filings/8': { ...READY_FILING, id: 8 },
    'GET /filings/8/sections/12': BUSINESS,
    [ASK]: { ...ANSWER, saved_id: 12 },
    ...routes,
  })
}

function main() {
  return within(screen.getByRole('main'))
}

/** The box, once the server has said whether accounts are on. */
async function findBox() {
  await screen.findByText('Server ready')
  return main().findByRole('textbox', { name: 'Ask about this filing' })
}

/** Type a question into the box and send it. */
async function ask(user: Pick<typeof userEvent, 'type' | 'click'> = userEvent) {
  await user.type(await findBox(), 'Will demand fall?')
  await user.click(main().getByRole('button', { name: 'Ask' }))
}

function findAnswer() {
  return main().findByRole('region', { name: 'Answer' })
}

/** The sentence that says where the questions go, or null. */
function note() {
  return main().queryByText(/^Your questions and answers are saved/)
}

/** The Authorization header of each question sent, or null where there was none. */
function tokensSent(fetchMock: ReturnType<typeof mockApi>) {
  return fetchMock.mock.calls
    .filter(([url]) => url.endsWith('/ask'))
    .map(([, init]) => new Headers(init?.headers).get('Authorization'))
}

/** No note, no line under an answer, no link: the page as it was before there was a history. */
function expectNothingAboutHistory() {
  expect(main().queryByText(/histor|sav(e|ed|ing)\b|sign-in/i)).not.toBeInTheDocument()
  const links = main().queryAllByRole('link')
  expect(links.filter((link) => link.getAttribute('href')?.startsWith('/history'))).toEqual([])
}

// ---------- Before asking ----------

test('somebody signed in reads that the answers are saved before they can ask', async () => {
  mockAskApi()
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await findBox()

  expect(note()).toHaveTextContent(NOTE)
  expect(within(note()!).getByRole('link', { name: 'your history' })).toHaveAttribute(
    'href',
    '/history',
  )
  // Somebody going from the box to the button with a screen reader would skip the text.
  expect(main().getByRole('button', { name: 'Ask' })).toHaveAccessibleDescription(NOTE)
})

test('the question goes out with the token, and the token is nowhere on the page', async () => {
  const fetchMock = mockAskApi()
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await ask()
  await findAnswer()

  expect(tokensSent(fetchMock)).toEqual(['Bearer token-of-ann'])
  expect(document.documentElement.outerHTML).not.toContain(ANN.token)
})

test('somebody signed out sees nothing about a history, and no token is sent', async () => {
  const fetchMock = mockAskApi({ [ASK]: ANSWER })
  renderApp('/filings/7')
  await findBox()
  expectNothingAboutHistory()
  expect(main().getByRole('button', { name: 'Ask' })).not.toHaveAttribute('aria-describedby')

  await ask()
  await findAnswer()

  expectNothingAboutHistory()
  expect(tokensSent(fetchMock)).toEqual([null])
})

test.each([
  ['switched off', { ...ACCOUNTS_ON, accounts: 'off' }],
  ['not there yet', { status: 'ok', database: 'ok' }],
])('where accounts are %s, a kept sign-in changes nothing', async (_how, health) => {
  const fetchMock = mockAskApi({ 'GET /health': health, [ASK]: ANSWER })
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await ask()
  await findAnswer()

  expectNothingAboutHistory()
  expect(tokensSent(fetchMock)).toEqual([null])
})

test('before the server has said that accounts are on, a kept sign-in counts already', async () => {
  const health = slowly()
  const answer = slowly()
  const fetchMock = mockAskApi({ 'GET /health': health.route, [ASK]: answer.route })
  rememberSignIn(ANN)
  renderApp('/filings/7')
  const box = await main().findByRole('textbox')
  expect(note()).toHaveTextContent(NOTE)
  await userEvent.type(box, 'Will demand fall?')
  await userEvent.click(main().getByRole('button', { name: 'Ask' }))
  expect(tokensSent(fetchMock)).toEqual(['Bearer token-of-ann'])

  await health.answer(jsonResponse(ACCOUNTS_ON))
  expect(main().getByRole('textbox')).toHaveValue('Will demand fall?') // nothing typed is lost
  await answer.answer(jsonResponse({ ...ANSWER, saved_id: 12 }))

  expect(await main().findByRole('link', { name: SAVED })).toHaveAttribute('href', '/history/12')
})

// Without the token the server would keep the words of somebody signed in, where they
// cannot find them or delete them.
test('the token goes out also when the server could not say whether accounts are on', async () => {
  const fetchMock = mockAskApi({
    'GET /health': () => jsonResponse({ status: 'degraded', accounts: 'on' }, 503),
  })
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await screen.findByText(/^Can.t reach the server/)
  expect(note()).toHaveTextContent(NOTE)
  await userEvent.type(main().getByRole('textbox'), 'Will demand fall?{Enter}')
  await findAnswer()

  expect(tokensSent(fetchMock)).toEqual(['Bearer token-of-ann'])
})

// ---------- Under the answer ----------

test.each([
  ['an answer', ANSWER],
  ['“not found”', NO_ANSWER],
])('%s that was saved says so and links to it', async (_what, written) => {
  mockAskApi({ [ASK]: { ...written, saved_id: 12 } })
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await ask()

  const answer = within(await findAnswer())
  expect(answer.getByRole('link', { name: SAVED })).toHaveAttribute('href', '/history/12')
  expect(answer.getByRole('status')).toHaveTextContent(SAVED)
  expect(answer.queryByRole('alert')).not.toBeInTheDocument()
})

test('an answer that could not be saved is shown, and says so', async () => {
  mockAskApi({ [ASK]: ANSWER })
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await ask()

  const answer = within(await findAnswer())
  expect(answer.getByText('“Will demand fall?”')).toBeInTheDocument()
  expect(answer.getByRole('alert')).toHaveTextContent(NOT_SAVED)
  expect(answer.queryByText(SAVED)).not.toBeInTheDocument()
  expect(getSignIn()).toEqual(ANN)
})

test('an answer asked with a sign-in that has ended is shown, and says why it was not saved', async () => {
  mockAskApi({ [ASK]: { ...ANSWER, sign_in_ended: true } })
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await ask()

  const answer = within(await findAnswer())
  expect(answer.getByText('“Will demand fall?”')).toBeInTheDocument()
  expect(answer.getByRole('alert')).toHaveTextContent(ENDED)
  expect(main().queryByText(NOT_SAVED)).not.toBeInTheDocument()
  // The page no longer claims that anybody is signed in, or that questions are saved.
  expect(getSignIn()).toBeNull()
  expect(note()).not.toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'ann' })).not.toBeInTheDocument()
})

test('a question that fails shows the API’s sentence, and nothing about saving', async () => {
  const detail = 'This site answers at most 50 questions a day, and today’s are used up.'
  mockAskApi({ [ASK]: () => jsonResponse({ detail }, 429) })
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await ask()

  expect(await main().findByRole('alert')).toHaveTextContent(detail)
  expect(main().queryByText(SAVED)).not.toBeInTheDocument()
  expect(main().queryByText(NOT_SAVED)).not.toBeInTheDocument()
})

test('the line belongs to its answer: it goes with Clear, and with the next question', async () => {
  const second = slowly()
  let asked = 0
  mockAskApi({
    [ASK]: () => (++asked === 2 ? second.route() : jsonResponse({ ...ANSWER, saved_id: 12 })),
  })
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await ask()
  await main().findByText(SAVED)

  await userEvent.click(main().getByRole('button', { name: 'Ask' }))
  expect(main().queryByText(SAVED)).not.toBeInTheDocument()
  await second.answer(jsonResponse(ANSWER))
  expect(main().getByText(NOT_SAVED)).toBeInTheDocument()
  expect(main().queryByText(SAVED)).not.toBeInTheDocument()

  await userEvent.click(main().getByRole('button', { name: 'Clear' }))
  expect(main().queryByText(NOT_SAVED)).not.toBeInTheDocument()
  expect(note()).toBeInTheDocument()
})

test('the closest passages go without the token, and the line stays', async () => {
  const fetchMock = mockAskApi({
    [ASK]: { ...NO_ANSWER, saved_id: 12 },
    'GET /filings/7/search?q=Will%20demand%20fall%3F': FOUND_PASSAGES,
  })
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await ask()
  await userEvent.click(await main().findByRole('button', { name: 'Show the closest passages' }))
  await main().findByRole('region', { name: 'Passages found' })

  expect(main().getByText(SAVED)).toBeInTheDocument()
  const search = fetchMock.mock.calls.filter(([url]) => url.includes('/search'))
  expect(search).toHaveLength(1)
  expect(JSON.stringify(search)).not.toContain(ANN.token)
})

test('asking and saving also work in development, where React mounts every component twice', async () => {
  const fetchMock = mockAskApi()
  rememberSignIn(ANN)
  render(
    <StrictMode>
      <MemoryRouter initialEntries={['/filings/7']}>
        <AppRoutes />
      </MemoryRouter>
    </StrictMode>,
  )
  await ask()

  expect(await main().findByRole('link', { name: SAVED })).toBeInTheDocument()
  expect(tokensSent(fetchMock)).toHaveLength(1)
})

// ---------- A sign-in that ends while the answer is on its way ----------

test.each([
  ['not saved', { ...ANSWER, sign_in_ended: true }, ENDED],
  ['saved just before', { ...ANSWER, saved_id: 12 }, SAVED],
])('24 hours that end while the answer is written do not cost the reader the answer: %s', async (_how, written, line) => {
  const { route, answer } = slowly()
  mockAskApi({ [ASK]: route })
  vi.useFakeTimers({ now: new Date('2026-12-30T12:00:00Z'), shouldAdvanceTime: true })
  rememberSignIn({ ...ANN, expiresAt: '2026-12-31T12:00:00Z' })
  renderApp('/filings/7')
  await ask(userEvent.setup({ advanceTimers: vi.advanceTimersByTime }))

  act(() => void vi.advanceTimersByTime(24 * 60 * 60 * 1000))
  expect(getSignIn()).toBeNull()
  expect(note()).not.toBeInTheDocument()
  expect(main().getByRole('status')).toHaveTextContent(/^Reading the filing/) // still waiting

  await answer(jsonResponse(written))
  expect(await findAnswer()).toHaveTextContent('Demand for phones may fall [1].')
  expect(main().getByText(line)).toBeInTheDocument()
})

test('24 hours that ended unnoticed: the question goes out with the sign-in the box showed', async () => {
  const fetchMock = mockAskApi({ [ASK]: { ...ANSWER, sign_in_ended: true } })
  vi.useFakeTimers({ now: new Date('2026-12-30T12:00:00Z'), toFake: ['Date'] })
  rememberSignIn({ ...ANN, expiresAt: '2026-12-31T12:00:00Z' })
  renderApp('/filings/7')
  await userEvent.type(await findBox(), 'Will demand fall?')
  expect(note()).toBeInTheDocument()

  // The computer slept: the clock moved on, and the page's timer did not run.
  vi.setSystemTime(new Date('2027-01-02T12:00:00Z'))
  await userEvent.click(main().getByRole('button', { name: 'Ask' }))

  // Without the token, the words would be kept as those of somebody signed out.
  expect(tokensSent(fetchMock)).toEqual(['Bearer token-of-ann'])
  expect(await findAnswer()).toHaveTextContent('Demand for phones may fall [1].')
  expect(main().getByRole('alert')).toHaveTextContent(ENDED)
  expect(screen.queryByRole('link', { name: 'ann' })).not.toBeInTheDocument()
})

test('a sign-in that another request finds to be over does not cost the reader the answer', async () => {
  const account = slowly()
  const { route, answer } = slowly()
  const fetchMock = mockAskApi({ 'GET /account': account.route, [ASK]: route })
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await ask()
  await waitFor(() => expect(requestsMade(fetchMock)).toContain('GET /account'))

  await account.answer(refused())
  expect(getSignIn()).toBeNull()
  await answer(jsonResponse({ ...ANSWER, sign_in_ended: true }))

  expect(await findAnswer()).toHaveTextContent('Demand for phones may fall [1].')
  expect(main().getByText(ENDED)).toBeInTheDocument()
})

// ---------- Late answers, and the next reader ----------

/** Nothing is left of the question Ann asked: not her words, not the answer, not the marks. */
function expectNothingOfAnn() {
  expect(main().queryByText(/Will demand fall/)).not.toBeInTheDocument()
  expect(main().getByRole('textbox')).toHaveValue('')
  expect(main().queryByRole('region', { name: 'Answer' })).not.toBeInTheDocument()
  expect(main().queryByText(SAVED)).not.toBeInTheDocument()
  expect(main().queryByText(ENDED)).not.toBeInTheDocument()
  expect(main().queryByText(NOT_SAVED)).not.toBeInTheDocument()
  expect(main().getByText('The Company designs phones.')).not.toHaveClass('reading__found')
}

test('an answer on the page goes when somebody else signs in, marks and all', async () => {
  mockAskApi()
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await ask()
  await main().findByText(SAVED)
  expect(await main().findByText('The Company designs phones.')).toHaveClass('reading__found')

  act(() => rememberSignIn(BOB))

  expectNothingOfAnn()
  expect(note()).toBeInTheDocument() // Bob's own
})

test.each([
  ['saved', () => jsonResponse({ ...ANSWER, saved_id: 12 })],
  ['not saved, because the sign-in ended', () => jsonResponse({ ...ANSWER, sign_in_ended: true })],
  ['failed', () => jsonResponse({ detail: 'The answer could not be written.' }, 502)],
])('an answer that comes after somebody else signed in is not shown to them: %s', async (_how, late) => {
  const { route, answer } = slowly()
  const fetchMock = mockAskApi({ [ASK]: route })
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await ask()
  await waitFor(() => expect(tokensSent(fetchMock)).toHaveLength(1))

  act(() => rememberSignIn({ ...BOB, username: 'ann' })) // the same name, another sign-in
  expect(main().queryByRole('status')).not.toBeInTheDocument() // Bob is not waiting for anything
  await answer(late())

  expectNothingOfAnn()
  expect(main().queryByRole('alert')).not.toBeInTheDocument()
  expect(getSignIn()?.token).toBe(BOB.token)
})

test('the answer to a reader whose sign-in ended does not pass to the one who signs in next', async () => {
  mockAskApi({ [ASK]: { ...ANSWER, sign_in_ended: true } })
  rememberSignIn(ANN)
  renderApp('/filings/7')
  await ask()
  await main().findByText(ENDED)

  act(() => rememberSignIn(BOB))

  expectNothingOfAnn()
})

test('a question asked signed out stays when the reader signs in, and is not called saved', async () => {
  // The form for signing in was sent before, and a slow server answers it only now.
  const { route, answer } = slowly()
  const fetchMock = mockAskApi({ [ASK]: route })
  renderApp('/filings/7')
  await ask()
  await waitFor(() => expect(tokensSent(fetchMock)).toEqual([null]))

  act(() => rememberSignIn(ANN))
  await answer(jsonResponse(ANSWER))

  expect(await findAnswer()).toHaveTextContent('Demand for phones may fall [1].')
  expect(main().queryByText(SAVED)).not.toBeInTheDocument()
  expect(main().queryByText(NOT_SAVED)).not.toBeInTheDocument()
  expect(note()).toBeInTheDocument() // from now on

  await userEvent.click(main().getByRole('button', { name: 'Ask' }))
  await waitFor(() => expect(tokensSent(fetchMock)).toEqual([null, 'Bearer token-of-ann']))
})

test('an answer that comes after the reader went to another filing is not shown there', async () => {
  const { route, answer } = slowly()
  const fetchMock = mockAskApi({ [ASK]: route })
  rememberSignIn(ANN)
  renderAt(
    '/filings/7',
    <>
      <AppRoutes />
      <Link to="/filings/8">Go to filing 8</Link>
    </>,
  )
  await ask()
  await waitFor(() => expect(tokensSent(fetchMock)).toHaveLength(1))
  await userEvent.click(screen.getByRole('link', { name: 'Go to filing 8' }))
  await main().findByText('The Company designs phones.')

  await answer(jsonResponse({ ...ANSWER, sign_in_ended: true }))

  expectNothingOfAnn()
  expect(getSignIn()).toBeNull() // that the sign-in is over is still true
})
