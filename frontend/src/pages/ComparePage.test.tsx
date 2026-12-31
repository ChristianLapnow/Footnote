import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { IDENTICAL_COMPARISON, RISK_COMPARISON, UNITED } from '../test/data'
import { jsonResponse, mockApi, renderApp, requestsMade } from '../test/helpers'
import type { Company, RiskComparison } from '../types'

const COMPARE_2023_2025 = 'GET /compare/risk-factors?older=57&newer=49'

// The fixture's risks by kind, so a test does not depend on where each sits in the list.
const [REMOVED, ADDED, CHANGED, MINOR, UNCHANGED] = RISK_COMPARISON.risks

/** The row of the comparison for the risk with this heading. */
async function findRisk(heading: string) {
  return screen.findByRole('listitem', { name: heading })
}

test('the page names the company, links back to it, and offers its annual reports by year', async () => {
  mockApi({ 'GET /companies/UAL': UNITED })
  renderApp('/company/UAL/compare')

  expect(screen.getByText('Looking up UAL…')).toHaveAttribute('role', 'status')
  expect(
    await screen.findByRole('heading', { level: 1, name: 'Compare Risk Factors' }),
  ).toBeVisible()
  expect(screen.getByRole('link', { name: 'United Airlines Holdings, Inc.' })).toHaveAttribute(
    'href',
    '/company/UAL',
  )

  // Quarterly reports have no place here; a report never opened is listed, and marked.
  const later = screen.getByLabelText('Later report')
  expect(
    within(later)
      .getAllByRole('option')
      .map((option) => option.textContent),
  ).toEqual(['2025 annual report', '2024 annual report (not processed yet)', '2023 annual report'])
})

test('the two newest processed reports are chosen to start with, and nothing is compared yet', async () => {
  const api = mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare')

  expect(await screen.findByLabelText('Later report')).toHaveDisplayValue('2025 annual report')
  expect(screen.getByLabelText('Earlier report')).toHaveDisplayValue('2023 annual report')
  expect(requestsMade(api)).not.toContain(COMPARE_2023_2025)
})

test('pressing Compare asks the API about the two reports and shows what changed', async () => {
  const user = userEvent.setup()
  const api = mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare')

  await user.click(await screen.findByRole('button', { name: 'Compare' }))

  const heading = await screen.findByRole('heading', {
    level: 2,
    name: 'Risk Factors: 2023 compared with 2025',
  })
  expect(requestsMade(api)).toContain(COMPARE_2023_2025)
  expect(
    screen.getByText('1 added · 1 removed · 1 changed · 1 minor edit · 1 unchanged'),
  ).toBeVisible()
  expect(screen.getByText(/Compared in code, word for word, with no AI model\./)).toBeVisible()
  // The button that was pressed stays, but what it brought is announced from its heading.
  await waitFor(() => expect(heading).toHaveFocus())

  const changed = await findRisk('Fuel prices affect results.')
  expect(within(changed).getByText('Changed')).toBeVisible()
  expect(
    within(await findRisk('Artificial intelligence brings new risks.')).getByText('Added'),
  ).toBeVisible()
  expect(within(await findRisk('The pandemic reduced demand.')).getByText('Removed')).toBeVisible()
})

test('a comparison named in the address runs at once and fills in the two choices', async () => {
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare?older=57&newer=49')

  expect(
    await screen.findByRole('heading', { name: 'Risk Factors: 2023 compared with 2025' }),
  ).toBeVisible()
  expect(screen.getByLabelText('Earlier report')).toHaveDisplayValue('2023 annual report')
  expect(screen.getByLabelText('Later report')).toHaveDisplayValue('2025 annual report')
})

test('an added risk says the earlier report lacks it, and a removed one that the later report does', async () => {
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare?older=57&newer=49')

  const added = await findRisk('Artificial intelligence brings new risks.')
  const addedEarlier = within(added).getByRole('group', { name: '2023 report' })
  const addedLater = within(added).getByRole('group', { name: '2025 report' })
  expect(addedEarlier).toHaveTextContent('Not in the 2023 report')
  expect(addedLater).toHaveTextContent('Use of AI tools could cause harm.')

  const removed = await findRisk('The pandemic reduced demand.')
  expect(within(removed).getByRole('group', { name: '2023 report' })).toHaveTextContent(
    'COVID-19 cut demand for travel.',
  )
  expect(within(removed).getByRole('group', { name: '2025 report' })).toHaveTextContent(
    'Not in the 2025 report',
  )
})

