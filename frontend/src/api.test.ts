import { expect, test, vi } from 'vitest'
import { askFiling, getCompany, getHealth, getSection, searchFiling, startIngest } from './api'
import { jsonResponse, mockApi, requestsMade } from './test/helpers'

test('getHealth requests /health on the API and returns the parsed body', async () => {
  const fetchMock = mockApi({})

  const health = await getHealth()

  expect(fetchMock).toHaveBeenCalledWith('http://api.test/health', undefined)
  expect(health).toEqual({ status: 'ok', database: 'ok' })
})

test('a failed request throws an ApiError with the status and the message the API sent', async () => {
  mockApi({
    'GET /companies/ZZZZ': () => jsonResponse({ detail: 'No company found for ticker ZZZZ.' }, 404),
  })

  await expect(getCompany('ZZZZ')).rejects.toMatchObject({
    name: 'ApiError',
    status: 404,
    message: 'No company found for ticker ZZZZ.',
  })
})

test('a failed request without an API message still explains what happened', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('oops', { status: 500 })))

  await expect(getHealth()).rejects.toMatchObject({
    status: 500,
    message: 'The server returned an error (500).',
  })
})

test('a ticker is encoded before it is put in the URL', async () => {
  const fetchMock = mockApi({})

  await getCompany('a/b').catch(() => {})

  expect(requestsMade(fetchMock)).toEqual(['GET /companies/a%2Fb'])
})

test('startIngest sends a POST, and getSection asks for one section of one filing', async () => {
  const fetchMock = mockApi({
    'POST /filings/7/ingest': { id: 7, status: 'ingesting' },
    'GET /filings/7/sections/12': { id: 12, item: 'Item 1', title: 'Business', passages: [] },
  })

  await startIngest(7)
  await getSection(7, 12)

  expect(requestsMade(fetchMock)).toEqual(['POST /filings/7/ingest', 'GET /filings/7/sections/12'])
})

test('searchFiling sends the question, encoded, to the filing it is about', async () => {
  const fetchMock = mockApi({})

  await searchFiling(7, 'What are the risks & costs?').catch(() => {})

  expect(requestsMade(fetchMock)).toEqual([
    'GET /filings/7/search?q=What%20are%20the%20risks%20%26%20costs%3F',
  ])
})

test('askFiling posts the question as JSON to the filing it is about', async () => {
  const fetchMock = mockApi({})

  await askFiling(7, 'What are the risks & costs?', null).catch(() => {})

  // A question can be long and is the reader's own words, so it travels in
  // the body, where it is neither logged with the address nor cut short.
  const [url, init] = fetchMock.mock.calls[0]
  expect(url).toBe('http://api.test/filings/7/ask')
  expect(init?.method).toBe('POST')
  expect(new Headers(init?.headers).get('Content-Type')).toBe('application/json')
  expect(JSON.parse(String(init?.body))).toEqual({ question: 'What are the risks & costs?' })
})
