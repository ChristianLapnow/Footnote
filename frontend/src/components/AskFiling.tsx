import { useEffect, useId, useRef, useState } from 'react'
import { Link, useOutletContext } from 'react-router'
import { useSignIn, type SignIn } from '../account'
import { askFiling, errorMessage, searchFiling } from '../api'
import { sectionHeading } from '../format'
import type { AskResponse, SearchResponse } from '../types'
import { Answer } from './Answer'
import type { PageContext } from './Layout'

// The API refuses anything longer, so the box does not accept it.
const LONGEST_QUESTION = 500

interface AskFilingProps {
  filingId: number
  onFound: (passageIds: number[]) => void
}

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
 *
 * While somebody is signed in, the box says that answers are saved in their
 * history, and the question goes out with their sign-in.
 */
export function AskFiling(props: AskFilingProps) {
  const signIn = useSignIn()
  // Null where the page stands outside the frame, as in some tests.
  const context = useOutletContext<PageContext | null>()
  const [lastToken, setLastToken] = useState<string | null>(null)
  const [readersBefore, setReadersBefore] = useState(0)

  // Somebody else signed in while this page was open. The new key makes React build a fresh
  // box for them, and throw away the one before with everything in it. A sign-in that only
  // ends changes nothing here: the reader keeps the answer, and the one still on its way.
  if (signIn !== null && signIn.token !== lastToken) {
    setLastToken(signIn.token)
    if (lastToken !== null) setReadersBefore(readersBefore + 1)
  }

  // Somebody has a sign-in only because this server gave them one. So it counts until the server
  // says that accounts are off: without it their words would be kept where they cannot delete them.
  const askingAs = context?.accountsOn === false ? null : signIn

  return <QuestionBox key={readersBefore} askingAs={askingAs} {...props} />
}

interface QuestionBoxProps extends AskFilingProps {
  askingAs: SignIn | null // whose history the answers go in, or null when they are not saved
}

function QuestionBox({ filingId, onFound, askingAs }: QuestionBoxProps) {
  const id = useId() // ties the label, the note and the headings to what they belong to
  const [question, setQuestion] = useState('')
  // What the page is waiting for, if anything. Only one request runs at a time.
  const [waiting, setWaiting] = useState<'answer' | 'passages' | null>(null)
  const [answer, setAnswer] = useState<AskResponse | null>(null)
  // Whether the last question went out with a sign-in, so the page has to say if it was saved.
  const [askedSignedIn, setAskedSignedIn] = useState(false)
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

  // When this box goes, an answer still on its way is no longer wanted, and the marks in the
  // text go as well: the next box can be somebody else's.
  useEffect(
    () => () => {
      turn.current++
      onFound([])
    },
    [onFound],
  )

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
    setAskedSignedIn(askingAs !== null)
    askFiling(filingId, asked, askingAs)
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
          <button
            className="button"
            type="submit"
            aria-disabled={waiting !== null || undefined}
            aria-describedby={askingAs !== null ? `${id}-saved` : undefined}
          >
            Ask
          </button>
        </div>
        {askingAs !== null && (
          <p className="ask__note" id={`${id}-saved`}>
            Your questions and answers are saved in <Link to="/history">your history</Link>. The
            newest 100 are kept. To keep a question out of it, sign out first. The question is then
            stored without your name.
          </p>
        )}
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
          <Answer answer={answer} linkTo={(source) => ({ search: passageAddress(source) })} />
          {!answer.answered && passages === null && (
            <button
              className="button button--secondary answer__closest"
              type="button"
              aria-disabled={waiting !== null || undefined}
              onClick={() => showClosestPassages(answer)}
            >
              Show the closest passages
            </button>
          )}
          {askedSignedIn && <WhetherSaved answer={answer} />}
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
                  <p className="found__excerpt">{result.excerpt}</p>
                </li>
              ))}
            </ol>
          )}
        </section>
      )}
    </div>
  )
}

/** Under an answer that was asked for while signed in: whether it is in the history now. */
function WhetherSaved({ answer }: { answer: AskResponse }) {
  if (answer.saved_id) {
    return (
      <p className="answer__saved" role="status">
        <Link to={`/history/${answer.saved_id}`}>Saved in your history.</Link>
      </p>
    )
  }
  return (
    <p className="notice notice--error answer__saved" role="alert">
      {answer.sign_in_ended
        ? 'Your sign-in has ended, so this answer was not saved.'
        : 'This answer could not be saved.'}
    </p>
  )
}

/** The part of the address that opens a passage's section and goes to the passage. */
function passageAddress(passage: { section_id: number; passage_id: number }): string {
  return `?section=${passage.section_id}&passage=${passage.passage_id}`
}
