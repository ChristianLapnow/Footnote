import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode } from 'react'
import { MemoryRouter } from 'react-router'
import { expect, test } from 'vitest'
import { getSignIn, rememberSignIn } from '../account'
import App, { AppRoutes } from '../App'
import { ACCOUNTS_ON, ANN, ANNS_SESSION } from '../test/accounts'
import { APPLE, READY_FILING, RISK_FACTORS } from '../test/data'
import { jsonResponse, mockApi, noContent, renderApp, requestsMade } from '../test/helpers'

const PASSWORD = 'four unrelated plain words'

/** Fill in the form and press the button. */
async function signInAs(username: string, password = PASSWORD) {
  await userEvent.type(screen.getByLabelText('Username'), username)
  await userEvent.type(screen.getByLabelText('Password'), password)
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}

/** A route whose answer comes when the test says so. */
function slowly() {
  let answer: (response: Response) => void = () => {}
  const route = () =>
    new Promise<Response>((resolve) => {
      answer = resolve
    })
  return { route, answer: (response: Response) => act(async () => answer(response)) }
}

function signInRequests(fetchMock: ReturnType<typeof mockApi>) {
  return requestsMade(fetchMock).filter((request) => request === 'POST /session')
}

test('the boxes have labels, and tell password managers and phones what they are', () => {
  mockApi({})
  renderApp('/sign-in')

  expect(screen.getByRole('heading', { name: 'Sign in', level: 1 })).toBeInTheDocument()
  const username = screen.getByLabelText('Username')
  expect(username).toHaveAttribute('autocomplete', 'username')
  // A phone would otherwise start the name with a capital and mark it as misspelled.
  expect(username).toHaveAttribute('autocapitalize', 'none')
  expect(username).toHaveAttribute('spellcheck', 'false')
  const password = screen.getByLabelText('Password')
  expect(password).toHaveAttribute('autocomplete', 'current-password')
  expect(password).toHaveAttribute('type', 'password')
})

test('signing in goes back to the page the reader came from', async () => {
  const fetchMock = mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /companies/AAPL': APPLE,
    'POST /session': ANNS_SESSION,
  })
  renderApp('/company/AAPL')
  await userEvent.click(await screen.findByRole('link', { name: 'Sign in' }))

  await signInAs('ann')

  expect(await screen.findByRole('heading', { name: 'Apple Inc.' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'ann' })).toHaveAttribute('href', '/account')
  expect(getSignIn()).toEqual(ANN)
  const sent = fetchMock.mock.calls.find(([url]) => url.endsWith('/session'))
  expect(JSON.parse(String(sent?.[1]?.body))).toEqual({ username: 'ann', password: PASSWORD })
})

test('the part of the address after the question mark is kept too', async () => {
  mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/13': RISK_FACTORS,
    'POST /session': ANNS_SESSION,
  })
  renderApp('/filings/7?section=13')
  await userEvent.click(await screen.findByRole('link', { name: 'Sign in' }))

  await signInAs('ann')

  expect(await screen.findByText('Demand for phones may fall.')).toBeInTheDocument()
})

test('pressing Sign in at the top of the sign-in page does not lose the page before', async () => {
  mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /companies/AAPL': APPLE,
    'POST /session': ANNS_SESSION,
  })
  renderApp('/company/AAPL')
  await userEvent.click(await screen.findByRole('link', { name: 'Sign in' }))
  await userEvent.click(screen.getByRole('link', { name: 'Sign in' }))

  await signInAs('ann')

  expect(await screen.findByRole('heading', { name: 'Apple Inc.' })).toBeInTheDocument()
})

test.each([
  ['nothing', undefined],
  ['something that is not an address', 7],
  ['another site', 'https://elsewhere.example/'],
  ['another site without its protocol', '//elsewhere.example/'],
  ['another site with a backslash', '/\\elsewhere.example/'],
  ['another site with a tab in between', '/\t/elsewhere.example/'],
  ['a script', 'javascript:alert(1)'],
])('signing in goes to the home page when the page before is %s', async (_what, from) => {
  mockApi({ 'POST /session': ANNS_SESSION })
  renderApp({ pathname: '/sign-in', state: { from } })

  await signInAs('ann')

  expect(await screen.findByLabelText('Ticker')).toBeInTheDocument()
})

