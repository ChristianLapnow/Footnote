import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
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
