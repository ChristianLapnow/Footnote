import { Link } from 'react-router'
import { PageTitle } from '../components/PageTitle'

/** Shown for any address the app has no page for. */
export function NotFoundPage() {
  return (
    <section className="not-found">
      <PageTitle>Page not found</PageTitle>
      <h1 className="title">Page not found</h1>
      <p className="notice">There is nothing at this address.</p>
      <p>
        <Link to="/">Search for a company</Link>
      </p>
    </section>
  )
}
