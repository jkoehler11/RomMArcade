/**
 * Happy DOM is enough for these tests: they exercise pure helpers and, when a
 * component test needs it, a mounted tree without a real layout engine.
 */
import { afterEach } from 'vitest'

afterEach(() => {
  document.body.innerHTML = ''
})
