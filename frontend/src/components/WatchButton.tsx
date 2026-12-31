import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useOutletContext } from 'react-router'
import { SIGN_IN_ENDED, useSignIn } from '../account'
import { errorMessage, getWatchlist, SignInEnded, unwatchCompany, watchCompany } from '../api'
import type { PageContext } from './Layout'

/** On the page of a company: the button to watch it, or the way to sign in for that. */
export function WatchButton({ cik }: { cik: number }) {
  const signIn = useSignIn()
  const { accountsOn } = useOutletContext<PageContext>()
  const { pathname, search } = useLocation()
  // Whether the reader pressed the button and it turned out that their sign-in was over.
  const [ended, setEnded] = useState(false)
  const link = useRef<HTMLAnchorElement>(null)

  // The button that was pressed is gone, and the focus with it. What stands in its place
  // gets the focus, unless the reader has moved on to something else meanwhile.
  useEffect(() => {
    if (ended && document.activeElement === document.body) link.current?.focus()
  }, [ended])

  if (ended && signIn !== null) setEnded(false) // somebody signed in since: it is old news

  if (!accountsOn) return null

  // The key makes React build a fresh button for every sign-in, and throw away the one before.
  // So nothing of one reader, not even an answer still on its way, is left for the next.
  if (signIn !== null) {
    return <Button key={signIn.token} cik={cik} onSignInEnded={() => setEnded(true)} />
  }

  return (
    <div className="watch">
      {ended && (
        <p className="notice notice--error" role="alert">
          {SIGN_IN_ENDED}
        </p>
      )}
      <Link ref={link} className="watch__sign-in" to="/sign-in" state={{ from: pathname + search }}>
        Sign in to watch this company
      </Link>
    </div>
  )
}

function Button({ cik, onSignInEnded }: { cik: number; onSignInEnded: () => void }) {
  const [watched, setWatched] = useState<boolean | null>(null) // null until the server has said
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let ignore = false // set if the reader leaves or signs out before the answer arrives
    getWatchlist()
      .then((companies) => {
        // By number, because a company can change its name and its ticker.
        if (!ignore) setWatched(companies.some((company) => company.cik === cik))
      })
      .catch(() => {
        if (!ignore) setError('Your watchlist could not be loaded. Reload the page to try again.')
      })
    return () => {
      ignore = true
    }
  }, [cik])

  function press() {
    if (waiting) return // one press, one request, however slow the server is
    setWaiting(true)
    setError(null)
    const answer = watched ? unwatchCompany(cik) : watchCompany(cik)
    answer
      .then(() => setWatched(!watched)) // only now: before, nothing was saved
      .catch((problem: unknown) => {
        if (problem instanceof SignInEnded) onSignInEnded()
        else setError(errorMessage(problem))
      })
      .finally(() => setWaiting(false))
  }

  // While the watchlist loads this is empty, but as high as the button, so nothing jumps.
  return (
    <div className="watch">
      {watched !== null && (
        <button
          className={watched ? 'button button--secondary' : 'button'}
          type="button"
          aria-disabled={waiting || undefined} // not `disabled`, which would drop the focus
          onClick={press}
        >
          {watched ? 'Stop watching' : 'Watch'}
        </button>
      )}
      {waiting && (
        <p className="notice" role="status">
          {watched ? 'Removing…' : 'Adding…'}
        </p>
      )}
      {error !== null && (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      )}
    </div>
  )
}
