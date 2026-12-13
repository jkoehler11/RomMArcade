/**
 * #356: the shelf kept the desktop type scale under a 46 px heading.
 *
 * Measured on a real screen at ten-foot density: the game name - the choice -
 * was 15 px, the shelf count 12.5, and the legend 10.5 in `--muted-2` at the
 * bottom edge.  The legend is where `Hold B` and `LB/RB` are taught, and a hold
 * can only be learned by being told, so the smallest string on the cabinet was
 * the discovery path for two of this rewrite's four gestures.
 *
 * jsdom has no layout and applies no stylesheet, so these rows read the
 * declarations.  The rendered sizes are @ux's sweep over live nodes; this is
 * the half that can red a rule before it ships.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const CSS = readFileSync(resolve(process.cwd(), 'src/kiosk/kiosk.css'), 'utf8')
const SHEET = readFileSync(resolve(process.cwd(), 'src/components/settings/PinDialog.vue'), 'utf8')

/** Every `selector { body }` block, with comments stripped. */
function rules(): Array<{ selector: string; body: string }> {
  const stripped = CSS.replace(/\/\*[\s\S]*?\*\//g, '')
  const found: Array<{ selector: string; body: string }> = []
  for (const match of stripped.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    found.push({ selector: (match[1] ?? '').trim(), body: match[2] ?? '' })
  }
  return found
}

function tenFoot(needle: string): string {
  const rule = rules().find((entry) => entry.selector.includes('[data-density="ten-foot"]')
    && entry.selector.includes(needle))
  return rule?.body ?? ''
}

describe('the ten-foot shelf type scale (#356)', () => {
  it('sizes the game name above the tab that describes the shelf', () => {
    expect(tenFoot('.kiosk-card .n')).toContain('font-size: 22px')
    // The tab is 18: a tab names the shelf, the card name is the choice.
    expect(tenFoot('.kiosk-shelf-tab')).toContain('font-size: 18px')
  })

  it('teaches the gestures at a size a person can read from a sofa', () => {
    expect(tenFoot('.kiosk-hint')).toContain('font-size: 18px')
    expect(tenFoot('.kiosk-sub')).toContain('font-size: 18px')
  })

  it('drops the file size rather than growing it', () => {
    // On a desk it sits beside a detail panel; on a cabinet it costs a line
    // under the title and tells a person with a controller nothing.
    expect(tenFoot('.kiosk-card .s')).toContain('display: none')
  })

  it('carries the selected tab with weight and wash, not a 1 px hairline', () => {
    const on = rules().find((entry) => entry.selector === '.kiosk-shelf-tab.on')
    expect(on?.body).toContain('font-weight: 700')
    const alpha = Number(on?.body.match(/rgba\(34, 211, 238, \.(\d+)\)/)?.[1] ?? '0')
    expect(alpha).toBeGreaterThanOrEqual(14)
  })

  it('keeps every ten-foot font-size at or above the cabinet floor', () => {
    // A sweep rather than four literals: the next element added to this screen
    // under a ten-foot rule is covered by the same assertion.
    const offenders: string[] = []
    for (const rule of rules()) {
      if (!rule.selector.includes('[data-density="ten-foot"]')) continue
      for (const match of rule.body.matchAll(/font-size:\s*(\d+(?:\.\d+)?)px/g)) {
        if (Number(match[1]) < 18) offenders.push(`${rule.selector} -> ${match[1]}px`)
      }
    }
    expect(offenders).toEqual([])
  })

  it('bounds the card box so a long title cannot set the shelf height', () => {
    // Measured: a 53-character RomM name grew a 720p card 86 px and put it
    // under the legend, on a screen with no scroll input.  Every card in a row
    // is the same height now, whatever the library contains.
    const card = tenFoot('.kiosk-card .n')
    expect(card).toContain('-webkit-line-clamp: 3')
    expect(card).toContain('overflow: hidden')
    const short = CSS.match(/@media \(max-height: 820px\)\s*\{[^}]*\.kiosk-card \.n[^}]*\}/)?.[0] ?? ''
    expect(short).toContain('-webkit-line-clamp: 2')
  })

  it('keeps the legend inside a broadcast safe area', () => {
    // `position: fixed; bottom: 14px` is 14 px off the edge of a television,
    // where most sets overscan and crop it.  Headless 1080p has no overscan,
    // so no rendered row can see this.
    const hint = rules().find((entry) => entry.selector === '.kiosk-hint')
    expect(hint?.body).toContain('bottom: max(14px, 4vh)')
    expect(hint?.body).not.toContain('bottom: 14px')
  })

  it('shrinks the keypad on short heights instead of letting row four clip', () => {
    // #353's second half: the footer move rescued the action row and left the
    // keypad scrolling, by 46 px measured at 720p during a wait.
    const short = SHEET.match(/@media \(max-height: 820px\)\s*\{[\s\S]*?\n\}/)?.[0] ?? ''
    expect(short).toContain('[data-density="ten-foot"] .pin-key { height: 60px; }')
    expect(short).toContain('[data-density="ten-foot"] .pin-sheet { gap: 10px; }')
  })
})
