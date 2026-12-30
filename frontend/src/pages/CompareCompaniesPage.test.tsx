import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useNavigate } from 'react-router'
import { expect, test } from 'vitest'
import { AppRoutes } from '../App'
import { COMPANIES_COMPARISON, NIKE, UNITED } from '../test/data'
import { jsonResponse, mockApi, renderApp, renderAt, requestsMade } from '../test/helpers'
import type { Company } from '../types'

const PAGE = '/company/UAL/compare-companies'
const COMPARED = `${PAGE}?with=NKE&report=49&other=71`
const COMPARE_49_71 = 'GET /compare/risk-factors/companies?first=49&second=71'
const BOTH = { 'GET /companies/UAL': UNITED, 'GET /companies/NKE': NIKE }

// A third company, with two reports that can be compared.
const DELTA = {
  ...NIKE,
  name: 'Delta Air Lines, Inc.',
  tickers: ['DAL'],
  filings: NIKE.filings.map((filing) => ({
    ...filing,
    id: filing.id + 100,
    status: 'ready' as const,
  })),
}

/** Type a ticker into the box for the other company and look it up. */
async function pickOther(user: ReturnType<typeof userEvent.setup>, ticker: string) {
  const box = await screen.findByLabelText('Ticker of the other company')
  await user.clear(box)
  await user.type(box, ticker)
  await user.click(screen.getByRole('button', { name: 'Find company' }))
}

/** Stands in for the browser's Back button, which a test does not have. */
function BackButton() {
  const navigate = useNavigate()
  return <button onClick={() => navigate(-1)}>Back in the browser</button>
}

function renderWithBack(path: string) {
  return renderAt(
    path,
    <>
      <AppRoutes />
      <BackButton />
    </>,
  )
}

test('the page names the company and asks for the other one', async () => {
  const api = mockApi(BOTH)
  renderApp(PAGE)

  expect(screen.getByText('Looking up UAL…')).toHaveAttribute('role', 'status')
  expect(
    await screen.findByRole('heading', { level: 1, name: 'Compare Risk Factors with another company' }),
  ).toBeVisible()
  expect(screen.getByRole('link', { name: 'United Airlines Holdings, Inc.' })).toHaveAttribute(
    'href',
    '/company/UAL',
  )
  expect(screen.getByLabelText('Ticker of the other company')).toHaveValue('')
  expect(screen.queryByRole('button', { name: 'Compare' })).toBeNull()
  expect(requestsMade(api)).not.toContain('GET /companies/NKE')
})

test('picking the other company offers the annual reports of both, newest first', async () => {
  const user = userEvent.setup()
  mockApi(BOTH)
  renderApp(PAGE)

  await pickOther(user, 'nke')

  const other = await screen.findByLabelText('Nike, Inc.')
  expect(
    within(other)
      .getAllByRole('option')
      .map((option) => option.textContent),
  ).toEqual(['2025 annual report', '2024 annual report (not processed yet)'])
  expect(other).toHaveDisplayValue('2025 annual report')
  expect(screen.getByLabelText('United Airlines Holdings, Inc.')).toHaveDisplayValue(
    '2025 annual report',
  )
})

test('the newest report that is ready is chosen to start with, not the newest one', async () => {
  const [older, newer] = NIKE.filings
  mockApi({
    ...BOTH,
    'GET /companies/NKE': {
      ...NIKE,
      filings: [
        { ...newer, status: 'listed' },
        { ...older, status: 'ready' },
      ],
    },
  })
  renderApp(`${PAGE}?with=NKE`)

  expect(await screen.findByLabelText('Nike, Inc.')).toHaveDisplayValue('2024 annual report')
})

