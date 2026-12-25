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
  it('teaches the gestures at a size a person can read from a sofa', () => {
    expect(tenFoot('.kiosk-hint')).toContain('font-size: 18px')
    expect(tenFoot('.kiosk-sub')).toContain('font-size: 20px')
  })

  it('sizes the game, which is the choice, above what stands beside it', () => {
    const size = (selector: string): number =>
      Number(rules().find((entry) => entry.selector === selector)?.body.match(/font-size: (\d+)px/)?.[1])
    expect(size('.bp-game .n')).toBe(22)
    expect(size('.bp-game .p')).toBe(18)
    expect(size('.bp-facts')).toBeGreaterThanOrEqual(18)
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

  it('keeps a long title to one line, so every row is the same height', () => {
    const name = rules().find((entry) => entry.selector === '.bp-game .n')?.body
    expect(name).toContain('white-space: nowrap')
    expect(name).toContain('text-overflow: ellipsis')
  })

  it('keeps the legend inside a broadcast safe area', () => {
    // 14 px off the edge of a television is
    // where most sets overscan and crop it.  Headless 1080p has no overscan,
    // so no rendered row can see this.
    const hint = rules().find((entry) => entry.selector === '.kiosk-hint')
    // The page's own padding, made up to 4% of the height.
    expect(hint?.body).toContain('margin-bottom: max(0px, 4vh - clamp(16px, 2.4vw, 32px))')
  })

  it('shrinks the keypad on short heights instead of letting row four clip', () => {
    // #353's second half: the footer move rescued the action row and left the
    // keypad scrolling, by 46 px measured at 720p during a wait.
    const short = SHEET.match(/@media \(max-height: 820px\)\s*\{[\s\S]*?\n\}/)?.[0] ?? ''
    expect(short).toContain('[data-density="ten-foot"] .pin-key { height: 60px; }')
    expect(short).toContain('[data-density="ten-foot"] .pin-sheet { gap: 10px; }')
  })
})
