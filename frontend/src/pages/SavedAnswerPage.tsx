import { useEffect, useId, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { deleteSavedAnswer, errorMessage, getSavedAnswer } from '../api'
import { Answer } from '../components/Answer'
import { PageTitle } from '../components/PageTitle'
import { SignedInOnly } from '../components/SignedInOnly'
import { formatDay, reportName } from '../format'
import type { SavedAnswer, SavedCitation } from '../types'

const TITLE = 'Saved answer'

/** One question the reader asked while signed in, with the answer and the sources of that day. */
export function SavedAnswerPage() {
  const { id = '' } = useParams()
  return (
    <SignedInOnly title={TITLE}>
      <OpenedAnswer id={id} />
    </SignedInOnly>
  )
}

function OpenedAnswer({ id }: { id: string }) {
  const headingId = useId() // ties the heading to the part it names
  const [saved, setSaved] = useState<SavedAnswer | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let ignore = false // set if the reader leaves or signs out before the answer arrives
    getSavedAnswer(id)
      .then((found) => {
        if (!ignore) setSaved(found)
      })
      .catch((problem: unknown) => {
        if (!ignore) setError(errorMessage(problem))
      })
    return () => {
      ignore = true
    }
  }, [id])

  return (
    <article className="saved">
      {/* The company, and never the question: the browser keeps titles in a history of its own. */}
      <PageTitle>{saved === null ? TITLE : `${TITLE}: ${saved.filing.company_name}`}</PageTitle>
      <p className="title-context">
        <Link to="/history">Your saved answers</Link>
      </p>
      <h1 className="title">{TITLE}</h1>
      {error !== null && (
        <p className="notice notice--error history__line" role="alert">
          {error}
        </p>
      )}
      {error === null && saved === null && (
        <p className="notice history__line" role="status">
          Loading this answer…
        </p>
      )}
      {saved !== null && (
        <>
          <p className="saved__about">
            <Link to={`/filings/${saved.filing.id}`}>{reportName(saved.filing)}</Link>
            <span>Asked {formatDay(saved.asked_at)}</span>
          </p>
          <section className="found" aria-labelledby={headingId}>
            <div className="found__head">
              <h2 className="found__heading" id={headingId}>
                Answer
              </h2>
            </div>
            <Answer answer={saved} linkTo={(source) => sourceAddress(saved.filing.id, source)} />
          </section>
          <DeleteThis id={saved.id} />
        </>
      )}
    </article>
  )
}

/** Where the words of a source are in the filing today: the passage, or its section, or nowhere. */
function sourceAddress(filingId: number, source: SavedCitation): string | null {
  if (source.section_id === null) return null
  const section = `/filings/${filingId}?section=${source.section_id}`
  return source.passage_id === null ? section : `${section}&passage=${source.passage_id}`
}

/** The button that deletes this answer and goes back to the list. */
function DeleteThis({ id }: { id: number }) {
  const navigate = useNavigate()
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const button = useRef<HTMLButtonElement>(null)

  function remove() {
    if (waiting) return // one press, one request, however slow the server is
    setWaiting(true)
    setError(null)
    deleteSavedAnswer(id)
      .then(() => {
        // Without a button the reader has left this page, or somebody else has signed in since.
        if (button.current === null) return
        // `replace` takes this page out of the browser's history, so Back does not lead to it.
        void navigate('/history', { replace: true, state: { afterDeleting: true } })
      })
      .catch((problem: unknown) => {
        setError(errorMessage(problem))
        setWaiting(false)
      })
  }

  return (
    <>
      <button
        className="button button--danger saved__delete"
        type="button"
        ref={button}
        aria-disabled={waiting || undefined} // not `disabled`, which would drop the focus
        onClick={remove}
      >
        Delete this answer
      </button>
      {waiting && (
        <p className="notice history__line" role="status">
          Deleting…
        </p>
      )}
      {error !== null && (
        <p className="notice notice--error history__line" role="alert">
          {error}
        </p>
      )}
    </>
  )
}