test('a changed risk strikes the words that left on the earlier side and marks the new ones on the later side', async () => {
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare?older=57&newer=49')

  const changed = await findRisk('Fuel prices affect results.')
  const earlier = within(changed).getByRole('group', { name: '2023 report' })
  const later = within(changed).getByRole('group', { name: '2025 report' })

  expect(earlier).toHaveTextContent('Fuel prices may hurt results.')
  expect(earlier.querySelector('del')).toHaveTextContent('may')
  expect(earlier.querySelector('ins')).toBeNull()

  expect(later).toHaveTextContent('Fuel prices will hurt results.')
  expect(later.querySelector('ins')).toHaveTextContent('will')
  expect(later.querySelector('del')).toBeNull()
})

test('each side links to its passage in the reader', async () => {
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare?older=57&newer=49')

  const changed = await findRisk('Fuel prices affect results.')
  expect(within(changed).getByRole('link', { name: 'Open in the 2023 report' })).toHaveAttribute(
    'href',
    '/filings/57?section=567&passage=9001',
  )
  expect(within(changed).getByRole('link', { name: 'Open in the 2025 report' })).toHaveAttribute(
    'href',
    '/filings/49?section=296&passage=3692',
  )

  // A risk only one report has links only to that report.
  const added = await findRisk('Artificial intelligence brings new risks.')
  expect(within(added).getByRole('link', { name: 'Open in the 2025 report' })).toHaveAttribute(
    'href',
    '/filings/49?section=296&passage=3700',
  )
  expect(within(added).queryByRole('link', { name: 'Open in the 2023 report' })).toBeNull()
})

test('unchanged risks stay out of the way until the reader asks for them', async () => {
  const user = userEvent.setup()
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare?older=57&newer=49')

  await findRisk('Fuel prices affect results.')
  expect(
    screen.queryByRole('listitem', { name: 'Labor disputes could disrupt operations.' }),
  ).toBeNull()
  expect(screen.getByRole('checkbox', { name: 'Added (1)' })).toBeChecked()
  expect(screen.getByRole('checkbox', { name: 'Removed (1)' })).toBeChecked()
  expect(screen.getByRole('checkbox', { name: 'Changed (1)' })).toBeChecked()
  expect(screen.getByRole('checkbox', { name: 'Minor edits (1)' })).not.toBeChecked()
  const unchanged = screen.getByRole('checkbox', { name: 'Unchanged (1)' })
  expect(unchanged).not.toBeChecked()

  await user.click(unchanged)
  const same = await findRisk('Labor disputes could disrupt operations.')
  expect(within(same).getByText('Unchanged')).toBeVisible()
  // The same words are printed once, with a way into either report.
  expect(within(same).getAllByText('Unions represent most employees.')).toHaveLength(1)
  expect(within(same).getByRole('link', { name: 'Open in the 2023 report' })).toHaveAttribute(
    'href',
    '/filings/57?section=567&passage=9020',
  )
  expect(within(same).getByRole('link', { name: 'Open in the 2025 report' })).toHaveAttribute(
    'href',
    '/filings/49?section=296&passage=3710',
  )

  await user.click(screen.getByRole('checkbox', { name: 'Changed (1)' }))
  expect(screen.queryByRole('listitem', { name: 'Fuel prices affect results.' })).toBeNull()
})

test('with every kind switched off, the page says nothing is selected', async () => {
  const user = userEvent.setup()
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare?older=57&newer=49')

  await findRisk('Fuel prices affect results.')
  for (const name of ['Added (1)', 'Removed (1)', 'Changed (1)']) {
    await user.click(screen.getByRole('checkbox', { name }))
  }
  expect(screen.getByText('No risks of the kinds ticked above.')).toBeVisible()
})