test('pressing Compare shows the summary and the three groups', async () => {
  const user = userEvent.setup()
  const api = mockApi({ ...BOTH, [COMPARE_49_71]: COMPANIES_COMPARISON })
  renderApp(PAGE)

  await pickOther(user, 'NKE')
  await user.click(await screen.findByRole('button', { name: 'Compare' }))

  const heading = await screen.findByRole('heading', {
    level: 2,
    name: 'Risk Factors: United Airlines Holdings, Inc. and Nike, Inc.',
  })
  await waitFor(() => expect(heading).toHaveFocus())
  expect(requestsMade(api)).toContain(COMPARE_49_71)
  expect(
    screen.getByText(
      '2 matches · 1 risk only in United Airlines Holdings, Inc. · 1 risk only in Nike, Inc.',
    ),
  ).toBeVisible()
  const note = screen.getByText(/may be one the other company describes in other words/)
  expect(note).toHaveTextContent('Two matched risks may share only part of their subject')

  const shared = screen.getByRole('list', { name: 'Risks both describe' })
  const [strongest, second] = within(shared).getAllByRole('listitem')
  const left = within(strongest).getByRole('group', { name: 'United Airlines Holdings, Inc.' })
  const right = within(strongest).getByRole('group', { name: 'Nike, Inc.' })
  expect(within(left).getByRole('heading')).toHaveTextContent('A data breach could harm us.')
  expect(within(right).getByRole('heading')).toHaveTextContent('We rely on information technology.')
  expect(strongest).toHaveTextContent('Words in common: hacker, breach')
  expect(second).toHaveTextContent('Our systems could fail.')

  const onlyUnited = screen.getByRole('list', { name: 'Only United Airlines Holdings, Inc.' })
  expect(within(onlyUnited).getByRole('listitem')).toHaveTextContent('Fuel prices affect results.')
  const onlyNike = screen.getByRole('list', { name: 'Only Nike, Inc.' })
  expect(within(onlyNike).getByRole('listitem')).toHaveTextContent('Tastes in shoes change.')
})

test('a risk shows its heading, and its text when the reader opens it', async () => {
  const user = userEvent.setup()
  mockApi({ ...BOTH, [COMPARE_49_71]: COMPANIES_COMPARISON })
  renderApp(COMPARED)

  const list = await screen.findByRole('list', { name: 'Only Nike, Inc.' })
  expect(screen.queryByText('A shoe nobody wants ends up in an outlet.')).toBeNull()

  const toggle = within(list).getByRole('button', { name: 'Read the text' })
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await user.click(toggle)
  // The heading is above the text already, so it is not printed twice.
  expect(within(list).getByText('A shoe nobody wants ends up in an outlet.')).toBeVisible()

  await user.click(within(list).getByRole('button', { name: 'Hide the text' }))
  expect(screen.queryByText('A shoe nobody wants ends up in an outlet.')).toBeNull()
})

test('every risk links to its passage in its own filing', async () => {
  mockApi({ ...BOTH, [COMPARE_49_71]: COMPANIES_COMPARISON })
  renderApp(COMPARED)

  const shared = await screen.findByRole('list', { name: 'Risks both describe' })
  const [strongest] = within(shared).getAllByRole('listitem')
  const links = within(strongest).getAllByRole('link', { name: 'Open in the 2025 report' })
  expect(links.map((link) => link.getAttribute('href'))).toEqual([
    '/filings/49?section=296&passage=3701',
    '/filings/71?section=710&passage=7101',
  ])
  const onlyNike = screen.getByRole('list', { name: 'Only Nike, Inc.' })
  expect(within(onlyNike).getByRole('link')).toHaveAttribute(
    'href',
    '/filings/71?section=710&passage=7102',
  )
})

test('a comparison named in the address runs at once and fills in the choices', async () => {
  mockApi({ ...BOTH, [COMPARE_49_71]: COMPANIES_COMPARISON })
  renderApp(COMPARED)

  expect(await screen.findByRole('list', { name: 'Risks both describe' })).toBeVisible()
  expect(screen.getByLabelText('Ticker of the other company')).toHaveValue('NKE')
  expect(screen.getByRole('combobox', { name: 'Nike, Inc.' })).toHaveDisplayValue(
    '2025 annual report',
  )
})

test('a company whose section has no headings is named, with what its rows are', async () => {
  mockApi({
    ...BOTH,
    [COMPARE_49_71]: {
      ...COMPANIES_COMPARISON,
      second: { ...COMPANIES_COMPARISON.second, has_headings: false, risks: 200 },
    },
  })
  renderApp(COMPARED)

  const note = await screen.findByText(/found no risk headings/)
  expect(note).toHaveTextContent(
    'Footnote found no risk headings in Nike, Inc.’s report, so its 200 paragraphs are compared one by one. A paragraph listed as only in Nike, Inc. is not a whole risk.',
  )
  expect(screen.getAllByText(/found no risk headings/)).toHaveLength(1)
})

