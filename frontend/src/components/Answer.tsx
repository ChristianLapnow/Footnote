import { useId } from 'react'
import { Link, type To } from 'react-router'
import { sectionHeading } from '../format'
import type { Source } from '../types'

interface AnswerProps<S extends Source> {
  answer: { question: string; answered: boolean; answer: string; citations: S[] }
  linkTo: (source: S) => To | null // where a source can be read, or null for no link
}

/**
 * A question and the answer to it: the text with a link at each [n], the sources, and what to
 * check. It is the same under the question box and on the page of a saved answer. Only where the
 * links go differs, so the page around it says that, with `linkTo`.
 */
export function Answer<S extends Source>({ answer, linkTo }: AnswerProps<S>) {
  const id = useId() // ties the heading to the list it names
  return (
    <>
      <p className="answer__question">“{answer.question}”</p>

      {answer.answered ? (
        <>
          <div className="answer__text">
            {paragraphs(answer.answer).map((paragraph, index) => (
              // The answer never changes once shown, so position is a safe key.
              // oxlint-disable-next-line react/no-array-index-key
              <p key={index}>
                <WithSourceLinks text={paragraph} sources={answer.citations} linkTo={linkTo} />
              </p>
            ))}
          </div>
          {answer.citations.length > 0 && (
            <>
              <h3 className="answer__sources" id={id}>
                Sources
              </h3>
              <ol className="found__list" aria-labelledby={id}>
                {answer.citations.map((source) => (
                  // The number is the one in the answer, which need not start at 1.
                  <li
                    className="found__item found__item--numbered"
                    key={source.number}
                    value={source.number}
                  >
                    <span className="found__number" aria-hidden="true">
                      {source.number}.
                    </span>
                    <SourceText source={source} address={linkTo(source)} />
                  </li>
                ))}
              </ol>
            </>
          )}
          <p className="answer__caution">
            Written by an AI model from the passages listed. Tables in filings are stored as plain
            text, so check any number against the cited passage.
          </p>
        </>
      ) : (
        // The API's own sentence: it knows why there is no answer.
        <p className="answer__none">{answer.answer}</p>
      )}
    </>
  )
}

/** One source: the section it is from, and the few lines that matter. */
function SourceText({ source, address }: { source: Source; address: To | null }) {
  const section = sectionHeading({ item: source.section_item, title: source.section_title })
  return (
    <>
      {address !== null ? (
        <Link className="found__link" to={address}>
          {section}
        </Link>
      ) : (
        <span className="found__name">{section}</span>
      )}
      <p className="found__excerpt">{source.excerpt}</p>
      {address === null && (
        <p className="found__note">
          This passage is no longer in the filing as it is stored now.
        </p>
      )}
    </>
  )
}

/**
 * A paragraph of an answer, with each [n] turned into a link to its source.
 *
 * The text comes from a model, so it is only ever shown as text. A marker
 * whose number matches no source stays as written: a link to nowhere would
 * look like a source that is not there. The same goes for a source without a link.
 */
function WithSourceLinks<S extends Source>({
  text,
  sources,
  linkTo,
}: {
  text: string
  sources: S[]
  linkTo: AnswerProps<S>['linkTo']
}) {
  // Splitting on a pattern in brackets keeps the markers: "a [1] b" becomes "a ", "[1]", " b".
  const pieces = text.split(/(\[\d+\])/)
  return pieces.map((piece, index) => {
    const number = /^\[(\d+)\]$/.exec(piece)?.[1]
    const source = sources.find((candidate) => String(candidate.number) === number)
    const address = source === undefined ? null : linkTo(source)
    if (address === null) return piece
    return (
      <Link
        // oxlint-disable-next-line react/no-array-index-key
        key={index}
        className="answer__marker"
        to={address}
        aria-label={`Source ${number}`}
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
