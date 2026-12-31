import { useEffect, useId, useRef, useState, type FormEvent, type RefObject } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { compareCompanies, errorMessage, getCompany } from '../api'
import { PageTitle } from '../components/PageTitle'
import { ReportOptions } from '../components/ReportOptions'
import { TickerSearch } from '../components/TickerSearch'
import { annualReports, idFrom, yearOf } from '../reports'
import type { CompaniesComparison, Company, ComparedCompany, CompanyRisk, Filing } from '../types'

/** What came back for one request, tagged with the request it answers. */
interface Outcome<T> {
  key: string
  result?: T
  error?: string
}

/**
 * Ask the API for something, again whenever `key` changes. Null while there is
 * nothing to ask (`key` is null) or no answer yet: an answer to an earlier
 * request is never returned for a later one.
 */
function useAnswer<T>(key: string | null, ask: () => Promise<T>): Outcome<T> | null {
  const [outcome, setOutcome] = useState<Outcome<T> | null>(null)
  const latestAsk = useRef(ask)
  useEffect(() => {
    latestAsk.current = ask
  })

  useEffect(() => {
    if (key === null) return
    let ignore = false // set if the reader moves on before the answer arrives
    latestAsk
      .current()
      .then((result) => {
        if (!ignore) setOutcome({ key, result })
      })
      .catch((problem: unknown) => {
        if (!ignore) setOutcome({ key, error: errorMessage(problem) })
      })
    return () => {
      ignore = true
    }
  }, [key])

  return outcome !== null && outcome.key === key ? outcome : null
}

/** The newest report that can be compared at once, or just the newest when none can. */
function newestReady(reports: Filing[]): Filing | undefined {
  return reports.find((report) => report.status === 'ready') ?? reports[0]
}

/** Whether a ticker is one of the company's own. The SEC writes BRK.B as BRK-B. */
function isOwnTicker(company: Company, ticker: string): boolean {
  return company.tickers.includes(ticker.replaceAll('.', '-'))
}

/** "1 risk", "26 risks". */
function risks(count: number): string {
  return count === 1 ? '1 risk' : `${count} risks`
}

/**
 * Compare the Risk Factors of two companies.
 *
 * Everything chosen lives in the address (?with=NKE&report=49&other=71), so a
 * comparison can be linked to. It takes two steps: naming the other company
 * writes `with`, and pressing Compare writes the two reports.
 */