test('choosing the same report twice asks for two different years and sends nothing', async () => {
  const user = userEvent.setup()
  const api = mockApi({ 'GET /companies/UAL': UNITED })
  renderApp('/company/UAL/compare')

  await user.selectOptions(await screen.findByLabelText('Earlier report'), '2025 annual report')
  await user.click(screen.getByRole('button', { name: 'Compare' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Pick two different years.')
  expect(requestsMade(api).filter((request) => request.includes('/compare/'))).toEqual([])
})

test('a report that was never processed is named, with a link to open it, and nothing is sent', async () => {
  const user = userEvent.setup()
  const api = mockApi({ 'GET /companies/UAL': UNITED })
  renderApp('/company/UAL/compare')

  await user.selectOptions(
    await screen.findByLabelText('Earlier report'),
    '2024 annual report (not processed yet)',
  )
  await user.click(screen.getByRole('button', { name: 'Compare' }))

  const notice = await screen.findByRole('alert')
  expect(notice).toHaveTextContent(
    'The 2024 annual report has not been processed yet. Open it to process it, then come back and compare.',
  )
  expect(within(notice).getByRole('link', { name: 'Open it' })).toHaveAttribute(
    'href',
    '/filings/53',
  )
  expect(requestsMade(api).filter((request) => request.includes('/compare/'))).toEqual([])
})

test('when the API itself says a report is not processed, its message is shown and the choices stay', async () => {
  mockApi({
    'GET /companies/UAL': UNITED,
    [COMPARE_2023_2025]: () =>
      jsonResponse(
        {
          detail:
            'The annual report for 2023 has no separate Risk Factors section, so it cannot be compared.',
        },
        409,
      ),
  })
  renderApp('/company/UAL/compare?older=57&newer=49')

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'The annual report for 2023 has no separate Risk Factors section, so it cannot be compared.',
  )
  expect(screen.getByLabelText('Earlier report')).toBeEnabled()
  expect(screen.getByRole('button', { name: 'Compare' })).toBeEnabled()
})

test('a failed comparison can be tried again with the same two reports', async () => {
  const user = userEvent.setup()
  let attempts = 0
  mockApi({
    'GET /companies/UAL': UNITED,
    [COMPARE_2023_2025]: () => {
      attempts += 1
      if (attempts === 1) throw new TypeError('Failed to fetch')
      return jsonResponse(RISK_COMPARISON)
    },
  })
  renderApp('/company/UAL/compare?older=57&newer=49')

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Can’t reach the server. Check your connection and try again.',
  )

  await user.click(screen.getByRole('button', { name: 'Compare' }))
  expect(
    await screen.findByRole('heading', { name: 'Risk Factors: 2023 compared with 2025' }),
  ).toBeVisible()
  expect(screen.queryByRole('alert')).toBeNull()
})

test('two reports with the same Risk Factors say so, and can still show the unchanged risks', async () => {
  const user = userEvent.setup()
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: IDENTICAL_COMPARISON })
  renderApp('/company/UAL/compare?older=57&newer=49')

  expect(await screen.findByText('The Risk Factors are the same in both reports.')).toBeVisible()
  expect(
    screen.getByText('0 added · 0 removed · 0 changed · 0 minor edits · 1 unchanged'),
  ).toBeVisible()
  expect(
    screen.queryByRole('listitem', { name: 'Labor disputes could disrupt operations.' }),
  ).toBeNull()

  await user.click(screen.getByRole('checkbox', { name: 'Unchanged (1)' }))
  expect(await findRisk('Labor disputes could disrupt operations.')).toBeVisible()
})

