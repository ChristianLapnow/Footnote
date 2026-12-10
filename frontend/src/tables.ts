/**
 * Putting a filing's tables back together for the reader.
 *
 * The API stores a filing as lines of text. A table row with three or more
 * cells is stored as one line with " | " between the cells; everything else
 * is an ordinary paragraph. This module groups the lines back into tables.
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
  | { kind: 'paragraph'; key: string; text: string }
  | { kind: 'table'; key: string; rows: Row[] }

const CELL_SEPARATOR = ' | '

// A row with one or two cells is stored without the separator, so inside a
// table it looks like a short paragraph. Lines this short, and at most this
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

/** Group the lines of a section into paragraphs and tables, in their original order. */
export function toBlocks(lines: Line[]): Block[] {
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