export function CompareCompaniesPage() {
  const { ticker = '' } = useParams()
  const symbol = ticker.toUpperCase()
  const id = useId() // ties each label to its select
  const [searchParams, setSearchParams] = useSearchParams()
  const otherSymbol = (searchParams.get('with') ?? '').toUpperCase()
  // What the reader has chosen since the address last changed. Empty means "as the address says".
  const [picked, setPicked] = useState<{ report?: string; other?: string }>({})
  // The Back button changes the address too. The lists then name the reports it names, not picks
  // made for the address before.
  const address = searchParams.toString()
  const [pickedAt, setPickedAt] = useState(address)
  if (pickedAt !== address) {
    setPickedAt(address)
    setPicked({})
  }
  // Count the presses that change nothing in the address, so pressing again after a failure
  // asks again. Counting the others too would repeat the request the address still names.
  const [otherAttempt, setOtherAttempt] = useState(0)
  const [attempt, setAttempt] = useState(0)
  // The two reports Compare was last pressed for, and how many presses there have been.
  const [pressed, setPressed] = useState({ pair: '', count: 0 })
  // Reports found to be ready since the companies were looked up: opened in another tab, say.
  const [nowReady, setNowReady] = useState<number[]>([])
  const resultHeading = useRef<HTMLHeadingElement>(null)

  const lookup = useAnswer(symbol, () => getCompany(symbol))
  const company = lookup?.result ?? null

  const sameCompany = company !== null && isOwnTicker(company, otherSymbol)
  const otherKey =
    company !== null && otherSymbol !== '' && !sameCompany ? `${otherSymbol}-${otherAttempt}` : null
  const otherLookup = useAnswer(otherKey, () => getCompany(otherSymbol))
  const other = otherLookup?.result ?? null

  const upToDate = (filing: Filing): Filing =>
    nowReady.includes(filing.id) ? { ...filing, status: 'ready' } : filing
  const reports = company === null ? [] : annualReports(company).map(upToDate)
  const otherReports = other === null ? [] : annualReports(other).map(upToDate)
  const reportId = idFrom(searchParams.get('report'))
  const otherId = idFrom(searchParams.get('other'))
  const report = reports.find((filing) => filing.id === reportId)
  const otherReport = otherReports.find((filing) => filing.id === otherId)
  const asked = company !== null && other !== null && reportId !== null && otherId !== null
  // The ids come from the address, so they can be of any two reports.
  const unknownReport = asked && (report === undefined || otherReport === undefined)

  // A report that was never opened has no text to compare. Opening it is what processes it.
  const unprocessed =
    company !== null && other !== null && report !== undefined && otherReport !== undefined
      ? [
          { ticker: symbol, name: company.name, filing: report },
          { ticker: otherSymbol, name: other.name, filing: otherReport },
        ].filter(({ filing }) => filing.status !== 'ready')
      : []
  // It may have been opened since this page looked, so pressing Compare looks again. That is
  // a request of its own: asking `lookup` again would take the form away while it runs.
  const checkKey =
    unprocessed.length > 0 && pressed.pair === `${reportId}-${otherId}`
      ? `${pressed.pair}-${pressed.count}`
      : null
  const check = useAnswer(checkKey, async () => {
    const found = await Promise.all(unprocessed.map(({ ticker }) => getCompany(ticker)))
    const ready = found.flatMap(annualReports).filter((filing) => filing.status === 'ready')
    setNowReady((known) => [...known, ...ready.map((filing) => filing.id)])
  })
  const checking = checkKey !== null && check === null
  const compareKey =
    asked && !unknownReport && unprocessed.length === 0
      ? `${reportId}-${otherId}-${attempt}`
      : null
  const outcome = useAnswer(compareKey, () => compareCompanies(Number(reportId), Number(otherId)))
  const result = outcome?.result ?? null

  // The button that was pressed stays where it is, so nothing would tell a
  // screen-reader user the result arrived. Moving focus to its heading does.
  useEffect(() => {
    if (result !== null) resultHeading.current?.focus()
  }, [result])

  if (lookup?.error !== undefined) {
    return (
      <p className="notice notice--error" role="alert">
        {lookup.error}
      </p>
    )
  }

  if (company === null) {
    return (
      <p className="notice" role="status">
        Looking up {symbol}…
      </p>
    )
  }

  function findOther(found: string) {
    // The other report belongs to the company that was named before, so it goes, from the
    // address and from what was picked. The report of the page's own company stays.
    const own = picked.report ?? report?.id
    setSearchParams(own === undefined ? { with: found } : { with: found, report: String(own) })
    setPicked({ report: picked.report })
    if (found === otherSymbol) setOtherAttempt((count) => count + 1)
  }

  const chosen = picked.report ?? String((report ?? newestReady(reports))?.id)
  const otherChosen = picked.other ?? String((otherReport ?? newestReady(otherReports))?.id)

  function compare(event: FormEvent) {
    event.preventDefault()
    const unchanged = String(reportId) === chosen && String(otherId) === otherChosen
    // Comparing the same two again should not add a step to the Back button.
    setSearchParams(
      { with: otherSymbol, report: chosen, other: otherChosen },
      { replace: unchanged },
    )
    setPicked({})
    setPressed(({ count }) => ({ pair: `${chosen}-${otherChosen}`, count: count + 1 }))
    if (unchanged) setAttempt((count) => count + 1)
  }

  return (
    <section className="compare">
      <PageTitle>
        {`Compare Risk Factors: ${company.name}${other === null ? '' : ` and ${other.name}`}`}
      </PageTitle>
      <p className="title-context">
        <Link to={`/company/${symbol}`}>{company.name}</Link>
      </p>
      <h1 className="title">Compare Risk Factors with another company</h1>

      {reports.length === 0 ? (
        <NoReports name={company.name} />
      ) : (
        <>
          <p className="compare__lede">
            Name another company to see which risks both describe in their annual reports, and which
            only one of them does.
          </p>
          <TickerSearch
            label="Ticker of the other company"
            button="Find company"
            initial={otherSymbol}
            onFind={findOther}
          />
        </>
      )}

      {sameCompany && (
        <p className="notice notice--error compare__notice" role="alert">
          {otherSymbol} is {company.name} itself. Pick another company.
        </p>
      )}

      {otherKey !== null && otherLookup === null && (
        <p className="notice compare__notice" role="status">
          Looking up {otherSymbol}…
        </p>
      )}

      {otherLookup?.error !== undefined && (
        <p className="notice notice--error compare__notice" role="alert">
          {otherLookup.error}
        </p>
      )}

      {other !== null && otherReports.length === 0 && <NoReports name={other.name} />}

      {other !== null && reports.length > 0 && otherReports.length > 0 && (
        <form className="compare__form" onSubmit={compare}>
          <div className="compare__field">
            <label className="compare__label" htmlFor={`${id}-report`}>
              {company.name}
            </label>
            <select
              id={`${id}-report`}
              className="compare__select"
              value={chosen}
              onChange={(event) => setPicked({ ...picked, report: event.target.value })}
            >
              <ReportOptions reports={reports} />
            </select>
          </div>
          <div className="compare__field">
            <label className="compare__label" htmlFor={`${id}-other`}>
              {other.name}
            </label>
            <select
              id={`${id}-other`}
              className="compare__select"
              value={otherChosen}
              onChange={(event) => setPicked({ ...picked, other: event.target.value })}
            >
              <ReportOptions reports={otherReports} />
            </select>
          </div>
          <button className="button" type="submit">
            Compare
          </button>
        </form>
      )}

      {unknownReport && (
        <p className="notice notice--error compare__notice" role="alert">
          This link names a report that is not in the lists. Pick a report of each company.
        </p>
      )}

      {checking && (
        <p className="notice compare__notice" role="status">
          Checking whether the text is ready…
        </p>
      )}

      {check?.error !== undefined && (
        <p className="notice notice--error compare__notice" role="alert">
          {check.error}
        </p>
      )}

      {unprocessed.length > 0 && !checking && check?.error === undefined && (
        <div className="notice compare__notice" role="alert">
          {unprocessed.map(({ name, filing }) => (
            <p key={filing.id}>
              The {yearOf(filing)} annual report of {name} has not been processed yet.{' '}
              <Link to={`/filings/${filing.id}`}>Open it</Link> to process it, then come back and
              compare.
            </p>
          ))}
        </div>
      )}

      {compareKey !== null && outcome === null && (
        <p className="notice compare__notice" role="status">
          Comparing the two reports…
        </p>
      )}

      {outcome?.error !== undefined && (
        <p className="notice notice--error compare__notice" role="alert">
          {outcome.error}
        </p>
      )}

      {result !== null && (
        // The key starts each comparison afresh, with every risk closed.
        <Result key={compareKey} result={result} heading={resultHeading} />
      )}
    </section>
  )
}

