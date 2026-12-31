// One saved answer, opened again.
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode } from 'react'
import { Link, MemoryRouter, useNavigate } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { getSignIn, rememberSignIn } from '../account'
import { AppRoutes } from '../App'
import { ACCOUNTS_ON, ANN, ANNS_SESSION, BOB } from '../test/accounts'
import { BUSINESS, READY_FILING, RISK_FACTORS, SAVED_ANSWER, SAVED_ANSWERS } from '../test/data'
import {
  jsonResponse,
  mockApi,
  noContent,
  renderApp,
  renderAt,
  requestsMade,
  slowly,
} from '../test/helpers'

const CAUTION =
  'Written by an AI model from the passages listed. Tables in filings are stored as plain text, so check any number against the cited passage.'
const NO_LONGER = 'This passage is no longer in the filing as it is stored now.'
const NOT_THERE = 'This saved answer does not exist.'
const ENDED = 'Your sign-in has ended. Sign in again.'
const REPORT = 'Apple Inc., Annual report (10-K), Year ended September 28, 2024'

const notThere = () => jsonResponse({ detail: NOT_THERE }, 404)

beforeEach(() => {
  // As in index.html. The browser shows the first title it finds.
  document.head.innerHTML = '<title>Footnote</title>'
})

afterEach(() => {
  vi.useRealTimers()
})

/** A fake API with accounts on and a saved answer, plus whatever a test adds. */
function mockHistoryApi(routes: Parameters<typeof mockApi>[0] = {}) {
  return mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /account': { username: 'ann', created_at: '2026-12-30T12:00:00Z' },
    'GET /history': SAVED_ANSWERS,
    'GET /history/12': SAVED_ANSWER,
    'DELETE /history/12': noContent,
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    'GET /filings/7/sections/13': RISK_FACTORS,
    ...routes,
  })
}

function main() {
  return within(screen.getByRole('main'))
}

function findAnswer() {
  return main().findByRole('region', { name: 'Answer' })
}

function historyRequests(fetchMock: ReturnType<typeof mockApi>) {
  return requestsMade(fetchMock).filter((request) => request.includes('/history'))
}

async function openAnswer() {
  rememberSignIn(ANN)
  renderApp('/history/12')
  return findAnswer()
}

/** The button of the browser that goes back to the page before. */
function BackButton() {
  const navigate = useNavigate()
  return <button onClick={() => navigate(-1)}>Browser: back</button>
}

/** Nothing on the page, or in the title of the tab, is from Ann's answer. */
function expectNothingOfAnn() {
  expect(main().queryByText(/demand|Apple/i)).not.toBeInTheDocument()
  expect(main().queryByRole('region')).not.toBeInTheDocument()
  expect(document.title).not.toMatch(/Apple/)
}

test('a saved answer is shown with its question, its report, the day, and what to check', async () => {
  const fetchMock = mockHistoryApi()
  const answer = await openAnswer()

  expect(main().getByRole('heading', { name: 'Saved answer', level: 1 })).toBeInTheDocument()
  expect(main().getByRole('link', { name: REPORT })).toHaveAttribute('href', '/filings/7')
  expect(main().getByText('Asked December 30, 2026')).toBeInTheDocument()
  expect(main().getByRole('link', { name: 'Your saved answers' })).toHaveAttribute(
    'href',
    '/history',
  )
  expect(within(answer).getByText('“Will demand fall?”')).toBeInTheDocument()
  expect(within(answer).getByText(CAUTION)).toBeInTheDocument()
  const call = fetchMock.mock.calls.find(([url]) => url.endsWith('/history/12'))
  expect(new Headers(call?.[1]?.headers).get('Authorization')).toBe('Bearer token-of-ann')
})

