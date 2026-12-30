import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, test, vi } from 'vitest'
import { forgetSignIn, getSignIn, rememberSignIn } from '../account'
import { ACCOUNTS_ON, ANN } from '../test/accounts'
import { jsonResponse, mockApi, renderApp, requestsMade } from '../test/helpers'

afterEach(() => {
  vi.useRealTimers()
})

/** The band at the top of the page. */
function header() {
  return within(screen.getByRole('banner'))
}

test('a server without accounts shows no way to sign in', async () => {
  mockApi({ 'GET /health': { status: 'ok', database: 'ok', accounts: 'off' } })
  renderApp('/')

  await screen.findByText('Server ready')
  expect(header().queryByRole('link', { name: 'Sign in' })).not.toBeInTheDocument()
  expect(header().queryByRole('navigation')).not.toBeInTheDocument()
})

test('a server older than accounts shows no way to sign in either', async () => {
  mockApi({ 'GET /health': { status: 'ok', database: 'ok' } })
  renderApp('/')

  await screen.findByText('Server ready')
  expect(header().queryByRole('link', { name: 'Sign in' })).not.toBeInTheDocument()
})

test('a server with accounts offers to sign in', async () => {
  mockApi({ 'GET /health': ACCOUNTS_ON })
  renderApp('/')

  expect(await header().findByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/sign-in')
})

test('somebody signed in sees their name, linking to their account, before the server answers', () => {
  mockApi({ 'GET /health': () => new Promise<Response>(() => {}) })
  rememberSignIn(ANN)
  renderApp('/')

  expect(header().getByRole('link', { name: 'ann' })).toHaveAttribute('href', '/account')
  expect(header().queryByRole('link', { name: 'Sign in' })).not.toBeInTheDocument()
})

test('the name goes when the sign-in is forgotten', async () => {
  mockApi({ 'GET /health': ACCOUNTS_ON })
  rememberSignIn(ANN)
  renderApp('/')
  await screen.findByText('Server ready')

  act(() => forgetSignIn())

  expect(header().queryByRole('link', { name: 'ann' })).not.toBeInTheDocument()
  expect(header().getByRole('link', { name: 'Sign in' })).toBeInTheDocument()
})

test('the name goes when the sign-in runs out while the page is open', () => {
  vi.useFakeTimers({ now: new Date('2026-12-30T12:00:00Z') })
  mockApi({ 'GET /health': ACCOUNTS_ON })
  rememberSignIn({ ...ANN, expiresAt: '2026-12-31T12:00:00Z' })
  renderApp('/')
  expect(header().getByRole('link', { name: 'ann' })).toBeInTheDocument()

  act(() => vi.advanceTimersByTime(24 * 60 * 60 * 1000))

  expect(header().queryByRole('link', { name: 'ann' })).not.toBeInTheDocument()
})

test('the health of the server is asked for once, also when the reader moves between pages', async () => {
  const fetchMock = mockApi({ 'GET /health': ACCOUNTS_ON })
  renderApp('/no/such/page')
  await userEvent.click(screen.getByRole('link', { name: 'Search for a company' }))
  await screen.findByLabelText('Ticker')

  const checks = requestsMade(fetchMock).filter((request) => request === 'GET /health')
  expect(checks).toEqual(['GET /health'])
})

test('the name goes once the server says that the sign-in has ended', async () => {
  mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /account': () => jsonResponse({ detail: 'Your sign-in has ended. Sign in again.' }, 401),
  })
  rememberSignIn(ANN)
  renderApp('/')

  expect(await header().findByRole('link', { name: 'Sign in' })).toBeInTheDocument()
  expect(header().queryByRole('link', { name: 'ann' })).not.toBeInTheDocument()
  expect(getSignIn()).toBeNull()
})

test('the name stays when the server cannot say whether the sign-in still counts', async () => {
  const fetchMock = mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /account': () => jsonResponse({ detail: 'The server is busy.' }, 503),
  })
  rememberSignIn(ANN)
  renderApp('/')

  await waitFor(() => expect(requestsMade(fetchMock)).toContain('GET /account'))
  await screen.findByText('Server ready')
  expect(header().getByRole('link', { name: 'ann' })).toBeInTheDocument()
})