function NoReports({ name }: { name: string }) {
  // Many names end in a full stop of their own ("Nike, Inc.").
  return (
    <p className="notice compare__empty">
      The SEC lists no annual report for {name.endsWith('.') ? name : `${name}.`}
    </p>
  )
}

/** What to say of a section in which no risk headings were found. */
function withoutHeadings({ company_name: name, risks: paragraphs }: ComparedCompany): string {
  if (paragraphs === 0) return `Footnote found no text to compare in ${name}’s Risk Factors section.`
  const found = `Footnote found no risk headings in ${name}’s report`
  // A section can be a single sentence: "Not required for smaller reporting companies."
  if (paragraphs === 1) return `${found}, only one paragraph. It is compared as if it were a risk.`
  return `${found}, so its ${paragraphs} paragraphs are compared one by one. A paragraph listed as only in ${name} is not a whole risk.`
}

/** What the comparison found: the counts, then the three groups of risks. */
function Result({
  result,
  heading,
}: {
  result: CompaniesComparison
  heading: RefObject<HTMLHeadingElement | null>
}) {
  const id = useId() // ties each list to the title that names it
  const { first, second, summary } = result
  const matches = summary.shared === 1 ? '1 match' : `${summary.shared} matches`

  return (
    <div className="compare__result">
      <h2 className="compare__heading" ref={heading} tabIndex={-1}>
        Risk Factors: {first.company_name} and {second.company_name}
      </h2>
      <p className="compare__summary">
        {matches} · {risks(summary.only_first)} only in {first.company_name} ·{' '}
        {risks(summary.only_second)} only in {second.company_name}
      </p>
      <p className="compare__caution">
        Two risks are matched when they share enough telling words: the fewer risks use a word, the
        more it counts. Two matched risks may share only part of their subject, and a risk listed
        under “Only” may be one the other company describes in other words, so check the source text
        before relying on either.
      </p>
      {[first, second]
        .filter((side) => !side.has_headings)
        .map((side) => (
          <p key={side.filing_id} className="notice compare__notice">
            {withoutHeadings(side)}
          </p>
        ))}

      <h3 className="compare__group" id={`${id}-shared`}>
        Risks both describe
      </h3>
      {result.shared.length === 0 ? (
        <p className="notice compare__none">No two risks have enough words in common.</p>
      ) : (
        <>
          <p className="compare__order">
            Strongest match first. A risk can appear in more than one match.
          </p>
          <ol className="risks" aria-labelledby={`${id}-shared`}>
            {result.shared.map((pair, index) => (
              <li key={index} className="risk">
                <div className="risk__sides">
                  <PairSide company={first} risk={pair.first} />
                  <PairSide company={second} risk={pair.second} />
                </div>
                <p className="risk__size">Words in common: {pair.shared_words.join(', ')}</p>
              </li>
            ))}
          </ol>
        </>
      )}

      <OnlyList company={first} risks={result.only_first} />
      <OnlyList company={second} risks={result.only_second} />
    </div>
  )
}

