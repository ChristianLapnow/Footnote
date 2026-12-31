import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { errorMessage, getCompany } from '../api'
import { PageTitle } from '../components/PageTitle'
import { TickerSearch } from '../components/TickerSearch'
import { WatchButton } from '../components/WatchButton'
import { formatDate, formLabel, periodLabel } from '../format'
import type { Company, FilingStatus } from '../types'

// What the list says about each filing. One that was never opened says nothing.
const STATUS_NOTES: Record<FilingStatus, string> = {
  listed: '',
  ingesting: 'Being processed',
  ready: 'Ready to read',
  failed: 'Could not be processed',
}

/** A company and its recent annual and quarterly reports. */
export function CompanyPage() {
  const { ticker = '' } = useParams()
  const symbol = ticker.toUpperCase()
  const [company, setCompany] = useState<Company | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let ignore = false // set if the reader leaves before the answer arrives
    getCompany(symbol)
      .then((found) => {
        if (!ignore) setCompany(found)
      })
      .catch((problem: unknown) => {
        if (!ignore) setError(errorMessage(problem))
      })
    return () => {
      ignore = true
    }
  }, [symbol])

  if (error !== null) {
    return (
      <section className="company">
        <p className="notice notice--error" role="alert">
          {error}
        </p>
        <TickerSearch />
      </section>
    )
  }

  if (company === null) {
    return (
      <p className="notice" role="status">
        Looking up {symbol}…
      </p>
    )
  }

  return (
    <section className="company">
      <PageTitle>{company.name}</PageTitle>
      <p className="title-context">{company.tickers.join(', ')}</p>
      <h1 className="title">{company.name}</h1>
      <WatchButton cik={company.cik} />

      {company.filings.length === 0 ? (
        <p className="notice company__empty">
          The SEC lists no recent annual or quarterly reports for this company.
        </p>
      ) : (
        <>
          <ul className="filings">
            {company.filings.map((filing) => (
              <li key={filing.id} className="filings__item">
                <Link to={`/filings/${filing.id}`} className="filings__link">
                  <span className="filings__form">{formLabel(filing.form_type)}</span>{' '}
                  <span>{periodLabel(filing.form_type, filing.period_end)}</span>{' '}
                  <span className="filings__filed">Filed {formatDate(filing.filing_date)}</span>{' '}
                  {STATUS_NOTES[filing.status] && (
                    <span className="filings__status">{STATUS_NOTES[filing.status]}</span>
                  )}
                </Link>
              </li>
            ))}
          </ul>
          {/* Comparing takes two annual reports. Quarterly ones carry no full Risk Factors. */}
          {company.filings.filter((filing) => filing.form_type === '10-K').length >= 2 && (
            <p className="company__compare">
              <Link to={`/company/${symbol}/compare`}>Compare Risk Factors between years</Link>
            </p>
          )}
          {/* One is enough here: the other report comes from the other company. */}
          {company.filings.some((filing) => filing.form_type === '10-K') && (
            <p className="company__compare">
              <Link to={`/company/${symbol}/compare-companies`}>
                Compare Risk Factors with another company
              </Link>
            </p>
          )}
          <p className="company__note">
            The first time anyone opens a report, it is fetched from the SEC and split into
            sections. That takes up to a minute; after that it opens at once.
          </p>
        </>
      )}
    </section>
  )
}
