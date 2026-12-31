import { act, render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { MemoryRouter, type InitialEntry } from 'react-router'
import { vi } from 'vitest'
import { AppRoutes } from '../App'

/** Build the kind of Response the API sends, for tests that replace fetch. */
export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

/** The empty answer the API gives when there is nothing to say but "done". */
export function noContent(): Response {
  return new Response(null, { status: 204 })
}

/** What a test route answers with: a JSON body, or a function for anything else (a late answer, say). */
type Answer = object | (() => Response | Promise<Response>)

/**
 * Replace fetch with a fake API. Routes are written as "METHOD /path":
 *
 *   mockApi({ 'GET /companies/AAPL': { name: 'Apple Inc.', ... } })
 *
 * Returns the mock so a test can check which requests were made.
 */
export function mockApi(routes: Record<string, Answer>) {
  const allRoutes: Record<string, Answer> = {
    'GET /health': { status: 'ok', database: 'ok' }, // every page checks this on load
    ...routes,
  }
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url.replace('http://api.test', '')}`
    const answer = allRoutes[key]
    if (answer === undefined) {
      return jsonResponse({ detail: `The test has no route for ${key}` }, 500)
    }
    return typeof answer === 'function' ? answer() : jsonResponse(answer)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

/** A route whose answers come when the test says so. The oldest request is answered first. */
export function slowly() {
  const waiting: ((response: Response) => void)[] = []
  return {
    route: () => new Promise<Response>((resolve) => waiting.push(resolve)),
    answer: (response: Response) => act(async () => waiting.shift()!(response)),
  }
}

/** The requests a fake API received, as "METHOD /path" strings. */
export function requestsMade(fetchMock: ReturnType<typeof mockApi>): string[] {
  return fetchMock.mock.calls.map(
    ([url, init]) => `${init?.method ?? 'GET'} ${url.replace('http://api.test', '')}`,
  )
}

/** Render the whole app as if the browser were at `path`, which can carry router state too. */
export function renderApp(path: InitialEntry) {
  return renderAt(path, <AppRoutes />)
}

/** Render any element inside a router that starts at `path`. */
export function renderAt(path: InitialEntry, element: ReactElement) {
  return render(<MemoryRouter initialEntries={[path]}>{element}</MemoryRouter>)
}
