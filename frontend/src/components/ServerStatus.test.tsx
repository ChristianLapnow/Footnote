import { render, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import { jsonResponse } from '../test/helpers'
import { ServerStatus } from './ServerStatus'

test('says the server is waking until the health check answers', async () => {
  let answer: (response: Response) => void = () => {}
  const pending = new Promise<Response>((resolve) => {
    answer = resolve
  })
  vi.stubGlobal('fetch', vi.fn().mockReturnValue(pending))

  render(<ServerStatus />)
  expect(screen.getByText('Waking the server…')).toBeInTheDocument()

  answer(jsonResponse({ status: 'ok', database: 'ok' }))
  expect(await screen.findByText('Server ready')).toBeInTheDocument()
})

test('says the server cannot be reached when the health check fails', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))

  render(<ServerStatus />)

  expect(await screen.findByText('Can’t reach the server. Reload to try again.')).toBeInTheDocument()
})
