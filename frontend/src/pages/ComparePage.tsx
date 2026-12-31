import { useEffect, useId, useRef, useState, type FormEvent, type RefObject } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { compareRiskFactors, errorMessage, getCompany } from '../api'
import { PageTitle } from '../components/PageTitle'
import { ReportOptions } from '../components/ReportOptions'
import { annualReports, idFrom, yearOf } from '../reports'
import type {
  ComparedReport,
  ComparedRisk,
  Company,
  Filing,
  RiskChange,
  RiskComparison,
  RiskSide,
  RiskStatus,
} from '../types'

const STATUSES: RiskStatus[] = ['added', 'removed', 'changed', 'minor', 'unchanged']

// What a row is labelled with.
const STATUS_NAMES: Record<RiskStatus, string> = {
  added: 'Added',
  removed: 'Removed',
  changed: 'Changed',
  minor: 'Minor edit',
  unchanged: 'Unchanged',
}

// What a filter is labelled with: it stands for many rows, so the minor edits are plural.
const FILTER_NAMES: Record<RiskStatus, string> = { ...STATUS_NAMES, minor: 'Minor edits' }

/** "1 word", "46 words". */
function words(count: number): string {
  return count === 1 ? '1 word' : `${count} words`
}

/** How a kind is counted in the summary line: "1 changed", "1 minor edit", "3 minor edits". */
function counted(status: RiskStatus, count: number): string {
  if (status !== 'minor') return `${count} ${status}`
  return count === 1 ? '1 minor edit' : `${count} minor edits`
}

/**
 * How much of a risk changed, as a sentence. Null for an unchanged risk,
 * which has nothing to say.
 */
function sizeOf(risk: ComparedRisk, olderYear: string, newerYear: string): string | null {
  if (risk.status === 'unchanged') return null
  if (risk.status === 'added') return `New in the ${newerYear} report: ${words(risk.words_added)}.`
  if (risk.status === 'removed') {
    return `Dropped after the ${olderYear} report: ${words(risk.words_removed)}.`
  }
  // A share that rounds to nothing is still a change, so it is never called 0%.
  const share =
    risk.change_share < 0.01
      ? 'Less than 1% of the wording changed'
      : `About ${Math.round(risk.change_share * 100)}% of the wording changed`
  // A side with no words is left out: "46 words removed", not "0 words added, 46 removed".
  const counts =
    risk.words_added > 0 && risk.words_removed > 0
      ? `${words(risk.words_added)} added, ${risk.words_removed} removed`
      : risk.words_added > 0
        ? `${words(risk.words_added)} added`
        : risk.words_removed > 0
          ? `${words(risk.words_removed)} removed`
          : null
  return counts === null ? `${share}.` : `${share}: ${counts}.`
}

// A risk can run to a page. Past this many characters it is cut until the reader asks for all of it.
const CUT_AT = 600
// A risk only a little over the limit is shown whole: hiding one more line helps nobody.
const CUT_SLACK = 100

/** What came back for one request, tagged with the request it answers. */
interface Outcome {
  key: string
  result?: RiskComparison
  error?: string
}

/**
 * Compare the Risk Factors of two annual reports of one company.
 *
 * The two reports live in the address (?older=57&newer=49), so a comparison
 * can be linked to and survives a reload. The selects only hold a choice
 * until Compare is pressed; pressing it writes the choice to the address,
 * and everything below the form is worked out from the address.
 */
