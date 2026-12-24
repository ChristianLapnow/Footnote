import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router'
import { expect, test } from 'vitest'
import {
  BUSINESS,
  FAILED_FILING,
  FOUND_PASSAGES,
  INGESTING_FILING,
  LISTED_FILING,
  READY_FILING,
  RISK_FACTORS,
} from '../test/data'
import { jsonResponse, mockApi, renderAt, requestsMade } from '../test/helpers'
import { FilingPage } from './FilingPage'

/** Render the reader for filing 7, checking for progress every 10 ms instead of every 2 s. */
function renderFilingPage(path = '/filings/7') {
  return renderAt(
    path,
    <Routes>
      <Route path="/filings/:id" element={<FilingPage pollMs={10} />} />
    </Routes>,
  )
}

/** Answer each request with the next item of `answers`, repeating the last one. */
function inTurn(...answers: object[]) {
  let call = 0
  return () => jsonResponse(answers[Math.min(call++, answers.length - 1)])
}

test('a ready filing opens on its first numbered section', async () => {
  mockApi({ 'GET /filings/7': READY_FILING, 'GET /filings/7/sections/12': BUSINESS })
  renderFilingPage()

  expect(
    await screen.findByRole('heading', { name: 'Annual report (10-K)', level: 1 }),
  ).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Apple Inc.' })).toHaveAttribute('href', '/company/AAPL')
  expect(screen.getByText('Year ended September 28, 2024')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Original on SEC.gov' })).toHaveAttribute(
    'href',
    READY_FILING.source_url,
  )

  expect(await screen.findByRole('heading', { name: 'Item 1. Business' })).toBeInTheDocument()
  expect(screen.getByText('The Company designs phones.')).toBeInTheDocument()
  expect(screen.getByText('It also sells services.')).toBeInTheDocument()
  // Column headings stand over the figures, not over the labels.
  const headings = screen.getByRole('row', { name: 'Fiscal 2024 Fiscal 2023' })
  expect(
    within(headings)
      .getAllByRole('columnheader')
      .map((cell) => cell.textContent),
  ).toEqual(['Fiscal 2024', 'Fiscal 2023'])
  // A row of a table from the filing is shown as a row of a real table.
  const row = screen.getByRole('row', { name: 'Products 294,866 298,085' })
  expect(within(row).getByRole('rowheader', { name: 'Products' })).toBeInTheDocument()
  expect(
    within(row)
      .getAllByRole('cell')
      .map((cell) => cell.textContent),
  ).toEqual(['294,866', '298,085'])
})

test('choosing another section shows its text and marks it as current', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    'GET /filings/7/sections/13': RISK_FACTORS,
  })
  renderFilingPage()

  await userEvent.click(await screen.findByRole('link', { name: 'Item 1A Risk Factors' }))

  expect(await screen.findByText('Demand for phones may fall.')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Item 1A Risk Factors' })).toHaveAttribute(
    'aria-current',
    'true',
  )
  expect(screen.getByRole('link', { name: 'Item 1 Business' })).not.toHaveAttribute('aria-current')
  // Focus moves to the new heading, which also scrolls the page up to it.
  expect(screen.getByRole('heading', { name: 'Item 1A. Risk Factors' })).toHaveFocus()
})

test('the section list opens from a button and closes when a section is chosen', async () => {
  // On a narrow screen the list is folded away behind this button.
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    'GET /filings/7/sections/13': RISK_FACTORS,
  })
  renderFilingPage()

  const toggle = await screen.findByRole('button', { name: 'Sections Item 1. Business' })
  expect(toggle).toHaveAttribute('aria-expanded', 'false')

  await userEvent.click(toggle)
  expect(toggle).toHaveAttribute('aria-expanded', 'true')

  await userEvent.click(screen.getByRole('link', { name: 'Item 1A Risk Factors' }))
  const closed = await screen.findByRole('button', { name: 'Sections Item 1A. Risk Factors' })
  expect(closed).toHaveAttribute('aria-expanded', 'false')
})

