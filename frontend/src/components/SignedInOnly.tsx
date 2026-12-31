import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useLocation } from 'react-router'
import { SIGN_IN_ENDED, useSignIn } from '../account'
import { PageTitle } from './PageTitle'

/**
 * A page that only a signed-in reader can see. Anybody else gets its title and a way to
 * sign in, which leads back here.
 */
export function SignedInOnly({ title, children }: { title: string; children: ReactNode }) {
  const signIn = useSignIn()
  const { pathname, search } = useLocation()
  const [wasSignedIn, setWasSignedIn] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)

  if (signIn !== null && !wasSignedIn) setWasSignedIn(true)

  // The page is gone, and the focus with it. The heading gets it, unless the reader was
  // somewhere else, such as at the top of the page.
  const ended = wasSignedIn && signIn === null
  useEffect(() => {
    if (ended && document.activeElement === document.body) heading.current?.focus()
  }, [ended])

  // The key makes React build a fresh page for every sign-in, and throw away the one before.
  // So nothing of one reader, not even an answer still on its way, is left for the next.
  if (signIn !== null) return <Fragment key={signIn.token}>{children}</Fragment>

  return (
    <section className="account">
      <PageTitle>{title}</PageTitle>
      {/* Focusable from code only, so focus can move here; Tab still skips it. */}
      <h1 className="title history__title" ref={heading} tabIndex={-1}>
        {title}
      </h1>
      <p className="account__line" role="status">
        {/* Nobody can sign out on this page, so the sign-in ran out or was refused. */}
        {ended ? SIGN_IN_ENDED : 'You are not signed in.'}
      </p>
      <p className="account__line">
        <Link to="/sign-in" state={{ from: pathname + search }}>
          Sign in
        </Link>
      </p>
    </section>
  )
}
