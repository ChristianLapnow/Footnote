import react from '@vitejs/plugin-react'
import type { Plugin } from 'vite'
import { defineConfig } from 'vitest/config'

/**
 * Puts a content security policy into the built page: a list of what the
 * browser may load and run there. The page keeps the token of whoever is signed
 * in, and a script that somebody managed to slip into it could steal that. With
 * this list the browser runs only the site's own script file, and sends
 * requests only to the API.
 *
 * It is a <meta> tag because the host of the static files sends no headers of
 * our choice. The dev server gets none: Vite puts scripts of its own into the page.
 */
function contentSecurityPolicy(): Plugin {
  let api: string
  return {
    name: 'content-security-policy',
    apply: 'build',
    configResolved(config) {
      // The same address, with the same fallback, as in src/api.ts.
      api = new URL(config.env.VITE_API_URL ?? 'http://localhost:8000').origin
    },
    transformIndexHtml() {
      const policy = [
        "default-src 'none'", // whatever is not named below is refused
        "script-src 'self'",
        "style-src 'self'",
        "font-src 'self'",
        "img-src 'self'",
        `connect-src ${api}`,
        "base-uri 'none'",
        "form-action 'none'", // the forms here are sent by the script, never by the browser
      ].join('; ')
      // First in <head>: a policy covers only what comes after it.
      return [
        {
          tag: 'meta',
          attrs: { 'http-equiv': 'Content-Security-Policy', content: policy },
          injectTo: 'head-prepend',
        },
      ]
    },
  }
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), contentSecurityPolicy()],
  server: {
    // Listen on all interfaces so the dev server is reachable from outside its Docker container.
    host: true,
    port: 5173,
    // Inside Docker on Windows the container is not told when a file changes,
    // so docker compose asks Vite to check for changes on a timer instead.
    watch: { usePolling: process.env.VITE_USE_POLLING === 'true' },
  },
  test: {
    // jsdom gives the tests a fake browser page to render components into.
    environment: 'jsdom',
    setupFiles: './src/test/setup.ts',
    // Tests always see the same API address, whatever is in a local .env file.
    env: { VITE_API_URL: 'http://api.test' },
  },
})
