import { describe, expect, it } from 'vitest'
import type { Rom } from '@/api/types'
import { groupByPlatform, OTHER_PLATFORMS, platformOf } from '@/lib/platformGroups'

function rom(id: number, name: string, platform: string, slug = ''): Rom {
  return { id, name, platform_name: platform, platform_fs_slug: slug } as Rom
}

describe('platformOf', () => {
  it('reads the display name and the fs slug a link needs', () => {
    expect(platformOf(rom(1, 'Sonic', 'Genesis', 'genesis'))).toEqual({ name: 'Genesis', slug: 'genesis' })
  })

  it('falls back to the romm slug when there is no fs slug', () => {
    const row = { id: 2, name: 'Pong', platform_name: 'Arcade', platform_slug: 'arcade' } as Rom
    expect(platformOf(row)).toEqual({ name: 'Arcade', slug: 'arcade' })
  })

  it('is null when the row names no platform', () => {
    expect(platformOf(rom(3, 'Mystery Disc', ''))).toBeNull()
    expect(platformOf(rom(4, 'Blank', '   '))).toBeNull()
  })
})

describe('groupByPlatform', () => {
  it('keeps the order the list arrived in and holds every game once', () => {
    // The server sorted this: Genesis, NES, SNES, then the unplatformed row.
    const roms = [
      rom(1, 'Sonic', 'Genesis', 'genesis'),
      rom(2, 'Battletoads', 'NES', 'nes'),
      rom(3, 'Zelda II', 'NES', 'nes'),
      rom(4, 'ActRaiser', 'SNES', 'snes'),
      rom(5, 'Mystery Disc', ''),
    ]
    const groups = groupByPlatform(roms)
    expect(groups.map((group) => group.name)).toEqual(['Genesis', 'NES', 'SNES', OTHER_PLATFORMS])
    expect(groups.map((group) => group.roms.map((entry) => entry.id))).toEqual([[1], [2, 3], [4], [5]])
    expect(groups.flatMap((group) => group.roms)).toHaveLength(roms.length)
  })

  it('puts the no-platform bucket last even when it arrives first', () => {
    const groups = groupByPlatform([
      rom(1, 'Mystery Disc', ''),
      rom(2, 'Sonic', 'Genesis', 'genesis'),
    ])
    expect(groups.map((group) => group.name)).toEqual(['Genesis', OTHER_PLATFORMS])
  })

  it('folds case and accents into one heading', () => {
    const groups = groupByPlatform([
      rom(1, 'Sonic', 'Genesis', 'genesis'),
      rom(2, 'Sonic 2', 'genesis', 'genesis'),
      rom(3, 'École', 'École', 'ecole'),
      rom(4, 'Ecole 2', 'Ecole', 'ecole'),
    ])
    expect(groups.map((group) => group.name)).toEqual(['Genesis', 'École'])
    expect(groups[1].roms.map((entry) => entry.id)).toEqual([3, 4])
    // The heading keeps the first spelling that reached it.
    expect(groups[1].key).toBe('ecole')
  })

  it('keeps a slug it learned from a later row', () => {
    const groups = groupByPlatform([
      rom(1, 'Sonic', 'Genesis'),
      rom(2, 'Sonic 2', 'Genesis', 'genesis'),
    ])
    expect(groups[0].slug).toBe('genesis')
  })

  it('returns nothing for an empty list', () => {
    expect(groupByPlatform([])).toEqual([])
  })
})
