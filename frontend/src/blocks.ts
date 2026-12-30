/**
 * Giving a filing's text its shape back for the reader.
 *
 * The API stores a filing as lines of plain text: the styling of the original
 * page is gone. A table row is stored as one line with " | " between its
 * cells. This module groups the lines into tables, and works out from the
 * wording alone which of the other lines are headings and notes.
 */

export interface Line {
  key: string
  text: string
}

export interface Row {
  key: string
  cells: string[] // one cell means a heading inside the table, such as "Current assets:"
}

export type Block =
  | { kind: 'paragraph' | 'heading' | 'note'; key: string; text: string }
  | { kind: 'table'; key: string; rows: Row[] }

const CELL_SEPARATOR = ' | '

// A row with a single cell is stored without the separator, and so is a row
// of two cells in a filing stored before those were given one. Inside a table
// such a line looks like a short paragraph. Lines this short, and at most this
// many in a row, are kept in the table when table rows come before and after.
const LONGEST_INNER_LINE = 100
const MOST_INNER_LINES = 2

// An amount, a percentage, a year or a dash: "$13,013", "(457)", "4.5%", "—".
const FIGURE = /^(?:[($]*\d[\d,.]*[)%]*|[—–-])$/

/** Is this cell a number (to be lined up on the right) and not words? */
export function isFigure(cell: string): boolean {
  return FIGURE.test(cell)
}

function isRow(line: Line): boolean {
  return line.text.includes(CELL_SEPARATOR)
}

/** Turn the lines of a section into paragraphs, headings, notes and tables, in their order. */
export function toBlocks(lines: Line[]): Block[] {
  const blocks = groupTables(lines)
  return blocks.map((block, index) => {
    if (block.kind === 'table') return block
    if (isNote(block.text)) return { ...block, kind: 'note' }
    if (looksLikeHeading(block.text) && startsBody(blocks, index + 1)) {
      return { ...block, kind: 'heading' }
    }
    return block
  })
}

// A heading is short and does not end the way a sentence or a list item does.
const LONGEST_HEADING = 90
const HEADING = /^[\p{Lu}\p{N}“"‘'][^|]*[^.,;:!?)]$/u
const YEAR = /^(?:19|20)\d\d$/
// Body text is at least this long; anything shorter is a heading, label or caption.
const SHORTEST_BODY = 120
// A whole line in brackets: "(Unaudited)", "(dollars in millions)".
const NOTE = /^\([^()]*\)$/

function isNote(text: string): boolean {
  return text.length <= SHORTEST_BODY && NOTE.test(text)
}

function looksLikeHeading(text: string): boolean {
  // A line that ends in an amount is a row of a small table, not a heading.
  // A year is fine: "Fiscal 2025 Compared to Fiscal 2024".
  const lastWord = text.slice(text.lastIndexOf(' ') + 1)
  const endsInAmount = isFigure(lastWord) && !YEAR.test(lastWord)
  return text.length <= LONGEST_HEADING && HEADING.test(text) && !endsInAmount
}

/** Is the block at `index` what a heading stands above: body text or a table? Notes are skipped. */
function startsBody(blocks: Block[], index: number): boolean {
  let block = blocks[index]
  while (block !== undefined && block.kind !== 'table' && isNote(block.text)) {
    index += 1
    block = blocks[index]
  }
  if (block === undefined) return false
  return block.kind === 'table' || block.text.length >= SHORTEST_BODY
}

/** Group the lines of a section into paragraphs and tables, in their original order. */
function groupTables(lines: Line[]): Block[] {
  const blocks: Block[] = []
  let index = 0
  while (index < lines.length) {
    const line = lines[index]
    if (!isRow(line)) {
      blocks.push({ kind: 'paragraph', key: line.key, text: line.text })
      index += 1
      continue
    }

    const rows: Row[] = []
    while (index < lines.length) {
      const inner = innerLinesAt(lines, index)
      if (!isRow(lines[index]) && inner === 0) break
      // Either one table row, or the short lines that sit between two rows.
      for (const next of lines.slice(index, index + Math.max(inner, 1))) {
        rows.push({ key: next.key, cells: next.text.split(CELL_SEPARATOR) })
      }
      index += Math.max(inner, 1)
    }
    blocks.push({ kind: 'table', key: line.key, rows })
  }
  return blocks
}

/** How many short lines start at `index` and are followed by another table row (0 if none). */
function innerLinesAt(lines: Line[], index: number): number {
  let count = 0
  while (count < MOST_INNER_LINES) {
    const line = lines[index + count]
    if (line === undefined || isRow(line) || line.text.length > LONGEST_INNER_LINE) break
    count += 1
  }
  const after = lines[index + count]
  return count > 0 && after !== undefined && isRow(after) ? count : 0
}

/**
 * How many rows at the top of a table are column headings.
 *
 * The first row with a label and a figure ("Net sales | $13,013") is where the
 * data starts; everything above it names the columns. A table with no such
 * row is a table of words, and has no figure columns to put headings over.
 */
export function columnHeadingRows(rows: Row[]): number {
  return Math.max(0, rows.findIndex((row) => !isFigure(row.cells[0]) && row.cells.some(isFigure)))
}

// "Condensed Consolidated Balance Sheet 5": a title, then a page number.
const CONTENTS_LINE = /\D (\d{1,3})$/
const FEWEST_CONTENTS_LINES = 3

/**
 * Leave out the lines of a contents page at the very start of a section.
 *
 * Some filings have no heading where their first item starts, so the section
 * begins at the item's entry in the table of contents and the rest of that
 * table comes along. Its lines end in page numbers that only go up. Only the
 * start of the section is looked at, so figures further down are never touched.
 */
export function withoutContentsLines(lines: Line[]): Line[] {
  let count = 0
  let lastPage = 0
  while (count < lines.length) {
    const match = isRow(lines[count]) ? null : CONTENTS_LINE.exec(lines[count].text)
    const page = match === null ? -1 : Number(match[1])
    if (page < lastPage) break
    lastPage = page
    count += 1
  }
  return count >= FEWEST_CONTENTS_LINES ? lines.slice(count) : lines
}
