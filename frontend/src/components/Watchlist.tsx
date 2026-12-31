import { useEffect, useId, useState } from 'react'
import { Link, useOutletContext } from 'react-router'
import { useSignIn } from '../account'
import { errorMessage, getWatchlist } from '../api'
import { formatDate, formLabel } from '../format'
import type { WatchedCompany } from '../types'
import type { PageContext } from './Layout'

/** On the home page: the companies the reader watches. Nothing for somebody who is not signed in. */
export function Watchlist() {
  const signIn = useSignIn()
  const { accountsOn } = useOutletContext<PageContext>()
  if (signIn === null || !accountsOn) return null
  // The key makes React build a fresh list for every sign-in, and throw away the one before.
  // So nothing of one reader, not even an answer still on its way, is left for the next.
  return <WatchedCompanies key={signIn.token} />
}

function WatchedCompanies() {
  const id = useId() // ties the heading to the part it names
  const [companies, setCompanies] = useState<WatchedCompany[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let ignore = false // set if the reader leaves or signs out before the answer arrives
    getWatchlist()
      .then((found) => {
        if (!ignore) setCompanies(found)
      })
      .catch((problem: unknown) => {
        if (!ignore) setError(errorMessage(problem))
      })
    return () => {
      ignore = true
    }
  }, [])

  return (
    <section className="watchlist" aria-labelledby={id}>
      <h2 className="watchlist__heading" id={id}>
        Your watchlist
      </h2>
      {error !== null && (
        <p className="notice notice--error watchlist__line" role="alert">
          {error}
        </p>
      )}
      {error === null && companies === null && (
        <p className="notice watchlist__line" role="status">
          Loading your watchlist…
        </p>
      )}
      {companies?.length === 0 && (
        <p className="notice watchlist__line">
          You are not watching any companies yet. Open a company and press Watch.
        </p>
      )}
      {companies !== null && companies.length > 0 && (
        <>
          <ul className="watchlist__list">
            {companies.map((company) => (
              <li key={company.cik} className="watchlist__item">
                <CompanyName company={company} />{' '}
                <span className="watchlist__newest">{newestReport(company)}</span>
              </li>
            ))}
          </ul>
          <p className="watchlist__note">
            Footnote looks for new reports when you open a company, so a newer one may exist.
          </p>
        </>
      )}
    </section>
  )
}

/** The name, linking to the company's page. That page goes by ticker, so without one there is none. */
function CompanyName({ company }: { company: WatchedCompany }) {
  if (company.tickers.length === 0) return <span className="watchlist__name">{company.name}</span>
  return (
    <Link
      className="watchlist__name watchlist__link"
      to={`/company/${encodeURIComponent(company.tickers[0])}`}
    >
      {company.name}
    </Link>
  )
}

function newestReport({ latest_filing: newest }: WatchedCompany): string {
  if (newest === null) return 'No reports yet'
  return `Newest report: ${formLabel(newest.form_type)}, filed ${formatDate(newest.filing_date)}`
}
