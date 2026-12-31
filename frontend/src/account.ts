// Who is signed in on this page, and the token that proves it to the API.
//
// The token is kept in sessionStorage: it survives a reload and goes away with
// the tab. A script injected into the page could read it there, which is why
// the token lasts 24 hours only and the built page refuses foreign scripts
// (see vite.config.ts).

import { useSyncExternalStore } from 'react'

export interface SignIn {
  username: string
  token: string
  expiresAt: string // a moment such as "2026-12-31T16:12:00Z"
}

/** What the page says when a sign-in is over: the API's own sentence for it. */
export const SIGN_IN_ENDED = 'Your sign-in has ended. Sign in again.'

/** What a new password needs, shown before anybody types one. The API has the full rules. */
export const PASSWORD_HINT = 'At least 15 characters. A few unrelated words work well.'

const STORAGE_KEY = 'footnote.sign-in'
const ONE_MINUTE = 60_000

// The page works from this copy, so signing in works even where the browser blocks storage.
let current = readStorage()
let timer: number | undefined
const listeners = new Set<() => void>()

// On a slow server a reader can send a second sign-in form before the first is answered, or
// sign out in between. What they did last must win, in whatever order the answers arrive.
// So every form gets a number when it is sent, and a form counts only if it is newer than
// the last one that signed somebody in, and than the last thing done while signed in.
let formsSent = 0
let settledUpTo = 0

function readStorage(): SignIn | null {
  try {
    const kept = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? 'null')
    const parts = [kept?.username, kept?.token, kept?.expiresAt]
    return parts.every((part) => typeof part === 'string') ? kept : null
  } catch {
    return null // storage is blocked, or holds something this page did not write
  }
}

/** Who is signed in now, or null. A sign-in whose time is up counts as nobody. */
export function getSignIn(): SignIn | null {
  return current !== null && timeLeft(current) > 0 ? current : null
}

/** The number of a form for signing in or up. Ask for it when the form is sent. */
export function numberForm(): number {
  return ++formsSent
}

/** The reader does something as whoever is signed in now, so forms sent before no longer count. */
export function ignoreEarlierForms(): void {
  settledUpTo = formsSent
}

/** Sign somebody in on this page. Returns false, and does nothing, if the form came too late. */
export function rememberSignIn(signIn: SignIn, form = numberForm()): boolean {
  if (form <= settledUpTo) return false
  settledUpTo = form
  current = signIn
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(signIn))
  } catch {
    // Storage is blocked or full. The sign-in then lasts until the page is closed or reloaded.
  }
  watchTheTime()
  tellListeners()
  return true
}

export function forgetSignIn(): void {
  current = null
  try {
    sessionStorage.removeItem(STORAGE_KEY)
  } catch {
    // Storage is blocked, so nothing was kept there.
  }
  watchTheTime()
  tellListeners()
}

/**
 * Forget the sign-in with this token. If the reader has signed out or in again since,
 * nothing changes, and the answer is false.
 */
export function forgetSignInWith(token: string): boolean {
  if (current?.token !== token) return false
  forgetSignIn()
  return true
}

/** `getSignIn` for components: they are drawn again when somebody signs in or out. */
export function useSignIn(): SignIn | null {
  return useSyncExternalStore(subscribe, getSignIn)
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function tellListeners() {
  listeners.forEach((listener) => listener())
}

/** Milliseconds until a sign-in ends. NaN, which is never more than 0, for an unreadable date. */
function timeLeft(signIn: SignIn): number {
  return Date.parse(signIn.expiresAt) - Date.now()
}

/**
 * Forgets the sign-in when its time is up, so an open page never goes on
 * showing a name after that. It looks at the clock at least once a minute,
 * because one long timer runs late when the computer sleeps in between.
 */
function watchTheTime() {
  window.clearTimeout(timer)
  if (current === null) return
  const left = timeLeft(current)
  if (left > 0) timer = window.setTimeout(watchTheTime, Math.min(left, ONE_MINUTE))
  else forgetSignIn()
}

watchTheTime() // for a sign-in kept from before a reload
document.addEventListener('visibilitychange', watchTheTime) // the reader comes back to this tab
