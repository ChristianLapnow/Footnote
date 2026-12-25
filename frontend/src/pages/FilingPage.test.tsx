import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router'
import { expect, test } from 'vitest'
import {
  ANSWER,
  BUSINESS,
  FAILED_FILING,
  FOUND_PASSAGES,
  INGESTING_FILING,
  LISTED_FILING,
  NO_ANSWER,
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
  // The heading comes from the filing's list of sections and is on the page
  // before the section's text has been fetched, so wait for the text as well.
  expect(await screen.findByText('The Company designs phones.')).toBeInTheDocument()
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

const ASK = 'POST /filings/7/ask'
const SEARCH = 'GET /filings/7/search?q=Will%20demand%20fall%3F'
const TABLE_NOTE =
  'Written by an AI model from the passages listed. Tables in filings are stored as plain text, so check any number against the cited passage.'

/** Type a question into the box above the text and send it. */
async function ask(question: string) {
  await userEvent.type(
    await screen.findByRole('textbox', { name: 'Ask about this filing' }),
    question,
  )
  await userEvent.click(screen.getByRole('button', { name: 'Ask' }))
}

/** Ask a question the filing does not answer, then ask for the closest passages instead. */
async function askThenShowPassages(question: string) {
  await ask(question)
  await userEvent.click(await screen.findByRole('button', { name: 'Show the closest passages' }))
  return screen.findByRole('region', { name: 'Passages found' })
}

/** The questions the fake API was sent, as the JSON bodies of the requests to /ask. */
function questionsAsked(fetchMock: ReturnType<typeof mockApi>): unknown[] {
  return fetchMock.mock.calls
    .filter(([url]) => url.endsWith('/filings/7/ask'))
    .map(([, init]) => JSON.parse(String(init?.body)))
}

test('a question is answered in writing, with a link to each source', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: ANSWER,
  })
  renderFilingPage()

  await ask('Will demand fall?')

  const answer = await screen.findByRole('region', { name: 'Answer' })
  expect(within(answer).getByText('“Will demand fall?”')).toBeInTheDocument()
  expect(answer).toHaveTextContent(
    'Demand for phones may fall [1]. Services are sold as well [2]. Nothing says when [3].',
  )
  // Each [n] goes to the passage it stands for, in the section that holds it.
  expect(within(answer).getByRole('link', { name: 'Source 1' })).toHaveAttribute(
    'href',
    '/filings/7?section=13&passage=103',
  )
  expect(within(answer).getByRole('link', { name: 'Source 2' })).toHaveAttribute(
    'href',
    '/filings/7?section=12&passage=101',
  )

  const sources = within(within(answer).getByRole('list', { name: 'Sources' })).getAllByRole(
    'listitem',
  )
  expect(sources).toHaveLength(2)
  expect(within(sources[0]).getByRole('link', { name: 'Item 1A. Risk Factors' })).toHaveAttribute(
    'href',
    '/filings/7?section=13&passage=103',
  )
  expect(within(sources[0]).getByText('Demand for phones may fall.')).toBeInTheDocument()
  // The preview is the part of the passage the API picked out, not its first lines.
  expect(within(sources[1]).getByText('…It also sells services.')).toBeInTheDocument()
  expect(within(sources[1]).queryByText(/The Company designs phones/)).not.toBeInTheDocument()
  expect(within(sources[1]).getByRole('link', { name: 'Item 1. Business' })).toHaveAttribute(
    'href',
    '/filings/7?section=12&passage=101',
  )
})

test('the question is sent once, in the body of the request', async () => {
  const fetchMock = mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: ANSWER,
  })
  renderFilingPage()

  await ask('  Will demand fall?  ')
  await screen.findByRole('region', { name: 'Answer' })

  expect(questionsAsked(fetchMock)).toEqual([{ question: 'Will demand fall?' }])
  // An answer is not also a search: nothing else was asked of the API.
  expect(requestsMade(fetchMock).filter((request) => request.includes('/search'))).toEqual([])
})

test('a marker with no source behind it is left as plain text', async () => {
  // A model can write [3] when it was given two passages. That must not become a dead link.
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: ANSWER,
  })
  renderFilingPage()

  await ask('Will demand fall?')

  const answer = await screen.findByRole('region', { name: 'Answer' })
  expect(answer).toHaveTextContent('Nothing says when [3].')
  expect(within(answer).queryByRole('link', { name: 'Source 3' })).not.toBeInTheDocument()
  expect(within(answer).getAllByRole('link', { name: /^Source \d+$/ })).toHaveLength(2)
})

test('an answer says who wrote it and to check numbers against the source', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: ANSWER,
  })
  renderFilingPage()

  await ask('Will demand fall?')

  const answer = await screen.findByRole('region', { name: 'Answer' })
  expect(within(answer).getByText(TABLE_NOTE)).toBeInTheDocument()
})

