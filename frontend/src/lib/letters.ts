import type { Rom } from '@/api/types'

/** One letter's worth of a name-sorted game list. */
export interface LetterGroup {
  /** The heading: `A`…`Z`, or `#` for anything with no first letter. */
  key: string
  roms: Rom[]
}

const OTHER = '#'

/**
 * Letters help someone find their place in a long list.  Under this many games
 * they do the opposite: most headings hold one or two covers, and a list that
 * would fit on a screen turns into a page of gaps.
 */
export const LETTERS_FROM = 60

/** The sections a name-sorted list of `count` games gets. */
export function nameGrouping(count: number): 'letter' | 'none' {
  return count >= LETTERS_FROM ? 'letter' : 'none'
}

/**
 * The heading a game files under, or `#` when its name starts with something
 * that is not a Latin letter.
 *
 * Accents are stripped so `É` files under `E`, and the case is ignored.  A
 * number, a bracket or a Japanese title joins the `#` section rather than
 * inventing a heading of its own — the same slot "Other" takes on the
 * Platforms page.
 */
export function letterOf(name: string | null | undefined): string {
  const first = String(name || '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .trim()
    .charAt(0)
    .toUpperCase()
  return /[A-Z]/.test(first) ? first : OTHER
}

function titleOf(rom: Rom): string {
  return String(rom.name || '')
}

/**
 * Section a name-sorted list of games under A, B, C … the way the Platforms
 * page shelves platforms under each company.  The names are re-sorted with the
 * same rule the server uses, so every section is one contiguous run, and `#`
 * comes last.
 */
export function groupByLetter(roms: Rom[]): LetterGroup[] {
  const sorted = [...roms].sort((a, b) =>
    titleOf(a).localeCompare(titleOf(b), undefined, { sensitivity: 'base' }))
  const groups = new Map<string, Rom[]>()
  for (const rom of sorted) {
    const key = letterOf(rom.name)
    const group = groups.get(key)
    if (group) group.push(rom)
    else groups.set(key, [rom])
  }
  return [...groups.entries()]
    .map(([key, entries]) => ({ key, roms: entries }))
    .sort((a, b) => (a.key === OTHER ? 1 : b.key === OTHER ? -1 : a.key.localeCompare(b.key)))
}
