import { expect, test } from 'vitest'
import { forgetSignIn, getSignIn, rememberSignIn } from './account'
import {
  askFiling,
  changePassword,
  compareCompanies,
  compareRiskFactors,
  deleteAccount,
  getAccount,
  getCompany,
  getFiling,
  getHealth,
  getReadyCompanies,
  getSection,
  getWatchlist,
  searchFiling,
  SignInEnded,
  signIn,
  signOut,
  signUp,
  startIngest,
  unwatchCompany,
  watchCompany,
} from './api'
import { ANN, ANNS_SESSION, BOB } from './test/accounts'
import { WATCHED } from './test/data'
import { jsonResponse, mockApi, noContent, requestsMade } from './test/helpers'

/** The Authorization header each request carried, or null, in the order they were made. */
function authorizationsSent(fetchMock: ReturnType<typeof mockApi>) {
  return fetchMock.mock.calls.map(([, init]) => new Headers(init?.headers).get('Authorization'))
}

/** The body of the one request a fake API received. */
function bodySent(fetchMock: ReturnType<typeof mockApi>) {
  return JSON.parse(String(fetchMock.mock.calls[0][1]?.body))
}

test('signing up and signing in post the name and the password as JSON', async () => {
  const signUpMock = mockApi({ 'POST /account': () => jsonResponse(ANNS_SESSION, 201) })
  expect(await signUp('ann', 'four unrelated plain words')).toEqual(ANNS_SESSION)
  expect(bodySent(signUpMock)).toEqual({ username: 'ann', password: 'four unrelated plain words' })

  const signInMock = mockApi({ 'POST /session': ANNS_SESSION })
  expect(await signIn('ann', 'four unrelated plain words')).toEqual(ANNS_SESSION)
  expect(bodySent(signInMock)).toEqual({ username: 'ann', password: 'four unrelated plain words' })
  const [, init] = signInMock.mock.calls[0]
  expect(new Headers(init?.headers).get('Content-Type')).toBe('application/json')
})

test('the token goes to the private routes, in a header and never in the address', async () => {
  rememberSignIn(ANN)
  const fetchMock = mockApi({
    'GET /account': { username: 'ann', created_at: '2026-12-30T12:00:00Z' },
    'POST /account/password': noContent,
    'POST /account/delete': noContent,
    'GET /watchlist': [],
    'PUT /watchlist/320193': noContent,
    'DELETE /watchlist/320193': noContent,
    'DELETE /session': noContent,
  })

  await getAccount()
  await changePassword('the old password', 'the new password')
  await deleteAccount('the new password')
  await getWatchlist()
  await watchCompany(320193)
  await unwatchCompany(320193)
  await signOut()

  expect(requestsMade(fetchMock)).toEqual([
    'GET /account',
    'POST /account/password',
    'POST /account/delete',
    'GET /watchlist',
    'PUT /watchlist/320193',
    'DELETE /watchlist/320193',
    'DELETE /session',
  ])
  expect(authorizationsSent(fetchMock)).toEqual(Array(7).fill('Bearer token-of-ann'))
  const [, change, remove] = fetchMock.mock.calls.map(([, init]) => init)
  expect(JSON.parse(String(change?.body))).toEqual({
    password: 'the old password',
    new_password: 'the new password',
  })
  expect(new Headers(change?.headers).get('Content-Type')).toBe('application/json')
  expect(JSON.parse(String(remove?.body))).toEqual({ password: 'the new password' })
})

test('the token goes to no other route, also when somebody is signed in', async () => {
  rememberSignIn(ANN)
  const fetchMock = mockApi({})

  await Promise.allSettled([
    getHealth(),
    getReadyCompanies(),
    getCompany('AAPL'),
    getFiling(7),
    startIngest(7),
    getSection(7, 12),
    searchFiling(7, 'Will demand fall?'),
    askFiling(7, 'Will demand fall?'),
    compareRiskFactors(57, 49),
    compareCompanies(49, 71),
    signUp('bob', 'four unrelated plain words'),
    signIn('bob', 'four unrelated plain words'),
  ])

  expect(authorizationsSent(fetchMock)).toEqual(Array(12).fill(null))
  expect(JSON.stringify(fetchMock.mock.calls)).not.toContain('token-of-ann')
})

