/**
 * How the list table's sortable headers speak to the service.
 *
 * The server already understands `name`, `platform`, `size`, `newest` and
 * their direction variants; the metadata columns add `released`, `rating` and
 * `length`.  Clicking a header toggles its own direction, and the header shows
 * the direction the view is actually sorted by.
 */
export type SortDirection = 'asc' | 'desc'

interface SortRule {
  asc: string
  desc: string
  /** Direction the first press on this column uses, like RomM's list. */
  first: SortDirection
}

const SORT_RULES: Record<string, SortRule> = {
  name: { asc: 'name', desc: 'name_desc', first: 'asc' },
  platform_id: { asc: 'platform', desc: 'platform_desc', first: 'asc' },
  fs_size_bytes: { asc: 'size_asc', desc: 'size', first: 'desc' },
  created_at: { asc: 'oldest', desc: 'newest', first: 'desc' },
  first_release_date: { asc: 'released_asc', desc: 'released', first: 'desc' },
  average_rating: { asc: 'rating_asc', desc: 'rating', first: 'desc' },
  hltb_main_story: { asc: 'length_asc', desc: 'length', first: 'desc' },
}

/** Which direction a column is active in, or null when another sort is on. */
export function columnSort(sort: string, column: string): SortDirection | null {
  const rule = SORT_RULES[column]
  if (!rule) return null
  const value = String(sort || '').toLowerCase()
  if (value === rule.asc) return 'asc'
  if (value === rule.desc) return 'desc'
  return null
}

/** The sort key one header press produces: same column toggles, a new one starts. */
export function nextColumnSort(sort: string, column: string): string {
  const rule = SORT_RULES[column]
  if (!rule) return sort
  const current = columnSort(sort, column)
  if (current === 'asc') return rule.desc
  if (current === 'desc') return rule.asc
  return rule[rule.first]
}

/**
 * The base option a sort select shows: direction variants fold onto their
 * column, and `oldest`/`name_desc` still read as the matching option.
 */
export function sortChoice(sort: string): string {
  const value = String(sort || '').toLowerCase()
  if (value === 'name' || value === 'name_desc' || value === 'title' || value === 'title_desc') return 'name'
  if (value === 'newest' || value === 'oldest' || value === 'added' || value === 'added_asc') return 'newest'
  if (value === 'size' || value === 'size_asc') return 'size'
  if (value === 'platform' || value === 'platform_desc') return 'platform'
  if (value === 'released' || value === 'released_asc') return 'released'
  if (value === 'rating' || value === 'rating_asc') return 'rating'
  if (value === 'length' || value === 'length_asc') return 'length'
  return 'name'
}
