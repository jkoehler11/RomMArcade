/**
 * #316: the pad's directions were inert in merged code — `DIRECTIONS[name]`
 * looked up pad names in a map keyed by `ArrowLeft`-style names, so every
 * direction press became `undefined` and neither the shelf nor the keypad ever
 * moved.  A, B and the exit chord worked because they never consult that map.
 *
 * These rows drive the wiring with a standard-mapping pad, which is the half no
 * unit row could see: `padIntent` was tested with pad names, the name →
 * direction step lived in the component and was never executed.
 */
import { describe, expect, it } from 'vitest'
import { directionOf, padEdges, type PadLike } from '@/lib/padIntent'

/** A W3C standard-mapping pad: buttons 12-15 are the D-pad, 0/1 are A/B. */
function pad(overrides: { buttons?: number[]; axes?: [number, number] } = {}): PadLike {
  const down = new Set(overrides.buttons ?? [])
  return {
    axes: overrides.axes ?? [0, 0],
    buttons: Array.from({ length: 17 }, (_, index) => ({ pressed: down.has(index) })),
  }
}

describe('pad wiring (#316)', () => {
  it('narrows a pad direction to a direction', () => {
    // The bug: this lookup used to be `DIRECTIONS['down']`, keyed by keyboard
    // names, so it was always `undefined`.
    expect(directionOf('down')).toBe('down')
    expect(directionOf('left')).toBe('left')
    expect(directionOf('a')).toBeUndefined()
    expect(directionOf('exit')).toBeUndefined()
  })

  it('fires one intent per press, not one per frame', () => {
    const state: Record<string, boolean> = {}
    const held = pad({ buttons: [13] })   // D-pad down, held
    expect(padEdges(held, state)).toEqual(['down'])
    expect(padEdges(held, state)).toEqual([])      // still held: no repeat
    expect(padEdges(pad(), state)).toEqual([])     // released
    expect(padEdges(held, state)).toEqual(['down']) // pressed again
  })

  it('reads the stick axes as well as the D-pad', () => {
    const state: Record<string, boolean> = {}
    expect(padEdges(pad({ axes: [0, 0.9] }), state)).toEqual(['down'])
    expect(padEdges(pad({ axes: [-0.9, 0] }), state)).toEqual(['left'])
  })

  it('keeps the buttons that already worked', () => {
    const state: Record<string, boolean> = {}
    expect(padEdges(pad({ buttons: [0] }), state)).toEqual(['a'])
    // #319: a tap goes back and a hold leaves, so B reports both edges and the
    // screen - the only side with a clock - decides which one it was.
    expect(padEdges(pad({ buttons: [1] }), state)).toEqual(['a-release', 'b-press'])
    expect(padEdges(pad({ buttons: [] }), state)).toEqual(['b-release'])
    expect(padEdges(pad({ buttons: [8, 9] }), state)).toEqual(['exit'])
  })

  it('reports a single Start as its own exit gesture', () => {
    const state: Record<string, boolean> = {}
    expect(padEdges(pad({ buttons: [9] }), state)).toEqual(['start'])
    expect(padEdges(pad({ buttons: [9] }), state)).toEqual([])
    expect(padEdges(pad({ buttons: [] }), state)).toEqual([])
  })

  it('swaps accept and back for a Switch pad labelled A/B', () => {
    const state: Record<string, boolean> = {}
    // Standard-mapping button 1 is the east face button: labelled A on Switch.
    expect(padEdges(pad({ buttons: [1] }), state, 'nintendo')).toEqual(['a'])
    expect(padEdges(pad({ buttons: [] }), state, 'nintendo')).toEqual(['a-release'])
    expect(padEdges(pad({ buttons: [0] }), state, 'nintendo')).toEqual(['b-press'])
    expect(padEdges(pad({ buttons: [] }), state, 'nintendo')).toEqual(['b-release'])
  })
})