test('the passages an answer cites are marked in the section that is open', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: ANSWER,
  })
  renderFilingPage()
  const text = (await screen.findByText('Fiscal 2024')).closest('.reading__text') as HTMLElement
  expect(within(text).getByText('The Company designs phones.')).not.toHaveClass('reading__found')

  await ask('Will demand fall?')
  await screen.findByRole('region', { name: 'Answer' })

  // Both paragraphs of the cited passage, and nothing from the passage after it.
  expect(within(text).getByText('The Company designs phones.')).toHaveClass('reading__found')
  expect(within(text).getByText('It also sells services.')).toHaveClass('reading__found')
  expect(within(text).getByRole('table').closest('.reading__found')).toBeNull()
})

test('choosing a source in the answer opens its section and goes to the passage', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    'GET /filings/7/sections/13': RISK_FACTORS,
    [ASK]: ANSWER,
  })
  renderFilingPage()

  await ask('Will demand fall?')
  const answer = await screen.findByRole('region', { name: 'Answer' })
  await userEvent.click(within(answer).getByRole('link', { name: 'Source 1' }))

  expect(await screen.findByRole('heading', { name: 'Item 1A. Risk Factors' })).toBeInTheDocument()
  const text = (await screen.findByText('Demand for phones may fall.', {
    selector: '.reading__text *',
  })) as HTMLElement
  expect(text).toHaveClass('reading__found')
  await waitFor(() => expect(text).toHaveFocus()) // focus moves just after the text is shown
  // The answer stays, so the reader can come back and check the next source.
  expect(screen.getByRole('region', { name: 'Answer' })).toBeInTheDocument()
})

test('while an answer is being written the page says so, and a second click sends nothing', async () => {
  let arrive: (response: Response) => void = () => {}
  const fetchMock = mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: () => new Promise<Response>((resolve) => (arrive = resolve)),
  })
  renderFilingPage()

  await ask('Will demand fall?')

  expect(await screen.findByRole('status')).toHaveTextContent(
    'Reading the filing and writing an answer. This can take up to half a minute…',
  )
  const button = screen.getByRole('button', { name: 'Ask' })
  // Not `disabled`: that would throw away the keyboard focus the button has.
  expect(button).toHaveAttribute('aria-disabled', 'true')
  expect(button).toHaveFocus()
  await userEvent.click(button)
  expect(questionsAsked(fetchMock)).toHaveLength(1)

  arrive(jsonResponse(ANSWER))

  expect(await screen.findByRole('region', { name: 'Answer' })).toBeInTheDocument()
  expect(screen.queryByRole('status')).not.toBeInTheDocument()
  expect(button).not.toHaveAttribute('aria-disabled')
})

test('a question the filing does not answer says so, without sources', async () => {
  const fetchMock = mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: NO_ANSWER,
  })
  renderFilingPage()

  await ask('Will demand fall?')

  const answer = await screen.findByRole('region', { name: 'Answer' })
  expect(within(answer).getByText(NO_ANSWER.answer)).toBeInTheDocument()
  expect(within(answer).queryByRole('list', { name: 'Sources' })).not.toBeInTheDocument()
  // Nothing was written by a model, so there is nothing to warn about.
  expect(screen.queryByText(TABLE_NOTE)).not.toBeInTheDocument()
  // The closest passages are offered, not fetched unasked.
  expect(screen.getByRole('button', { name: 'Show the closest passages' })).toBeInTheDocument()
  expect(requestsMade(fetchMock).filter((request) => request.includes('/search'))).toEqual([])
})

test('after “not found”, the reader can list the passages closest to the question', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: NO_ANSWER,
    [SEARCH]: FOUND_PASSAGES,
  })
  renderFilingPage()

  const found = await askThenShowPassages('Will demand fall?')

  const items = within(found).getAllByRole('listitem')
  expect(items).toHaveLength(2)
  expect(within(items[0]).getByRole('link', { name: 'Item 1A. Risk Factors' })).toBeInTheDocument()
  expect(within(items[0]).getByText('Demand for phones may fall.')).toBeInTheDocument()
  expect(within(items[1]).getByText('…It also sells services.')).toBeInTheDocument()
  expect(within(items[1]).getByRole('link', { name: 'Item 1. Business' })).toBeInTheDocument()
  // The button has done its work and gone; focus moves to what it brought.
  expect(
    screen.queryByRole('button', { name: 'Show the closest passages' }),
  ).not.toBeInTheDocument()
  expect(within(found).getByRole('heading', { name: 'Passages found' })).toHaveFocus()
  // Why the list is there stays on the page.
  expect(screen.getByText(NO_ANSWER.answer)).toBeInTheDocument()
})

test('a passage that was found is marked in the section that is open', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: NO_ANSWER,
    [SEARCH]: FOUND_PASSAGES,
  })
  renderFilingPage()
  const text = (await screen.findByText('Fiscal 2024')).closest('.reading__text') as HTMLElement

  await ask('Will demand fall?')
  await screen.findByRole('region', { name: 'Answer' })
  expect(within(text).getByText('The Company designs phones.')).not.toHaveClass('reading__found')

  await userEvent.click(screen.getByRole('button', { name: 'Show the closest passages' }))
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
    [ASK]: NO_ANSWER,
    [SEARCH]: FOUND_PASSAGES,
  })
  renderFilingPage()

  const found = await askThenShowPassages('Will demand fall?')
  await userEvent.click(within(found).getByRole('link', { name: 'Item 1A. Risk Factors' }))

  expect(await screen.findByRole('heading', { name: 'Item 1A. Risk Factors' })).toBeInTheDocument()
  const text = (await screen.findByText('Demand for phones may fall.', {
    selector: '.reading__text *',
  })) as HTMLElement
  expect(text).toHaveClass('reading__found')
  await waitFor(() => expect(text).toHaveFocus()) // focus moves just after the text is shown
  // The list stays, so the reader can go on to the next passage.
  expect(screen.getByRole('region', { name: 'Passages found' })).toBeInTheDocument()
})

