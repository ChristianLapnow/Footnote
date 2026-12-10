import { expect, test, vi } from 'vitest'
import { getHealth } from './api'
import { jsonResponse } from './test/helpers'

test('getHealth requests /health on the API and returns the parsed body', async () => {
  const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ status: 'ok', database: 'ok' }))
  vi.stubGlobal('fetch', fetchMock)

  const health = await getHealth()

  expect(fetchMock).toHaveBeenCalledWith('http://api.test/health', undefined)
  expect(health).toEqual({ status: 'ok', database: 'ok' })
})

test('a failed request throws an ApiError with the status and the message the API sent', async () => {
  const notFound = jsonResponse({ detail: 'No company found for ticker ZZZZ.' }, 404)
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(notFound))

  await expect(getHealth()).rejects.toMatchObject({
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
