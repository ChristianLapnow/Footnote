// Runs before every test file.
import '@testing-library/jest-dom/vitest' // adds matchers such as toBeInTheDocument()
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'

afterEach(() => {
  cleanup() // remove whatever the test rendered
  vi.unstubAllGlobals() // restore the real fetch
})
