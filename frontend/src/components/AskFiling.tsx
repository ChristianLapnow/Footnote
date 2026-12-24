import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router'
import { askFiling, errorMessage, searchFiling } from '../api'
import { sectionHeading } from '../format'
import type { AskResponse, Citation, SearchResponse } from '../types'

// The API refuses anything longer, so the box does not accept it.
const LONGEST_QUESTION = 500
// Enough of a passage to judge whether it is worth opening.
const EXCERPT_CHARS = 280

/**
 * The question box above a filing's text, and the answer written for the question.
 *
 * The answer is written by a model from passages of this filing. Each [n] in
 * it is a link to the passage it rests on, so every claim can be checked
 * against the filing's own words. When the filing does not answer the
 * question, the reader can list the passages closest to it instead.
 *
 * `onFound` tells the reader which passages to mark in the text: the ones an
 * answer cites, or the ones a search found.
 */
export function AskFiling({
  filingId,
  onFound,
}: {
  filingId: number
  onFound: (passageIds: number[]) => void
}) {
  const id = useId() // ties the label and the headings to what they name
  const [question, setQuestion] = useState('')
  // What the page is waiting for, if anything. Only one request runs at a time.
  const [waiting, setWaiting] = useState<'answer' | 'passages' | null>(null)
  const [answer, setAnswer] = useState<AskResponse | null>(null)
  const [passages, setPassages] = useState<SearchResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const passagesHeading = useRef<HTMLHeadingElement>(null)
  // Counts requests and clears, so an answer that arrives after the reader
  // has cleared the box or moved on is dropped instead of popping up late.
  const turn = useRef(0)

  // The button that asked for the passages is gone once they are here. Moving
  // focus to their heading keeps keyboard and screen-reader users in place.
  useEffect(() => {
    if (passages !== null) passagesHeading.current?.focus()
  }, [passages])

  function show(written: AskResponse | null, closest: SearchResponse | null) {
    setAnswer(written)
    setPassages(closest)
    onFound([
      ...(written?.citations.map((citation) => citation.passage_id) ?? []),
      ...(closest?.results.map((result) => result.passage_id) ?? []),
    ])
  }

  function ask() {
    const asked = question.trim()
    if (asked === '' || waiting !== null) return
    const mine = ++turn.current
    setWaiting('answer')
    setError(null)
    // The last answer goes at once: it must not sit under a new question for half a minute.
    show(null, null)
    askFiling(filingId, asked)
      .then((written) => {
        if (turn.current === mine) show(written, null)
      })
      .catch((problem: unknown) => {
        if (turn.current === mine) setError(errorMessage(problem))
      })
      .finally(() => {
        if (turn.current === mine) setWaiting(null)
      })
  }

  function showClosestPassages(written: AskResponse) {
    if (waiting !== null) return
    const mine = ++turn.current
    setWaiting('passages')
    setError(null)
    searchFiling(filingId, written.question)
      .then((closest) => {
        if (turn.current === mine) show(written, closest)
      })
      .catch((problem: unknown) => {
        if (turn.current === mine) setError(errorMessage(problem))
      })
      .finally(() => {
        if (turn.current === mine) setWaiting(null)
      })
  }

  function clear() {
    turn.current++ // whatever is still on its way is no longer wanted
    setWaiting(null)
    setError(null)
    show(null, null)
  }

  return (
    <div className="ask">
      <form
        onSubmit={(event) => {
          event.preventDefault() // stay on the page instead of reloading it
          ask()
        }}
      >
        <label className="ask__label" htmlFor={id}>
          Ask about this filing
        </label>
        <div className="ask__controls">
          <input
            id={id}
            className="ask__input"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            maxLength={LONGEST_QUESTION}
            placeholder="What are the main risks to revenue?"
            autoComplete="off"
          />
          {/* `aria-disabled`, not `disabled`: a disabled button drops the keyboard
            focus it holds. `ask` itself refuses a second question while waiting. */}
          <button className="button" type="submit" aria-disabled={waiting !== null || undefined}>
            Ask
          </button>
        </div>
      </form>

      {waiting !== null && (
        <p className="notice ask__status" role="status">
          {waiting === 'answer'
            ? 'Reading the filing and writing an answer. This can take up to half a minute…'
            : 'Searching this filing…'}
        </p>
      )}
      {error !== null && (
        <p className="notice notice--error ask__status" role="alert">
          {error}
        </p>
      )}

      {answer !== null && (
        <section className="found" aria-labelledby={`${id}-answer`}>
          <div className="found__head">
            <h2 className="found__heading" id={`${id}-answer`}>
              Answer
            </h2>
            <button className="found__clear" type="button" onClick={clear}>
              Clear
            </button>
          </div>
          <p className="answer__question">“{answer.question}”</p>

          {answer.answered ? (
            <>
              <div className="answer__text">
                {paragraphs(answer.answer).map((paragraph, index) => (
                  // The answer never changes once shown, so position is a safe key.
                  // oxlint-disable-next-line react/no-array-index-key
                  <p key={index}>
                    <WithSourceLinks text={paragraph} citations={answer.citations} />
                  </p>
                ))}
              </div>
              {answer.citations.length > 0 && (
                <>
                  <h3 className="answer__sources" id={`${id}-sources`}>
                    Sources
                  </h3>
                  <ol className="found__list" aria-labelledby={`${id}-sources`}>
                    {answer.citations.map((citation) => (
                      // The number is the one in the answer, which need not start at 1.
                      <li
                        className="found__item found__item--numbered"
                        key={citation.number}
                        value={citation.number}
                      >
                        <span className="found__number" aria-hidden="true">
                          {citation.number}.
                        </span>
                        <Link className="found__link" to={{ search: passageAddress(citation) }}>
                          {sectionHeading({
                            item: citation.section_item,
                            title: citation.section_title,
                          })}
                        </Link>
                        <p className="found__excerpt">{excerpt(citation.text)}</p>
                      </li>
                    ))}
                  </ol>
                </>
              )}
              <p className="answer__caution">
                Written by an AI model from the passages listed. Tables in filings are stored as
                plain text, so check any number against the cited passage.
              </p>
            </>
          ) : (
            <>
              {/* The API's own sentence: it knows why there is no answer. */}
              <p className="answer__none">{answer.answer}</p>
              {passages === null && (
                <button
                  className="button button--secondary answer__closest"
                  type="button"
                  aria-disabled={waiting !== null || undefined}
                  onClick={() => showClosestPassages(answer)}
                >
                  Show the closest passages
                </button>
              )}
            </>
          )}
        </section>
      )}

      {passages !== null && (
        <section className="found" aria-labelledby={`${id}-found`}>
          <div className="found__head">
            {/* Focusable from code only, so focus can move here; Tab still skips it. */}
            <h2 className="found__heading" id={`${id}-found`} ref={passagesHeading} tabIndex={-1}>
              Passages found
            </h2>
          </div>
          <p className="found__note">
            The passages closest in meaning to “{passages.question}”, closest first. They are places
            to look, not an answer.
          </p>
          {passages.results.length === 0 ? (
            <p className="notice">No passages were found.</p>
          ) : (
            <ol className="found__list">
              {passages.results.map((result) => (
                <li className="found__item" key={result.passage_id}>
                  <Link className="found__link" to={{ search: passageAddress(result) }}>
                    {sectionHeading({ item: result.section_item, title: result.section_title })}
                  </Link>
                  <p className="found__excerpt">{excerpt(result.text)}</p>
                </li>
              ))}
            </ol>
          )}
        </section>
      )}
    </div>
  )
}

