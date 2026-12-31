import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { errorMessage, getFiling, startIngest } from '../api'
import { FilingReader } from '../components/FilingReader'
import { PageTitle } from '../components/PageTitle'
import { formatDate, formLabel, periodLabel } from '../format'
import type { FilingDetail } from '../types'

/**
 * One filing: its details at the top and, once it has been processed, its text.
 *
 * A filing nobody has opened before must first be fetched from the SEC and
 * split into sections. The API does that in the background, so this page
 * starts the work and then asks every `pollMs` milliseconds how it is going.
 */
export function FilingPage({ pollMs = 2000 }: { pollMs?: number }) {
  const filingId = Number(useParams().id)
  const [filing, setFiling] = useState<FilingDetail | null>(null)
  const [error, setError] = useState<string | null>(null)

  // Decide what to do next from what we know so far. Each answer from the API
  // replaces `filing`, which runs this effect again, so it keeps going until
  // the filing is "ready" or "failed" and then has nothing left to do.
  useEffect(() => {
    let ignore = false // set if the reader leaves before an answer arrives
    let timer: number | undefined
    const load = () =>
      getFiling(filingId).then((loaded) => {
        if (!ignore) setFiling(loaded)
      })
    const fail = (problem: unknown) => {
      if (!ignore) setError(errorMessage(problem))
    }

    if (filing === null) {
      load().catch(fail) // the page has just opened
    } else if (filing.status === 'listed') {
      startIngest(filingId).then(load).catch(fail) // never processed: start now
    } else if (filing.status === 'ingesting') {
      timer = window.setTimeout(() => load().catch(fail), pollMs) // look again soon
    }

    return () => {
      ignore = true
      window.clearTimeout(timer)
    }
  }, [filing, filingId, pollMs])

  if (filing === null) {
    return error !== null ? (
      <p className="notice notice--error" role="alert">
        {error}
      </p>
    ) : (
      <p className="notice" role="status">
        Loading this filing…
      </p>
    )
  }

  function tryAgain() {
    // "listed" is what a filing is before its first attempt. Putting it back
    // there makes the effect above start the work again.
    if (filing !== null) setFiling({ ...filing, status: 'listed', error: null })
  }

  function body(shown: FilingDetail) {
    if (error !== null) {
      return (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      )
    }
    if (shown.status === 'ready') {
      return <FilingReader filing={shown} />
    }
    if (shown.status === 'failed') {
      return (
        <div className="notice notice--error" role="alert">
          <p>{shown.error ?? 'This filing could not be processed.'}</p>
          <button className="button" type="button" onClick={tryAgain}>
            Try again
          </button>
        </div>
      )
    }
    return (
      <div className="notice" role="status">
        <p className="notice__lead">Getting this filing from the SEC…</p>
        <p>
          It is being downloaded and split into sections. This happens once per filing and usually
          takes under a minute. The text will appear here when it is done.
        </p>
      </div>
    )
  }

  const ticker = filing.company_tickers[0]
  const period = periodLabel(filing.form_type, filing.period_end)

  return (
    <article className="filing">
      <PageTitle>
        {[filing.company_name, formLabel(filing.form_type), period].filter(Boolean).join(', ')}
      </PageTitle>
      <header className="filing__head">
        <div>
          <p className="title-context">
            {ticker ? (
              <Link to={`/company/${ticker}`}>{filing.company_name}</Link>
            ) : (
              filing.company_name
            )}
          </p>
          <h1 className="title">{formLabel(filing.form_type)}</h1>
          <p className="filing__meta">
            {period && <span>{period}</span>}
            <a href={filing.source_url} target="_blank" rel="noreferrer">
              Original on SEC.gov
            </a>
          </p>
        </div>
        {/* Set like the date stamp the SEC once put on paper filings. */}
        <p className="stamp">
          <span className="stamp__label">Filed with the SEC</span>{' '}
          <span className="stamp__date">{formatDate(filing.filing_date)}</span>
        </p>
      </header>
      <div className="filing__body">{body(filing)}</div>
    </article>
  )
}
