import { describe, expect, it } from 'vitest'
import { coresForPlatform } from '@/lib/cores'

describe('coresForPlatform', () => {
  it('keeps only the cores the selected platform maps to', () => {
    const list = {
      preferred: ['fbneo', 'mame'],
      installed: [{ name: 'fbneo' }, { name: 'mame' }, { name: 'mesen' }, { name: 'a5200' }],
      missing: [],
    }
    expect(coresForPlatform(list).map((core) => core.name)).toEqual(['fbneo', 'mame'])
  })

  it('returns nothing when the platform has no core map', () => {
    expect(coresForPlatform({ preferred: [], installed: [{ name: 'mesen' }] })).toEqual([])
  })

  it('tolerates a missing response', () => {
    expect(coresForPlatform(undefined)).toEqual([])
  })
})
