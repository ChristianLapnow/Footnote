// "Your saved answers": the list of what a signed-in reader has asked.
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { forgetSignIn, getSignIn, rememberSignIn } from '../account'
import { AppRoutes } from '../App'
import { ACCOUNTS_ON, ANN, ANNS_SESSION, BOB } from '../test/accounts'
import { SAVED_ANSWER, SAVED_ANSWERS } from '../test/data'
import { jsonResponse, mockApi, noContent, renderApp, requestsMade, slowly } from '../test/helpers'
import type { SavedAnswerSummary } from '../types'

const EMPTY =
  'No saved answers yet. When you are signed in and ask a question about a filing, the answer is kept here. On a site where asking is turned off, such as the public demo, this list stays empty.'
const REMOVES = 'This removes them from Footnote’s database.'
const ENDED = 'Your sign-in has ended. Sign in again.'
const LOADING = 'Loading your saved answers…'

const refused = () => jsonResponse({ detail: ENDED }, 401)
const gone = () => jsonResponse({ detail: 'This saved answer does not exist.' }, 404)

afterEach(() => {
  vi.useRealTimers()
})

/** A fake API with accounts on and two saved answers, plus whatever a test adds. */
function mockHistoryApi(routes: Parameters<typeof mockApi>[0] = {}) {
  return mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /account': { username: 'ann', created_at: '2026-12-30T12:00:00Z' },
    'GET /history': SAVED_ANSWERS,
    'GET /history/12': SAVED_ANSWER,
    'DELETE /history/12': noContent,
    'DELETE /history/11': noContent,
    'DELETE /history': noContent,
    ...routes,
  })
}

function main() {
  return within(screen.getByRole('main'))
}

function heading() {
  return main().getByRole('heading', { name: 'Your saved answers', level: 1 })
}

/** The questions in the list, in order. */
function questions() {
  return main()
    .queryAllByRole('listitem')
    .map((line) => within(line).getByRole('link').textContent)
}

function deleteButton(question: string) {
  return main().getByRole('button', { name: `Delete “${question}”` })
}

function historyRequests(fetchMock: ReturnType<typeof mockApi>) {
  return requestsMade(fetchMock).filter((request) => request.includes('/history'))
}

/** Open the page as Ann and wait for her list. */
async function openHistory() {
  rememberSignIn(ANN)
  renderApp('/history')
  return main().findAllByRole('listitem')
}

/** Press "Delete all", which asks once more. */
async function startDeletingAll() {
  await openHistory()
  await userEvent.click(main().getByRole('button', { name: 'Delete all' }))
}

// ---------- The list ----------

test('each saved answer is a line: its question as a link, the report, and the day it was asked', async () => {
  const fetchMock = mockHistoryApi()
  const lines = await openHistory()

  expect(heading()).toBeInTheDocument()
  expect(lines).toHaveLength(2)
  expect(within(lines[0]).getByRole('link', { name: 'Will demand fall?' })).toHaveAttribute(
    'href',
    '/history/12',
  )
  expect(lines[0]).toHaveTextContent(
    'Will demand fall? Apple Inc., Annual report (10-K), Year ended September 28, 2024 Asked December 30, 2026',
  )
  expect(lines[1]).toHaveTextContent(
    'Who is the auditor? United Airlines Holdings, Inc., Quarterly report (10-Q), Quarter ended September 30, 2025 Asked December 29, 2026',
  )
  const call = fetchMock.mock.calls.find(([url]) => url.endsWith('/history'))
  expect(new Headers(call?.[1]?.headers).get('Authorization')).toBe('Bearer token-of-ann')
})

test('what the reader wrote is shown as text, never as markup', async () => {
  const question = '<img src=x onerror="alert(1)"> & <b>bold</b>?'
  mockHistoryApi({ 'GET /history': [{ ...SAVED_ANSWERS[0], question }] })
  const [line] = await openHistory()

  expect(within(line).getByRole('link')).toHaveTextContent(question)
  expect(main().queryByRole('img')).not.toBeInTheDocument()
  expect(deleteButton(question)).toBeInTheDocument()
})

test('while the list is on its way the page says so, and not that it is empty', async () => {
  const { route, answer } = slowly()
  const fetchMock = mockHistoryApi({ 'GET /history': route })
  rememberSignIn(ANN)
  renderApp('/history')
  await waitFor(() => expect(historyRequests(fetchMock)).toHaveLength(1))

  expect(main().getByRole('status')).toHaveTextContent(LOADING)
  expect(main().queryByText(EMPTY)).not.toBeInTheDocument()
  expect(main().queryByRole('button')).not.toBeInTheDocument()

  await answer(jsonResponse(SAVED_ANSWERS))
  expect(main().queryByRole('status')).not.toBeInTheDocument()
  expect(questions()).toHaveLength(2)
})

