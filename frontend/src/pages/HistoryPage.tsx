import { useEffect, useId, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router'
import { deleteHistory, deleteSavedAnswer, errorMessage, getHistory } from '../api'
import { PageTitle } from '../components/PageTitle'
import { SignedInOnly } from '../components/SignedInOnly'
import { formatDay, reportName } from '../format'
import type { SavedAnswerSummary } from '../types'

const TITLE = 'Your saved answers'

/** What the reader asked while signed in, newest first, and how to delete it. */
export function HistoryPage() {
  return (
    <SignedInOnly title={TITLE}>
      <SavedAnswers />
    </SignedInOnly>
  )
}

function SavedAnswers() {
  const [answers, setAnswers] = useState<SavedAnswerSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [deleted, setDeleted] = useState<'one' | 'all' | null>(null) // what was deleted here last
  const heading = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    let ignore = false // set if the reader leaves or signs out before the answer arrives
    getHistory()
      .then((found) => {
        if (!ignore) setAnswers(found)
      })
      .catch((problem: unknown) => {
        if (!ignore) setError(errorMessage(problem))
      })
    return () => {
      ignore = true
    }
  }, [])

  // From the page of an answer that was just deleted there: its button had the focus and is gone.
  const { state } = useLocation()
  const afterDeleting = state?.afterDeleting === true
  useEffect(() => {
    if (afterDeleting) heading.current?.focus()
  }, [afterDeleting])

  // With the last answer goes everything that could have the focus, "Delete all" included.
  const emptied = deleted !== null && answers?.length === 0
  useEffect(() => {
    if (emptied && document.activeElement === document.body) heading.current?.focus()
  }, [emptied])

  function removeLine(id: number, line: HTMLElement | null) {
    // The button goes with its line. If the reader is still on it, the next question gets the
    // focus, or the heading when there is none.
    if (line?.contains(document.activeElement)) {
      const next = line.nextElementSibling?.querySelector('a') ?? heading.current
      next?.focus()
    }
    setDeleted('one')
    // A function, because another line can have gone since this one was asked to.
    setAnswers((listed) => listed?.filter((saved) => saved.id !== id) ?? null)
  }

  function removeAll() {
    setDeleted('all')
    setAnswers([])
  }

  return (
    <section className="history">
      <PageTitle>{TITLE}</PageTitle>
      {/* Focusable from code only, so focus can move here; Tab still skips it. */}
      <h1 className="title history__title" ref={heading} tabIndex={-1}>
        {TITLE}
      </h1>
      {error !== null && (
        <p className="notice notice--error history__line" role="alert">
          {error}
        </p>
      )}
      {error === null && answers === null && (
        <p className="notice history__line" role="status">
          Loading your saved answers…
        </p>
      )}
      {deleted === 'all' && (
        <p className="history__line" role="status">
          Your saved answers are deleted.
        </p>
      )}
      {answers?.length === 0 && (
        <p className="notice history__line">
          No saved answers yet. When you are signed in and ask a question about a filing, the answer
          is kept here. On a site where asking is turned off, such as the public demo, this list
          stays empty.
        </p>
      )}
      {answers !== null && answers.length > 0 && (
        <>
          <ul className="history__list">
            {answers.map((saved) => (
              <SavedAnswerLine
                key={saved.id}
                saved={saved}
                onDeleted={(line) => removeLine(saved.id, line)}
              />
            ))}
          </ul>
          <DeleteAll onDeleted={removeAll} />
        </>
      )}
    </section>
  )
}

interface SavedAnswerLineProps {
  saved: SavedAnswerSummary
  onDeleted: (line: HTMLElement | null) => void // null when the page has gone meanwhile
}

function SavedAnswerLine({ saved, onDeleted }: SavedAnswerLineProps) {
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const line = useRef<HTMLLIElement>(null)

  function remove() {
    if (waiting) return // one press, one request, however slow the server is
    setWaiting(true)
    setError(null)
    deleteSavedAnswer(saved.id)
      .then(() => onDeleted(line.current)) // only now: before, nothing was deleted
      .catch((problem: unknown) => {
        setError(errorMessage(problem))
        setWaiting(false)
      })
  }

  return (
    <li className="history__item" ref={line}>
      <div className="history__what">
        <Link className="history__question" to={`/history/${saved.id}`}>
          {saved.question}
        </Link>{' '}
        <span className="history__report">{reportName(saved.filing)}</span>{' '}
        <span className="history__report">Asked {formatDay(saved.asked_at)}</span>
      </div>
      <button
        className="history__delete"
        type="button"
        aria-label={`Delete “${saved.question}”`} // the same word on every line says too little
        aria-disabled={waiting || undefined} // not `disabled`, which would drop the focus
        onClick={remove}
      >
        Delete
      </button>
      {waiting && (
        <p className="notice history__outcome" role="status">
          Deleting…
        </p>
      )}
      {error !== null && (
        <p className="notice notice--error history__outcome" role="alert">
          {error}
        </p>
      )}
    </li>
  )
}

/** The button under the list. It asks once more, on the page itself: nothing brings them back. */
function DeleteAll({ onDeleted }: { onDeleted: () => void }) {
  const id = useId() // ties the question to the buttons that answer it
  const [asking, setAsking] = useState<boolean | null>(null) // null until something was pressed
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const button = useRef<HTMLButtonElement>(null)
  const question = useRef<HTMLParagraphElement>(null)

  // Each press takes away the button that was pressed. What comes in its place gets the focus.
  // That is the question and not its first button, so a second Enter does not delete anything.
  useEffect(() => {
    if (asking === true) question.current?.focus()
    if (asking === false) button.current?.focus()
  }, [asking])

  function cancel() {
    if (waiting) return // the request is out, and nothing here could take it back
    setError(null)
    setAsking(false)
  }

  function removeAll() {
    if (waiting) return // one press, one request, however slow the server is
    setWaiting(true)
    setError(null)
    deleteHistory()
      .then(onDeleted)
      .catch((problem: unknown) => {
        setError(errorMessage(problem))
        setWaiting(false)
      })
  }

  if (!asking) {
    return (
      <button
        className="button button--danger history__all"
        type="button"
        ref={button}
        onClick={() => setAsking(true)}
      >
        Delete all
      </button>
    )
  }

  return (
    <div className="history__all" role="group" aria-labelledby={id}>
      <p className="history__sure" id={id} ref={question} tabIndex={-1}>
        Delete all saved answers? This removes them from Footnote’s database.
      </p>
      <div className="history__choice">
        <button
          className="button button--danger"
          type="button"
          aria-disabled={waiting || undefined}
          onClick={removeAll}
        >
          Yes, delete all
        </button>
        <button
          className="button button--secondary"
          type="button"
          aria-disabled={waiting || undefined}
          onClick={cancel}
        >
          Cancel
        </button>
      </div>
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
    </div>
  )
}
