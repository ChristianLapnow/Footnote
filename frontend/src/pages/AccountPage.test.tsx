import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { forgetSignIn, getSignIn, rememberSignIn } from '../account'
import { ACCOUNTS_ON, ANN, ANNS_SESSION } from '../test/accounts'
import { jsonResponse, mockApi, noContent, renderApp, requestsMade } from '../test/helpers'

const ENDED = 'Your sign-in has ended. Sign in again.'

beforeEach(() => {
  rememberSignIn(ANN)
})

afterEach(() => {
  vi.useRealTimers()
})

/** A fake API where Ann's sign-in is good, plus whatever a test adds. */
function mockAnnsApi(routes: Parameters<typeof mockApi>[0] = {}) {
  return mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /account': { username: 'ann', created_at: '2026-12-30T12:00:00Z' },
    ...routes,
  })
}

function main() {
  return within(screen.getByRole('main'))
}

function changeForm() {
  return within(screen.getByRole('form', { name: 'Change your password' }))
}

function deleteForm() {
  return within(screen.getByRole('form', { name: 'Delete your account' }))
}

async function changePasswordTo(newPassword: string) {
  await userEvent.type(changeForm().getByLabelText('Current password'), 'the old password')
  await userEvent.type(changeForm().getByLabelText('New password'), newPassword)
  await userEvent.click(changeForm().getByRole('button', { name: 'Change password' }))
}

async function deleteWith(password: string) {
  await userEvent.type(deleteForm().getByLabelText('Password'), password)
  await userEvent.click(deleteForm().getByRole('button', { name: 'Delete account' }))
}

/** The JSON body of the request a fake API received at `path`. */
function bodySent(fetchMock: ReturnType<typeof mockApi>, path: string) {
  const call = fetchMock.mock.calls.find(([url]) => url === `http://api.test${path}`)
  return JSON.parse(String(call?.[1]?.body))
}

function countOf(fetchMock: ReturnType<typeof mockApi>, request: string) {
  return requestsMade(fetchMock).filter((made) => made === request).length
}

test('says who is signed in and for how long, and checks that with the server', async () => {
  const fetchMock = mockAnnsApi()
  renderApp('/account')

  expect(screen.getByRole('heading', { name: 'Your account', level: 1 })).toBeInTheDocument()
  expect(main().getByText(/^Signed in as/)).toHaveTextContent('Signed in as ann.')
  expect(
    main().getByText(
      'You stay signed in for up to 24 hours, in this tab. A new tab may ask you to sign in again.',
    ),
  ).toBeInTheDocument()
  await screen.findByText('Server ready')
  expect(requestsMade(fetchMock)).toContain('GET /account')
})

test('the page leads to the saved answers', async () => {
  mockAnnsApi({ 'GET /history': [] })
  renderApp('/account')

  await userEvent.click(main().getByRole('link', { name: 'Your saved answers' }))

  expect(main().getByRole('heading', { name: 'Your saved answers', level: 1 })).toBeInTheDocument()
  expect(await main().findByText(/^No saved answers yet/)).toBeInTheDocument()
})

test('the token is nowhere on the page', async () => {
  mockAnnsApi()
  renderApp('/account')
  await screen.findByText('Server ready')
  expect(main().getByText(/^Signed in as/)).toBeInTheDocument()

  expect(document.documentElement.outerHTML).not.toContain(ANN.token)
})

test('a sign-in that the server has ended is said to have ended, and the page forgets it', async () => {
  mockAnnsApi({ 'GET /account': () => jsonResponse({ detail: ENDED }, 401) })
  renderApp('/account')

  expect(await main().findByRole('status')).toHaveTextContent(ENDED)
  expect(main().getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/sign-in')
  expect(screen.queryByText(/Signed in as/)).not.toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'ann' })).not.toBeInTheDocument()
  expect(main().queryByRole('form')).not.toBeInTheDocument()
  expect(getSignIn()).toBeNull()
})

test('a sign-in that runs out while the page is open is said to have ended', () => {
  vi.useFakeTimers({ now: new Date('2026-12-30T12:00:00Z') })
  rememberSignIn({ ...ANN, expiresAt: '2026-12-31T12:00:00Z' })
  mockAnnsApi()
  renderApp('/account')
  expect(main().getByText(/^Signed in as/)).toBeInTheDocument()

  act(() => vi.advanceTimersByTime(24 * 60 * 60 * 1000))

  expect(main().getByRole('status')).toHaveTextContent(ENDED)
  expect(screen.queryByText(/Signed in as/)).not.toBeInTheDocument()
})

test('a server that cannot be reached is reported, and the reader stays signed in', async () => {
  mockAnnsApi({
    'GET /account': () => {
      throw new TypeError('Failed to fetch')
    },
  })
  renderApp('/account')

  expect(await main().findByRole('alert')).toHaveTextContent(
    'Can’t reach the server. Check your connection and try again.',
  )
  expect(main().getByText(/^Signed in as/)).toBeInTheDocument()
  expect(main().getByRole('button', { name: 'Sign out' })).toBeInTheDocument()
})