test('an empty list says how it fills, and offers nothing to delete', async () => {
  mockHistoryApi({ 'GET /history': [] })
  rememberSignIn(ANN)
  renderApp('/history')

  expect(await main().findByText(EMPTY)).toBeInTheDocument()
  expect(heading()).not.toHaveFocus() // nothing was deleted, so the focus stays where it was
  expect(main().queryByRole('list')).not.toBeInTheDocument()
  expect(main().queryByRole('button')).not.toBeInTheDocument()
})

test('a list that cannot be loaded is explained, and not called empty', async () => {
  const detail = 'The server is busy. Try again in a moment.'
  mockHistoryApi({ 'GET /history': () => jsonResponse({ detail }, 503) })
  rememberSignIn(ANN)
  renderApp('/history')

  expect(await main().findByRole('alert')).toHaveTextContent(detail)
  expect(heading()).toBeInTheDocument()
  expect(main().queryByText(EMPTY)).not.toBeInTheDocument()
  expect(main().queryByRole('status')).not.toBeInTheDocument()
  expect(main().queryByRole('button')).not.toBeInTheDocument()
})

test('the list also loads in development, where React mounts every component twice', async () => {
  // The first of the two requests is dropped, so that it failed is nobody's concern.
  let asked = 0
  mockHistoryApi({
    'GET /history': () => (++asked === 1 ? jsonResponse({}, 503) : jsonResponse(SAVED_ANSWERS)),
  })
  rememberSignIn(ANN)
  render(
    <StrictMode>
      <MemoryRouter initialEntries={['/history']}>
        <AppRoutes />
      </MemoryRouter>
    </StrictMode>,
  )
  await main().findAllByRole('listitem')
  expect(asked).toBe(2)
  expect(main().queryByRole('alert')).not.toBeInTheDocument()

  await userEvent.click(deleteButton('Will demand fall?'))

  await waitFor(() => expect(questions()).toEqual(['Who is the auditor?']))
})

// ---------- Deleting one ----------

test('a line goes once the server has deleted it, and the next line gets the focus', async () => {
  const { route, answer } = slowly()
  const fetchMock = mockHistoryApi({ 'DELETE /history/12': route })
  await openHistory()
  const button = deleteButton('Will demand fall?')

  await userEvent.dblClick(button)
  await userEvent.keyboard('{Enter}')
  // One press, one request. Nothing is called deleted before the server has said so.
  expect(historyRequests(fetchMock)).toEqual(['GET /history', 'DELETE /history/12'])
  expect(questions()).toHaveLength(2)
  expect(main().getByRole('status')).toHaveTextContent('Deleting…')
  expect(button).toHaveAttribute('aria-disabled', 'true')
  expect(button).toHaveFocus()

  await answer(noContent())
  expect(questions()).toEqual(['Who is the auditor?'])
  expect(main().getByRole('link', { name: 'Who is the auditor?' })).toHaveFocus()
  expect(main().queryByRole('status')).not.toBeInTheDocument()
})

test('after the last line is deleted, the focus is on the heading', async () => {
  mockHistoryApi()
  await openHistory()

  await userEvent.click(deleteButton('Who is the auditor?'))

  await waitFor(() => expect(questions()).toEqual(['Will demand fall?']))
  expect(heading()).toHaveFocus()

  await userEvent.click(deleteButton('Will demand fall?'))

  expect(await main().findByText(EMPTY)).toBeInTheDocument()
  expect(heading()).toHaveFocus()
})

test('the focus is not taken from somebody who moved on before the line was gone', async () => {
  const { route, answer } = slowly()
  mockHistoryApi({ 'DELETE /history/12': route })
  await openHistory()
  await userEvent.click(deleteButton('Will demand fall?'))
  const all = main().getByRole('button', { name: 'Delete all' })
  act(() => all.focus())

  await answer(noContent())

  expect(questions()).toEqual(['Who is the auditor?'])
  expect(all).toHaveFocus()
})