test('each source links to its passage, or to its section, or says that it is gone', async () => {
  mockHistoryApi()
  const answer = within(await openAnswer())

  expect(answer.getByRole('link', { name: 'Source 1' })).toHaveAttribute(
    'href',
    '/filings/7?section=13&passage=103',
  )
  expect(answer.getByRole('link', { name: 'Source 2' })).toHaveAttribute(
    'href',
    '/filings/7?section=12',
  )
  const sources = within(answer.getByRole('list', { name: 'Sources' })).getAllByRole('listitem')
  expect(sources).toHaveLength(3)
  expect(within(sources[0]).getByRole('link', { name: 'Item 1A. Risk Factors' })).toHaveAttribute(
    'href',
    '/filings/7?section=13&passage=103',
  )
  expect(within(sources[1]).getByRole('link', { name: 'Item 1. Business' })).toHaveAttribute(
    'href',
    '/filings/7?section=12',
  )
  expect(within(sources[1]).queryByText(NO_LONGER)).not.toBeInTheDocument()
  // The section of the third is gone from the filing. Its words are not: they were copied.
  expect(within(sources[2]).queryByRole('link')).not.toBeInTheDocument()
  expect(sources[2]).toHaveTextContent('Item 2. Properties')
  expect(within(sources[2]).getByText('Shops are rented.')).toBeInTheDocument()
  expect(within(sources[2]).getByText(NO_LONGER)).toBeInTheDocument()
})

test('a marker without a source, or whose source has no link, stays plain text', async () => {
  mockHistoryApi()
  const answer = within(await openAnswer())

  expect(answer.getByText('Shops may close [3]. Nothing says when [9].')).toBeInTheDocument()
  expect(answer.getAllByRole('link', { name: /^Source \d+$/ })).toHaveLength(2)
})

test('a source opens the filing at the passage', async () => {
  mockHistoryApi()
  const answer = within(await openAnswer())

  await userEvent.click(answer.getByRole('link', { name: 'Source 1' }))

  const passage = await main().findByText('Demand for phones may fall.')
  expect(passage).toHaveClass('reading__found')
  await waitFor(() => expect(passage).toHaveFocus())
})

test('a question that the filing did not answer is shown with that sentence', async () => {
  const none = 'This filing does not appear to answer that question.'
  mockHistoryApi({
    'GET /history/12': { ...SAVED_ANSWER, answered: false, answer: none, citations: [] },
  })
  const answer = within(await openAnswer())

  expect(answer.getByText(none)).toBeInTheDocument()
  expect(answer.queryByRole('list')).not.toBeInTheDocument()
  expect(answer.queryByText(CAUTION)).not.toBeInTheDocument()
  expect(main().queryByRole('button', { name: /closest/ })).not.toBeInTheDocument()
})

test('what the reader and the model wrote is shown as text, never as markup', async () => {
  const markup = '<img src=x onerror="alert(1)"> <b>bold</b> [link](https://example.com)'
  mockHistoryApi({
    'GET /history/12': {
      ...SAVED_ANSWER,
      question: markup,
      answer: `${markup} [1]`,
      citations: [{ ...SAVED_ANSWER.citations[0], excerpt: markup }],
    },
  })
  const answer = await openAnswer()

  expect(answer.textContent?.split(markup)).toHaveLength(4) // question, answer and source
  expect(answer.querySelector('img, b, a[href*="example"]')).toBeNull()
})

test('while the answer is on its way the page says so', async () => {
  const { route, answer } = slowly()
  const fetchMock = mockHistoryApi({ 'GET /history/12': route })
  rememberSignIn(ANN)
  renderApp('/history/12')
  await waitFor(() => expect(historyRequests(fetchMock)).toHaveLength(1))

  expect(main().getByRole('status')).toHaveTextContent('Loading this answer…')
  expect(main().queryByRole('button')).not.toBeInTheDocument()

  await answer(jsonResponse(SAVED_ANSWER))
  expect(main().queryByRole('status')).not.toBeInTheDocument()
  expect(await findAnswer()).toBeInTheDocument()
})