test('signing out ends the sign-in on the server and here', async () => {
  const fetchMock = mockAnnsApi({ 'DELETE /session': noContent })
  renderApp('/account')
  await screen.findByText('Server ready')

  await userEvent.click(main().getByRole('button', { name: 'Sign out' }))

  expect(main().getByRole('status')).toHaveTextContent('You are signed out.')
  expect(main().getByRole('link', { name: 'Sign in' })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'ann' })).not.toBeInTheDocument()
  expect(getSignIn()).toBeNull()
  expect(countOf(fetchMock, 'DELETE /session')).toBe(1)
  // The button is gone, so the keyboard is taken to the top of what replaced it.
  expect(screen.getByRole('heading', { name: 'Your account' })).toHaveFocus()
})

test('signing out works without the server, and says what that means', async () => {
  mockAnnsApi({
    'DELETE /session': () => {
      throw new TypeError('Failed to fetch')
    },
  })
  renderApp('/account')

  await userEvent.click(main().getByRole('button', { name: 'Sign out' }))

  expect(getSignIn()).toBeNull()
  expect(sessionStorage.length).toBe(0)
  await waitFor(() =>
    expect(main().getByRole('status')).toHaveTextContent(
      'You are signed out in this tab. The server did not confirm it, so it may keep the sign-in open until the 24 hours are over.',
    ),
  )
})

test('changing the password sends both, says so, and keeps this sign-in', async () => {
  const fetchMock = mockAnnsApi({ 'POST /account/password': noContent })
  renderApp('/account')

  await changePasswordTo('four unrelated plain words')

  expect(await main().findByRole('status')).toHaveTextContent(
    'Your password is changed. Every other sign-in of this account has ended.',
  )
  expect(bodySent(fetchMock, '/account/password')).toEqual({
    password: 'the old password',
    new_password: 'four unrelated plain words',
  })
  expect(changeForm().getByLabelText('Current password')).toHaveValue('')
  expect(changeForm().getByLabelText('New password')).toHaveValue('')
  expect(getSignIn()).toEqual(ANN)
})

test.each([
  [400, 'A password needs at least 15 characters. A few unrelated words work well.'],
  [403, 'That password is wrong.'],
  [429, 'Too many wrong passwords. Try again in 15 minutes.'],
  [503, 'The server is busy. Try again in a moment.'],
])('a refused change (%i) shows the API’s sentence: %s', async (status, detail) => {
  mockAnnsApi({ 'POST /account/password': () => jsonResponse({ detail }, status) })
  renderApp('/account')

  await changePasswordTo('too short')

  expect(await main().findByRole('alert')).toHaveTextContent(detail)
  expect(changeForm().getByRole('button', { name: 'Change password' })).toHaveFocus()
  expect(getSignIn()).toEqual(ANN)
})

test('a refusal does not stand next to the good news of the change before it', async () => {
  let changes = 0
  mockAnnsApi({
    'POST /account/password': () =>
      ++changes === 1 ? noContent() : jsonResponse({ detail: 'That password is wrong.' }, 403),
  })
  renderApp('/account')
  await changePasswordTo('four unrelated plain words')
  await main().findByText(/^Your password is changed/)

  await changePasswordTo('five unrelated and plain words')

  expect(await main().findByRole('alert')).toHaveTextContent('That password is wrong.')
  expect(main().queryByText(/^Your password is changed/)).not.toBeInTheDocument()
})

test('a change that finds the sign-in ended says that instead', async () => {
  mockAnnsApi({ 'POST /account/password': () => jsonResponse({ detail: ENDED }, 401) })
  renderApp('/account')

  await changePasswordTo('four unrelated plain words')

  expect(await main().findByText(ENDED)).toBeInTheDocument()
  expect(main().queryByRole('form')).not.toBeInTheDocument()
  expect(getSignIn()).toBeNull()
})

test('deleting says what goes, asks for the password, and signs the reader out', async () => {
  const fetchMock = mockAnnsApi({ 'POST /account/delete': noContent })
  renderApp('/account')
  expect(deleteForm().getByRole('button', { name: 'Delete account' })).toHaveAccessibleDescription(
    /your username, your password, your watchlist, your saved answers and every sign-in from.*cannot be undone/,
  )

  await deleteWith('the old password')

  expect(await main().findByText('Your account is deleted.')).toHaveAttribute('role', 'status')
  expect(bodySent(fetchMock, '/account/delete')).toEqual({ password: 'the old password' })
  expect(getSignIn()).toBeNull()
  expect(screen.queryByRole('link', { name: 'ann' })).not.toBeInTheDocument()
  expect(main().queryByRole('form')).not.toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'Your account' })).toHaveFocus()
})