test.each([
  [
    1,
    'Footnote found no risk headings in Nike, Inc.’s report, only one paragraph. It is compared as if it were a risk.',
  ],
  [0, 'Footnote found no text to compare in Nike, Inc.’s Risk Factors section.'],
])('a section of %i paragraphs without headings is described as it is', async (risks, words) => {
  mockApi({
    ...BOTH,
    [COMPARE_49_71]: {
      ...COMPANIES_COMPARISON,
      second: { ...COMPANIES_COMPARISON.second, has_headings: false, risks },
    },
  })
  renderApp(COMPARED)

  expect(await screen.findByText(/^Footnote found no/)).toHaveTextContent(words)
})

test('a group with nothing in it says why', async () => {
  const { first } = COMPANIES_COMPARISON
  mockApi({
    ...BOTH,
    [COMPARE_49_71]: {
      ...COMPANIES_COMPARISON,
      first: { ...first, risks: 0 },
      summary: { shared: 0, only_first: 0, only_second: 0 },
      shared: [],
      only_first: [],
      only_second: [],
    },
  })
  renderApp(COMPARED)

  expect(await screen.findByText('No two risks have enough words in common.')).toBeVisible()
  expect(screen.getByText('No risks were found in this report.')).toBeVisible()
  expect(screen.getByText('Every risk in this report has a match.')).toBeVisible()
})

test('a report that was never processed is named, with a link to open it, and nothing is sent', async () => {
  const user = userEvent.setup()
  const api = mockApi(BOTH)
  renderApp(`${PAGE}?with=NKE`)

  await user.selectOptions(
    await screen.findByLabelText('Nike, Inc.'),
    '2024 annual report (not processed yet)',
  )
  await user.click(screen.getByRole('button', { name: 'Compare' }))

  const notice = await screen.findByRole('alert')
  expect(notice).toHaveTextContent(
    'The 2024 annual report of Nike, Inc. has not been processed yet. Open it to process it, then come back and compare.',
  )
  expect(within(notice).getByRole('link', { name: 'Open it' })).toHaveAttribute(
    'href',
    '/filings/72',
  )
  expect(requestsMade(api).filter((request) => request.includes('/compare/'))).toEqual([])
})

test('the company’s own ticker is refused before the API is asked', async () => {
  const user = userEvent.setup()
  const google = { ...UNITED, name: 'Alphabet Inc.', tickers: ['GOOGL', 'GOOG'] }
  const api = mockApi({ 'GET /companies/GOOG': google, 'GET /companies/GOOGL': google })
  renderApp('/company/GOOG/compare-companies')

  // Another ticker of the same company is still the same company.
  await pickOther(user, 'googl')

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'GOOGL is Alphabet Inc. itself. Pick another company.',
  )
  expect(requestsMade(api)).not.toContain('GET /companies/GOOGL')
  expect(screen.queryByRole('button', { name: 'Compare' })).toBeNull()
})

test('an unknown ticker shows the API’s message, and another can be typed', async () => {
  const user = userEvent.setup()
  mockApi({
    ...BOTH,
    'GET /companies/ZZZZ': () =>
      jsonResponse({ detail: 'No company found for ticker ZZZZ.' }, 404),
  })
  renderApp(PAGE)

  await pickOther(user, 'zzzz')
  expect(await screen.findByRole('alert')).toHaveTextContent('No company found for ticker ZZZZ.')

  await pickOther(user, 'NKE')
  expect(await screen.findByLabelText('Nike, Inc.')).toBeVisible()
  expect(screen.queryByRole('alert')).toBeNull()
})

test('what cannot be a ticker is refused by the box itself', async () => {
  const user = userEvent.setup()
  mockApi(BOTH)
  renderApp(PAGE)

  await pickOther(user, 'nike shoes')

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'A ticker is 1 to 10 letters or digits, such as AAPL or BRK.B.',
  )
})

test('another company without annual reports says there is nothing to compare', async () => {
  mockApi({ ...BOTH, 'GET /companies/NKE': { ...NIKE, filings: [] } })
  renderApp(`${PAGE}?with=NKE`)

  expect(await screen.findByText('The SEC lists no annual report for Nike, Inc.')).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Compare' })).toBeNull()
})

