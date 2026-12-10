import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'
import { APPLE } from '../test/data'
import { mockApi, renderApp, requestsMade } from '../test/helpers'

test('searching for a ticker opens that company’s page', async () => {
  const fetchMock = mockApi({ 'GET /companies/AAPL': APPLE })
  renderApp('/')

  await userEvent.type(screen.getByLabelText('Ticker'), ' aapl ')
  await userEvent.click(screen.getByRole('button', { name: 'Find filings' }))

  expect(await screen.findByRole('heading', { name: 'Apple Inc.' })).toBeInTheDocument()
  expect(requestsMade(fetchMock)).toContain('GET /companies/AAPL')
})

test('pressing Enter searches too', async () => {
  mockApi({ 'GET /companies/AAPL': APPLE })
  renderApp('/')

  await userEvent.type(screen.getByLabelText('Ticker'), 'AAPL{Enter}')

  expect(await screen.findByRole('heading', { name: 'Apple Inc.' })).toBeInTheDocument()
})

test('searching with nothing typed does nothing', async () => {
  const fetchMock = mockApi({})
  renderApp('/')

  await userEvent.click(screen.getByRole('button', { name: 'Find filings' }))

  expect(screen.getByLabelText('Ticker')).toBeInTheDocument() // still on the home page
  expect(requestsMade(fetchMock)).toEqual(['GET /health'])
})

test('something that cannot be a ticker is explained instead of being looked up', async () => {
  const fetchMock = mockApi({})
  renderApp('/')

  await userEvent.type(screen.getByLabelText('Ticker'), 'apple inc{Enter}')

  expect(screen.getByRole('alert')).toHaveTextContent(
    'A ticker is 1 to 10 letters or digits, such as AAPL or BRK.B.',
  )
  expect(requestsMade(fetchMock)).toEqual(['GET /health'])
})

test('an example ticker is one click away', async () => {
  mockApi({ 'GET /companies/AAPL': APPLE })
  renderApp('/')

  await userEvent.click(screen.getByRole('link', { name: 'AAPL' }))

  expect(await screen.findByRole('heading', { name: 'Apple Inc.' })).toBeInTheDocument()
})

test('an address that does not exist says so and offers a way back', async () => {
  mockApi({})
  renderApp('/no/such/page')

  expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Search for a company' })).toHaveAttribute('href', '/')
})
