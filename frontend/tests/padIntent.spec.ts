/**
 * #279: the pad path while a dialog is open.  The keyboard was guarded in #292
 * and the controller was not, so a D-pad press scrolled the shelf behind the
 * PIN sheet and `B` walked out from under it.
 */
import { describe, expect, it } from 'vitest'
import { KEYPAD_DIGITS, nextIndex, nextKeyIndex, padIntent } from '@/lib/padIntent'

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
    expect(padIntent('start', false)).toBe('exit-sheet')
    expect(padIntent('start', true)).toBe('ignored')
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

describe('keypad traversal edges', () => {
  const ACTION = KEYPAD_DIGITS // one action control below the four digit rows

  it('lands on the action from any bottom-row key', () => {
    // `down` from `Clear`, `0` or `Back` reaches Unlock: one press from the
    // action wherever a person is.
    for (const index of [9, 10, 11]) {
      expect(nextKeyIndex(index, 'down', ACTION)).toBe(ACTION)
    }
  })

  it('returns from the action to `0`, the middle of that row', () => {
    expect(nextKeyIndex(ACTION, 'up', ACTION)).toBe(10)
  })

  it('keeps rows and wraps sideways within a row', () => {
    expect(nextKeyIndex(0, 'down', ACTION)).toBe(3)
    expect(nextKeyIndex(2, 'right', ACTION)).toBe(0)
    expect(nextKeyIndex(0, 'left', ACTION)).toBe(2)
    // Top row has nowhere above it: stay put rather than wrap into the action.
    expect(nextKeyIndex(1, 'up', ACTION)).toBe(1)
  })
})