test('spaces around the username are dropped, and the password is sent as typed', async () => {
  const fetchMock = mockApi({ 'POST /session': ANNS_SESSION })
  renderApp('/sign-in')

  await signInAs(' ann ', ' four unrelated plain words ')

  await waitFor(() => expect(signInRequests(fetchMock)).toHaveLength(1))
  const sent = fetchMock.mock.calls.find(([url]) => url.endsWith('/session'))
  expect(JSON.parse(String(sent?.[1]?.body))).toEqual({
    username: 'ann',
    password: ' four unrelated plain words ',
  })
})

test('pressing Enter in the password box signs in too', async () => {
  const fetchMock = mockApi({ 'POST /session': ANNS_SESSION })
  renderApp('/sign-in')

  await userEvent.type(screen.getByLabelText('Username'), 'ann')
  await userEvent.type(screen.getByLabelText('Password'), `${PASSWORD}{Enter}`)

  expect(await screen.findByLabelText('Ticker')).toBeInTheDocument()
  expect(signInRequests(fetchMock)).toHaveLength(1)
})

test('with a box left empty, nothing is sent', async () => {
  const fetchMock = mockApi({ 'POST /session': ANNS_SESSION })
  renderApp('/sign-in')

  await userEvent.type(screen.getByLabelText('Username'), 'ann{Enter}')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))

  expect(signInRequests(fetchMock)).toEqual([])
})

test.each([
  [401, 'The username or password is wrong.'],
  [429, 'Too many wrong passwords. Try again in 15 minutes.'],
  [503, 'Accounts are turned off on this server.'],
  [503, 'Accounts are not set up on this server: IP_HASH_KEY is missing.'],
  [503, 'The server is busy. Try again in a moment.'],
])('a refusal (%i) shows the API’s sentence and keeps the username: %s', async (status, detail) => {
  mockApi({ 'POST /session': () => jsonResponse({ detail }, status) })
  renderApp('/sign-in')

  await signInAs('ann')

  expect(await screen.findByRole('alert')).toHaveTextContent(detail)
  expect(screen.getByLabelText('Username')).toHaveValue('ann')
  expect(screen.getByRole('button', { name: 'Sign in' })).toHaveFocus()
  expect(getSignIn()).toBeNull()
})

test('after a refusal the reader can try again', async () => {
  let tries = 0
  const fetchMock = mockApi({
    'POST /session': () =>
      ++tries === 1
        ? jsonResponse({ detail: 'The username or password is wrong.' }, 401)
        : jsonResponse(ANNS_SESSION),
  })
  renderApp('/sign-in')
  await signInAs('ann')
  await screen.findByRole('alert')

  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))

  expect(await screen.findByLabelText('Ticker')).toBeInTheDocument()
  expect(signInRequests(fetchMock)).toHaveLength(2)
})

test('a server that cannot be reached is reported plainly', async () => {
  mockApi({
    'POST /session': () => {
      throw new TypeError('Failed to fetch')
    },
  })
  renderApp('/sign-in')

  await signInAs('ann')

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Can’t reach the server. Check your connection and try again.',
  )
})

test('a slow server gets one request, however often the reader presses', async () => {
  const { route, answer } = slowly()
  const fetchMock = mockApi({ 'POST /session': route })
  renderApp('/sign-in')
  await userEvent.type(screen.getByLabelText('Username'), 'ann')
  await userEvent.type(screen.getByLabelText('Password'), PASSWORD)
  const button = screen.getByRole('button', { name: 'Sign in' })

  await userEvent.dblClick(button)
  await userEvent.keyboard('{Enter}')
  await userEvent.type(screen.getByLabelText('Password'), '{Enter}')
  await userEvent.click(button)

  expect(signInRequests(fetchMock)).toHaveLength(1)
  expect(screen.getByText('Signing in…')).toHaveAttribute('role', 'status')
  expect(button).toHaveAttribute('aria-disabled', 'true')
  expect(button).toHaveFocus() // the keyboard keeps its place while it waits

  await answer(jsonResponse(ANNS_SESSION))
  expect(await screen.findByLabelText('Ticker')).toBeInTheDocument()
})

