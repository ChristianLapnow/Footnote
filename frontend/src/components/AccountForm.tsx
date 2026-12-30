import { useEffect, useId, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { getSignIn, rememberSignIn, useSignIn } from '../account'
import { errorMessage } from '../api'
import type { NewSession } from '../types'
import { Field, ShowPassword } from './Field'

interface AccountFormProps {
  title: string
  button: string
  waitingFor: string // what to say while the server works on it
  passwordKind: 'current-password' | 'new-password' // for password managers
  usernameHint?: string
  passwordHint?: string
  warning?: string // shown right before the button
  send: (username: string, password: string) => Promise<NewSession>
  children: ReactNode // the line under the form, with the way to the other page
}

// How often a form was sent since the page was loaded, and which one signed the reader in.
// A slow server can answer the first one after the second. If both worked, the one sent
// last counts. If only one worked, that one does.
let timesSent = 0
let lastThatWorked = 0

/** The form that signing in and signing up share: a username, a password, and back to where you were. */
export function AccountForm({
  title,
  button,
  waitingFor,
  passwordKind,
  usernameHint,
  passwordHint,
  warning,
  send,
  children,
}: AccountFormProps) {
  const id = useId() // ties the warning to the button
  const signedIn = useSignIn()
  const { state } = useLocation()
  const navigate = useNavigate()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [shown, setShown] = useState(false)
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const stillHere = useRef(true)
  useEffect(() => {
    stillHere.current = true
    return () => {
      stillHere.current = false
    }
  }, [])

  function submit() {
    if (waiting) return // one press, one request, however slow the server is
    setWaiting(true)
    setError(null)
    const mine = ++timesSent
    // Phones and password managers like to add a space after a name. In a password, a space counts.
    send(username.trim(), password)
      .then((session) => {
        if (mine < lastThatWorked) return // the reader left and sent another one since
        lastThatWorked = mine
        rememberSignIn({
          username: session.username,
          token: session.token,
          expiresAt: session.expires_at,
        })
        if (getSignIn() === null) {
          // It is over already, so the clock here must be more than a day ahead of the server's.
          setError(
            'This worked, but the clock of this device looks wrong, so your sign-in already counts as over. Correct the clock, then sign in.',
          )
          setWaiting(false)
          return
        }
        // Somebody who has moved on meanwhile is signed in too, but stays where they are now.
        // `replace` takes this form out of the history, so Back does not lead to it.
        if (stillHere.current) navigate(pageBefore(state), { replace: true })
      })
      .catch((problem: unknown) => {
        setError(errorMessage(problem))
        setWaiting(false)
      })
  }

  // While waiting, the form stays until the page before is back: without that, the
  // reader would see "already signed in" flash by right after signing in.
  if (signedIn !== null && !waiting) {
    return (
      <section className="account">
        <h1 className="title">{title}</h1>
        <p className="account__line">
          You are already signed in as <strong>{signedIn.username}</strong>.
        </p>
        <p className="account__line">
          <Link to="/account">Your account</Link>
        </p>
      </section>
    )
  }

  return (
    <section className="account">
      <h1 className="title">{title}</h1>
      <form
        onSubmit={(event) => {
          event.preventDefault() // stay on the page instead of reloading it
          submit()
        }}
      >
        <Field
          label="Username"
          hint={usernameHint}
          name="username"
          autoComplete="username"
          value={username}
          onChange={(event) => setUsername(event.target.value)}
        />
        <Field
          label="Password"
          hint={passwordHint}
          name="password"
          type={shown ? 'text' : 'password'}
          autoComplete={passwordKind}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <ShowPassword shown={shown} onChange={setShown} />
        {warning && (
          <p className="account__line" id={`${id}-warning`}>
            {warning}
          </p>
        )}
        {/* `aria-disabled`, not `disabled`: a disabled button drops the keyboard
            focus it holds. `submit` itself refuses a second press while waiting. */}
        <button
          className="button account__button"
          type="submit"
          aria-disabled={waiting || undefined}
          aria-describedby={warning ? `${id}-warning` : undefined}
        >
          {button}
        </button>
      </form>
      {waiting && (
        <p className="notice account__line" role="status">
          {waitingFor}
        </p>
      )}
      {error !== null && (
        <p className="notice notice--error account__line" role="alert">
          {error}
        </p>
      )}
      <p className="account__line">{children}</p>
    </section>
  )
}

/**
 * The page the reader came from, or the home page.
 *
 * It travels in the router's state, not in the address, so a link from
 * elsewhere cannot set it. It is checked all the same: only this site will do.
 */
function pageBefore(state: { from?: unknown } | null): string {
  const from = state?.from
  const here = window.location.origin
  if (typeof from !== 'string' || !URL.canParse(from, here)) return '/'
  return new URL(from, here).origin === here ? from : '/'
}