test('the end of a section links to the sections before and after it', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    'GET /filings/7/sections/13': RISK_FACTORS,
  })
  renderFilingPage()

  expect(await screen.findByRole('link', { name: 'Previous: Cover page' })).toBeInTheDocument()
  await userEvent.click(screen.getByRole('link', { name: 'Next: Item 1A. Risk Factors' }))

  expect(await screen.findByText('Demand for phones may fall.')).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'Item 1A. Risk Factors' })).toHaveFocus()
  expect(screen.getByRole('link', { name: 'Previous: Item 1. Business' })).toBeInTheDocument()
  // The last section has nothing after it.
  expect(screen.queryByRole('link', { name: /^Next:/ })).not.toBeInTheDocument()
})

test('the section in the address is the one shown', async () => {
  mockApi({ 'GET /filings/7': READY_FILING, 'GET /filings/7/sections/13': RISK_FACTORS })
  renderFilingPage('/filings/7?section=13')

  expect(await screen.findByText('Demand for phones may fall.')).toBeInTheDocument()
})

test('a filing that was never opened is processed, then shown when it is ready', async () => {
  const fetchMock = mockApi({
    'GET /filings/7': inTurn(LISTED_FILING, INGESTING_FILING, READY_FILING),
    'POST /filings/7/ingest': () => jsonResponse({ ...LISTED_FILING, status: 'ingesting' }, 202),
    'GET /filings/7/sections/12': BUSINESS,
  })
  renderFilingPage()

  expect(await screen.findByText('Getting this filing from the SEC…')).toBeInTheDocument()
  expect(await screen.findByText('The Company designs phones.')).toBeInTheDocument()

  const posts = requestsMade(fetchMock).filter((request) => request.startsWith('POST'))
  expect(posts).toEqual(['POST /filings/7/ingest'])
})

test('a filing that failed shows why and can be tried again', async () => {
  const fetchMock = mockApi({
    'GET /filings/7': inTurn(FAILED_FILING, READY_FILING),
    'POST /filings/7/ingest': () => jsonResponse({ ...LISTED_FILING, status: 'ingesting' }, 202),
    'GET /filings/7/sections/12': BUSINESS,
  })
  renderFilingPage()

  expect(
    await screen.findByText('The filing could not be downloaded from the SEC.'),
  ).toBeInTheDocument()
  // It waits for the reader to ask; it does not retry on its own.
  expect(requestsMade(fetchMock)).not.toContain('POST /filings/7/ingest')

  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))

  expect(await screen.findByText('The Company designs phones.')).toBeInTheDocument()
  expect(requestsMade(fetchMock)).toContain('POST /filings/7/ingest')
})

test('a refusal to process the filing is shown in the API’s words', async () => {
  const limit = 'This site processes at most 25 new filings a day, and today’s are used up.'
  mockApi({
    'GET /filings/7': LISTED_FILING,
    'POST /filings/7/ingest': () => jsonResponse({ detail: limit }, 429),
  })
  renderFilingPage()

  expect(await screen.findByText(limit)).toBeInTheDocument()
})

test('a filing that does not exist says so', async () => {
  mockApi({ 'GET /filings/7': () => jsonResponse({ detail: 'No such filing.' }, 404) })
  renderFilingPage()

  expect(await screen.findByText('No such filing.')).toBeInTheDocument()
})

const SEARCH = 'GET /filings/7/search?q=Will%20demand%20fall%3F'

/** Type a question into the box above the text and send it. */
async function ask(question: string) {
  await userEvent.type(
    await screen.findByRole('textbox', { name: 'Ask about this filing' }),
    question,
  )
  await userEvent.click(screen.getByRole('button', { name: 'Find passages' }))
}