test('somebody who moves on while a slow server signs them in is not pulled away', async () => {
  const { route, answer } = slowly()
  mockApi({ 'POST /session': route, 'GET /companies/AAPL': APPLE })
  renderApp({ pathname: '/sign-in', state: { from: '/company/AAPL' } })
  await signInAs('ann')
  await userEvent.click(screen.getByRole('link', { name: /^Footnote/ }))

  await answer(jsonResponse(ANNS_SESSION))

  expect(screen.getByRole('link', { name: 'ann' })).toBeInTheDocument()
  expect(screen.getByText(/^Read what a company told the SEC/)).toBeInTheDocument() // still the home page
})

test('“already signed in” does not flash by while signing in', async () => {
  mockApi({ 'POST /session': ANNS_SESSION, 'GET /companies/AAPL': APPLE })
  renderApp({ pathname: '/sign-in', state: { from: '/company/AAPL' } })
  const shown: (string | null)[] = []
  const watcher = new MutationObserver((changes) => {
    for (const change of changes) {
      change.addedNodes.forEach((node) => shown.push(node.textContent))
    }
  })
  watcher.observe(document.body, { childList: true, subtree: true })

  await signInAs('ann')
  await screen.findByRole('heading', { name: 'Apple Inc.' })
  watcher.disconnect()

  expect(shown).toContainEqual(expect.stringContaining('Apple Inc.'))
  expect(shown).not.toContainEqual(expect.stringContaining('already signed in'))
})

test('Back, after signing in, does not lead to the form again', async () => {
  mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /companies/AAPL': APPLE,
    'POST /session': ANNS_SESSION,
  })
  window.history.replaceState(null, '', '/no/such/page')
  render(<App />) // the real router, so that the real history is used
  await userEvent.click(await screen.findByRole('link', { name: 'Sign in' }))
  await signInAs('ann')
  await screen.findByRole('heading', { name: 'Page not found' })

  const moved = new Promise((resolve) => window.addEventListener('popstate', resolve, { once: true }))
  window.history.back()
  await act(() => moved)

  expect(window.location.pathname).toBe('/no/such/page')
  window.history.replaceState(null, '', '/')
})

test('“Show password” shows the letters and hides them again', async () => {
  mockApi({})
  renderApp('/sign-in')
  const show = screen.getByRole('checkbox', { name: 'Show password' })

  await userEvent.click(show)
  expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'text')

  await userEvent.click(show)
  expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password')
})

test('somebody already signed in is told so instead of getting a form', () => {
  mockApi({})
  rememberSignIn(ANN)
  renderApp('/sign-in')

  const main = within(screen.getByRole('main'))
  expect(main.getByText(/You are already signed in as/)).toHaveTextContent('ann')
  expect(main.getByRole('link', { name: 'Your account' })).toHaveAttribute('href', '/account')
  expect(main.queryByRole('button')).not.toBeInTheDocument()
  expect(main.queryByLabelText('Password')).not.toBeInTheDocument()
})

test('a sign-in that the server has ended does not stand in the way of a new one', async () => {
  mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /account': () => jsonResponse({ detail: 'Your sign-in has ended. Sign in again.' }, 401),
  })
  rememberSignIn(ANN)
  renderApp('/sign-in')

  expect(await screen.findByLabelText('Password')).toBeInTheDocument()
  expect(screen.queryByText(/already signed in/)).not.toBeInTheDocument()
})