test('the only line takes “Delete all” with it, and the focus of somebody who was there', async () => {
  const { route, answer } = slowly()
  mockHistoryApi({ 'GET /history': [SAVED_ANSWERS[0]], 'DELETE /history/12': route })
  await openHistory()
  await userEvent.click(deleteButton('Will demand fall?'))
  await userEvent.tab()
  expect(main().getByRole('button', { name: 'Delete all' })).toHaveFocus()

  await answer(noContent())

  expect(main().queryByRole('button')).not.toBeInTheDocument()
  expect(heading()).toHaveFocus()
})

test('two lines can be deleted at once, whichever is answered first', async () => {
  const first = slowly()
  const second = slowly()
  mockHistoryApi({ 'DELETE /history/12': first.route, 'DELETE /history/11': second.route })
  await openHistory()
  await userEvent.click(deleteButton('Will demand fall?'))
  await userEvent.click(deleteButton('Who is the auditor?'))

  await second.answer(noContent())
  expect(questions()).toEqual(['Will demand fall?'])
  await first.answer(noContent())
  expect(questions()).toEqual([])
  expect(main().getByText(EMPTY)).toBeInTheDocument()
})

test('a line that another tab deleted already goes like any other', async () => {
  mockHistoryApi({ 'DELETE /history/12': gone })
  await openHistory()

  await userEvent.click(deleteButton('Will demand fall?'))

  await waitFor(() => expect(questions()).toEqual(['Who is the auditor?']))
  expect(main().queryByRole('alert')).not.toBeInTheDocument()
})

test('a line that could not be deleted stays and says why, and can be deleted again', async () => {
  const detail = 'The server is busy. Try again in a moment.'
  let tries = 0
  mockHistoryApi({
    'DELETE /history/12': () => (++tries === 1 ? jsonResponse({ detail }, 503) : noContent()),
  })
  const [line] = await openHistory()

  await userEvent.click(deleteButton('Will demand fall?'))

  expect(await within(line).findByRole('alert')).toHaveTextContent(detail)
  expect(questions()).toHaveLength(2)
  expect(deleteButton('Will demand fall?')).toHaveFocus()
  expect(deleteButton('Will demand fall?')).not.toHaveAttribute('aria-disabled')

  await userEvent.click(deleteButton('Will demand fall?'))
  await waitFor(() => expect(questions()).toEqual(['Who is the auditor?']))
  expect(main().queryByRole('alert')).not.toBeInTheDocument()
})

// ---------- Deleting all ----------

test('“Delete all” asks once more, on the page itself, and says what it does', async () => {
  const confirm = vi.fn()
  vi.stubGlobal('confirm', confirm)
  const fetchMock = mockHistoryApi()
  await startDeletingAll()

  const question = main().getByRole('group', { name: /^Delete all saved answers\?/ })
  expect(question).toHaveTextContent(REMOVES)
  // The button is gone. The focus is on the question, so that a second Enter deletes nothing.
  expect(within(question).getByText(new RegExp(REMOVES))).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await userEvent.keyboard(' ')
  expect(main().queryByRole('button', { name: 'Delete all' })).not.toBeInTheDocument()
  expect(historyRequests(fetchMock)).toEqual(['GET /history'])
  expect(confirm).not.toHaveBeenCalled()
})

test('cancelling deletes nothing, and the focus goes back to the button', async () => {
  const fetchMock = mockHistoryApi()
  await startDeletingAll()

  await userEvent.click(main().getByRole('button', { name: 'Cancel' }))

  expect(main().getByRole('button', { name: 'Delete all' })).toHaveFocus()
  expect(main().queryByText(new RegExp(REMOVES))).not.toBeInTheDocument()
  expect(questions()).toHaveLength(2)
  expect(historyRequests(fetchMock)).toEqual(['GET /history'])
})

test('all answers go once the server has deleted them, and the focus is on the heading', async () => {
  const { route, answer } = slowly()
  const fetchMock = mockHistoryApi({ 'DELETE /history': route })
  await startDeletingAll()
  const button = main().getByRole('button', { name: 'Yes, delete all' })

  await userEvent.dblClick(button)
  expect(historyRequests(fetchMock)).toEqual(['GET /history', 'DELETE /history'])
  expect(questions()).toHaveLength(2)
  expect(main().getByRole('status')).toHaveTextContent('Deleting…')
  expect(button).toHaveAttribute('aria-disabled', 'true')
  expect(button).toHaveFocus()

  await answer(noContent())
  expect(questions()).toEqual([])
  expect(main().getByText(EMPTY)).toBeInTheDocument()
  expect(main().getByRole('status')).toHaveTextContent('Your saved answers are deleted.')
  expect(main().queryByRole('button')).not.toBeInTheDocument()
  expect(heading()).toHaveFocus()
})

