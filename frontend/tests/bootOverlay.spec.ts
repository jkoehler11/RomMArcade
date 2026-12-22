/**
 * The boot overlay is hidden once the app is up, but it stays in the page, and
 * WebKitGTK redraws the window for a hidden animation too: 250% of a Pi 4's
 * processor for as long as the app was open (#112).
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

describe('the boot overlay', () => {
  it('stops its bar when it is done', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/assets/arcade.css'), 'utf8')
    expect(css).toMatch(/\.boot-bar i \{[^}]*animation: boot [^}]*infinite/)
    expect(css).toMatch(/\.boot\.done \.boot-bar i \{ animation: none; \}/)
  })
})