test('an error from the API is shown, and the comparison can be tried again', async () => {
  const user = userEvent.setup()
  const problem =
    'Nike, Inc.: The annual report for 2025 has no separate Risk Factors section, so it cannot be compared.'
  let attempts = 0
  mockApi({
    ...BOTH,
    [COMPARE_49_71]: () => {
      attempts += 1
      return attempts === 1
        ? jsonResponse({ detail: problem }, 409)
        : jsonResponse(COMPANIES_COMPARISON)
    },
  })
  renderApp(COMPARED)

  expect(await screen.findByRole('alert')).toHaveTextContent(problem)

  await user.click(screen.getByRole('button', { name: 'Compare' }))
  expect(await screen.findByRole('list', { name: 'Risks both describe' })).toBeVisible()
  expect(screen.queryByRole('alert')).toBeNull()
})

test('going back puts the ticker of the address in the box again', async () => {
  const user = userEvent.setup()
  mockApi({ ...BOTH, 'GET /companies/DAL': DELTA })
  renderWithBack(PAGE)
  const back = screen.getByRole('button', { name: 'Back in the browser' })

  await pickOther(user, 'NKE')
  await screen.findByLabelText('Nike, Inc.')
  await pickOther(user, 'DAL')
  await screen.findByLabelText('Delta Air Lines, Inc.')
  // The box is still the same one, so a keyboard user has not lost their place.
  const box = screen.getByLabelText('Ticker of the other company')
  expect(box).toHaveValue('DAL')

  await user.click(back)
  expect(await screen.findByLabelText('Nike, Inc.')).toBeVisible()
  expect(box).toHaveValue('NKE')

  await user.click(back)
  expect(screen.queryByLabelText('Nike, Inc.')).toBeNull()
  expect(box).toHaveValue('')
  expect(box).toBeInTheDocument()
})

test('a report picked for one company is forgotten when going back to another', async () => {
  const user = userEvent.setup()
  const api = mockApi({
    ...BOTH,
    'GET /companies/DAL': DELTA,
    [COMPARE_49_71]: COMPANIES_COMPARISON,
  })
  renderWithBack(`${PAGE}?with=NKE`)

  await pickOther(user, 'DAL')
  await user.selectOptions(
    await screen.findByLabelText('Delta Air Lines, Inc.'),
    '2024 annual report',
  )
  await user.click(screen.getByRole('button', { name: 'Back in the browser' }))
  await screen.findByLabelText('Nike, Inc.')
  await user.click(screen.getByRole('button', { name: 'Compare' }))

  expect(await screen.findByRole('list', { name: 'Risks both describe' })).toBeVisible()
  expect(requestsMade(api)).toContain(COMPARE_49_71)
})

test('finding another company does not ask for the previous one again', async () => {
  const user = userEvent.setup()
  const api = mockApi({ ...BOTH, 'GET /companies/DAL': DELTA })
  renderApp(`${PAGE}?with=NKE`)
  await screen.findByLabelText('Nike, Inc.')

  await pickOther(user, 'DAL')
  await screen.findByLabelText('Delta Air Lines, Inc.')

  expect(requestsMade(api).filter((request) => request === 'GET /companies/NKE')).toHaveLength(1)
})

test('finding the same company again asks again', async () => {
  const user = userEvent.setup()
  const api = mockApi(BOTH)
  renderApp(`${PAGE}?with=NKE`)
  await screen.findByLabelText('Nike, Inc.')

  await pickOther(user, 'NKE')

  await waitFor(() =>
    expect(requestsMade(api).filter((request) => request === 'GET /companies/NKE')).toHaveLength(2),
  )
})

test('comparing other reports does not ask for the previous comparison again', async () => {
  const user = userEvent.setup()
  const older = 'GET /compare/risk-factors/companies?first=57&second=71'
  const api = mockApi({
    ...BOTH,
    [COMPARE_49_71]: COMPANIES_COMPARISON,
    [older]: COMPANIES_COMPARISON,
  })
  renderApp(COMPARED)
  await screen.findByRole('list', { name: 'Risks both describe' })

  await user.selectOptions(
    screen.getByRole('combobox', { name: 'United Airlines Holdings, Inc.' }),
    '2023 annual report',
  )
  await user.click(screen.getByRole('button', { name: 'Compare' }))

  await waitFor(() => expect(requestsMade(api)).toContain(older))
  expect(requestsMade(api).filter((request) => request === COMPARE_49_71)).toHaveLength(1)
})

test('a link that names a report of neither company sends nothing and says so', async () => {
  const api = mockApi(BOTH)
  renderApp(`${PAGE}?with=NKE&report=49&other=999`)

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'This link names a report that is not in the lists. Pick a report of each company.',
  )
  expect(requestsMade(api).filter((request) => request.includes('/compare/'))).toEqual([])
})

