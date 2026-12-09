import { Link, Outlet } from 'react-router'
import { ServerStatus } from './ServerStatus'

/** The frame around every page: the name at the top, the footnote at the bottom. */
export function Layout() {
  return (
    <div className="page">
      <header className="masthead">
        <Link to="/" className="wordmark">
          Footnote<sup>1</sup>
        </Link>
      </header>

      <main className="content">
        <Outlet />
      </main>

      <footer className="footnotes">
        <div className="footnotes__row">
          <p className="footnote">
            <sup>1</sup> Filings come straight from SEC EDGAR. Nothing here is investment advice.
          </p>
          <ServerStatus />
        </div>
      </footer>
    </div>
  )
}