export function ComparePage() {
  const { ticker = '' } = useParams()
  const symbol = ticker.toUpperCase()
  const id = useId() // ties each label to its select
  const [searchParams, setSearchParams] = useSearchParams()
  const [company, setCompany] = useState<Company | null>(null)
  const [companyError, setCompanyError] = useState<string | null>(null)
  // What the reader has chosen since the last Compare. Empty means "as the address says".
  const [picked, setPicked] = useState<{ older?: string; newer?: string }>({})
  // Counts presses of Compare, so pressing it again after a failure asks again.
  const [attempt, setAttempt] = useState(0)
  const [outcome, setOutcome] = useState<Outcome | null>(null)
  // The two reports Compare was last pressed for, and what came back when the page then
  // looked again whether they are ready.
  const [pressed, setPressed] = useState('')
  const [checked, setChecked] = useState<Outcome | null>(null)
  const resultHeading = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    let ignore = false // set if the reader leaves before the answer arrives
    getCompany(symbol)
      .then((found) => {
        if (!ignore) setCompany(found)
      })
      .catch((problem: unknown) => {
        if (!ignore) setCompanyError(errorMessage(problem))
      })
    return () => {
      ignore = true
    }
  }, [symbol])

  const reports = company === null ? [] : annualReports(company)
  const olderId = idFrom(searchParams.get('older'))
  const newerId = idFrom(searchParams.get('newer'))
  const asked = olderId !== null && newerId !== null
  const olderReport = reports.find((report) => report.id === olderId)
  const newerReport = reports.find((report) => report.id === newerId)
  const sameTwice = asked && olderId === newerId
  // A report that was never opened has no text to compare. Opening it is what processes it.
  const unprocessed =
    asked && !sameTwice
      ? [olderReport, newerReport].filter(
          (report): report is Filing => report !== undefined && report.status !== 'ready',
        )
      : []
  // It may have been opened since this page looked, in another tab say, so pressing Compare
  // looks again. The form stays on the page meanwhile.
  const checkKey =
    unprocessed.length > 0 && pressed === `${olderId}-${newerId}` ? `${pressed}-${attempt}` : null

  useEffect(() => {
    if (checkKey === null) return
    let ignore = false
    getCompany(symbol)
      .then((found) => {
        if (ignore) return
        setCompany(found)
        setChecked({ key: checkKey })
      })
      .catch((problem: unknown) => {
        if (!ignore) setChecked({ key: checkKey, error: errorMessage(problem) })
      })
    return () => {
      ignore = true
    }
  }, [checkKey, symbol])

  const check = checked !== null && checked.key === checkKey ? checked : null
  const checking = checkKey !== null && check === null

  // A report this page does not know is still sent: the API explains what is wrong with it.
  const requestKey =
    company !== null && asked && !sameTwice && unprocessed.length === 0
      ? `${olderId}-${newerId}-${attempt}`
      : null

  useEffect(() => {
    if (requestKey === null || olderId === null || newerId === null || company === null) return
    let ignore = false
    compareRiskFactors(olderId, newerId)
      .then((result) => {
        if (ignore) return
        // The ids come from the address, so they can be any two reports, and the API compares
        // them without knowing whose page this is. The company's own list of tickers is what
        // to go by: the address may spell one differently (BRK.B for the SEC's BRK-B).
        if (result.company_tickers.some((ticker) => company.tickers.includes(ticker))) {
          setOutcome({ key: requestKey, result })
        } else {
          const error = `Those two reports are not ${company.name}’s. Pick two years from the lists.`
          setOutcome({ key: requestKey, error })
        }
      })
      .catch((problem: unknown) => {
        if (!ignore) setOutcome({ key: requestKey, error: errorMessage(problem) })
      })
    return () => {
      ignore = true
    }
  }, [requestKey, olderId, newerId, company])

  // An answer to an earlier request is not shown under a later one.
  const current = outcome !== null && outcome.key === requestKey ? outcome : null
  const result = current?.result ?? null

  // The button that was pressed stays where it is, so nothing would tell a
  // screen-reader user the result arrived. Moving focus to its heading does.
  useEffect(() => {
    if (result !== null) resultHeading.current?.focus()
  }, [result])

  if (companyError !== null) {
    return (
      <p className="notice notice--error" role="alert">
        {companyError}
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

  const head = (
    <>
      <PageTitle>{`Compare Risk Factors: ${company.name}`}</PageTitle>
      <p className="title-context">
        <Link to={`/company/${symbol}`}>{company.name}</Link>
      </p>
      <h1 className="title">Compare Risk Factors</h1>
    </>
  )

  if (reports.length < 2) {
    return (
      <section className="compare">
        {head}
        <p className="notice compare__empty">
          Comparing needs two annual reports, and the SEC lists fewer than two for this company.
        </p>
      </section>
    )
  }

  // To start with: the newest processed report, against the processed one before it.
  const ready = reports.filter((report) => report.status === 'ready')
  const defaultNewer = ready[0] ?? reports[0]
  const defaultOlder = ready[1] ?? reports.find((report) => report !== defaultNewer) ?? reports[0]
  const older = picked.older ?? String((olderReport ?? defaultOlder).id)
  const newer = picked.newer ?? String((newerReport ?? defaultNewer).id)

  function compare(event: FormEvent) {
    event.preventDefault()
    const unchanged = String(olderId) === older && String(newerId) === newer
    // Comparing the same two again should not add a step to the Back button.
    setSearchParams({ older, newer }, { replace: unchanged })
    setPicked({})
    setPressed(`${older}-${newer}`)
    setAttempt((count) => count + 1)
  }

  const years = [olderReport, newerReport]
    .filter((report) => report !== undefined)
    .map(yearOf)
    .sort()

  return (
    <section className="compare">
      {head}
      <p className="compare__lede">
        Pick two annual reports to see which risks were added, removed or reworded between them.
      </p>

      <form className="compare__form" onSubmit={compare}>
        <div className="compare__field">
          <label className="compare__label" htmlFor={`${id}-older`}>
            Earlier report
          </label>
          <select
            id={`${id}-older`}
            className="compare__select"
            value={older}
            onChange={(event) => setPicked({ ...picked, older: event.target.value })}
          >
            <ReportOptions reports={reports} />
          </select>
        </div>
        <div className="compare__field">
          <label className="compare__label" htmlFor={`${id}-newer`}>
            Later report
          </label>
          <select
            id={`${id}-newer`}
            className="compare__select"
            value={newer}
            onChange={(event) => setPicked({ ...picked, newer: event.target.value })}
          >
            <ReportOptions reports={reports} />
          </select>
        </div>
        <button className="button" type="submit">
          Compare
        </button>
      </form>

      {sameTwice && (
        <p className="notice notice--error compare__notice" role="alert">
          Pick two different years.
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
          {unprocessed.map((report) => (
            <p key={report.id}>
              The {yearOf(report)} annual report has not been processed yet.{' '}
              <Link to={`/filings/${report.id}`}>Open it</Link> to process it, then come back and
              compare.
            </p>
          ))}
        </div>
      )}

      {requestKey !== null && current === null && (
        <p className="notice compare__notice" role="status">
          {years.length === 2
            ? `Comparing the ${years[0]} and ${years[1]} reports…`
            : 'Comparing the two reports…'}
        </p>
      )}

      {current?.error !== undefined && (
        <p className="notice notice--error compare__notice" role="alert">
          {current.error}
        </p>
      )}

      {result !== null && (
        // The key starts each comparison afresh: filters back to their defaults, risks cut short.
        <Result key={current?.key} result={result} heading={resultHeading} />
      )}
    </section>
  )
}

/** What the comparison found: the counts, the filters, and the risks one under another. */
function Result({
  result,
  heading,
}: {
  result: RiskComparison
  heading: RefObject<HTMLHeadingElement | null>
}) {
  // Most risks are carried over word for word, or nearly. They are what the reader came
  // to skip, so the first view is only the changes that matter.
  const [shown, setShown] = useState<Record<RiskStatus, boolean>>({
    added: true,
    removed: true,
    changed: true,
    minor: false,
    unchanged: false,
  })
  const { summary } = result
  const olderYear = yearOf(result.older)
  const newerYear = yearOf(result.newer)
  const empty = result.risks.length === 0
  // A minor edit is still a difference: only word-for-word sections are called the same.
  const identical =
    !empty && summary.added + summary.removed + summary.changed + summary.minor === 0
  // Filtered, never re-sorted: the API sends the risks with the biggest changes first.
  const risks = result.risks.filter((risk) => shown[risk.status])

  return (
    <div className="compare__result">
      <h2 className="compare__heading" ref={heading} tabIndex={-1}>
        Risk Factors: {olderYear} compared with {newerYear}
      </h2>
      <p className="compare__summary">
        {STATUSES.map((status) => counted(status, summary[status])).join(' · ')}
      </p>
      <p className="compare__caution">
        Compared in code, word for word, with no AI model. Reworded or moved risks are matched to
        their earlier version; check the source text before relying on a difference.
      </p>

      {empty && <p className="notice compare__none">No risks were found in these two sections.</p>}
      {identical && (
        <p className="notice compare__identical">The Risk Factors are the same in both reports.</p>
      )}

      <fieldset className="compare__filters">
        <legend className="compare__legend">Show</legend>
        {STATUSES.map((status) => (
          <label key={status} className="compare__filter">
            <input
              type="checkbox"
              checked={shown[status]}
              onChange={(event) => setShown({ ...shown, [status]: event.target.checked })}
            />{' '}
            {FILTER_NAMES[status]} ({summary[status]})
          </label>
        ))}
      </fieldset>
      <p className="compare__order">
        Biggest changes first. Minor edits are small wording changes: under 5% of a risk’s text and
        at most 40 words.
      </p>

      {risks.length === 0 ? (
        !identical &&
        !empty && <p className="notice compare__none">No risks of the kinds ticked above.</p>
      ) : (
        <ol className="risks">
          {risks.map((risk) => (
            <Risk
              // Two short risks can start in the same passage, so the passages alone do
              // not tell rows apart. The risk's place in the whole list does.
              key={result.risks.indexOf(risk)}
              risk={risk}
              older={result.older}
              newer={result.newer}
            />
          ))}
        </ol>
      )}
    </div>
  )
}

/** One risk: what kind of difference it is, its heading, and the two wordings side by side. */
function Risk({
  risk,
  older,
  newer,
}: {
  risk: ComparedRisk
  older: ComparedReport
  newer: ComparedReport
}) {
  const id = useId() // ties the row, its columns and its links to the headings that name them
  const [expanded, setExpanded] = useState(false)
  const olderYear = yearOf(older)
  const newerYear = yearOf(newer)

  const size = sizeOf(risk, olderYear, newerYear)

  // Each side as runs of words. Only a changed risk has runs that differ, and a
  // minor edit is a changed risk: the older side keeps what was removed, the
  // newer side what was added.
  const changed = (risk.status === 'changed' || risk.status === 'minor') && risk.changes.length > 0
  const olderRuns = withoutHeading(
    changed ? risk.changes.filter((run) => run.op !== 'added') : plain(risk.older),
    risk.heading,
  )
  const newerRuns = withoutHeading(
    changed ? risk.changes.filter((run) => run.op !== 'removed') : plain(risk.newer),
    risk.heading,
  )
  const olderCut = cutShort(olderRuns)
  const newerCut = cutShort(newerRuns)
  const long = olderCut.cut || newerCut.cut
  // Cutting a risk short must never make it look less changed than it is.
  const hidesChanges = !expanded && (olderCut.hidesChanges || newerCut.hidesChanges)

  const link = (report: ComparedReport, side: RiskSide, year: string) => (
    <p className="risk__source">
      <Link
        to={`/filings/${report.filing_id}?section=${side.section_id}&passage=${side.passage_id}`}
        aria-describedby={`${id}-heading`}
      >
        Open in the {year} report
      </Link>
    </p>
  )

  const side = (
    name: 'older' | 'newer',
    report: ComparedReport,
    year: string,
    passage: RiskSide | null,
    runs: RiskChange[],
  ) => (
    <div className="risk__side" role="group" aria-labelledby={`${id}-${name}`}>
      <h4 className="risk__year" id={`${id}-${name}`}>
        {year} report
      </h4>
      {passage === null ? (
        <p className="risk__absent">Not in the {year} report</p>
      ) : (
        <>
          <Runs runs={runs} />
          {link(report, passage, year)}
        </>
      )}
    </div>
  )

  return (
    <li className="risk" aria-labelledby={`${id}-heading`}>
      {/* In words, and boxed: the kind of difference never rests on colour alone. */}
      <p className={`risk__status risk__status--${risk.status}`}>{STATUS_NAMES[risk.status]}</p>
      <h3 className="risk__heading" id={`${id}-heading`}>
        {risk.heading}
      </h3>
      {/* How much changed, so 27 "changed" risks can be told apart at a glance. */}
      {size !== null && <p className="risk__size">{size}</p>}

      {risk.status === 'unchanged' && risk.newer !== null ? (
        // The same words in both reports are printed once, with a way into either.
        <div className="risk__same">
          <Runs runs={expanded ? newerRuns : newerCut.runs} />
          <div className="risk__sources">
            {risk.older !== null && link(older, risk.older, olderYear)}
            {link(newer, risk.newer, newerYear)}
          </div>
        </div>
      ) : (
        <div className="risk__sides">
          {side('older', older, olderYear, risk.older, expanded ? olderRuns : olderCut.runs)}
          {side('newer', newer, newerYear, risk.newer, expanded ? newerRuns : newerCut.runs)}
        </div>
      )}

      {long && (
        <p className="risk__more">
          {hidesChanges && <span className="risk__more-note">More changes further down.</span>}{' '}
          <button
            className="risk__toggle"
            type="button"
            aria-expanded={expanded}
            aria-describedby={`${id}-heading`}
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? 'Show less' : 'Show all'}
          </button>
        </p>
      )}
    </li>
  )
}