test.each([
  [403, 'That password is wrong.'],
  [429, 'Too many wrong passwords. Try again in 15 minutes.'],
  [503, 'The server is busy. Try again in a moment.'],
])('a refused deletion (%i) shows the API’s sentence: %s', async (status, detail) => {
  mockAnnsApi({ 'POST /account/delete': () => jsonResponse({ detail }, status) })
  renderApp('/account')

  await deleteWith('not the password')

  expect(await main().findByRole('alert')).toHaveTextContent(detail)
  expect(getSignIn()).toEqual(ANN)
})

test('a slow server gets one change and one deletion, however often the reader presses', async () => {
  const never = () => new Promise<Response>(() => {})
  const fetchMock = mockAnnsApi({ 'POST /account/password': never, 'POST /account/delete': never })
  renderApp('/account')

  await changePasswordTo('four unrelated plain words')
  const change = changeForm().getByRole('button', { name: 'Change password' })
  await userEvent.dblClick(change)
  await userEvent.keyboard('{Enter}')
  expect(change).toHaveAttribute('aria-disabled', 'true')
  expect(change).toHaveFocus()

  await deleteWith('the old password')
  const remove = deleteForm().getByRole('button', { name: 'Delete account' })
  await userEvent.dblClick(remove)
  await userEvent.keyboard('{Enter}')
  expect(remove).toHaveAttribute('aria-disabled', 'true')
  expect(remove).toHaveFocus()

  expect(countOf(fetchMock, 'POST /account/password')).toBe(1)
  expect(countOf(fetchMock, 'POST /account/delete')).toBe(1)
})

test('somebody who moves on while their account is being deleted is signed out all the same', async () => {
  let answer: (response: Response) => void = () => {}
  mockAnnsApi({
    'POST /account/delete': () =>
      new Promise<Response>((resolve) => {
        answer = resolve
      }),
  })
  renderApp('/account')
  await deleteWith('the old password')
  await userEvent.click(screen.getByRole('link', { name: /^Footnote/ }))

  await act(async () => answer(noContent()))

  expect(getSignIn()).toBeNull()
  expect(screen.queryByRole('link', { name: 'ann' })).not.toBeInTheDocument()
})

test('a deletion that is answered late does not sign out somebody who signed in since', async () => {
  let answer: (response: Response) => void = () => {}
  mockAnnsApi({
    'POST /account/delete': () =>
      new Promise<Response>((resolve) => {
        answer = resolve
      }),
  })
  renderApp('/account')
  await deleteWith('the old password')
  const bob = { ...ANN, username: 'bob', token: 'token-of-bob' }
  act(() => rememberSignIn(bob))

  await act(async () => answer(noContent()))

  expect(getSignIn()).toEqual(bob)
})

test('“Show password” shows both passwords of the form it is in', async () => {
  mockAnnsApi()
  renderApp('/account')

  await userEvent.click(changeForm().getByRole('checkbox', { name: 'Show password' }))

  expect(changeForm().getByLabelText('Current password')).toHaveAttribute('type', 'text')
  expect(changeForm().getByLabelText('New password')).toHaveAttribute('type', 'text')
  expect(deleteForm().getByLabelText('Password')).toHaveAttribute('type', 'password')
})

test('password managers are told which password is which, and whose', () => {
  mockAnnsApi()
  renderApp('/account')

  expect(changeForm().getByLabelText('Current password')).toHaveAttribute(
    'autocomplete',
    'current-password',
  )
  expect(changeForm().getByLabelText('New password')).toHaveAttribute('autocomplete', 'new-password')
  // Without the name, a manager could save the new password for nobody, and it cannot be reset.
  const form = screen.getByRole('form', { name: 'Change your password' })
  expect(form.querySelector('input[autocomplete="username"]')).toHaveValue('ann')
})

test('somebody signed out gets a way to sign in, and comes back here after that', async () => {
  const fetchMock = mockAnnsApi({ 'POST /session': ANNS_SESSION, 'DELETE /session': noContent })
  renderApp('/account')
  await userEvent.click(main().getByRole('button', { name: 'Sign out' }))

  await userEvent.click(main().getByRole('link', { name: 'Sign in' }))
  await userEvent.type(screen.getByLabelText('Username'), 'ann')
  await userEvent.type(screen.getByLabelText('Password'), 'the old password{Enter}')

  expect(await main().findByText(/^Signed in as/)).toBeInTheDocument()
  expect(countOf(fetchMock, 'POST /session')).toBe(1)
})

test('somebody who was never signed in is told so, and nothing private is asked for', async () => {
  forgetSignIn()
  const fetchMock = mockAnnsApi()
  renderApp('/account')
  await screen.findByText('Server ready')

  expect(main().getByText('You are not signed in.')).toBeInTheDocument()
  expect(main().getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/sign-in')
  expect(requestsMade(fetchMock)).toEqual(['GET /health'])
})