/** A company as the API lists it once every one of its reports has been processed. */
function processed(company: Company): Company {
  return {
    ...company,
    filings: company.filings.map((filing) => ({ ...filing, status: 'ready' as const })),
  }
}

const UNPROCESSED = `${PAGE}?with=NKE&report=53&other=72`
const COMPARE_53_72 = 'GET /compare/risk-factors/companies?first=53&second=72'

test('reports processed in another tab are compared when Compare is pressed, without a reload', async () => {
  const user = userEvent.setup()
  let united: Company = UNITED
  let nike: () => Response | Promise<Response> = () => jsonResponse(NIKE)
  const api = mockApi({
    'GET /companies/UAL': () => jsonResponse(united),
    'GET /companies/NKE': () => nike(),
    [COMPARE_53_72]: COMPANIES_COMPARISON,
  })
  renderApp(UNPROCESSED)
  const lookups = () => requestsMade(api).filter((request) => request.includes('/companies/'))

  // Opening the address only names what is missing.
  expect(await screen.findAllByRole('link', { name: 'Open it' })).toHaveLength(2)
  expect(lookups()).toEqual(['GET /companies/UAL', 'GET /companies/NKE'])
  expect(requestsMade(api)).not.toContain(COMPARE_53_72)

  let arrive: (response: Response) => void = () => {}
  united = processed(UNITED)
  nike = () => new Promise<Response>((resolve) => (arrive = resolve))
  const button = screen.getByRole('button', { name: 'Compare' })
  await user.click(button)

  // While the page finds out, the form, the choices and the reader's place all stay.
  expect(await screen.findByText('Checking whether the text is ready…')).toHaveAttribute(
    'role',
    'status',
  )
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.queryByText(/^Looking up/)).toBeNull()
  expect(button).toHaveFocus()
  const ours = screen.getByRole('combobox', { name: 'United Airlines Holdings, Inc.' })
  const theirs = screen.getByRole('combobox', { name: 'Nike, Inc.' })
  expect(ours).toHaveDisplayValue('2024 annual report (not processed yet)')
  expect(theirs).toHaveDisplayValue('2024 annual report (not processed yet)')

  arrive(jsonResponse(processed(NIKE)))
  expect(await screen.findByRole('list', { name: 'Risks both describe' })).toBeVisible()
  expect(ours).toHaveDisplayValue('2024 annual report')
  expect(theirs).toHaveDisplayValue('2024 annual report')
  expect(screen.queryByRole('alert')).toBeNull()
  expect(requestsMade(api).filter((request) => request === COMPARE_53_72)).toHaveLength(1)

  // Now that both are known to be ready, nothing needs finding out again.
  await user.click(button)
  await waitFor(() =>
    expect(requestsMade(api).filter((request) => request === COMPARE_53_72)).toHaveLength(2),
  )
  expect(lookups()).toHaveLength(4)
})

test('a report that is still not processed is named again, and each press of Compare asks again', async () => {
  const user = userEvent.setup()
  const api = mockApi(BOTH)
  renderApp(`${PAGE}?with=NKE&report=49&other=72`)
  await screen.findByRole('alert')

  for (const lookups of [2, 3]) {
    await user.click(screen.getByRole('button', { name: 'Compare' }))
    await waitFor(() =>
      expect(requestsMade(api).filter((request) => request === 'GET /companies/NKE')).toHaveLength(
        lookups,
      ),
    )
    const notice = await screen.findByRole('alert')
    expect(notice).toHaveTextContent('The 2024 annual report of Nike, Inc. has not been processed')
    expect(within(notice).getByRole('link', { name: 'Open it' })).toBeVisible()
  }
  // United's report was ready all along, so there was nothing to find out about it.
  expect(requestsMade(api).filter((request) => request === 'GET /companies/UAL')).toHaveLength(1)
  expect(requestsMade(api).filter((request) => request.includes('/compare/'))).toEqual([])
})

