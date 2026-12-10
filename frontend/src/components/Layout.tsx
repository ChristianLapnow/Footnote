import { Link, Outlet, useLocation } from 'react-router'
import { ServerStatus } from './ServerStatus'

/**
 * The frame around every page: a band with the name at the top, the
 * footnote at the bottom. The band runs the full width of the window; the
 * page itself sits in a centred column (`.frame`).
 */
export function Layout() {
  const { pathname } = useLocation()

  return (
    <div className="page">
      <header className="masthead">
        <div className="frame masthead__row">
          <Link to="/" className="wordmark">
            Footnote<sup>1</sup>
          </Link>
          <p className="masthead__note">Company filings from SEC EDGAR</p>
        </div>
      </header>

      <main className="frame content">
        {/* <Outlet /> is where the current page goes. The key makes React build
            a fresh page whenever the path changes, so going from one company
            to another never shows the previous company's data. */}
        <Outlet key={pathname} />
      </main>

      <footer className="frame footnotes">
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
