import { expect, test, vi } from 'vitest'
import { getCompany, getHealth, getSection, startIngest } from './api'
import { jsonResponse, mockApi, requestsMade } from './test/helpers'

test('getHealth requests /health on the API and returns the parsed body', async () => {
  const fetchMock = mockApi({})

  const health = await getHealth()

  expect(fetchMock).toHaveBeenCalledWith('http://api.test/health', undefined)
  expect(health).toEqual({ status: 'ok', database: 'ok' })
})

test('a failed request throws an ApiError with the status and the message the API sent', async () => {
  mockApi({
    'GET /companies/ZZZZ': () =>
      jsonResponse({ detail: 'No company found for ticker ZZZZ.' }, 404),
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