test('when finding out whether a report is ready fails, the page says so and can be asked again', async () => {
  const user = userEvent.setup()
  let nike = () => jsonResponse(NIKE)
  mockApi({
    'GET /companies/UAL': UNITED,
    'GET /companies/NKE': () => nike(),
    'GET /compare/risk-factors/companies?first=49&second=72': COMPANIES_COMPARISON,
  })
  renderApp(`${PAGE}?with=NKE&report=49&other=72`)
  await screen.findByRole('alert')

  nike = () => jsonResponse({ detail: 'The database is not answering.' }, 503)
  await user.click(screen.getByRole('button', { name: 'Compare' }))
  await waitFor(() =>
    expect(screen.getByRole('alert')).toHaveTextContent('The database is not answering.'),
  )
  expect(screen.getByRole('combobox', { name: 'Nike, Inc.' })).toHaveDisplayValue(
    '2024 annual report (not processed yet)',
  )

  nike = () => jsonResponse(processed(NIKE))
  await user.click(screen.getByRole('button', { name: 'Compare' }))
  expect(await screen.findByRole('list', { name: 'Risks both describe' })).toBeVisible()
  expect(screen.queryByRole('alert')).toBeNull()
})

test('what is found out about one choice is not shown under a newer one', async () => {
  const user = userEvent.setup()
  let arrive: (response: Response) => void = () => {}
  let nike: () => Response | Promise<Response> = () => jsonResponse(NIKE)
  const api = mockApi({
    'GET /companies/UAL': UNITED,
    'GET /companies/NKE': () => nike(),
    [COMPARE_49_71]: COMPANIES_COMPARISON,
  })
  renderApp(`${PAGE}?with=NKE&report=49&other=72`)
  await screen.findByRole('alert')
  nike = () => new Promise<Response>((resolve) => (arrive = resolve))
  await user.click(screen.getByRole('button', { name: 'Compare' }))
  await screen.findByText('Checking whether the text is ready…')

  await user.selectOptions(
    screen.getByRole('combobox', { name: 'Nike, Inc.' }),
    '2025 annual report',
  )
  await user.click(screen.getByRole('button', { name: 'Compare' }))
  // Two ready reports are compared at once, whatever the page is still waiting for.
  expect(await screen.findByRole('list', { name: 'Risks both describe' })).toBeVisible()
  expect(screen.queryByText('Checking whether the text is ready…')).toBeNull()

  arrive(jsonResponse({ detail: 'The database is not answering.' }, 503))
  await new Promise((resolve) => setTimeout(resolve, 50)) // long enough for the page to hear it
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.getByRole('list', { name: 'Risks both describe' })).toBeVisible()
  expect(requestsMade(api).filter((request) => request === 'GET /companies/NKE')).toHaveLength(2)
})

test('leaving an unprocessed report for a ready one looks no company up again', async () => {
  const user = userEvent.setup()
  const api = mockApi({ ...BOTH, [COMPARE_49_71]: COMPANIES_COMPARISON })
  renderApp(`${PAGE}?with=NKE&report=49&other=72`)
  await screen.findByRole('alert')

  await user.selectOptions(
    screen.getByRole('combobox', { name: 'Nike, Inc.' }),
    '2025 annual report',
  )
  await user.click(screen.getByRole('button', { name: 'Compare' }))

  expect(await screen.findByRole('list', { name: 'Risks both describe' })).toBeVisible()
  expect(requestsMade(api).filter((request) => request.includes('/companies/'))).toEqual([
    'GET /companies/UAL',
    'GET /companies/NKE',
  ])
})

test('naming another company keeps the report compared last, drops the other one, and compares nothing', async () => {
  const user = userEvent.setup()
  const withNike = 'GET /compare/risk-factors/companies?first=57&second=71'
  const withDelta = 'GET /compare/risk-factors/companies?first=57&second=171'
  const api = mockApi({
    ...BOTH,
    'GET /companies/DAL': DELTA,
    [withNike]: COMPANIES_COMPARISON,
    [withDelta]: COMPANIES_COMPARISON,
  })
  renderWithBack(`${PAGE}?with=NKE&report=57&other=71`)
  await screen.findByRole('list', { name: 'Risks both describe' })
  const comparisons = () => requestsMade(api).filter((request) => request.includes('/compare/'))
  const ours = () => screen.getByRole('combobox', { name: 'United Airlines Holdings, Inc.' })

  await pickOther(user, 'DAL')
  expect(await screen.findByLabelText('Delta Air Lines, Inc.')).toHaveDisplayValue(
    '2025 annual report',
  )
  expect(ours()).toHaveDisplayValue('2023 annual report')
  expect(screen.queryByRole('alert')).toBeNull()
  expect(comparisons()).toEqual([withNike])

  await user.click(screen.getByRole('button', { name: 'Compare' }))
  await screen.findByRole('list', { name: 'Risks both describe' })
  expect(comparisons()).toEqual([withNike, withDelta])

  // One step back is Delta without a comparison, and two are the comparison with Nike.
  await user.click(screen.getByRole('button', { name: 'Back in the browser' }))
  await waitFor(() => expect(screen.queryByRole('list')).toBeNull())
  expect(ours()).toHaveDisplayValue('2023 annual report')
  await user.click(screen.getByRole('button', { name: 'Back in the browser' }))
  expect(await screen.findByRole('list', { name: 'Risks both describe' })).toBeVisible()
  expect(screen.getByRole('combobox', { name: 'Nike, Inc.' })).toBeVisible()
  expect(ours()).toHaveDisplayValue('2023 annual report')
})