test('“Cancel” does nothing once the request is out, because it could not take it back', async () => {
  const { route, answer } = slowly()
  mockHistoryApi({ 'DELETE /history': route })
  await startDeletingAll()
  await userEvent.click(main().getByRole('button', { name: 'Yes, delete all' }))

  await userEvent.click(main().getByRole('button', { name: 'Cancel' }))
  expect(main().getByRole('button', { name: 'Cancel' })).toHaveAttribute('aria-disabled', 'true')
  expect(main().getByRole('status')).toHaveTextContent('Deleting…')

  await answer(noContent())
  expect(questions()).toEqual([])
})

test('when all could not be deleted, the page says why and can try again', async () => {
  const detail = 'The server is busy. Try again in a moment.'
  let tries = 0
  mockHistoryApi({
    'DELETE /history': () => (++tries === 1 ? jsonResponse({ detail }, 503) : noContent()),
  })
  await startDeletingAll()

  await userEvent.click(main().getByRole('button', { name: 'Yes, delete all' }))

  expect(await main().findByRole('alert')).toHaveTextContent(detail)
  expect(questions()).toHaveLength(2)
  expect(main().getByRole('button', { name: 'Yes, delete all' })).toHaveFocus()

  await userEvent.click(main().getByRole('button', { name: 'Yes, delete all' }))
  expect(await main().findByText(EMPTY)).toBeInTheDocument()
  expect(main().queryByRole('alert')).not.toBeInTheDocument()
})

test('deleting works with the keyboard alone', async () => {
  mockHistoryApi()
  await openHistory()

  await userEvent.click(heading()) // start at the top of the page
  await userEvent.tab() // the first question
  await userEvent.tab()
  expect(deleteButton('Will demand fall?')).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await waitFor(() => expect(questions()).toEqual(['Who is the auditor?']))

  while (document.activeElement?.textContent !== 'Delete all') await userEvent.tab()
  await userEvent.keyboard('{Enter}')
  await userEvent.tab()
  expect(main().getByRole('button', { name: 'Yes, delete all' })).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  expect(await main().findByText(EMPTY)).toBeInTheDocument()
})

// ---------- Nobody signed in ----------

test('somebody signed out is told so, asks for nothing private, and comes back after signing in', async () => {
  const fetchMock = mockHistoryApi({ 'POST /session': ANNS_SESSION })
  renderApp('/history')
  await screen.findByText('Server ready')

  expect(heading()).toBeInTheDocument()
  expect(main().getByRole('status')).toHaveTextContent('You are not signed in.')
  expect(historyRequests(fetchMock)).toEqual([])

  await userEvent.click(main().getByRole('link', { name: 'Sign in' }))
  await userEvent.type(screen.getByLabelText('Username'), 'ann')
  await userEvent.type(screen.getByLabelText('Password'), 'four unrelated plain words{Enter}')

  expect(await main().findAllByRole('listitem')).toHaveLength(2)
  expect(heading()).toBeInTheDocument()
})