test('while the comparison is on its way, the page says which years are being compared', async () => {
  let arrive: (response: Response) => void = () => {}
  const api = mockApi({
    'GET /companies/UAL': UNITED,
    [COMPARE_2023_2025]: () => new Promise<Response>((resolve) => (arrive = resolve)),
  })
  renderApp('/company/UAL/compare?older=57&newer=49')

  expect(await screen.findByText('Comparing the 2023 and 2025 reports…')).toBeVisible()
  expect(screen.getByText('Comparing the 2023 and 2025 reports…')).toHaveAttribute('role', 'status')

  // The sentence can be there a moment before the request is made, and only a request can be answered.
  await waitFor(() => expect(requestsMade(api)).toContain(COMPARE_2023_2025))
  arrive(jsonResponse(RISK_COMPARISON))
  expect(
    await screen.findByRole('heading', { name: 'Risk Factors: 2023 compared with 2025' }),
  ).toBeVisible()
  expect(screen.queryByText('Comparing the 2023 and 2025 reports…')).toBeNull()
})

/** A changed risk long enough to be cut short, whose only change comes near its end. */
function longComparison(): RiskComparison {
  const opening = 'Fuel is the largest cost. '.repeat(40) // about 1,000 characters
  return {
    ...RISK_COMPARISON,
    summary: { added: 0, removed: 0, changed: 1, minor: 0, unchanged: 0 },
    risks: [
      {
        ...CHANGED,
        older: { passage_id: 9001, section_id: 567, text: `${opening}Hedges may help.` },
        newer: { passage_id: 3692, section_id: 296, text: `${opening}Hedges will not help.` },
        changes: [
          { op: 'same', text: `${opening}Hedges ` },
          { op: 'removed', text: 'may ' },
          { op: 'added', text: 'will not ' },
          { op: 'same', text: 'help.' },
        ],
      },
    ],
  }
}

test('a long risk is cut short, says when changes lie beyond the cut, and opens in full on request', async () => {
  const user = userEvent.setup()
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: longComparison() })
  renderApp('/company/UAL/compare?older=57&newer=49')

  const risk = await findRisk('Fuel prices affect results.')
  const later = within(risk).getByRole('group', { name: '2025 report' })
  expect(later).not.toHaveTextContent('Hedges will not help.')
  expect(later.querySelector('ins')).toBeNull()
  expect(within(risk).getByText('More changes further down.')).toBeVisible()

  const toggle = within(risk).getByRole('button', { name: 'Show all' })
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await user.click(toggle)

  expect(later).toHaveTextContent('Hedges will not help.')
  expect(later.querySelector('ins')).toHaveTextContent('will not')
  expect(within(risk).queryByText('More changes further down.')).toBeNull()
  expect(within(risk).getByRole('button', { name: 'Show less' })).toHaveAttribute(
    'aria-expanded',
    'true',
  )
})

test('a short risk has nothing to expand', async () => {
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare?older=57&newer=49')

  const risk = await findRisk('Fuel prices affect results.')
  expect(within(risk).queryByRole('button', { name: 'Show all' })).toBeNull()
})

test('a company with a single annual report has nothing to compare', async () => {
  mockApi({ 'GET /companies/UAL': { ...UNITED, filings: UNITED.filings.slice(0, 2) } })
  renderApp('/company/UAL/compare')

  expect(
    await screen.findByText(
      'Comparing needs two annual reports, and the SEC lists fewer than two for this company.',
    ),
  ).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Compare' })).toBeNull()
})

test('an unknown ticker shows the API’s message', async () => {
  mockApi({
    'GET /companies/ZZZZ': () => jsonResponse({ detail: 'No company found for ticker ZZZZ.' }, 404),
  })
  renderApp('/company/ZZZZ/compare')

  expect(await screen.findByRole('alert')).toHaveTextContent('No company found for ticker ZZZZ.')
})

