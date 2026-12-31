import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router'
import { forgetSignInWith, PASSWORD_HINT, SIGN_IN_ENDED, useSignIn } from '../account'
import { changePassword, deleteAccount, errorMessage, getAccount, signOut } from '../api'
import { Field, ShowPassword } from '../components/Field'
import { PageTitle } from '../components/PageTitle'

/** Who is signed in, and what they can do about it: sign out, change the password, delete the account. */
export function AccountPage() {
  const signedIn = useSignIn()
  const [signedInAtFirst] = useState(signedIn !== null)
  // What the page says to somebody who signed out or deleted the account here.
  const [goodbye, setGoodbye] = useState<string | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)

  // Everything a signed-in reader could press is gone once they are signed out. Moving
  // focus to the heading keeps keyboard and screen-reader users in place.
  const left = signedInAtFirst && signedIn === null
  useEffect(() => {
    if (left) heading.current?.focus()
  }, [left])

  function leave() {
    setGoodbye('You are signed out.')
    signOut().catch(() => {
      setGoodbye(
        'You are signed out in this tab. The server did not confirm it, so it may keep the sign-in open until the 24 hours are over.',
      )
    })
  }

  return (
    <section className="account">
      <PageTitle>Your account</PageTitle>
      {/* Focusable from code only, so focus can move here; Tab still skips it. */}
      <h1 className="title account__title" ref={heading} tabIndex={-1}>
        Your account
      </h1>
      {signedIn !== null ? (
        <SignedIn
          username={signedIn.username}
          onSignOut={leave}
          onDeleted={() => {
            setGoodbye('Your account is deleted.')
            forgetSignInWith(signedIn.token) // the server ended every sign-in with the account
          }}
        />
      ) : (
        <>
          <p className="account__line" role="status">
            {/* Nobody pressed anything, and still the sign-in is gone: it ran out or was refused. */}
            {goodbye ?? (signedInAtFirst ? SIGN_IN_ENDED : 'You are not signed in.')}
          </p>
          <p className="account__line">
            <Link to="/sign-in" state={{ from: '/account' }}>
              Sign in
            </Link>
          </p>
        </>
      )}
    </section>
  )
}

function SignedIn({
  username,
  onSignOut,
  onDeleted,
}: {
  username: string
  onSignOut: () => void
  onDeleted: () => void
}) {
  const [error, setError] = useState<string | null>(null)

  // The name comes from this tab. Only the server knows whether the sign-in still
  // counts, because it can be ended from another place. If it was, `getAccount`
  // forgets it, and the page above says so.
  useEffect(() => {
    let ignore = false // set if the reader leaves before the answer arrives
    getAccount().catch((problem: unknown) => {
      if (!ignore) setError(errorMessage(problem))
    })
    return () => {
      ignore = true
    }
  }, [])

  return (
    <>
      <p className="account__line">
        Signed in as <strong>{username}</strong>.
      </p>
      <p className="notice account__line">
        You stay signed in for up to 24 hours, in this tab. A new tab may ask you to sign in again.
      </p>
      <p className="account__line">
        <Link to="/history">Your saved answers</Link>
      </p>
      {error !== null && (
        <p className="notice notice--error account__line" role="alert">
          {error}
        </p>
      )}
      <button className="button account__button" type="button" onClick={onSignOut}>
        Sign out
      </button>
      <ChangePassword username={username} />
      <DeleteAccount username={username} onDeleted={onDeleted} />
    </>
  )
}

function ChangePassword({ username }: { username: string }) {
  const id = useId() // ties the heading to the form it names
  const [password, setPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [shown, setShown] = useState(false)
  const [waiting, setWaiting] = useState(false)
  const [changed, setChanged] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function submit() {
    if (waiting) return // one press, one request, however slow the server is
    setWaiting(true)
    setChanged(false)
    setError(null)
    changePassword(password, newPassword)
      .then(() => {
        setPassword('')
        setNewPassword('')
        setChanged(true)
      })
      .catch((problem: unknown) => setError(errorMessage(problem)))
      .finally(() => setWaiting(false))
  }

  return (
    <form
      className="account__part"
      aria-labelledby={id}
      onSubmit={(event) => {
        event.preventDefault() // stay on the page instead of reloading it
        submit()
      }}
    >
      <h2 className="account__heading" id={id}>
        Change your password
      </h2>
      <WhoseAccount username={username} />
      <Field
        label="Current password"
        name="password"
        type={shown ? 'text' : 'password'}
        autoComplete="current-password"
        value={password}
        onChange={(event) => setPassword(event.target.value)}
      />
      <Field
        label="New password"
        hint={PASSWORD_HINT}
        name="new-password"
        type={shown ? 'text' : 'password'}
        autoComplete="new-password"
        value={newPassword}
        onChange={(event) => setNewPassword(event.target.value)}
      />
      <ShowPassword shown={shown} onChange={setShown} />
      <button
        className="button account__button"
        type="submit"
        aria-disabled={waiting || undefined} // not `disabled`, which would drop the focus
      >
        Change password
      </button>
      {waiting && (
        <p className="notice account__line" role="status">
          Changing your password…
        </p>
      )}
      {changed && (
        <p className="account__line" role="status">
          Your password is changed. Every other sign-in of this account has ended.
        </p>
      )}
      {error !== null && (
        <p className="notice notice--error account__line" role="alert">
          {error}
        </p>
      )}
    </form>
  )
}

function DeleteAccount({ username, onDeleted }: { username: string; onDeleted: () => void }) {
  const id = useId() // ties the heading to the form, and what is deleted to the button
  const [password, setPassword] = useState('')
  const [shown, setShown] = useState(false)
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function submit() {
    if (waiting) return // one press, one request, however slow the server is
    setWaiting(true)
    setError(null)
    deleteAccount(password)
      .then(onDeleted)
      .catch((problem: unknown) => setError(errorMessage(problem)))
      .finally(() => setWaiting(false))
  }

  return (
    <form
      className="account__part"
      aria-labelledby={id}
      onSubmit={(event) => {
        event.preventDefault() // stay on the page instead of reloading it
        submit()
      }}
    >
      <h2 className="account__heading" id={id}>
        Delete your account
      </h2>
      <p className="account__line" id={`${id}-what`}>
        This removes your username, your password, your watchlist, your saved answers and every
        sign-in from Footnote’s database. It cannot be undone. Backups of the database may keep a
        copy for a while.
      </p>
      <WhoseAccount username={username} />
      <Field
        label="Password"
        name="password"
        type={shown ? 'text' : 'password'}
        autoComplete="current-password"
        value={password}
        onChange={(event) => setPassword(event.target.value)}
      />
      <ShowPassword shown={shown} onChange={setShown} />
      <button
        className="button button--danger account__button"
        type="submit"
        aria-disabled={waiting || undefined}
        aria-describedby={`${id}-what`}
      >
        Delete account
      </button>
      {waiting && (
        <p className="notice account__line" role="status">
          Deleting your account…
        </p>
      )}
      {error !== null && (
        <p className="notice notice--error account__line" role="alert">
          {error}
        </p>
      )}
    </form>
  )
}

/**
 * The username, for password managers only. Without it one could save a new
 * password under no name, and a password that is lost here cannot be reset.
 */
function WhoseAccount({ username }: { username: string }) {
  return <input type="text" name="username" autoComplete="username" value={username} readOnly hidden />
}