/** Runs of words as text: struck through where they left, underlined where they arrived. */
function Runs({ runs }: { runs: RiskChange[] }) {
  return (
    <p className="risk__text">
      {runs.map((run, index) =>
        run.op === 'removed' ? (
          <del key={index}>{run.text}</del>
        ) : run.op === 'added' ? (
          <ins key={index}>{run.text}</ins>
        ) : (
          run.text
        ),
      )}
    </p>
  )
}

/**
 * A risk's text opens with its heading, which the row already prints above
 * both sides. When a side's heading is exactly that one, it is left out here.
 * A heading that was reworded stays, so the rewording can be seen.
 */
function withoutHeading(runs: RiskChange[], heading: string): RiskChange[] {
  const opening = `${heading}\n`
  const [first, ...rest] = runs
  if (first === undefined || first.op !== 'same' || !first.text.startsWith(opening)) return runs
  return [{ op: 'same', text: first.text.slice(opening.length) }, ...rest]
}

/** A risk's text as a single run of words that did not change. */
function plain(side: RiskSide | null): RiskChange[] {
  return side === null ? [] : [{ op: 'same', text: side.text }]
}

/**
 * The opening of a long risk: about the first 600 characters, ending between
 * words, with "…" where it stops. `hidesChanges` says whether any removed or
 * added words fall beyond that point, so the page can say so.
 */
function cutShort(runs: RiskChange[]): {
  runs: RiskChange[]
  cut: boolean
  hidesChanges: boolean
} {
  const whole = runs.map((run) => run.text).join('')
  if (whole.length <= CUT_AT + CUT_SLACK) return { runs, cut: false, hidesChanges: false }

  // Step back to the last space before the limit, unless that would lose most of a line.
  const space = whole.lastIndexOf(' ', CUT_AT)
  const end = space > CUT_AT - CUT_SLACK ? space : CUT_AT

  const kept: RiskChange[] = []
  let hidesChanges = false
  let start = 0
  for (const run of runs) {
    const stop = start + run.text.length
    if (start < end) kept.push({ op: run.op, text: run.text.slice(0, end - start) })
    if (stop > end && run.op !== 'same') hidesChanges = true
    start = stop
  }
  kept.push({ op: 'same', text: '…' })
  return { runs: kept, cut: true, hidesChanges }
}