test('a heading that is the same on both sides is printed once, above them', async () => {
  const heading = 'Fuel prices affect results.'
  const comparison = {
    ...RISK_COMPARISON,
    risks: [
      {
        status: 'changed',
        heading,
        similarity: 0.9,
        older: { passage_id: 9001, section_id: 567, text: `${heading}\nFuel may cost more.` },
        newer: { passage_id: 3692, section_id: 296, text: `${heading}\nFuel will cost more.` },
        changes: [
          { op: 'same', text: `${heading}\nFuel ` },
          { op: 'removed', text: 'may ' },
          { op: 'added', text: 'will ' },
          { op: 'same', text: 'cost more.' },
        ],
        change_share: 0.4,
        words_added: 1,
        words_removed: 1,
      },
      {
        status: 'added',
        heading: 'A new risk.',
        similarity: 0,
        older: null,
        newer: { passage_id: 3700, section_id: 296, text: 'A new risk.\nIt is described here.' },
        changes: [],
        change_share: 1,
        words_added: 7,
        words_removed: 0,
      },
    ],
  }
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: comparison })
  renderApp('/company/UAL/compare?older=57&newer=49')

  const changed = await findRisk(heading)
  expect(within(changed).getAllByText(heading)).toHaveLength(1)
  expect(within(changed).getByRole('group', { name: '2023 report' })).toHaveTextContent(
    /^2023 reportFuel may cost more\./,
  )
  const added = await findRisk('A new risk.')
  expect(within(added).getAllByText('A new risk.')).toHaveLength(1)
  expect(within(added).getByRole('group', { name: '2025 report' })).toHaveTextContent(
    'It is described here.',
  )
})

test('two risks that start in the same passages are both listed, each once', async () => {
  const sides = {
    older: { passage_id: 9020, section_id: 567, text: 'Same words.' },
    newer: { passage_id: 3710, section_id: 296, text: 'Same words.' },
    change_share: 0,
    words_added: 0,
    words_removed: 0,
  }
  const comparison = {
    ...IDENTICAL_COMPARISON,
    summary: { added: 0, removed: 0, changed: 0, minor: 0, unchanged: 2 },
    risks: [
      { status: 'unchanged', heading: 'First short risk.', similarity: 1, ...sides, changes: [] },
      { status: 'unchanged', heading: 'Second short risk.', similarity: 1, ...sides, changes: [] },
    ],
  }
  const complaints = vi.spyOn(console, 'error').mockImplementation(() => {})
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: comparison })
  renderApp('/company/UAL/compare?older=57&newer=49')

  await userEvent.click(await screen.findByRole('checkbox', { name: 'Unchanged (2)' }))

  expect(await findRisk('First short risk.')).toBeInTheDocument()
  expect(await findRisk('Second short risk.')).toBeInTheDocument()
  // React complains on the console when two rows of a list have the same key.
  expect(complaints).not.toHaveBeenCalled()
  complaints.mockRestore()
})

test('sections in which no risks could be told apart are not called the same', async () => {
  const comparison = {
    ...IDENTICAL_COMPARISON,
    summary: { added: 0, removed: 0, changed: 0, minor: 0, unchanged: 0 },
    risks: [],
  }
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: comparison })
  renderApp('/company/UAL/compare?older=57&newer=49')

  expect(await screen.findByText('No risks were found in these two sections.')).toBeInTheDocument()
  expect(
    screen.queryByText('The Risk Factors are the same in both reports.'),
  ).not.toBeInTheDocument()
})

test('the risks are listed in the order the API sends them, biggest change first', async () => {
  const user = userEvent.setup()
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare?older=57&newer=49')

  const names = () =>
    screen.getAllByRole('heading', { level: 3 }).map((heading) => heading.textContent)
  await findRisk(CHANGED.heading)
  // Sorting by kind or by heading would put the added risk first. The API's order stands.
  expect(names()).toEqual([REMOVED.heading, ADDED.heading, CHANGED.heading])
  expect(
    screen.getByText(
      'Biggest changes first. Minor edits are small wording changes: under 5% of a risk’s text and at most 40 words.',
    ),
  ).toBeVisible()

  await user.click(screen.getByRole('checkbox', { name: 'Minor edits (1)' }))
  await user.click(screen.getByRole('checkbox', { name: 'Unchanged (1)' }))
  expect(names()).toEqual(RISK_COMPARISON.risks.map((risk) => risk.heading))
})