/** One company's side of a match, under the company's name. */
function PairSide({ company, risk }: { company: ComparedCompany; risk: CompanyRisk }) {
  const id = useId()
  return (
    <div className="risk__side" role="group" aria-labelledby={id}>
      <p className="risk__year" id={id}>
        {company.company_name}
      </p>
      <RiskEntry company={company} risk={risk} />
    </div>
  )
}

/** The risks that only one of the two companies describes. */
function OnlyList({ company, risks }: { company: ComparedCompany; risks: CompanyRisk[] }) {
  const id = useId()
  return (
    <>
      <h3 className="compare__group" id={id}>
        Only {company.company_name}
      </h3>
      {risks.length === 0 ? (
        <p className="notice compare__none">
          {company.risks === 0
            ? 'No risks were found in this report.'
            : 'Every risk in this report has a match.'}
        </p>
      ) : (
        <ol className="risks" aria-labelledby={id}>
          {risks.map((risk, index) => (
            <li key={index} className="risk">
              <RiskEntry company={company} risk={risk} />
            </li>
          ))}
        </ol>
      )}
    </>
  )
}

/** A risk's heading, its text once the reader asks for it, and the way to its place in the filing. */
function RiskEntry({ company, risk }: { company: ComparedCompany; risk: CompanyRisk }) {
  const id = useId() // ties the button and the link to the heading they belong to
  const [open, setOpen] = useState(false)
  // A risk's text opens with its heading, which is printed above it already.
  const opening = `${risk.heading}\n`
  const text = risk.text.startsWith(opening) ? risk.text.slice(opening.length) : risk.text

  return (
    <>
      <h4 className="risk__heading" id={id}>
        {risk.heading}
      </h4>
      <p className="risk__more">
        <button
          className="risk__toggle"
          type="button"
          aria-expanded={open}
          aria-describedby={id}
          onClick={() => setOpen(!open)}
        >
          {open ? 'Hide the text' : 'Read the text'}
        </button>
      </p>
      {open && <p className="risk__text">{text}</p>}
      <p className="risk__source">
        <Link
          to={`/filings/${company.filing_id}?section=${risk.section_id}&passage=${risk.passage_id}`}
          aria-describedby={id}
        >
          Open in the {yearOf(company)} report
        </Link>
      </p>
    </>
  )
}
