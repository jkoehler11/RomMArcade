import type { Platform } from '@/api/types'

/** One shelf of platforms that share a company. */
export interface CompanyGroup {
  /** Lower-cased key used for grouping; stable as a `v-for` key. */
  key: string
  /** The company as the library spells it (first spelling seen wins). */
  name: string
  platforms: Platform[]
  games: number
}

export const OTHER_COMPANY = 'Other'

export function companyName(platform: Platform): string {
  const name = String(platform.family_name || platform.manufacturer || '').trim()
  return name || OTHER_COMPANY
}

function gamesOf(platform: Platform): number {
  return Number(platform.game_count ?? platform.rom_count) || 0
}

/**
 * Group platforms by the company that made them (Sony, Nintendo, Sega…).
 *
 * RomM reports the company as `family_name`; a custom platform can leave it
 * empty, so fall back to `manufacturer` and then to a single trailing "Other"
 * shelf.  Grouping is case-insensitive so "Nintendo" and "nintendo" are one
 * shelf, and the shelves are alphabetical with "Other" last.
 */
export function groupByCompany(platforms: Platform[]): CompanyGroup[] {
  const groups = new Map<string, CompanyGroup>()
  for (const platform of platforms) {
    const name = companyName(platform)
    const key = name.toLowerCase()
    const group = groups.get(key)
    if (group) {
      group.platforms.push(platform)
      group.games += gamesOf(platform)
    } else {
      groups.set(key, { key, name, platforms: [platform], games: gamesOf(platform) })
    }
  }
  return [...groups.values()].sort((a, b) => {
    if (a.name === OTHER_COMPANY || b.name === OTHER_COMPANY) return a.name === OTHER_COMPANY ? 1 : -1
    return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })
  })
}
