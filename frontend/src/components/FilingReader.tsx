import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { errorMessage, getSection } from '../api'
import { sectionHeading } from '../format'
import type { FilingDetail, Section, SectionSummary } from '../types'

/**
 * A processed filing: the list of its sections beside the text of one of them.
 *
 * Which section is open lives in the address (?section=13), so a link to a
 * section can be shared and the browser's Back button works.
 */
export function FilingReader({ filing }: { filing: FilingDetail }) {
  const [searchParams] = useSearchParams()
  const heading = useRef<HTMLHeadingElement>(null)
  const current = chooseSection(filing.sections, searchParams.get('section'))

  if (current === undefined) {
    return <p className="notice">This filing has no sections.</p>
  }

  return (
    <div className="reader">
      <nav className="sections" aria-label="Sections of this filing">
        <ol className="sections__list">
          {filing.sections.map((section) => (
            <li key={section.id}>
              <Link
                className="sections__link"
                to={{ search: `?section=${section.id}` }}
                aria-current={section.id === current.id ? 'true' : undefined}
                // Moving focus to the heading scrolls the page up to it, and
                // tells screen-reader users which section they are now in.
                onClick={() => heading.current?.focus()}
              >
                {section.item !== '' && (
                  <>
                    <span className="sections__item">{section.item}</span>{' '}
                  </>
                )}
                <span>{section.title}</span>
              </Link>
            </li>
          ))}
        </ol>
      </nav>

      <section className="reading">
        <h2 className="reading__heading" ref={heading} tabIndex={-1}>
          {sectionHeading(current)}
        </h2>
        {/* `key` gives each section its own SectionText, so the text of the
            previous section can never be shown under the new heading. */}
        <SectionText key={current.id} filingId={filing.id} sectionId={current.id} />
      </section>
    </div>
  )
}

/** The section named in the address, or else the first numbered one (skipping the cover page). */
function chooseSection(
  sections: SectionSummary[],
  requested: string | null,
): SectionSummary | undefined {
  return (
    sections.find((section) => String(section.id) === requested) ??
    sections.find((section) => section.item !== '') ??
    sections[0]
  )
}

/** Loads one section and shows its text. */
function SectionText({ filingId, sectionId }: { filingId: number; sectionId: number }) {
  const [section, setSection] = useState<Section | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let ignore = false // set if the reader moves on before the answer arrives
    getSection(filingId, sectionId)
      .then((loaded) => {
        if (!ignore) setSection(loaded)
      })
      .catch((problem: unknown) => {
        if (!ignore) setError(errorMessage(problem))
      })
    return () => {
      ignore = true
    }
  }, [filingId, sectionId])

  if (error !== null) {
    return (
      <p className="notice notice--error" role="alert">
        {error}
      </p>
    )
  }
  if (section === null) {
    return (
      <p className="notice" role="status">
        Loading this section…
      </p>
    )
  }

  // A passage holds a few paragraphs, one per line.
  const lines = section.passages.flatMap((passage) =>
    passage.text.split('\n').map((text, index) => ({ key: `${passage.id}-${index}`, text })),
  )
  return (
    <div className="reading__text">
      {lines.map((line) => (
        // A table row arrives as its cells joined by " | " and gets a compact style.
        <p key={line.key} className={line.text.includes(' | ') ? 'reading__row' : 'reading__para'}>
          {line.text}
        </p>
      ))}
    </div>
  )
}