test('an answer that another tab deleted says so, and leads back to the list', async () => {
  mockHistoryApi({ 'GET /history/12': notThere, 'GET /history': [SAVED_ANSWERS[1]] })
  rememberSignIn(ANN)
  renderApp('/history/12')

  expect(await main().findByRole('alert')).toHaveTextContent(NOT_THERE)
  expect(main().queryByRole('status')).not.toBeInTheDocument()
  expect(main().queryByRole('button')).not.toBeInTheDocument()

  await userEvent.click(main().getByRole('link', { name: 'Your saved answers' }))
  expect(await main().findByRole('link', { name: 'Who is the auditor?' })).toBeInTheDocument()
})

test.each([
  ['/history/abc', 'GET /history/abc'],
  ['/history/1%3Fa=b%23c', 'GET /history/1%3Fa%3Db%23c'],
  ['/history/%C3%A9%20%22', 'GET /history/%C3%A9%20%22'],
])('an id that makes no sense, %s, gets the server’s own sentence', async (path, request) => {
  const fetchMock = mockHistoryApi({ [request]: notThere })
  rememberSignIn(ANN)
  renderApp(path)

  expect(await main().findByRole('alert')).toHaveTextContent(NOT_THERE)
  expect(historyRequests(fetchMock)).toEqual([request])
})

test('another saved answer at the same place starts empty, without the one before', async () => {
  const { route, answer } = slowly()
  const fetchMock = mockHistoryApi({ 'GET /history/11': route })
  rememberSignIn(ANN)
  renderAt(
    '/history/12',
    <>
      <AppRoutes />
      <Link to="/history/11">The other one</Link>
    </>,
  )
  await findAnswer()

  await userEvent.click(screen.getByRole('link', { name: 'The other one' }))
  await waitFor(() => expect(historyRequests(fetchMock)).toContain('GET /history/11'))
  expect(main().queryByRole('region')).not.toBeInTheDocument()
  expect(main().getByRole('status')).toHaveTextContent('Loading this answer…')

  await answer(jsonResponse({ ...SAVED_ANSWER, id: 11, question: 'Who is the auditor?' }))
  expect(await findAnswer()).toHaveTextContent('Who is the auditor?')
})

test('the answer also loads in development, where React mounts every component twice', async () => {
  // The first of the two requests is dropped, so that it failed is nobody's concern.
  let asked = 0
  mockHistoryApi({
    'GET /history/12': () => (++asked === 1 ? jsonResponse({}, 503) : jsonResponse(SAVED_ANSWER)),
  })
  rememberSignIn(ANN)
  render(
    <StrictMode>
      <MemoryRouter initialEntries={['/history/12']}>
        <AppRoutes />
      </MemoryRouter>
    </StrictMode>,
  )
  await findAnswer()
  expect(asked).toBe(2)
  expect(main().queryByRole('alert')).not.toBeInTheDocument()

  await userEvent.click(main().getByRole('button', { name: 'Delete this answer' }))

  expect(await main().findByRole('heading', { name: 'Your saved answers' })).toBeInTheDocument()
})

// ---------- Deleting it ----------

test('deleting goes back to the list, and Back does not lead to what is gone', async () => {
  const { route, answer } = slowly()
  let list = SAVED_ANSWERS
  const fetchMock = mockHistoryApi({
    'GET /history': () => jsonResponse(list),
    'DELETE /history/12': route,
  })
  rememberSignIn(ANN)
  renderAt(
    '/history',
    <>
      <AppRoutes />
      <BackButton />
    </>,
  )
  await userEvent.click(await main().findByRole('link', { name: 'Will demand fall?' }))
  const button = await main().findByRole('button', { name: 'Delete this answer' })

  await userEvent.dblClick(button)
  await userEvent.keyboard('{Enter}')
  expect(historyRequests(fetchMock)).toEqual([
    'GET /history',
    'GET /history/12',
    'DELETE /history/12',
  ])
  expect(main().getByRole('status')).toHaveTextContent('Deleting…')
  expect(button).toHaveAttribute('aria-disabled', 'true')
  expect(button).toHaveFocus()

  list = [SAVED_ANSWERS[1]]
  await answer(noContent())
  // The button is gone, so the focus is at the top of the page that came instead.
  expect(main().getByRole('heading', { name: 'Your saved answers' })).toHaveFocus()
  expect(await main().findAllByRole('listitem')).toHaveLength(1)

  await userEvent.click(screen.getByRole('button', { name: 'Browser: back' }))
  expect(await main().findAllByRole('listitem')).toHaveLength(1)
  expect(historyRequests(fetchMock).filter((made) => made === 'GET /history/12')).toHaveLength(1)
})

