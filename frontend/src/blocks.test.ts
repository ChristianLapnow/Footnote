import { expect, test } from 'vitest'
import { columnHeadingRows, isFigure, toBlocks, withoutContentsLines } from './blocks'

/** Number the lines the way the reader does, so each has a key. */
function lines(...texts: string[]) {
  return texts.map((text, index) => ({ key: `k${index}`, text }))
}

test('rows that follow each other become one table, split into cells', () => {
  const blocks = toBlocks(
    lines(
      'Results for the quarter follow.',
      '2026 | 2025 | 2026 | 2025',
      'Net sales | $13,013 | $11,369 | $36,770 | $32,869',
      'See the notes.',
    ),
  )

  expect(blocks).toEqual([
    { kind: 'paragraph', key: 'k0', text: 'Results for the quarter follow.' },
    {
      kind: 'table',
      key: 'k1',
      rows: [
        { key: 'k1', cells: ['2026', '2025', '2026', '2025'] },
        { key: 'k2', cells: ['Net sales', '$13,013', '$11,369', '$36,770', '$32,869'] },
      ],
    },
    { kind: 'paragraph', key: 'k3', text: 'See the notes.' },
  ])
})

test('a short line between two rows stays in the table as a row of one cell', () => {
  const blocks = toBlocks(
    lines(
      'Cash | 7,279 | 7,616',
      'Liabilities and Shareholders’ Investment',
      'Current liabilities:',
      'Trade accounts payable | 4,553 | 4,195',
    ),
  )

  expect(blocks).toHaveLength(1)
  expect(blocks[0]).toMatchObject({
    kind: 'table',
    rows: [
      { cells: ['Cash', '7,279', '7,616'] },
      { cells: ['Liabilities and Shareholders’ Investment'] },
      { cells: ['Current liabilities:'] },
      { cells: ['Trade accounts payable', '4,553', '4,195'] },
    ],
  })
})

test('a full paragraph between two tables keeps them apart', () => {
  const sentence = 'The decrease was driven by lower demand in several markets. '.repeat(3).trim()
  const blocks = toBlocks(lines('A | 1 | 2', sentence, 'B | 3 | 4'))

  expect(blocks.map((block) => block.kind)).toEqual(['table', 'paragraph', 'table'])
})

test('a short line after the last row is an ordinary paragraph', () => {
  const blocks = toBlocks(lines('A | 1 | 2', 'See accompanying notes.'))

  expect(blocks.map((block) => block.kind)).toEqual(['table', 'paragraph'])
})

test('isFigure tells amounts, years and dashes from words', () => {
  for (const figure of ['13,013', '$13,013', '(457)', '$(1.2)', '4.5%', '(3)%', '2026', '—', '-']) {
    expect(isFigure(figure), figure).toBe(true)
  }
  for (const words of ['Net sales', 'Q3 2026', 'Filed herewith', '10.1 Agreement', '']) {
    expect(isFigure(words), words).toBe(false)
  }
})

test('rows above the first row of figures are column headings', () => {
  const rows = [
    ['Three Months Ended', 'Nine Months Ended'],
    ['September 30', 'September 30'],
    ['2026', '2025', '2026', '2025'],
    ['Net sales', '$13,013', '$11,369', '$36,770', '$32,869'],
    ['Diluted', 'Not meaningful'],
  ].map((cells, index) => ({ key: `k${index}`, cells }))

  expect(columnHeadingRows(rows)).toBe(3)
})

test('a table of words has no column headings to place', () => {
  const rows = [
    ['Exhibit', 'Description', 'Filed'],
    ['10.1', 'Credit agreement', 'Herewith'],
  ].map((cells, index) => ({ key: `k${index}`, cells }))

  expect(columnHeadingRows(rows)).toBe(0)
})

const PROSE =
  'Sales grew in every segment during the quarter, led by continued demand for diagnostic products in the United States and abroad.'

test('a short line without end punctuation above a paragraph is a heading', () => {
  const blocks = toBlocks(
    lines(
      '2026 Outlook',
      PROSE,
      'Fiscal 2025 Compared to Fiscal 2024',
      PROSE,
      'We face intense competition.',
      PROSE,
    ),
  )

  expect(blocks.map((block) => block.kind)).toEqual([
    'heading',
    'paragraph',
    'heading', // a year at the end is not an amount
    'paragraph',
    'paragraph', // ends like a sentence
    'paragraph',
  ])
})

test('a short line above a table is a heading, and a line in brackets is a note', () => {
  const blocks = toBlocks(
    lines(
      'Abbott Laboratories and Subsidiaries',
      'Condensed Consolidated Balance Sheet',
      '(Unaudited)',
      '(dollars in millions)',
      'Cash | $4,052 | $8,522',
    ),
  )

  expect(blocks.map((block) => block.kind)).toEqual([
    'paragraph', // the line below it is not text or a table
    'heading',
    'note',
    'note',
    'table',
  ])
})

test('lines that are not headings: lists, sentences that introduce a table, the last line', () => {
  const blocks = toBlocks(
    lines(
      '•supply shortages',
      PROSE,
      'Total preliminary allocation of fair value $20.6', // the last row of a two-column table
      PROSE,
      'The detail of various balance sheet components is as follows:',
      'Cash | 1 | 2',
      'Total',
    ),
  )

  expect(blocks.map((block) => block.kind)).toEqual([
    'paragraph',
    'paragraph',
    'paragraph',
    'paragraph',
    'paragraph',
    'table',
    'paragraph',
  ])
})

test('contents-page lines at the start of a section are left out', () => {
  const kept = withoutContentsLines(
    lines(
      'Condensed Consolidated Statement of Earnings 3',
      'Condensed Consolidated Balance Sheet 5',
      'Item 4. Controls and Procedures 34',
      'Signature 37',
      'Abbott Laboratories and Subsidiaries',
      'Germany 12',
    ),
  )

  expect(kept.map((line) => line.text)).toEqual(['Abbott Laboratories and Subsidiaries', 'Germany 12'])
})

test('lines ending in numbers are kept when they are not a contents page', () => {
  // Too few of them, or page numbers that go backwards.
  const few = lines('Nine Months Ended September 30', 'Years ended December 31', PROSE)
  const backwards = lines('Ireland 431', 'Germany 12', 'Japan 610', PROSE)

  expect(withoutContentsLines(few)).toEqual(few)
  expect(withoutContentsLines(backwards)).toEqual(backwards)
})
