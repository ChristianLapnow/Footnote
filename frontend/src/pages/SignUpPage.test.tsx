import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'
import { getSignIn, rememberSignIn } from '../account'
import { ACCOUNTS_ON, ANN, ANNS_SESSION } from '../test/accounts'
import { APPLE } from '../test/data'
import { jsonResponse, mockApi, renderApp, requestsMade } from '../test/helpers'

const PASSWORD = 'four unrelated plain words'

/** Fill in the form and press the button. */
async function signUpAs(username: string, password = PASSWORD) {
  await userEvent.type(screen.getByLabelText('Username'), username)
  await userEvent.type(screen.getByLabelText('Password'), password)
  await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
}

function signUpRequests(fetchMock: ReturnType<typeof mockApi>) {
  return requestsMade(fetchMock).filter((request) => request === 'POST /account')
}

test('the boxes have labels, say what is asked of them, and offer to make up a password', () => {
  mockApi({})
  renderApp('/sign-up')

  expect(screen.getByRole('heading', { name: 'Create an account', level: 1 })).toBeInTheDocument()
  const username = screen.getByLabelText('Username')
  expect(username).toHaveAttribute('autocomplete', 'username')
  expect(username).toHaveAccessibleDescription(/3 to 30 letters, digits, - or _/)
  const password = screen.getByLabelText('Password')
  expect(password).toHaveAttribute('autocomplete', 'new-password')
  expect(password).toHaveAccessibleDescription(/At least 15 characters/)
})

test('the page says what an account is for', () => {
  mockApi({})
  renderApp('/sign-up')

  expect(
    screen.getByText('An account keeps a list of companies you watch and the answers you get.'),
  ).toBeInTheDocument()
})

test('the reader is told, before the button, that a forgotten password cannot be reset', () => {
  mockApi({})
  renderApp('/sign-up')

  const warning = screen.getByText(
    'Footnote does not ask for an email address, so a forgotten password cannot be reset. The account would be lost.',
  )
  const button = screen.getByRole('button', { name: 'Create account' })
  expect(warning.compareDocumentPosition(button)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
  // Somebody going from box to button with a screen reader would skip the text, so the button says it.
  expect(button).toHaveAccessibleDescription(warning.textContent)
})

test('creating an account signs the reader in and goes back to the page they came from', async () => {
  const fetchMock = mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /companies/AAPL': APPLE,
    'POST /account': () => jsonResponse(ANNS_SESSION, 201),
  })
  renderApp('/company/AAPL')
  await userEvent.click(await screen.findByRole('link', { name: 'Sign in' }))
  await userEvent.click(screen.getByRole('link', { name: 'Create an account' }))

  await signUpAs(' Ann ')

  expect(await screen.findByRole('heading', { name: 'Apple Inc.' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'ann' })).toBeInTheDocument()
  expect(getSignIn()).toEqual(ANN)
  const sent = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST')
  expect(JSON.parse(String(sent?.[1]?.body))).toEqual({ username: 'Ann', password: PASSWORD })
})

test.each([
  ['main', 'under the form'],
  ['banner', 'at the top'],
])('the link to sign in (%s, %s) keeps the page the reader came from', async (part) => {
  mockApi({
    'GET /health': ACCOUNTS_ON,
    'GET /companies/AAPL': APPLE,
    'POST /session': ANNS_SESSION,
  })
  renderApp({ pathname: '/sign-up', state: { from: '/company/AAPL' } })
  await screen.findByText('Server ready')
  await userEvent.click(within(screen.getByRole(part)).getByRole('link', { name: 'Sign in' }))

  await userEvent.type(screen.getByLabelText('Username'), 'ann')
  await userEvent.type(screen.getByLabelText('Password'), `${PASSWORD}{Enter}`)

  expect(await screen.findByRole('heading', { name: 'Apple Inc.' })).toBeInTheDocument()
})

test.each([
  [400, 'A username is 3 to 30 letters, digits, - or _, and starts with a letter or a digit.'],
  [400, 'A password needs at least 15 characters. A few unrelated words work well.'],
  [400, 'A password can have at most 128 characters.'],
  [400, 'A password must not contain the username or the name of this site.'],
  [400, 'That password is too easy to guess. Choose another.'],
  [409, 'That username is taken.'],
  [
    429,
    "This site takes at most 20 new accounts a day, and today's are used up. Reading, asking and comparing work without one.",
  ],
  [503, 'Accounts are turned off on this server.'],
  [503, 'The server is busy. Try again in a moment.'],
])('a refusal (%i) shows the API’s sentence and keeps the username: %s', async (status, detail) => {
  mockApi({ 'POST /account': () => jsonResponse({ detail }, status) })
  renderApp('/sign-up')

  await signUpAs('ann')

  expect(await screen.findByRole('alert')).toHaveTextContent(detail)
  expect(screen.getByLabelText('Username')).toHaveValue('ann')
  expect(screen.getByRole('button', { name: 'Create account' })).toHaveFocus()
  expect(getSignIn()).toBeNull()
})

test('one double click makes one account, also when the server is slow', async () => {
  const fetchMock = mockApi({ 'POST /account': () => new Promise<Response>(() => {}) })
  renderApp('/sign-up')
  await userEvent.type(screen.getByLabelText('Username'), 'ann')
  await userEvent.type(screen.getByLabelText('Password'), PASSWORD)
  const button = screen.getByRole('button', { name: 'Create account' })

  await userEvent.dblClick(button)
  await userEvent.keyboard('{Enter}')

  await waitFor(() => expect(signUpRequests(fetchMock)).toHaveLength(1))
  expect(screen.getByText('Creating your account…')).toHaveAttribute('role', 'status')
  expect(button).toHaveAttribute('aria-disabled', 'true')
  expect(button).toHaveFocus()
})

test('somebody already signed in is told so instead of getting a form', () => {
  mockApi({})
  rememberSignIn(ANN)
  renderApp('/sign-up')

  const main = within(screen.getByRole('main'))
  expect(main.getByText(/You are already signed in as/)).toHaveTextContent('ann')
  expect(main.queryByRole('button')).not.toBeInTheDocument()
})
