import type { Rom } from '@/api/types'

/** One platform's worth of a platform-sorted game list. */
export interface PlatformGroup {
  /** Stable key: the platform name with case and accents folded, or `''` for
   *  the bucket holding games whose platform this library does not name. */
  key: string
  /** The heading: the platform's own display name, or `Other platforms`. */
  name: string
  /** `/platform/<slug>` when the heading knows one, `''` when it does not. */
  slug: string
  roms: Rom[]
}

/** The heading every game without a platform files under, and the last one. */
export const OTHER_PLATFORMS = 'Other platforms'

function fold(value: string): string {
  return value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLocaleLowerCase()
}

/**
 * The platform a game belongs to, or `null` when the row does not name one.
 *
 * `platform_name` is what `enrich_rom()` fills from RomM's
 * `platform_display_name`, and a pseudo rom for a local install fills it too
 * (`lib/rom.ts`), so one field covers both shapes a list can arrive in.
 */
export function platformOf(rom: Rom): { name: string; slug: string } | null {
  const name = String(rom.platform_name || '').trim()
  if (!name) return null
  const slug = String(rom.platform_fs_slug || rom.platform_slug || '').trim()
  return { name, slug }
}

/**
 * Section a list under one heading per platform, the way `groupByLetter()`
 * cuts a name-sorted list into A, B, C.
 *
 * The order is the list's, not the headings': the server sorted the page by
 * platform and then by name (`_sort_roms()` in `rommarcade/server.py`), and
 * re-sorting here with `localeCompare` would disagree with it on accents — so
 * page two of a paged read would print its headings in a different order than
 * page one. The only move this makes is the bucket with no platform, which goes
 * last, the way `#` closes the letter sections.
 *
 * A name is folded for the key, so `Nintendo 64` and `nintendo 64`, or `École`
 * and `Ecole`, are one section and not two. The heading keeps the spelling of
 * the first game that reached it.
 */
export function groupByPlatform(roms: Rom[]): PlatformGroup[] {
  const groups = new Map<string, PlatformGroup>()
  for (const rom of roms) {
    const platform = platformOf(rom)
    const key = platform ? fold(platform.name) : ''
    const group = groups.get(key)
    if (group) {
      group.roms.push(rom)
      // A section first reached through a row with no slug can still learn one.
      if (!group.slug && platform?.slug) group.slug = platform.slug
      continue
    }
    groups.set(key, {
      key,
      name: platform?.name || OTHER_PLATFORMS,
      slug: platform?.slug || '',
      roms: [rom],
    })
  }
  const named = [...groups.values()].filter((group) => group.key !== '')
  const other = groups.get('')
  return other ? [...named, other] : named
}