test('minor edits stay out of the way until asked for, then show what changed like any changed risk', async () => {
  const user = userEvent.setup()
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare?older=57&newer=49')

  await findRisk(CHANGED.heading)
  expect(screen.queryByRole('listitem', { name: MINOR.heading })).toBeNull()
  const boxes = within(screen.getByRole('group', { name: 'Show' })).getAllByRole('checkbox')
  expect(boxes.map((box) => box.closest('label')?.textContent?.trim())).toEqual([
    'Added (1)',
    'Removed (1)',
    'Changed (1)',
    'Minor edits (1)',
    'Unchanged (1)',
  ])
  const filter = screen.getByRole('checkbox', { name: 'Minor edits (1)' })
  expect(filter).not.toBeChecked()

  await user.click(filter)
  const minor = await findRisk(MINOR.heading)
  expect(within(minor).getByText('Minor edit')).toBeVisible()
  const earlier = within(minor).getByRole('group', { name: '2023 report' })
  const later = within(minor).getByRole('group', { name: '2025 report' })
  expect(earlier).toHaveTextContent('Storms may delay many flights.')
  expect(earlier.querySelector('del')).toHaveTextContent('many')
  expect(later).toHaveTextContent('Storms may delay flights.')
  expect(later.querySelector('del')).toBeNull()
  expect(within(minor).getByRole('link', { name: 'Open in the 2025 report' })).toHaveAttribute(
    'href',
    '/filings/49?section=296&passage=3720',
  )
})

test('a minor edit that adds words marks them on the later side', async () => {
  const comparison: RiskComparison = {
    ...RISK_COMPARISON,
    summary: { added: 0, removed: 0, changed: 0, minor: 1, unchanged: 0 },
    risks: [{ ...CHANGED, status: 'minor', change_share: 0.02 }],
  }
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: comparison })
  renderApp('/company/UAL/compare?older=57&newer=49')

  await userEvent.click(await screen.findByRole('checkbox', { name: 'Minor edits (1)' }))
  const minor = await findRisk(CHANGED.heading)
  expect(
    within(minor).getByRole('group', { name: '2025 report' }).querySelector('ins'),
  ).toHaveTextContent('will')
  // A difference this small is still a difference: the reports are not called the same.
  expect(
    screen.getByText('0 added · 0 removed · 0 changed · 1 minor edit · 0 unchanged'),
  ).toBeVisible()
  expect(screen.queryByText('The Risk Factors are the same in both reports.')).toBeNull()
})

test('each risk says in words how much of it changed', async () => {
  const user = userEvent.setup()
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare?older=57&newer=49')

  expect(await findRisk(CHANGED.heading)).toHaveTextContent(
    'About 33% of the wording changed: 1 word added, 1 removed.',
  )
  expect(await findRisk(ADDED.heading)).toHaveTextContent('New in the 2025 report: 7 words.')
  expect(await findRisk(REMOVED.heading)).toHaveTextContent(
    'Dropped after the 2023 report: 5 words.',
  )

  await user.click(screen.getByRole('checkbox', { name: 'Minor edits (1)' }))
  await user.click(screen.getByRole('checkbox', { name: 'Unchanged (1)' }))
  // A count of nought is left out, and a share that rounds to nothing is not called 0%.
  expect(await findRisk(MINOR.heading)).toHaveTextContent(
    'Less than 1% of the wording changed: 1 word removed.',
  )
  const same = await findRisk(UNCHANGED.heading)
  expect(same.querySelector('.risk__size')).toBeNull()
  expect(same).not.toHaveTextContent('wording changed')
})

test('the size of a change counts words in the plural, and leaves out a side with none', async () => {
  const sized = (heading: string, share: number, added: number, removed: number) => ({
    ...CHANGED,
    heading,
    change_share: share,
    words_added: added,
    words_removed: removed,
  })
  const comparison: RiskComparison = {
    ...RISK_COMPARISON,
    summary: { added: 1, removed: 1, changed: 3, minor: 0, unchanged: 0 },
    risks: [
      { ...ADDED, heading: 'One word new.', words_added: 1 },
      { ...REMOVED, heading: 'One word gone.', words_removed: 1 },
      sized('Rewritten.', 0.516, 354, 185),
      sized('Only cut.', 0.2, 0, 46),
      sized('Only grown.', 0.074, 12, 0),
    ],
  }
  mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: comparison })
  renderApp('/company/UAL/compare?older=57&newer=49')

  expect(await findRisk('Rewritten.')).toHaveTextContent(
    'About 52% of the wording changed: 354 words added, 185 removed.',
  )
  expect(await findRisk('Only cut.')).toHaveTextContent(
    'About 20% of the wording changed: 46 words removed.',
  )
  expect(await findRisk('Only grown.')).toHaveTextContent(
    'About 7% of the wording changed: 12 words added.',
  )
  expect(await findRisk('One word new.')).toHaveTextContent('New in the 2025 report: 1 word.')
  expect(await findRisk('One word gone.')).toHaveTextContent(
    'Dropped after the 2023 report: 1 word.',
  )
})