test('a question lists the passages closest to it, each under its section', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [SEARCH]: FOUND_PASSAGES,
  })
  renderFilingPage()

  await ask('Will demand fall?')

  const found = await screen.findByRole('region', { name: 'Passages found' })
  const items = within(found).getAllByRole('listitem')
  expect(items).toHaveLength(2)
  expect(within(items[0]).getByRole('link', { name: 'Item 1A. Risk Factors' })).toBeInTheDocument()
  expect(within(items[0]).getByText('Demand for phones may fall.')).toBeInTheDocument()
  expect(within(items[1]).getByRole('link', { name: 'Item 1. Business' })).toBeInTheDocument()
})

test('a passage that was found is marked in the section that is open', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [SEARCH]: FOUND_PASSAGES,
  })
  renderFilingPage()
  const text = (await screen.findByText('Fiscal 2024')).closest('.reading__text') as HTMLElement
  expect(within(text).getByText('The Company designs phones.')).not.toHaveClass('reading__found')

  await ask('Will demand fall?')
  await screen.findByRole('region', { name: 'Passages found' })

  // Both paragraphs of the passage, and nothing from the passage after it.
  expect(within(text).getByText('The Company designs phones.')).toHaveClass('reading__found')
  expect(within(text).getByText('It also sells services.')).toHaveClass('reading__found')
  expect(within(text).getByRole('table').closest('.reading__found')).toBeNull()
})

test('choosing a found passage opens its section and goes to the passage', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    'GET /filings/7/sections/13': RISK_FACTORS,
    [SEARCH]: FOUND_PASSAGES,
  })
  renderFilingPage()

  await ask('Will demand fall?')
  const found = await screen.findByRole('region', { name: 'Passages found' })
  await userEvent.click(within(found).getByRole('link', { name: 'Item 1A. Risk Factors' }))

  expect(await screen.findByRole('heading', { name: 'Item 1A. Risk Factors' })).toBeInTheDocument()
  const text = (await screen.findByText('Demand for phones may fall.', {
    selector: '.reading__text *',
  })) as HTMLElement
  expect(text).toHaveClass('reading__found')
  expect(text).toHaveFocus()
  // The list stays, so the reader can go on to the next passage.
  expect(screen.getByRole('region', { name: 'Passages found' })).toBeInTheDocument()
})

test('a search that fails is explained in the API’s words', async () => {
  const problem = 'The question could not be processed. Try again later.'
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [SEARCH]: () => jsonResponse({ detail: problem }, 502),
  })
  renderFilingPage()

  await ask('Will demand fall?')

  expect(await screen.findByText(problem)).toBeInTheDocument()
  expect(screen.queryByRole('region', { name: 'Passages found' })).not.toBeInTheDocument()
})

test('an empty question is not sent', async () => {
  const fetchMock = mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
  })
  renderFilingPage()

  await ask('   ')

  expect(requestsMade(fetchMock).filter((request) => request.includes('/search'))).toEqual([])
})

test('a table that runs on into a found passage is marked too', async () => {
  // Passages are cut by length, so one can start in the middle of a table.
  const split = {
    ...BUSINESS,
    passages: [
      { id: 101, position: 0, text: 'The Company designs phones.\nProducts | 294,866 | 298,085' },
      { id: 102, position: 1, text: 'Services | 96,169 | 85,200\nIt also sells services.' },
    ],
  }
  const found = { ...FOUND_PASSAGES.results[1], passage_id: 102, text: split.passages[1].text }
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': split,
    [SEARCH]: { ...FOUND_PASSAGES, results: [found] },
  })
  renderFilingPage('/filings/7?section=12&passage=102')

  const table = (await screen.findByRole('table')).closest('.reading__table-box')
  expect(table).toHaveClass('reading__found')
  expect(table).toHaveFocus() // the passage starts here, not at the paragraph after it
  expect(screen.getByText('The Company designs phones.')).not.toHaveClass('reading__found')
})
