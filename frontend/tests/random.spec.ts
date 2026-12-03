import { describe, expect, it } from 'vitest'
import { randomIndex } from '@/lib/random'

describe('randomIndex', () => {
  it('returns -1 for an empty or invalid library', () => {
    expect(randomIndex(0)).toBe(-1)
    expect(randomIndex(Number.NaN)).toBe(-1)
    expect(randomIndex(-4)).toBe(-1)
  })

  it('covers every item and never runs off the end', () => {
    expect(randomIndex(10, () => 0)).toBe(0)
    expect(randomIndex(10, () => 0.5)).toBe(5)
    expect(randomIndex(10, () => 0.999999)).toBe(9)
    expect(randomIndex(1, () => 0.999999)).toBe(0)
  })

  it('clamps an rng that reaches one', () => {
    expect(randomIndex(10, () => 1)).toBe(9)
  })
})
