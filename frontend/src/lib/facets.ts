import type { LocationQuery } from 'vue-router'

/**
 * What a list of games can be narrowed by.  The names are the server's
 * (`src-tauri/src/commands/facets.rs`) and the keys the page's address holds,
 * in the order the bar shows them.
 */
export const FACET_LABELS = {
  platform: 'Platform',
  genre: 'Genre',
  franchise: 'Franchise',
  collection: 'Series',
  company: 'Company',
  region: 'Region',
  year: 'Year',
  players: 'Players',
  status: 'Status',
  installed: 'Installed',
  favorite: 'Favorite',
} as const
export type FacetName = keyof typeof FACET_LABELS
export const FACET_NAMES = Object.keys(FACET_LABELS) as FacetName[]
/** Yes-or-no facets: a button each, not a list of one. */
export const TOGGLES: readonly FacetName[] = ['installed', 'favorite']

export interface FacetValue {
  value: string
  label: string
  /** Null when some rows could not be read: never shown as a number. */
  count: number | null
}

export interface Facet {
  values: FacetValue[]
  /** Values were left out. */
  more: boolean
  partial: boolean
  /** Matches there would be without this facet's own choice. */
  total: number | null
}

export type Facets = Partial<Record<FacetName, Facet>>
export type Chosen = Partial<Record<FacetName, string[]>>

/** The filters in a page's address. */
export function chosenIn(query: LocationQuery): Chosen {
  const out: Chosen = {}
  for (const name of FACET_NAMES) {
    const given = query[name]
    const parts = (Array.isArray(given) ? given : [given]).flatMap((part) => (part ?? '').split(','))
    const values = [...new Set(parts.map((part) => part.trim()).filter(Boolean))]
    if (values.length) out[name] = values
  }
  return out
}

/** The address for these filters; anything else in it stays. */
export function withChosen(query: LocationQuery, chosen: Chosen): LocationQuery {
  const out = { ...query }
  for (const name of FACET_NAMES) {
    delete out[name]
    const values = chosen[name]
    if (values?.length) out[name] = values.join(',')
  }
  return out
}

/** The one filter whose removal brings the most games back, if any does. */
export function culprit(facets: Facets, chosen: Chosen): { name: FacetName, total: number } | null {
  let best: { name: FacetName, total: number } | null = null
  for (const name of FACET_NAMES) {
    const total = facets[name]?.total ?? 0
    if (chosen[name]?.length && total > (best?.total ?? 0)) best = { name, total }
  }
  return best
}

/** A filter as the page says it: "Region: Europe, USA". */
export function describe(name: FacetName, facets: Facets, chosen: Chosen): string {
  if (TOGGLES.includes(name)) return FACET_LABELS[name]
  const label = (value: string) => facets[name]?.values.find((row) => row.value === value)?.label ?? value
  return `${FACET_LABELS[name]}: ${(chosen[name] ?? []).map(label).join(', ')}`
}