test('naming another company keeps a report that was only picked in the list', async () => {
  const user = userEvent.setup()
  const api = mockApi({ ...BOTH, 'GET /companies/DAL': DELTA })
  renderApp(`${PAGE}?with=NKE`)

  await user.selectOptions(
    await screen.findByLabelText('United Airlines Holdings, Inc.'),
    '2023 annual report',
  )
  await pickOther(user, 'DAL')

  await screen.findByLabelText('Delta Air Lines, Inc.')
  expect(screen.getByLabelText('United Airlines Holdings, Inc.')).toHaveDisplayValue(
    '2023 annual report',
  )
  expect(requestsMade(api).filter((request) => request.includes('/compare/'))).toEqual([])
})

// The list is what tells the reader which year is compared, so after Back it has to name the
// report in the address, whatever was picked in it meanwhile.
const COMPARED_57 = `${PAGE}?with=NKE&report=57&other=71`
const COMPARE_57_71 = 'GET /compare/risk-factors/companies?first=57&second=71'
const ours = () => screen.getByRole('combobox', { name: 'United Airlines Holdings, Inc.' })

test('going back names the report compared, not one picked before naming another company', async () => {
  const user = userEvent.setup()
  mockApi({ ...BOTH, 'GET /companies/DAL': DELTA, [COMPARE_57_71]: COMPANIES_COMPARISON })
  renderWithBack(COMPARED_57)
  await screen.findByRole('list', { name: 'Risks both describe' })

  await user.selectOptions(ours(), '2025 annual report')
  await pickOther(user, 'DAL')
  await screen.findByLabelText('Delta Air Lines, Inc.')
  expect(ours()).toHaveDisplayValue('2025 annual report')

  await user.click(screen.getByRole('button', { name: 'Back in the browser' }))
  expect(await screen.findByRole('list', { name: 'Risks both describe' })).toBeVisible()
  expect(ours()).toHaveDisplayValue('2023 annual report')
})

test('going back names the report compared, not one picked after naming another company', async () => {
  const user = userEvent.setup()
  mockApi({ ...BOTH, 'GET /companies/DAL': DELTA, [COMPARE_57_71]: COMPANIES_COMPARISON })
  renderWithBack(COMPARED_57)
  await screen.findByRole('list', { name: 'Risks both describe' })

  await pickOther(user, 'DAL')
  await screen.findByLabelText('Delta Air Lines, Inc.')
  await user.selectOptions(ours(), '2025 annual report')

  await user.click(screen.getByRole('button', { name: 'Back in the browser' }))
  expect(await screen.findByRole('list', { name: 'Risks both describe' })).toBeVisible()
  expect(ours()).toHaveDisplayValue('2023 annual report')
})

test('going back to other reports of the same two companies names the ones compared', async () => {
  const user = userEvent.setup()
  mockApi({
    ...BOTH,
    [COMPARE_49_71]: COMPANIES_COMPARISON,
    [COMPARE_57_71]: COMPANIES_COMPARISON,
  })
  renderWithBack(COMPARED_57)
  await screen.findByRole('list', { name: 'Risks both describe' })
  await user.selectOptions(ours(), '2025 annual report')
  await user.click(screen.getByRole('button', { name: 'Compare' }))
  await screen.findByRole('list', { name: 'Risks both describe' })

  await user.selectOptions(ours(), '2024 annual report (not processed yet)')
  await user.click(screen.getByRole('button', { name: 'Back in the browser' }))
  expect(await screen.findByRole('list', { name: 'Risks both describe' })).toBeVisible()
  expect(ours()).toHaveDisplayValue('2023 annual report')
})