test('deleting an answer that another tab deleted meanwhile goes back to the list as well', async () => {
  mockHistoryApi({ 'DELETE /history/12': notThere })
  await openAnswer()

  await userEvent.click(main().getByRole('button', { name: 'Delete this answer' }))

  expect(await main().findByRole('heading', { name: 'Your saved answers' })).toHaveFocus()
  expect(main().queryByRole('alert')).not.toBeInTheDocument()
})

test('an answer that could not be deleted stays, says why, and can be deleted again', async () => {
  const detail = 'The server is busy. Try again in a moment.'
  let tries = 0
  mockHistoryApi({
    'DELETE /history/12': () => (++tries === 1 ? jsonResponse({ detail }, 503) : noContent()),
  })
  await openAnswer()
  const button = main().getByRole('button', { name: 'Delete this answer' })

  await userEvent.click(button)
  expect(await main().findByRole('alert')).toHaveTextContent(detail)
  expect(main().getByRole('region', { name: 'Answer' })).toBeInTheDocument()
  expect(button).toHaveFocus()
  expect(button).not.toHaveAttribute('aria-disabled')

  await userEvent.click(button)
  expect(await main().findByRole('heading', { name: 'Your saved answers' })).toBeInTheDocument()
})

test('a deletion answered after the reader went elsewhere does not take them away from there', async () => {
  const { route, answer } = slowly()
  const fetchMock = mockHistoryApi({ 'DELETE /history/12': route })
  rememberSignIn(ANN)
  renderAt(
    '/history/12',
    <>
      <AppRoutes />
      <Link to="/no/such/page">Go elsewhere</Link>
    </>,
  )
  await userEvent.click(await main().findByRole('button', { name: 'Delete this answer' }))
  await waitFor(() => expect(historyRequests(fetchMock)).toContain('DELETE /history/12'))
  await userEvent.click(screen.getByRole('link', { name: 'Go elsewhere' }))

  await answer(noContent())

  expect(main().getByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
})

// ---------- Nobody signed in, and the next reader ----------

test('somebody signed out is told so, and comes back to the answer after signing in', async () => {
  const fetchMock = mockHistoryApi({ 'POST /session': ANNS_SESSION })
  renderApp('/history/12')
  await screen.findByText('Server ready')

  expect(main().getByRole('heading', { name: 'Saved answer', level: 1 })).toBeInTheDocument()
  expect(main().getByRole('status')).toHaveTextContent('You are not signed in.')
  expect(historyRequests(fetchMock)).toEqual([])

  await userEvent.click(main().getByRole('link', { name: 'Sign in' }))
  await userEvent.type(screen.getByLabelText('Username'), 'ann')
  await userEvent.type(screen.getByLabelText('Password'), 'four unrelated plain words{Enter}')

  expect(await findAnswer()).toHaveTextContent('Will demand fall?')
})

test.each([
  ['GET /history/12', 'opening'],
  ['DELETE /history/12', 'deleting'],
])('a sign-in that the server no longer accepts ends here as well: %s', async (request, step) => {
  mockHistoryApi({ [request]: () => jsonResponse({ detail: ENDED }, 401) })
  rememberSignIn(ANN)
  renderApp('/history/12')
  if (step === 'deleting') {
    await userEvent.click(await main().findByRole('button', { name: 'Delete this answer' }))
  }

  expect(await main().findByText(ENDED)).toBeInTheDocument()
  expect(main().getByRole('link', { name: 'Sign in' })).toBeInTheDocument()
  expect(getSignIn()).toBeNull()
  expectNothingOfAnn()
})

test('24 hours that end while the answer is open take it with them, and its title', async () => {
  vi.useFakeTimers({ now: new Date('2026-12-30T12:00:00Z'), shouldAdvanceTime: true })
  mockHistoryApi()
  rememberSignIn({ ...ANN, expiresAt: '2026-12-31T12:00:00Z' })
  renderApp('/history/12')
  await findAnswer()
  act(() => main().getByRole('button', { name: 'Delete this answer' }).focus())

  act(() => void vi.advanceTimersByTime(24 * 60 * 60 * 1000))

  expect(main().getByRole('status')).toHaveTextContent(ENDED)
  expectNothingOfAnn()
  expect(main().getByRole('heading', { name: 'Saved answer' })).toHaveFocus()
})

test('the focus is not taken from somebody at the top of the page when the sign-in ends', async () => {
  vi.useFakeTimers({ now: new Date('2026-12-30T12:00:00Z'), shouldAdvanceTime: true })
  mockHistoryApi()
  rememberSignIn({ ...ANN, expiresAt: '2026-12-31T12:00:00Z' })
  renderApp('/history/12')
  await findAnswer()
  const wordmark = screen.getByRole('link', { name: /^Footnote/ })
  act(() => wordmark.focus())

  act(() => void vi.advanceTimersByTime(24 * 60 * 60 * 1000))

  expect(main().getByText(ENDED)).toBeInTheDocument()
  expect(wordmark).toHaveFocus()
})

test('an answer on the page goes when somebody else signs in, who is told it does not exist', async () => {
  let asked = 0
  mockHistoryApi({
    'GET /history/12': () => (++asked === 1 ? jsonResponse(SAVED_ANSWER) : notThere()),
  })
  await openAnswer()
  await waitFor(() => expect(document.title).toMatch(/Apple/))

  act(() => rememberSignIn({ ...BOB, username: 'ann' })) // the same name, another sign-in

  expectNothingOfAnn()
  expect(await main().findByRole('alert')).toHaveTextContent(NOT_THERE)
  expectNothingOfAnn()
})

test.each([
  ['before', [0, 1]],
  ['after', [1, 0]],
])('an answer of the reader before is never shown, arriving %s the refusal of the next', async (_when, order) => {
  const requests = [slowly(), slowly()]
  let asked = 0
  mockHistoryApi({ 'GET /history/12': () => requests[asked++].route() })
  rememberSignIn(ANN)
  renderApp('/history/12')
  await waitFor(() => expect(asked).toBe(1))
  act(() => rememberSignIn(BOB))
  await waitFor(() => expect(asked).toBe(2))

  const answers = [jsonResponse(SAVED_ANSWER), notThere()]
  for (const number of order) {
    await requests[number].answer(answers[number])
    expectNothingOfAnn()
  }

  expect(main().getByRole('alert')).toHaveTextContent(NOT_THERE)
})

test('a deletion of the reader before, answered late, does not move the next one', async () => {
  const { route, answer } = slowly()
  let asked = 0
  const fetchMock = mockHistoryApi({
    'GET /history/12': () => (++asked === 1 ? jsonResponse(SAVED_ANSWER) : notThere()),
    'DELETE /history/12': route,
  })
  await openAnswer()
  await userEvent.click(main().getByRole('button', { name: 'Delete this answer' }))
  await waitFor(() => expect(historyRequests(fetchMock)).toContain('DELETE /history/12'))
  act(() => rememberSignIn(BOB))
  await main().findByText(NOT_THERE)

  await answer(noContent())

  expect(main().getByRole('heading', { name: 'Saved answer', level: 1 })).toBeInTheDocument()
  expect(main().getByText(NOT_THERE)).toBeInTheDocument()
  expect(getSignIn()).toEqual(BOB)
})
