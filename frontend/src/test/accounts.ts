// Example API responses for the tests about accounts.

import type { SignIn } from '../account'
import type { Health, NewSession } from '../types'

/** The health check of a server that has accounts switched on. */
export const ACCOUNTS_ON: Health = { status: 'ok', database: 'ok', accounts: 'on' }

/** What the API answers when Ann signs in or creates her account. The end is far off on purpose. */
export const ANNS_SESSION: NewSession = {
  username: 'ann',
  token: 'token-of-ann',
  expires_at: '2099-12-31T12:00:00Z',
}

/** The same as the page remembers it. */
export const ANN: SignIn = {
  username: 'ann',
  token: 'token-of-ann',
  expiresAt: '2099-12-31T12:00:00Z',
}

/** Somebody else, who signs in after Ann on the same page. */
export const BOB: SignIn = { ...ANN, username: 'bob', token: 'token-of-bob' }
