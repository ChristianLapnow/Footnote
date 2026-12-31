// The built page carries a content security policy: a list of what the browser may
// load and run. These tests build the app with the real vite.config.ts.

import { build, createServer } from 'vite'
import { beforeAll, expect, test, vi } from 'vitest'

// `envDir: false`: a local .env file must not change what these tests see.
const CONFIG = { configFile: './vite.config.ts', envDir: false, logLevel: 'silent' } as const

/** Every text file of the production build, by name. */
async function buildApp(): Promise<Map<string, string>> {
  const result = await build({ ...CONFIG, mode: 'production', build: { write: false } })
  if (!('output' in result)) throw new Error('Expected one build.')
  return new Map(
    result.output.map((file) => [
      file.fileName,
      file.type === 'chunk' ? file.code : String(file.source),
    ]),
  )
}

function parse(html: string): Document {
  return new DOMParser().parseFromString(html, 'text/html')
}

function policyOf(page: Document): string | null | undefined {
  return page
    .querySelector('meta[http-equiv="Content-Security-Policy"]')
    ?.getAttribute('content')
}

let files: Map<string, string>
let page: Document

beforeAll(async () => {
  // Only the origin belongs in the policy, so the address here has more than that.
  vi.stubEnv('VITE_API_URL', 'https://api.example/some/path')
  files = await buildApp()
  page = parse(files.get('index.html') ?? '')
  vi.unstubAllEnvs()
}, 60_000)

test('the built page allows only its own files, and requests only to the API', () => {
  expect(policyOf(page)?.split('; ')).toEqual([
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "font-src 'self'",
    "img-src 'self'",
    'connect-src https://api.example',
    "base-uri 'none'",
    "form-action 'none'",
  ])
})

test('the policy comes before everything it is meant to cover', () => {
  const first = page.head.firstElementChild
  expect(first?.getAttribute('http-equiv')).toBe('Content-Security-Policy')
})

test('nothing in the build needs what the policy forbids', () => {
  const scripts = [...page.querySelectorAll('script')]
  expect(scripts.map((script) => [script.textContent, script.getAttribute('src')])).toEqual([
    ['', expect.stringMatching(/^\/assets\/.+\.js$/)],
  ])
  const links = [...page.querySelectorAll('link')].map((link) => link.getAttribute('href'))
  expect(links).toEqual(['/favicon.svg', expect.stringMatching(/^\/assets\/.+\.css$/)])
  expect(page.querySelectorAll('style, [style]')).toHaveLength(0)

  // Vite writes small files into the stylesheet as data: addresses. If a font ever
  // gets that small, the live page would lose it without a word.
  const styles = [...files].filter(([name]) => name.endsWith('.css')).map(([, text]) => text)
  expect(styles).toHaveLength(1)
  const addresses = [...styles[0].matchAll(/url\(([^)]*)\)/g)].map(([, address]) => address)
  expect(addresses.length).toBeGreaterThan(0)
  expect(addresses.filter((address) => !address.startsWith('/assets/'))).toEqual([])
})

test('without an address for the API, the policy allows the one the page falls back to', async () => {
  vi.stubEnv('VITE_API_URL', undefined)
  const built = await buildApp()
  vi.unstubAllEnvs()

  expect(policyOf(parse(built.get('index.html') ?? ''))).toContain(
    'connect-src http://localhost:8000;',
  )
}, 60_000)

test('the dev page has no policy: the dev server puts scripts of its own into it', async () => {
  const server = await createServer({ ...CONFIG, server: { middlewareMode: true } })
  const html = await server.transformIndexHtml('/', '<html><head></head><body></body></html>')
  await server.close()

  expect(html).toContain('/@vite/client') // it is the dev page
  expect(policyOf(parse(html))).toBeUndefined()
})