test.each([
  ['in the order they were asked for', [0, 1]],
  ['the other way round', [1, 0]],
])('of two sign-ins on a slow server the last one counts, answered %s', async (_order, order) => {
  const waiting: ((response: Response) => void)[] = []
  mockApi({ 'POST /session': () => new Promise<Response>((resolve) => waiting.push(resolve)) })
  const sessions = [ANNS_SESSION, { ...ANNS_SESSION, username: 'bob', token: 'token-of-bob' }]
  for (const { username } of sessions) {
    cleanup() // the reader leaves the form while the server is still busy with it
    renderApp('/sign-in')
    await signInAs(username)
  }

  for (const number of order) {
    await act(async () => waiting[number](jsonResponse(sessions[number])))
  }

  expect(getSignIn()?.username).toBe('bob')
})

test.each([
  ['first', [0, 1]],
  ['last', [1, 0]],
])('a sign-in that worked is kept when the one sent after it failed, answered %s', async (_when, order) => {
  const waiting: ((response: Response) => void)[] = []
  mockApi({ 'POST /session': () => new Promise<Response>((resolve) => waiting.push(resolve)) })
  for (let sent = 0; sent < 2; sent++) {
    cleanup() // the reader leaves the form while the server is still busy with it
    renderApp('/sign-in')
    await signInAs('ann')
  }

  const answers = [
    jsonResponse(ANNS_SESSION),
    jsonResponse({ detail: 'The server is busy. Try again in a moment.' }, 503),
  ]
  for (const number of order) {
    await act(async () => waiting[number](answers[number]))
  }

  expect(getSignIn()?.username).toBe('ann')
})

test.each([
  ['signed out', 'Sign out', 'DELETE /session', null],
  ['deleted the account', 'Delete account', 'POST /account/delete', null],
  ['changed the password', 'Change password', 'POST /account/password', ANNS_SESSION.token],
])('a sign-in answered after the reader %s no longer counts', async (_what, name, request, token) => {
  const waiting: ((response: Response) => void)[] = []
  const fetchMock = mockApi({
    'POST /session': () => new Promise<Response>((resolve) => waiting.push(resolve)),
    'DELETE /session': noContent,
    'POST /account/delete': noContent,
    'POST /account/password': noContent,
    'GET /account': { username: 'ann', created_at: '2026-12-30T16:12:00Z' },
  })
  for (let sent = 0; sent < 2; sent++) {
    cleanup() // the reader leaves the form while the server is still busy with it
    renderApp('/sign-in')
    await signInAs('ann')
  }
  await act(async () => waiting[0](jsonResponse(ANNS_SESSION)))
  await userEvent.click(screen.getByRole('link', { name: 'ann' }))
  const button = await screen.findByRole('button', { name })
  for (const box of button.closest('form')?.querySelectorAll('input[type=password]') ?? []) {
    await userEvent.type(box, PASSWORD)
  }
  await userEvent.click(button)
  expect(requestsMade(fetchMock)).toContain(request)

  await act(async () => waiting[1](jsonResponse({ ...ANNS_SESSION, token: 'token-of-the-second' })))

  expect(getSignIn()?.token ?? null).toBe(token)
})

test('a device whose clock is days ahead is told so, instead of nothing happening', async () => {
  mockApi({ 'POST /session': { ...ANNS_SESSION, expires_at: '2020-01-01T12:00:00Z' } })
  renderApp('/sign-in')

  await signInAs('ann')

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'This worked, but the clock of this device looks wrong, so your sign-in already counts as over. Correct the clock, then sign in.',
  )
  expect(screen.getByRole('button', { name: 'Sign in' })).not.toHaveAttribute('aria-disabled')
})

test('signing in also works in development, where React mounts every component twice', async () => {
  mockApi({ 'POST /session': ANNS_SESSION })
  render(
    // On the outside, as in main.tsx. Inside the router it would not mount anything twice.
    <StrictMode>
      <MemoryRouter initialEntries={['/sign-in']}>
        <AppRoutes />
      </MemoryRouter>
    </StrictMode>,
  )

  await signInAs('ann')

  expect(await screen.findByLabelText('Ticker')).toBeInTheDocument()
})
