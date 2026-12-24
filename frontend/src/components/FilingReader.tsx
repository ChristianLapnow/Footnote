import { useEffect, useId, useRef, useState, type RefObject } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router'
import { errorMessage, getSection } from '../api'
import { sectionHeading } from '../format'
import {
  columnHeadingRows,
  isFigure,
  toBlocks,
  withoutContentsLines,
  type Block,
  type Row,
} from '../blocks'
import type { FilingDetail, Section, SectionSummary } from '../types'
import { AskFiling } from './AskFiling'

/**
 * A processed filing: the list of its sections beside the text of one of them.
 *
 * Which section is open lives in the address (?section=13), so a link to a
 * section can be shared and the browser's Back button works. A link to one
 * passage adds its id (?section=13&passage=103): the page goes to that passage.
 *
 * Above the text is a box for asking a question. The answer is shown there,
 * and the passages it cites are marked in the text. Where the API has no
 * model to write answers (`can_ask` is false), a line says so instead.
 */
export function FilingReader({ filing }: { filing: FilingDetail }) {
  const [searchParams] = useSearchParams()
  const heading = useRef<HTMLHeadingElement>(null)
  const listId = useId() // ties the "Sections" button to the list it opens
  // On a narrow screen the list is folded away until the reader asks for it.
  const [listOpen, setListOpen] = useState(false)
  // The passages an answer cites, or a search found, to be marked in the text.
  const [found, setFound] = useState<number[]>([])
  // Changes on every visit, including a second click on the same link.
  const visit = useLocation().key
  const current = chooseSection(filing.sections, searchParams.get('section'))
  const passage = Number(searchParams.get('passage')) || null

  if (current === undefined) {
    return <p className="notice">This filing has no sections.</p>
  }

  const position = filing.sections.indexOf(current)
  const previous = filing.sections[position - 1] as SectionSummary | undefined
  const next = filing.sections[position + 1] as SectionSummary | undefined

  // Every link to a section does this as well as changing the address.
  // Moving focus to the heading scrolls the page up to it, and tells
  // screen-reader users which section they are now in.
  function arriveAtSection() {
    setListOpen(false)
    heading.current?.focus()
  }

  return (
    <>
      {filing.can_ask ? (
        <AskFiling filingId={filing.id} onFound={setFound} />
      ) : (
        <p className="notice ask ask--closed">Asking questions is available in the local demo.</p>
      )}
      <div className="reader">
        <nav className="sections" aria-label="Sections of this filing">
          {/* Shown on narrow screens only, where it stays at the top while the text scrolls. */}
          <button
            type="button"
            className="sections__toggle"
            aria-expanded={listOpen}
            aria-controls={listId}
            onClick={() => setListOpen(!listOpen)}
          >
            <span className="sections__toggle-label">Sections</span>{' '}
            <span className="sections__toggle-current">{sectionHeading(current)}</span>
          </button>
          <ol
            id={listId}
            className={listOpen ? 'sections__list sections__list--open' : 'sections__list'}
          >
            {filing.sections.map((section) => (
              <li key={section.id}>
                <Link
                  className="sections__link"
                  to={{ search: `?section=${section.id}` }}
                  aria-current={section.id === current.id ? 'true' : undefined}
                  onClick={arriveAtSection}
                >
                  {section.item !== '' && (
                    <>
                      <span className="sections__item">{section.item}</span>{' '}
                    </>
                  )}
                  <span className="sections__title">{section.title}</span>
                </Link>
              </li>
            ))}
          </ol>
        </nav>

        <section className="reading">
          {/* The item number sits on its own line above the title, but stays part of
            the heading, so it reads "Item 1A. Risk Factors" to a screen reader. */}
          <h2 className="reading__heading" ref={heading} tabIndex={-1}>
            {current.item !== '' && (
              <>
                <span className="reading__item">{current.item}.</span>{' '}
              </>
            )}
            <span className="reading__title">{current.title}</span>
          </h2>
          {/* `key` gives each section its own SectionText, so the text of the
            previous section can never be shown under the new heading. */}
          <SectionText
            key={current.id}
            filingId={filing.id}
            sectionId={current.id}
            found={found}
            goTo={passage}
            visit={visit}
          />

          {/* At the end of a section, the way on without going back to the list. */}
          <nav className="turn" aria-label="Previous and next section">
            {previous && (
              <Link
                className="turn__link"
                to={{ search: `?section=${previous.id}` }}
                onClick={arriveAtSection}
              >
                <span className="turn__way">Previous:</span> {sectionHeading(previous)}
              </Link>
            )}
            {next && (
              <Link
                className="turn__link turn__link--next"
                to={{ search: `?section=${next.id}` }}
                onClick={arriveAtSection}
              >
                <span className="turn__way">Next:</span> {sectionHeading(next)}
              </Link>
            )}
          </nav>
        </section>
      </div>
    </>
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

/**
 * Which passages a block holds text from. A line's key starts with its passage's id.
 *
 * Passages are cut by length, so a table can start in one and run on into the
 * next. Every other block comes from a single passage.
 */
function passagesOf(block: Block): number[] {
  const keys = block.kind === 'table' ? block.rows.map((row) => row.key) : [block.key]
  return keys.map((key) => Number(key.split('-')[0]))
}

/**
 * Loads one section and shows its text.
 *
 * The passages in `found` are marked, and so is `goTo`, the passage named in
 * the address, which the page also moves to on each `visit`.
 */
function SectionText({
  filingId,
  sectionId,
  found,
  goTo,
  visit,
}: {
  filingId: number
  sectionId: number
  found: number[]
  goTo: number | null
  visit: string
}) {
  const [section, setSection] = useState<Section | null>(null)
  const [error, setError] = useState<string | null>(null)
  const destination = useRef<HTMLElement | null>(null)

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

  // Once the text is there, go to the passage the address names. Focus tells
  // screen-reader users where they are; the scroll puts it mid-screen, clear
  // of the section list that stays at the top of a narrow screen.
  useEffect(() => {
    const block = destination.current
    if (section === null || goTo === null || block === null) return
    block.focus()
    if (typeof block.scrollIntoView === 'function') block.scrollIntoView({ block: 'center' })
  }, [section, goTo, visit])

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
  const blocks = toBlocks(withoutContentsLines(lines))
  const marked = new Set(goTo === null ? found : [...found, goTo])
  // A passage is several blocks; the page goes to the first of them.
  const first = blocks.find((block) => goTo !== null && passagesOf(block).includes(goTo))
  return (
    <div className="reading__text">
      {blocks.map((block) => (
        <ReadingBlock
          key={block.key}
          block={block}
          found={passagesOf(block).some((passage) => marked.has(passage))}
          destination={block === first ? destination : undefined}
        />
      ))}
    </div>
  )
}

/** What a block needs so it can be marked as found, and gone to when it is the destination. */
function marking(base: string, found: boolean, destination?: RefObject<HTMLElement | null>) {
  return {
    className: found ? `${base} reading__found` : base,
    // Focusable from code only, so the page can move to it; Tab still skips it.
    ...(destination && {
      tabIndex: -1,
      ref: (element: HTMLElement | null) => {
        destination.current = element
      },
    }),
  }
}

function ReadingBlock({
  block,
  found,
  destination,
}: {
  block: Block
  found: boolean
  destination?: RefObject<HTMLElement | null>
}) {
  switch (block.kind) {
    case 'table':
      return (
        <FilingTable rows={block.rows} box={marking('reading__table-box', found, destination)} />
      )
    case 'heading':
      return <h3 {...marking('reading__subheading', found, destination)}>{block.text}</h3>
    case 'note':
      return <p {...marking('reading__note', found, destination)}>{block.text}</p>
    default:
      return <p {...marking('reading__para', found, destination)}>{block.text}</p>
  }
}

/** A table from the filing: labels on the left, figures lined up on the right. */
function FilingTable({ rows, box }: { rows: Row[]; box: ReturnType<typeof marking> }) {
  const columns = Math.max(...rows.map((row) => row.cells.length))
  const headingRows = columnHeadingRows(rows)
  return (
    // A wide table scrolls sideways inside this box, so the page itself never does.
    <div {...box}>
      <table className="reading__table">
        <tbody>
          {rows.map((row, index) => (
            <tr key={row.key}>
              {index < headingRows && row.cells.length > 1
                ? columnHeadings(row.cells, columns)
                : tableCells(row.cells, columns)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** A row of column headings: it stands over the figure columns, not over the labels. */
function columnHeadings(cells: string[], columns: number) {
  // The first column holds the labels; the rest hold figures. When the
  // headings divide those evenly, each spans its share: "Three Months Ended"
  // over two years. Otherwise they take the right-most columns.
  const figureColumns = columns - 1
  const span = figureColumns % cells.length === 0 ? figureColumns / cells.length : 1
  const empty = columns - cells.length * span
  return (
    <>
      {empty > 0 && <td colSpan={empty} />}
      {cells.map((cell, index) => (
        // oxlint-disable-next-line react/no-array-index-key
        <th key={index} className="reading__column" scope="col" colSpan={span}>
          {cell}
        </th>
      ))}
    </>
  )
}

function tableCells(cells: string[], columns: number) {
  // One cell is a heading inside the table, such as "Current assets:".
  if (cells.length === 1) {
    return (
      <th className="reading__group" colSpan={columns} scope="rowgroup">
        {cells[0]}
      </th>
    )
  }
  // A row that starts with a figure has no label (a row of years, say), so
  // its cells belong above the figure columns, at the right-hand side.
  const hasLabel = !isFigure(cells[0])
  const figures = hasLabel ? cells.slice(1) : cells
  const missing = columns - cells.length
  return (
    <>
      {hasLabel && <th scope="row">{cells[0]}</th>}
      {!hasLabel && missing > 0 && <td colSpan={missing} />}
      {figures.map((cell, index) => (
        // Cells never move within a row, so their position is a safe key.
        // oxlint-disable-next-line react/no-array-index-key
        <td key={index} className={isFigure(cell) ? 'reading__figure' : undefined}>
          {cell}
        </td>
      ))}
      {hasLabel && missing > 0 && <td colSpan={missing} />}
    </>
  )
}