test('a comparison of another company’s reports is not shown under this company’s name', async () => {
  // The address can hold any two ids; the API compares them without knowing the page's company.
  const other: RiskComparison = {
    ...RISK_COMPARISON,
    company_name: 'Delta Air Lines, Inc.',
    company_tickers: ['DAL'],
  }
  mockApi({ 'GET /companies/UAL': UNITED, 'GET /compare/risk-factors?older=901&newer=902': other })
  renderApp('/company/UAL/compare?older=901&newer=902')

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Those two reports are not United Airlines Holdings, Inc.’s. Pick two years from the lists.',
  )
  expect(screen.queryByRole('heading', { level: 2 })).toBeNull()
})

test('a company reached by a ticker written with a dot still gets its comparison', async () => {
  // The address says BRK.B; the SEC, and so the API, writes the same ticker BRK-B.
  const berkshire = { ...UNITED, name: 'Berkshire Hathaway Inc.', tickers: ['BRK-A', 'BRK-B'] }
  const comparison: RiskComparison = {
    ...RISK_COMPARISON,
    company_name: 'Berkshire Hathaway Inc.',
    company_tickers: ['BRK-A', 'BRK-B'],
  }
  mockApi({ 'GET /companies/BRK.B': berkshire, [COMPARE_2023_2025]: comparison })
  renderApp('/company/BRK.B/compare?older=57&newer=49')

  expect(
    await screen.findByRole('heading', { name: 'Risk Factors: 2023 compared with 2025' }),
  ).toBeVisible()
  expect(screen.queryByRole('alert')).toBeNull()
})

const COMPARE_2024_2025 = 'GET /compare/risk-factors?older=53&newer=49'

/** United once its 2024 report has been processed as well. */
const UNITED_PROCESSED: Company = {
  ...UNITED,
  filings: UNITED.filings.map((filing) => ({ ...filing, status: 'ready' as const })),
}

test('a report processed in another tab is compared when Compare is pressed, without a reload', async () => {
  const user = userEvent.setup()
  let united: () => Response | Promise<Response> = () => jsonResponse(UNITED)
  const api = mockApi({
    'GET /companies/UAL': () => united(),
    [COMPARE_2024_2025]: RISK_COMPARISON,
  })
  renderApp('/company/UAL/compare?older=53&newer=49')
  const made = (request: string) => requestsMade(api).filter((one) => one === request)

  // Opening the address only names what is missing.
  expect(await screen.findByRole('link', { name: 'Open it' })).toBeVisible()
  expect(made('GET /companies/UAL')).toHaveLength(1)
  expect(made(COMPARE_2024_2025)).toHaveLength(0)

  let arrive: (response: Response) => void = () => {}
  united = () => new Promise<Response>((resolve) => (arrive = resolve))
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
  const earlier = screen.getByLabelText('Earlier report')
  expect(earlier).toHaveDisplayValue('2024 annual report (not processed yet)')

  arrive(jsonResponse(UNITED_PROCESSED))
  expect(await screen.findByRole('heading', { level: 2 })).toBeVisible()
  expect(earlier).toHaveDisplayValue('2024 annual report')
  expect(screen.queryByRole('alert')).toBeNull()
  expect(made(COMPARE_2024_2025)).toHaveLength(1)

  // Now that both are known to be ready, nothing needs finding out again.
  await user.click(button)
  await waitFor(() => expect(made(COMPARE_2024_2025)).toHaveLength(2))
  expect(made('GET /companies/UAL')).toHaveLength(2)
})