test('an empty answer (204) is a success with nothing in it', async () => {
  rememberSignIn(ANN)
  mockApi({ 'POST /account/password': noContent })

  await expect(changePassword('the old password', 'the new one')).resolves.toBeUndefined()
})

test('a private route that refuses the token signs the reader out and says so', async () => {
  rememberSignIn(ANN)
  mockApi({
    'GET /account': () => jsonResponse({ detail: 'Your sign-in has ended. Sign in again.' }, 401),
  })

  await expect(getAccount()).rejects.toMatchObject({
    status: 401,
    message: 'Your sign-in has ended. Sign in again.',
  })
  expect(getSignIn()).toBeNull()
})

test('any other refusal leaves the reader signed in', async () => {
  rememberSignIn(ANN)
  mockApi({
    'POST /account/password': () => jsonResponse({ detail: 'That password is wrong.' }, 403),
  })

  await expect(changePassword('not the password', 'the new one')).rejects.toMatchObject({
    status: 403,
    message: 'That password is wrong.',
  })
  expect(getSignIn()).toEqual(ANN)
})

test('a late refusal of an old token does not end the sign-in made after it', async () => {
  rememberSignIn(ANN)
  let refuse: (response: Response) => void = () => {}
  mockApi({
    'GET /account': () =>
      new Promise<Response>((resolve) => {
        refuse = resolve
      }),
  })
  const late = getAccount()

  rememberSignIn(BOB)
  refuse(jsonResponse({ detail: 'Your sign-in has ended. Sign in again.' }, 401))

  await expect(late).rejects.toMatchObject({ status: 401 })
  expect(getSignIn()).toEqual(BOB)
})

test('with nobody signed in, a private route is not even asked', async () => {
  const fetchMock = mockApi({})

  await expect(getAccount()).rejects.toMatchObject({
    status: 401,
    message: 'Your sign-in has ended. Sign in again.',
  })
  expect(fetchMock).not.toHaveBeenCalled()
})

test('signing out forgets the token at once, without waiting for the server', async () => {
  rememberSignIn(ANN)
  const fetchMock = mockApi({ 'DELETE /session': () => new Promise<Response>(() => {}) })

  void signOut()

  expect(getSignIn()).toBeNull()
  expect(authorizationsSent(fetchMock)).toEqual(['Bearer token-of-ann'])
})

test('signing out where the server had already ended the sign-in is a success', async () => {
  rememberSignIn(ANN)
  mockApi({
    'DELETE /session': () => jsonResponse({ detail: 'Your sign-in has ended. Sign in again.' }, 401),
  })

  await expect(signOut()).resolves.toBeUndefined()
})

test('the watchlist arrives as the server sent it', async () => {
  rememberSignIn(ANN)
  mockApi({ 'GET /watchlist': WATCHED })

  expect(await getWatchlist()).toEqual(WATCHED)
})

// A page that loses its reader this way has to say so. After signing out there is nothing to say.
test.each([
  ['the reader was still signed in', () => {}, true],
  ['the reader had signed out', forgetSignIn, false],
  ['somebody else had signed in', () => rememberSignIn(BOB), false],
])('a refused token (401) says that the sign-in ended if %s', async (_when, meanwhile, ended) => {
  rememberSignIn(ANN)
  let refuse: (response: Response) => void = () => {}
  mockApi({
    'PUT /watchlist/320193': () => new Promise<Response>((resolve) => (refuse = resolve)),
  })
  const press = watchCompany(320193).catch((problem: unknown) => problem)

  meanwhile()
  refuse(jsonResponse({ detail: 'Your sign-in has ended. Sign in again.' }, 401))

  expect(await press).toMatchObject({
    status: 401,
    message: 'Your sign-in has ended. Sign in again.',
  })
  expect((await press) instanceof SignInEnded).toBe(ended)
})