test('a sign-in that the server has ended is said to have ended, with a way to sign in', async () => {
  mockHistoryApi({ 'GET /history': refused, 'GET /account': refused })
  rememberSignIn(ANN)
  renderApp('/history')

  expect(await main().findByText(ENDED)).toHaveAttribute('role', 'status')
  expect(main().getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/sign-in')
  expect(main().queryByRole('alert')).not.toBeInTheDocument()
  expect(getSignIn()).toBeNull()
})

test('24 hours that end while the page is open take the list with them', async () => {
  vi.useFakeTimers({ now: new Date('2026-12-30T12:00:00Z'), shouldAdvanceTime: true })
  mockHistoryApi()
  rememberSignIn({ ...ANN, expiresAt: '2026-12-31T12:00:00Z' })
  renderApp('/history')
  await main().findAllByRole('listitem')
  act(() => main().getByRole('link', { name: 'Will demand fall?' }).focus())

  act(() => void vi.advanceTimersByTime(24 * 60 * 60 * 1000))

  expect(main().getByText(ENDED)).toBeInTheDocument()
  expect(questions()).toEqual([])
  expect(main().queryByText(/Will demand fall/)).not.toBeInTheDocument()
  expect(heading()).toHaveFocus() // what had the focus is gone
})

test.each([
  ['one', () => userEvent.click(deleteButton('Will demand fall?'))],
  [
    'all',
    async () => {
      await userEvent.click(main().getByRole('button', { name: 'Delete all' }))
      await userEvent.click(main().getByRole('button', { name: 'Yes, delete all' }))
    },
  ],
])('24 hours that ended unnoticed are noticed when the reader deletes %s', async (_what, remove) => {
  const fetchMock = mockHistoryApi()
  vi.useFakeTimers({ now: new Date('2026-12-30T12:00:00Z'), toFake: ['Date'] })
  rememberSignIn({ ...ANN, expiresAt: '2026-12-31T12:00:00Z' })
  renderApp('/history')
  await main().findAllByRole('listitem')

  // The computer slept: the clock moved on, and the page's timer did not run.
  vi.setSystemTime(new Date('2027-01-02T12:00:00Z'))
  await remove()

  expect(await main().findByRole('link', { name: 'Sign in' })).toBeInTheDocument()
  expect(main().getByText(ENDED)).toHaveAttribute('role', 'status')
  expect(questions()).toEqual([])
  expect(heading()).toHaveFocus()
  expect(historyRequests(fetchMock)).toEqual(['GET /history'])
})

// ---------- The next reader ----------

const BOBS: SavedAnswerSummary[] = [{ ...SAVED_ANSWERS[1], id: 21, question: 'Bob’s question?' }]

test('the list goes at once when the reader signs out, and a late one does not come back', async () => {
  const { route, answer } = slowly()
  const fetchMock = mockHistoryApi({ 'GET /history': route })
  rememberSignIn(ANN)
  renderApp('/history')
  await waitFor(() => expect(historyRequests(fetchMock)).toHaveLength(1))

  act(() => forgetSignIn())
  await answer(jsonResponse(SAVED_ANSWERS))

  expect(questions()).toEqual([])
  expect(main().queryByText(/Apple/)).not.toBeInTheDocument()
})

test('the list of the reader before is gone while that of the next one is on its way', async () => {
  const bobs = slowly()
  let asked = 0
  const fetchMock = mockHistoryApi({
    'GET /history': () => (++asked === 1 ? jsonResponse(SAVED_ANSWERS) : bobs.route()),
  })
  await openHistory()

  act(() => rememberSignIn({ ...BOB, username: 'ann' })) // the same name, another sign-in
  expect(questions()).toEqual([])
  expect(main().getByRole('status')).toHaveTextContent(LOADING)

  await waitFor(() => expect(asked).toBe(2))
  await bobs.answer(jsonResponse(BOBS))
  expect(questions()).toEqual(['Bob’s question?'])
  const tokens = fetchMock.mock.calls
    .filter(([url]) => url.endsWith('/history'))
    .map(([, init]) => new Headers(init?.headers).get('Authorization'))
  expect(tokens).toEqual(['Bearer token-of-ann', 'Bearer token-of-bob'])
})

test.each([
  ['before', [0, 1]],
  ['after', [1, 0]],
])('the list of the reader before is never shown, answered %s that of the next one', async (_when, order) => {
  const lists = [slowly(), slowly()]
  let asked = 0
  mockHistoryApi({ 'GET /history': () => lists[asked++].route() })
  rememberSignIn(ANN)
  renderApp('/history')
  await waitFor(() => expect(asked).toBe(1))
  act(() => rememberSignIn(BOB))
  await waitFor(() => expect(asked).toBe(2))

  const answers = [jsonResponse(SAVED_ANSWERS), jsonResponse(BOBS)]
  for (const number of order) {
    await lists[number].answer(answers[number])
    expect(main().queryByText('Will demand fall?')).not.toBeInTheDocument()
  }

  expect(questions()).toEqual(['Bob’s question?'])
})

test('“Delete all” of the reader before, answered late, does not empty the next one’s list', async () => {
  const { route, answer } = slowly()
  let asked = 0
  const fetchMock = mockHistoryApi({
    'GET /history': () => jsonResponse(++asked === 1 ? SAVED_ANSWERS : BOBS),
    'DELETE /history': route,
  })
  await startDeletingAll()
  await userEvent.click(main().getByRole('button', { name: 'Yes, delete all' }))
  await waitFor(() => expect(historyRequests(fetchMock)).toContain('DELETE /history'))

  act(() => rememberSignIn(BOB))
  await main().findByText('Bob’s question?')
  await answer(noContent())

  expect(questions()).toEqual(['Bob’s question?'])
  expect(main().queryByText('Your saved answers are deleted.')).not.toBeInTheDocument()
  expect(main().getByRole('button', { name: 'Delete all' })).toBeInTheDocument()
})
