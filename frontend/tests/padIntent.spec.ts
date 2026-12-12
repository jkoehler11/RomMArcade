/**
 * #279: the pad path while a dialog is open.  The keyboard was guarded in #292
 * and the controller was not, so a D-pad press scrolled the shelf behind the
 * PIN sheet and `B` walked out from under it.
 */
import { describe, expect, it } from 'vitest'
import { nextIndex, padIntent } from '@/lib/padIntent'

describe('pad intent', () => {
  it('gives every press to the dialog while one is open', () => {
    for (const name of ['up', 'down', 'left', 'right'] as const) {
      expect(padIntent(name, true)).toBe('dialog-focus')
    }
    expect(padIntent('a', true)).toBe('dialog-press')
    expect(padIntent('b', true)).toBe('dialog-cancel')
    // Two sheets stacked is the state nobody can leave from a sofa.
    expect(padIntent('exit', true)).toBe('ignored')
  })

  it('never returns a shelf intent while a dialog is open', () => {
    const shelf = ['shelf-move', 'shelf-open', 'shelf-back', 'exit-sheet']
    for (const name of ['up', 'down', 'left', 'right', 'a', 'b', 'exit'] as const) {
      expect(shelf).not.toContain(padIntent(name, true))
    }
  })

  it('keeps today’s behaviour with no dialog', () => {
    expect(padIntent('left', false)).toBe('shelf-move')
    expect(padIntent('a', false)).toBe('shelf-open')
    expect(padIntent('b', false)).toBe('shelf-back')
    expect(padIntent('exit', false)).toBe('exit-sheet')
  })

  it('traverses the keypad row-major and wraps at both ends', () => {
    // Every key reachable from every other one, so Unlock never needs a second
    // gesture to find.
    expect(nextIndex(0, 14, 1)).toBe(1)
    expect(nextIndex(13, 14, 1)).toBe(0)
    expect(nextIndex(0, 14, -1)).toBe(13)
    expect(nextIndex(-1, 14, 1)).toBe(0)
    expect(nextIndex(-1, 14, -1)).toBe(13)
  })
})
