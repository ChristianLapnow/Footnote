import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'

const NOON = new Date('2026-12-30T12:00:00Z')
const ANN = { username: 'ann', token: 'token-of-ann', expiresAt: '2026-12-31T12:00:00Z' }
const KEY = 'footnote.sign-in'

/** Load the store the way a reload does: afresh, with only what this tab's storage holds. */
async function loadPage() {
  vi.resetModules()
  return import('./account')
}

beforeEach(() => {
  vi.useFakeTimers({ now: NOON })
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks() // unblocks the storage
  sessionStorage.clear()
})

test('nobody is signed in to start with', async () => {
  const { getSignIn } = await loadPage()

  expect(getSignIn()).toBeNull()
})

test('a sign-in is remembered, also after the page is loaded again', async () => {
  const before = await loadPage()
  before.rememberSignIn(ANN)
  expect(before.getSignIn()).toEqual(ANN)

  const after = await loadPage()
  expect(after.getSignIn()).toEqual(ANN)
})

test('a forgotten sign-in is gone from the page and from the storage', async () => {
  const before = await loadPage()
  before.rememberSignIn(ANN)

  before.forgetSignIn()

  expect(before.getSignIn()).toBeNull()
  expect(sessionStorage.length).toBe(0)
  const after = await loadPage()
  expect(after.getSignIn()).toBeNull()
})

test('a sign-in that ran out while the page was closed counts as signed out', async () => {
  sessionStorage.setItem(KEY, JSON.stringify(ANN))
  vi.setSystemTime(new Date('2026-12-31T12:00:00Z'))
  const after = await loadPage()

  expect(after.getSignIn()).toBeNull()
})

test.each([
  ['not JSON', '{"username":'],
  ['nothing', 'null'],
  ['a list', '[]'],
  ['no token', JSON.stringify({ username: 'ann', expiresAt: ANN.expiresAt })],
  ['a token that is not text', JSON.stringify({ ...ANN, token: 7 })],
  ['no end', JSON.stringify({ username: 'ann', token: 'token-of-ann' })],
  ['an end that is not a date', JSON.stringify({ ...ANN, expiresAt: 'tomorrow' })],
])('damaged storage counts as signed out: %s', async (_what, stored) => {
  sessionStorage.setItem(KEY, stored)

  const { getSignIn } = await loadPage()

  expect(getSignIn()).toBeNull()
})

test('a browser that blocks storage still keeps the sign-in until the page is closed', async () => {
  vi.spyOn(window, 'sessionStorage', 'get').mockImplementation(() => {
    throw new DOMException('Access is denied for this document.', 'SecurityError')
  })
  const { forgetSignIn, getSignIn, rememberSignIn } = await loadPage()
  expect(getSignIn()).toBeNull()

  rememberSignIn(ANN)
  expect(getSignIn()).toEqual(ANN)

  forgetSignIn()
  expect(getSignIn()).toBeNull()
})

test('a component sees signing in and signing out at once', async () => {
  const { forgetSignIn, rememberSignIn, useSignIn } = await loadPage()
  const { result } = renderHook(() => useSignIn())
  expect(result.current).toBeNull()

  act(() => rememberSignIn(ANN))
  expect(result.current).toEqual(ANN)

  act(() => forgetSignIn())
  expect(result.current).toBeNull()
})

test('a sign-in that runs out while the page is open ends by itself', async () => {
  const { rememberSignIn, useSignIn } = await loadPage()
  const { result } = renderHook(() => useSignIn())
  act(() => rememberSignIn(ANN))

  act(() => vi.advanceTimersByTime(24 * 60 * 60 * 1000 - 1))
  expect(result.current).toEqual(ANN)

  act(() => vi.advanceTimersByTime(1))
  expect(result.current).toBeNull()
  expect(sessionStorage.length).toBe(0) // the token is not left behind either
})

test('a sign-in kept from before a reload ends by itself too', async () => {
  const before = await loadPage()
  before.rememberSignIn(ANN)
  const { useSignIn } = await loadPage()
  const { result } = renderHook(() => useSignIn())
  expect(result.current).toEqual(ANN)

  act(() => vi.advanceTimersByTime(24 * 60 * 60 * 1000))

  expect(result.current).toBeNull()
})

test('a sign-in that ran out while the computer slept is gone within a minute of waking', async () => {
  const { rememberSignIn, useSignIn } = await loadPage()
  const { result } = renderHook(() => useSignIn())
  act(() => rememberSignIn(ANN))

  // The clock moves on, but timers stand still while a computer sleeps.
  vi.setSystemTime(new Date('2027-01-02T08:00:00Z'))
  act(() => vi.advanceTimersByTime(60 * 1000))

  expect(result.current).toBeNull()
})

test('it is gone at once when the reader comes back to the tab', async () => {
  const { rememberSignIn, useSignIn } = await loadPage()
  const { result } = renderHook(() => useSignIn())
  act(() => rememberSignIn(ANN))
  expect(result.current).toEqual(ANN)

  vi.setSystemTime(new Date('2027-01-02T08:00:00Z'))
  act(() => {
    document.dispatchEvent(new Event('visibilitychange'))
  })

  expect(result.current).toBeNull()
})