/**
 * A paragraph of an answer, with each [n] turned into a link to its source.
 *
 * The text comes from a model, so it is only ever shown as text. A marker
 * whose number matches no citation stays as written: a link to nowhere would
 * look like a source that is not there.
 */
function WithSourceLinks({ text, citations }: { text: string; citations: Citation[] }) {
  // Splitting on a pattern in brackets keeps the markers: "a [1] b" becomes "a ", "[1]", " b".
  const pieces = text.split(/(\[\d+\])/)
  return pieces.map((piece, index) => {
    const number = /^\[(\d+)\]$/.exec(piece)?.[1]
    const citation = citations.find((candidate) => String(candidate.number) === number)
    if (citation === undefined) return piece
    return (
      <Link
        // oxlint-disable-next-line react/no-array-index-key
        key={index}
        className="answer__marker"
        to={{ search: passageAddress(citation) }}
        aria-label={`Source ${citation.number}`}
      >
        {piece}
      </Link>
    )
  })
}

/** The lines of an answer that have something on them. */
function paragraphs(text: string): string[] {
  return text.split('\n').filter((line) => line.trim() !== '')
}

/** The part of the address that opens a passage's section and goes to the passage. */
function passageAddress(passage: { section_id: number; passage_id: number }): string {
  return `?section=${passage.section_id}&passage=${passage.passage_id}`
}

/** The start of a passage, on one line. */
function excerpt(text: string): string {
  const oneLine = text.replaceAll('\n', ' ')
  return oneLine.length <= EXCERPT_CHARS ? oneLine : `${oneLine.slice(0, EXCERPT_CHARS).trimEnd()}…`
}
