import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router'
import { expect, test } from 'vitest'
import {
  BUSINESS,
  FAILED_FILING,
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
  expect(within(headings).getAllByRole('columnheader').map((cell) => cell.textContent)).toEqual([
    'Fiscal 2024',
    'Fiscal 2023',
  ])
  // A row of a table from the filing is shown as a row of a real table.
  const row = screen.getByRole('row', { name: 'Products 294,866 298,085' })
  expect(within(row).getByRole('rowheader', { name: 'Products' })).toBeInTheDocument()
  expect(within(row).getAllByRole('cell').map((cell) => cell.textContent)).toEqual([
    '294,866',
    '298,085',
  ])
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
