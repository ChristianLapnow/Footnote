import { screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import { jsonResponse, renderAt } from '../test/helpers'
import { Layout } from './Layout'

// The frame of the page makes the health check, so these tests render the frame.

test('says the server is waking until the health check answers', async () => {
  let answer: (response: Response) => void = () => {}
  const pending = new Promise<Response>((resolve) => {
    answer = resolve
  })
  vi.stubGlobal('fetch', vi.fn().mockReturnValue(pending))

  renderAt('/', <Layout />)
  expect(screen.getByText('Waking the server…')).toBeInTheDocument()

  answer(jsonResponse({ status: 'ok', database: 'ok' }))
  expect(await screen.findByText('Server ready')).toBeInTheDocument()
})

test('says the server cannot be reached when the health check fails', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))

  renderAt('/', <Layout />)

  expect(await screen.findByText('Can’t reach the server. Reload to try again.')).toBeInTheDocument()
})
