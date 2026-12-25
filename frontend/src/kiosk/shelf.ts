/**
 * What Big Picture walks through: the platforms, oldest first, then everything played lately and every game.
 */
import type { HistoryEntry, InstalledRom, Platform, Rom } from '@/api/types'
import { plural } from '@/lib/format'
import { companyName, OTHER_COMPANY } from '@/lib/platforms'
import { byRelease, platformKeys, platformName, releasedOn } from '@/lib/platformReleases'
import { platformTheme, themeKeys, type Theme } from './theme'

export interface ShelfEntry {
  /** What the address holds: the platform's folder name, or `@recent`, `@all`. */
  key: string
  kind: 'platform' | 'recent' | 'all'
  name: string
  maker: string
  /** `1991-08`; empty when nobody knows. */
  released: string
  /** Games on this machine. */
  count: number
  games: Rom[]
  /** Games of the platform RomM has and this machine doesn't. */
  missing: number
  /** The names a theme can call it by. */
  keys: string[]
  color: string
  platform?: Platform
}

/** How many games, for the line under the name. */
export function tally(entry: ShelfEntry): string {
  return entry.count || !entry.missing ? plural(entry.count, 'game') : `${plural(entry.missing, 'game')} to install`
}

/** An install row as the cards and the detail panel read it. */
function gameOf(entry: InstalledRom): Rom {
  return {
    id: entry.rom_id,
    name: entry.name,
    cover: entry.cover,
    size: entry.size,
    genres: entry.genres,
    platform_slug: String(entry.platform_slug || entry.platform || ''),
    platform_fs_slug: entry.platform,
    platform_name: entry.platform_name,
    installed: true,
  }
}

const lower = (value: unknown): string => String(value || '').trim().toLowerCase()

/** RomM's name for the platform first: two of them can share a game folder. */
function homeOf(entry: InstalledRom, platforms: Platform[]): Platform | undefined {
  const own = lower(entry.platform_slug)
  const folder = lower(entry.platform)
  return (own ? platforms.find((platform) => lower(platform.slug) === own || lower(platform.fs_slug) === own) : undefined)
    ?? platforms.find((platform) => platformKeys(platform).includes(folder))
}

export function buildShelf(
  platforms: Platform[],
  installs: InstalledRom[],
  history: HistoryEntry[],
  theme: Theme,
): ShelfEntry[] {
  const games = new Map<Platform, Rom[]>()
  const byName = [...installs].sort((left, right) => left.name.localeCompare(right.name))
  const all: Rom[] = []
  for (const entry of byName) {
    const game = gameOf(entry)
    all.push(game)
    const home = homeOf(entry, platforms)
    if (home) games.set(home, [...(games.get(home) ?? []), game])
  }

  const dated = platforms.map((platform) => {
    const keys = themeKeys(platform, '')
    const own = platformTheme(theme, keys)
    return { platform, keys, own, released: own.released || releasedOn(platform) }
  })
  dated.sort((left, right) => {
    if (left.released === right.released) return byRelease(left.platform, right.platform)
    if (!left.released || !right.released) return left.released ? -1 : 1
    return left.released < right.released ? -1 : 1
  })
  const shelf: ShelfEntry[] = dated.map(({ platform, keys, own, released }) => {
    const list = games.get(platform) ?? []
    const maker = companyName(platform)
    return {
      key: platform.fs_slug || platform.slug,
      kind: 'platform',
      name: own.name || platformName(platform),
      maker: maker === OTHER_COMPANY ? '' : maker,
      released,
      count: list.length || Number(platform.local?.installed_count) || 0,
      games: list,
      missing: Math.max(0, Number(platform.game_count ?? platform.rom_count ?? 0) - list.length),
      keys,
      color: own.color || '',
      platform,
    }
  })

  const byId = new Map(all.map((game) => [game.id, game]))
  const recent: Rom[] = []
  for (const played of history) {
    const game = byId.get(played.rom_id)
    if (game && !recent.includes(game)) recent.push(game)
  }
  const extra = (kind: 'recent' | 'all', name: string, list: Rom[]): void => {
    if (!list.length) return
    const key = `@${kind}`
    const keys = themeKeys(undefined, kind)
    const own = platformTheme(theme, keys)
    shelf.push({
      key, kind, name: own.name || name, maker: '', released: '', count: list.length, games: list, missing: 0, keys, color: own.color || '',
    })
  }
  if (shelf.length) {
    extra('recent', 'Recently played', recent)
    extra('all', 'All games', all)
  }
  return shelf
}