test('a search that fails is explained in the API’s words', async () => {
  const problem = 'The question could not be processed. Try again later.'
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: NO_ANSWER,
    [SEARCH]: () => jsonResponse({ detail: problem }, 502),
  })
  renderFilingPage()

  await ask('Will demand fall?')
  await userEvent.click(await screen.findByRole('button', { name: 'Show the closest passages' }))

  expect(await screen.findByRole('alert')).toHaveTextContent(problem)
  expect(screen.queryByRole('region', { name: 'Passages found' })).not.toBeInTheDocument()
  // The reader can try again.
  expect(screen.getByRole('button', { name: 'Show the closest passages' })).toBeInTheDocument()
})

test('a question that fails is explained in the API’s words, and can be asked again', async () => {
  const limit = 'This site answers at most 50 questions a day, and today’s are used up.'
  const answers = [() => jsonResponse({ detail: limit }, 429), () => jsonResponse(ANSWER)]
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: () => (answers.shift() ?? answers[0])(),
  })
  renderFilingPage()

  await ask('Will demand fall?')

  expect(await screen.findByRole('alert')).toHaveTextContent(limit)
  expect(screen.queryByRole('region', { name: 'Answer' })).not.toBeInTheDocument()
  // The question is still in the box, ready to be sent again.
  expect(screen.getByRole('textbox', { name: 'Ask about this filing' })).toHaveValue(
    'Will demand fall?',
  )

  await userEvent.click(screen.getByRole('button', { name: 'Ask' }))

  expect(await screen.findByRole('region', { name: 'Answer' })).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test('an empty question is not sent', async () => {
  const fetchMock = mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
  })
  renderFilingPage()

  await ask('   ')

  expect(questionsAsked(fetchMock)).toEqual([])
  expect(requestsMade(fetchMock).filter((request) => request.includes('/search'))).toEqual([])
})

test('Clear takes away the answer and the marks it put in the text', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: ANSWER,
  })
  renderFilingPage()

  await ask('Will demand fall?')
  const answer = await screen.findByRole('region', { name: 'Answer' })
  expect(screen.getByText('The Company designs phones.')).toHaveClass('reading__found')

  await userEvent.click(within(answer).getByRole('button', { name: 'Clear' }))

  expect(screen.queryByRole('region', { name: 'Answer' })).not.toBeInTheDocument()
  expect(screen.getByText('The Company designs phones.')).not.toHaveClass('reading__found')
})

test('Clear takes away the passages found and their marks as well', async () => {
  mockApi({
    'GET /filings/7': READY_FILING,
    'GET /filings/7/sections/12': BUSINESS,
    [ASK]: NO_ANSWER,
    [SEARCH]: FOUND_PASSAGES,
  })
  renderFilingPage()

  await askThenShowPassages('Will demand fall?')
  // One Clear for everything the question brought, so there is no doubt what it clears.
  await userEvent.click(screen.getByRole('button', { name: 'Clear' }))

  expect(screen.queryByRole('region', { name: 'Answer' })).not.toBeInTheDocument()
  expect(screen.queryByRole('region', { name: 'Passages found' })).not.toBeInTheDocument()
  expect(screen.getByText('The Company designs phones.')).not.toHaveClass('reading__found')
})

test('where questions are switched off, the page says where they can be asked', async () => {
  // The public site has no model to write answers, so it does not offer the box.
  const fetchMock = mockApi({
    'GET /filings/7': { ...READY_FILING, can_ask: false },
    'GET /filings/7/sections/12': BUSINESS,
  })
  renderFilingPage()

  expect(
    await screen.findByText('Asking questions is available in the local demo.'),
  ).toBeInTheDocument()
  expect(await screen.findByText('The Company designs phones.')).toBeInTheDocument()
  expect(screen.queryByRole('textbox', { name: 'Ask about this filing' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Ask' })).not.toBeInTheDocument()
  expect(requestsMade(fetchMock).filter((request) => /\/(ask|search)/.test(request))).toEqual([])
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
  mockApi({ 'GET /filings/7': READY_FILING, 'GET /filings/7/sections/12': split })
  renderFilingPage('/filings/7?section=12&passage=102')

  const table = (await screen.findByRole('table')).closest('.reading__table-box')
  expect(table).toHaveClass('reading__found')
  // The passage starts here, not at the paragraph after it. Focus moves just after the text is shown.
  await waitFor(() => expect(table).toHaveFocus())
  expect(screen.getByText('The Company designs phones.')).not.toHaveClass('reading__found')
})
