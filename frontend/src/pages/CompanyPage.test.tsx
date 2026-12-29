import { screen, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import { APPLE, UNITED } from '../test/data'
import { jsonResponse, mockApi, renderApp } from '../test/helpers'

test('shows the company and its reports, newest first, each linking to its reader', async () => {
  mockApi({ 'GET /companies/AAPL': APPLE })
  renderApp('/company/AAPL')

  expect(screen.getByText('Looking up AAPL…')).toBeInTheDocument()
  expect(await screen.findByRole('heading', { name: 'Apple Inc.' })).toBeInTheDocument()

  const [quarterly, annual] = screen.getAllByRole('listitem')
  expect(within(quarterly).getByRole('link')).toHaveAttribute('href', '/filings/8')
  expect(within(quarterly).getByText('Quarterly report (10-Q)')).toBeInTheDocument()
  expect(within(quarterly).getByText('Quarter ended December 28, 2024')).toBeInTheDocument()
  expect(within(quarterly).getByText('Filed January 31, 2025')).toBeInTheDocument()

  expect(within(annual).getByRole('link')).toHaveAttribute('href', '/filings/7')
  expect(within(annual).getByText('Annual report (10-K)')).toBeInTheDocument()
  expect(within(annual).getByText('Ready to read')).toBeInTheDocument()
})

test('an unknown ticker shows the API’s message and a way to search again', async () => {
  mockApi({
    'GET /companies/ZZZZ': () =>
      jsonResponse({ detail: 'No company found for ticker ZZZZ.' }, 404),
  })
  renderApp('/company/ZZZZ')

  expect(await screen.findByText('No company found for ticker ZZZZ.')).toBeInTheDocument()
  expect(screen.getByLabelText('Ticker')).toBeInTheDocument()
})

test('a company with no annual or quarterly reports says so', async () => {
  mockApi({ 'GET /companies/AAPL': { ...APPLE, filings: [] } })
  renderApp('/company/AAPL')

  expect(
    await screen.findByText('The SEC lists no recent annual or quarterly reports for this company.'),
  ).toBeInTheDocument()
})

test('a server that cannot be reached is reported plainly', async () => {
  mockApi({
    'GET /companies/AAPL': () => {
      throw new TypeError('Failed to fetch')
    },
  })
  renderApp('/company/AAPL')

  expect(
    await screen.findByText('Can’t reach the server. Check your connection and try again.'),
  ).toBeInTheDocument()
})

test('a company with two or more annual reports offers to compare their Risk Factors', async () => {
  mockApi({ 'GET /companies/UAL': UNITED })
  renderApp('/company/UAL')

  expect(
    await screen.findByRole('link', { name: 'Compare Risk Factors between years' }),
  ).toHaveAttribute('href', '/company/UAL/compare')
})

test('a company with fewer than two annual reports has nothing to compare', async () => {
  mockApi({ 'GET /companies/AAPL': APPLE })
  renderApp('/company/AAPL')

  await screen.findByRole('heading', { name: 'Apple Inc.' })
  expect(screen.queryByRole('link', { name: 'Compare Risk Factors between years' })).toBeNull()
})

test('a company with an annual report offers to compare it with another company', async () => {
  mockApi({ 'GET /companies/AAPL': APPLE })
  renderApp('/company/AAPL')

  expect(
    await screen.findByRole('link', { name: 'Compare Risk Factors with another company' }),
  ).toHaveAttribute('href', '/company/AAPL/compare-companies')
})

test('a company with only quarterly reports has nothing to compare with another company', async () => {
  mockApi({ 'GET /companies/AAPL': { ...APPLE, filings: [APPLE.filings[0]] } })
  renderApp('/company/AAPL')

  await screen.findByRole('heading', { name: 'Apple Inc.' })
  expect(
    screen.queryByRole('link', { name: 'Compare Risk Factors with another company' }),
  ).toBeNull()
})
