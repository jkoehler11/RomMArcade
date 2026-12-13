/**
 * Happy DOM is enough for these tests: they exercise pure helpers and, when a
 * component test needs it, a mounted tree without a real layout engine.
 */
import { afterEach } from 'vitest'
import { enableAutoUnmount } from '@vue/test-utils'

// Every wrapper is unmounted after every test, globally (#363).  Three red runs
// in a row came from components a spec never unmounted: a timer fires after the
// environment is torn down and `window` is gone by then.  Fixing them one timer
// at a time found the 20 s clock, then seven focus timeouts, then the boot
// clock; this is the part that does not depend on remembering.
enableAutoUnmount(afterEach)

afterEach(() => {
  document.body.innerHTML = ''
})