test('a report that is still not processed is named again, and each press of Compare asks again', async () => {
  const user = userEvent.setup()
  const api = mockApi({ 'GET /companies/UAL': UNITED })
  renderApp('/company/UAL/compare?older=53&newer=49')
  await screen.findByRole('alert')

  for (const lookups of [2, 3]) {
    await user.click(screen.getByRole('button', { name: 'Compare' }))
    await waitFor(() =>
      expect(requestsMade(api).filter((request) => request === 'GET /companies/UAL')).toHaveLength(
        lookups,
      ),
    )
    const notice = await screen.findByRole('alert')
    expect(notice).toHaveTextContent('The 2024 annual report has not been processed yet.')
    expect(within(notice).getByRole('link', { name: 'Open it' })).toBeVisible()
  }
  expect(requestsMade(api).filter((request) => request.includes('/compare/'))).toEqual([])
})

test('when finding out whether a report is ready fails, the page says so and can be asked again', async () => {
  const user = userEvent.setup()
  let united = () => jsonResponse(UNITED)
  mockApi({ 'GET /companies/UAL': () => united(), [COMPARE_2024_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare?older=53&newer=49')
  await screen.findByRole('alert')

  united = () => jsonResponse({ detail: 'The database is not answering.' }, 503)
  await user.click(screen.getByRole('button', { name: 'Compare' }))
  await waitFor(() =>
    expect(screen.getByRole('alert')).toHaveTextContent('The database is not answering.'),
  )
  expect(screen.getByLabelText('Earlier report')).toHaveDisplayValue(
    '2024 annual report (not processed yet)',
  )

  united = () => jsonResponse(UNITED_PROCESSED)
  await user.click(screen.getByRole('button', { name: 'Compare' }))
  expect(await screen.findByRole('heading', { level: 2 })).toBeVisible()
  expect(screen.queryByRole('alert')).toBeNull()
})

test('what is found out about one choice is not shown under a newer one', async () => {
  const user = userEvent.setup()
  let arrive: (response: Response) => void = () => {}
  let united: () => Response | Promise<Response> = () => jsonResponse(UNITED)
  const api = mockApi({
    'GET /companies/UAL': () => united(),
    [COMPARE_2023_2025]: RISK_COMPARISON,
  })
  renderApp('/company/UAL/compare?older=53&newer=49')
  await screen.findByRole('alert')
  united = () => new Promise<Response>((resolve) => (arrive = resolve))
  await user.click(screen.getByRole('button', { name: 'Compare' }))
  await screen.findByText('Checking whether the text is ready…')

  await user.selectOptions(screen.getByLabelText('Earlier report'), '2023 annual report')
  await user.click(screen.getByRole('button', { name: 'Compare' }))
  // Two ready reports are compared at once, whatever the page is still waiting for.
  expect(await screen.findByRole('heading', { level: 2 })).toBeVisible()
  expect(screen.queryByText('Checking whether the text is ready…')).toBeNull()

  arrive(jsonResponse(UNITED_PROCESSED))
  await new Promise((resolve) => setTimeout(resolve, 50)) // long enough for the page to hear it
  expect(screen.getByRole('heading', { level: 2 })).toBeVisible()
  expect(screen.queryByRole('alert')).toBeNull()
  expect(requestsMade(api).filter((request) => request.includes('/compare/'))).toEqual([
    COMPARE_2023_2025,
  ])
  expect(requestsMade(api).filter((request) => request === 'GET /companies/UAL')).toHaveLength(2)
})

test('leaving an unprocessed report for a ready one does not look the company up again', async () => {
  const user = userEvent.setup()
  const api = mockApi({ 'GET /companies/UAL': UNITED, [COMPARE_2023_2025]: RISK_COMPARISON })
  renderApp('/company/UAL/compare?older=53&newer=49')
  await screen.findByRole('alert')

  await user.selectOptions(screen.getByLabelText('Earlier report'), '2023 annual report')
  await user.click(screen.getByRole('button', { name: 'Compare' }))

  expect(await screen.findByRole('heading', { level: 2 })).toBeVisible()
  expect(requestsMade(api).filter((request) => request === 'GET /companies/UAL')).toHaveLength(1)
})
