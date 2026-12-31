import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { getReadyCompanies } from '../api'
import { TickerSearch } from '../components/TickerSearch'
import { Watchlist } from '../components/Watchlist'
import type { ReadyCompany } from '../types'

export function HomePage() {
  // Companies whose filings are already processed, so they open at once.
  const [ready, setReady] = useState<ReadyCompany[]>([])

  useEffect(() => {
    let ignore = false // set if the reader leaves before the answer arrives
    getReadyCompanies()
      .then((companies) => {
        if (!ignore) setReady(companies)
      })
      // Without the list, the search box still works, so a failure shows nothing.
      .catch(() => {})
    return () => {
      ignore = true
    }
  }, [])

  return (
    <section className="home">
      <h1 className="home__title">Read what a company told the SEC, one section at a time.</h1>
      <p className="home__lede">
        Footnote pulls a company’s annual (10-K) and quarterly (10-Q) reports from SEC EDGAR and
        splits them into the sections the form requires, such as Risk Factors and Management’s
        Discussion and Analysis.
      </p>
      <TickerSearch />
      <Watchlist />
      {ready.length > 0 && (
        <div className="ready">
          <p className="ready__lead">Ready to read now:</p>
          <ul className="ready__list">
            {ready.map((company) => (
              <li key={company.ticker}>
                {/* The ticker is what shows; the name is what a screen reader hears too. */}
                <Link
                  className="ready__link"
                  to={`/company/${encodeURIComponent(company.ticker)}`}
                  aria-label={`${company.ticker}, ${company.name}`}
                  title={company.name}
                >
                  {company.ticker}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
