import { useId, useState } from 'react'
import { Link } from 'react-router'
import { errorMessage, searchFiling } from '../api'
import { sectionHeading } from '../format'
import type { SearchResponse } from '../types'

// The API refuses anything longer, so the box does not accept it.
const LONGEST_QUESTION = 500
// Enough of a passage to judge whether it is worth opening.
const EXCERPT_CHARS = 280

/**
 * The question box above a filing's text, and the passages found for the question.
 *
 * It finds where in the filing an answer is likely to be; it does not write
 * an answer. `onFound` tells the reader which passages to mark in the text.
 */
export function PassageSearch({
  filingId,
  onFound,
}: {
  filingId: number
  onFound: (passageIds: number[]) => void
}) {
  const id = useId() // ties the label and the heading to what they name
  const [question, setQuestion] = useState('')
  const [searching, setSearching] = useState(false)
  const [found, setFound] = useState<SearchResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  function show(response: SearchResponse | null) {
    setFound(response)
    onFound(response === null ? [] : response.results.map((result) => result.passage_id))
  }

  function search() {
    const asked = question.trim()
    if (asked === '' || searching) return
    setSearching(true)
    setError(null)
    searchFiling(filingId, asked)
      .then(show)
      .catch((problem: unknown) => {
        show(null)
        setError(errorMessage(problem))
      })
      .finally(() => setSearching(false))
  }

  return (
    <div className="ask">
      <form
        onSubmit={(event) => {
          event.preventDefault() // stay on the page instead of reloading it
          search()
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
          <button className="button" type="submit">
            Find passages
          </button>
        </div>
      </form>

      {searching && (
        <p className="notice ask__status" role="status">
          Searching this filing…
        </p>
      )}
      {error !== null && (
        <p className="notice notice--error ask__status" role="alert">
          {error}
        </p>
      )}

      {found !== null && (
        <section className="found" aria-labelledby={`${id}-found`}>
          <div className="found__head">
            <h2 className="found__heading" id={`${id}-found`}>
              Passages found
            </h2>
            <button className="found__clear" type="button" onClick={() => show(null)}>
              Clear
            </button>
          </div>
          <p className="found__note">
            The passages closest in meaning to “{found.question}”, closest first. They are places to
            look, not an answer.
          </p>
          {found.results.length === 0 ? (
            <p className="notice">No passages were found.</p>
          ) : (
            <ol className="found__list">
              {found.results.map((result) => (
                <li className="found__item" key={result.passage_id}>
                  <Link
                    className="found__link"
                    to={{ search: `?section=${result.section_id}&passage=${result.passage_id}` }}
                  >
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

/** The start of a passage, on one line. */
function excerpt(text: string): string {
  const oneLine = text.replaceAll('\n', ' ')
  return oneLine.length <= EXCERPT_CHARS ? oneLine : `${oneLine.slice(0, EXCERPT_CHARS).trimEnd()}…`
}
