import { describe, expect, it } from 'vitest'
import type { Platform } from '@/api/types'
import { companyName, groupByCompany } from '@/lib/platforms'

function platform(name: string, family: string | undefined, games = 0): Platform {
  return { id: name.length, name, slug: name.toLowerCase(), family_name: family, game_count: games }
}

describe('companyName', () => {
  it('uses the library family name', () => {
    expect(companyName(platform('PlayStation 2', 'Sony'))).toBe('Sony')
  })

  it('falls back to manufacturer, then to Other', () => {
    expect(companyName({ ...platform('N-Gage', undefined), manufacturer: 'Nokia' })).toBe('Nokia')
    expect(companyName(platform('Commander X16', ''))).toBe('Other')
    expect(companyName(platform('Commander X16', undefined))).toBe('Other')
  })
})

describe('groupByCompany', () => {
  const platforms = [
    platform('PlayStation 5', 'Sony', 3),
    platform('Nintendo Switch 2', 'Nintendo', 0),
    platform('Mega Drive', 'Sega', 40),
    platform('PlayStation 2', 'Sony', 7),
    platform('Nintendo Switch', 'Nintendo', 22),
    platform('Commander X16', '', 1),
  ]

  it('puts each company in one group, alphabetically, with Other last', () => {
    const groups = groupByCompany(platforms)
    expect(groups.map((group) => group.name)).toEqual(['Nintendo', 'Sega', 'Sony', 'Other'])
  })

  it('keeps the platforms of one company together and totals their games', () => {
    const sony = groupByCompany(platforms).find((group) => group.name === 'Sony')
    expect(sony?.platforms.map((item) => item.name)).toEqual(['PlayStation 5', 'PlayStation 2'])
    expect(sony?.games).toBe(10)
  })

  it('treats family names case-insensitively and keeps the first spelling', () => {
    const groups = groupByCompany([
      platform('Mega Drive', 'Sega', 1),
      platform('Game Gear', 'sega', 2),
    ])
    expect(groups).toHaveLength(1)
    expect(groups[0].name).toBe('Sega')
    expect(groups[0].platforms).toHaveLength(2)
  })

  it('has no shelves for an empty list', () => {
    expect(groupByCompany([])).toEqual([])
  })
})
