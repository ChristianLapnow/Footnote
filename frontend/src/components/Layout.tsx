import { useEffect, useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router'
import { getSignIn, useSignIn } from '../account'
import { getAccount, getHealth } from '../api'
import { ServerStatus, type Status } from './ServerStatus'

/** What the pages get from the frame around them, with `useOutletContext`. */
export interface PageContext {
  // Null until the server has said it, which can take half a minute or fail.
  accountsOn: boolean | null
}

/**
 * The frame around every page: a band with the name at the top, the
 * footnote at the bottom. The band runs the full width of the window; the
 * page itself sits in a centred column (`.frame`).
 *
 * It calls the API's health check as soon as the page loads. The hosted API
 * shuts down when nobody is using it, and the first request starts it again.
 * Sending that request now means the server is usually awake by the time the
 * visitor has typed a ticker. The answer also says whether accounts are on.
 *
 * A name kept from before a reload may belong to a sign-in that has ended since,
 * for example because the password was changed elsewhere. So the server is asked
 * about it once, or the top of the page would go on showing it.
 */
export function Layout() {
  const { pathname, search, state } = useLocation()
  const signIn = useSignIn()
  const [status, setStatus] = useState<Status>('waking')
  const [accountsOn, setAccountsOn] = useState<boolean | null>(null)

  useEffect(() => {
    let ignore = false // set when the component is removed before the answer arrives
    getHealth()
      .then((health) => {
        if (ignore) return
        setStatus('ready')
        setAccountsOn(health.accounts === 'on')
        // If the sign-in has ended, `getAccount` forgets it. Any other failure says nothing about it.
        if (health.accounts === 'on' && getSignIn() !== null) getAccount().catch(() => {})
      })
      .catch(() => {
        if (!ignore) setStatus('unreachable')
      })
    return () => {
      ignore = true
    }
  }, [])

  // The sign-in page sends the reader back to where they were. On the sign-in and
  // sign-up pages themselves, that is still the page they came from before.
  const signingIn = pathname === '/sign-in' || pathname === '/sign-up'
  const signInState = signingIn ? state : { from: pathname + search }

  return (
    <div className="page">
      <header className="masthead">
        <div className="frame masthead__row">
          <Link to="/" className="wordmark">
            Footnote<sup>1</sup>
          </Link>
          {(signIn !== null || accountsOn) && (
            <nav className="masthead__account" aria-label="Account">
              {signIn !== null ? (
                <Link to="/account">{signIn.username}</Link>
              ) : (
                <Link to="/sign-in" state={signInState}>
                  Sign in
                </Link>
              )}
            </nav>
          )}
          <p className="masthead__note">Company filings from SEC EDGAR</p>
        </div>
      </header>

      <main className="frame content">
        {/* <Outlet /> is where the current page goes. The key makes React build
            a fresh page whenever the path changes, so going from one company
            to another never shows the previous company's data. */}
        <Outlet key={pathname} context={{ accountsOn } satisfies PageContext} />
      </main>

      <footer className="frame footnotes">
        <div className="footnotes__row">
          <p className="footnote">
            <sup>1</sup> Filings come straight from SEC EDGAR. Nothing here is investment advice.
          </p>
          <ServerStatus status={status} />
        </div>
      </footer>
    </div>
  )
}
