/**
 * Which row is chosen, across bodies that can change under the finger.
 *
 * A body can apply mid-keystroke and reorder or drop rows.  An index would then
 * point at whatever slid into that slot, and `Enter` would open a game the
 * person never chose — the one wrong action in this panel that reading the
 * screen afterwards cannot undo.  So selection is the row's identity
 * (`type:id`), it survives the row moving, and it clamps when the row is gone.
 */
import type { SearchHit } from './search'

export interface Selection {
  key: string
  index: number
}

export function hitKey(hit: Pick<SearchHit, 'type' | 'id'>): string {
  return `${hit.type}:${hit.id}`
}

/** The DOM id the input's `aria-activedescendant` points at. */
export function rowId(hit: Pick<SearchHit, 'type' | 'id'>): string {
  return `search-row-${hit.type}-${String(hit.id).replace(/[^A-Za-z0-9_-]/g, '-')}`
}

/** Groups in the order the wire sends them, already the reading order. */
export function flattenHits(hits: SearchHit[][]): SearchHit[] {
  return hits.flat()
}

export function firstSelection(rows: SearchHit[]): Selection | null {
  return rows.length ? { key: hitKey(rows[0]!), index: 0 } : null
}

export function lastSelection(rows: SearchHit[]): Selection | null {
  return rows.length ? { key: hitKey(rows[rows.length - 1]!), index: rows.length - 1 } : null
}

/**
 * Keep the same row selected if it survived; otherwise clamp the old index into
 * the new list.  Never returns an index the list does not have.
 */
export function selectionAfterUpdate(previous: Selection | null, rows: SearchHit[]): Selection | null {
  if (!rows.length) return null
  if (previous?.key) {
    const at = rows.findIndex((hit) => hitKey(hit) === previous.key)
    if (at >= 0) return { key: previous.key, index: at }
  }
  const index = Math.min(Math.max(previous?.index ?? 0, 0), rows.length - 1)
  return { key: hitKey(rows[index]!), index }
}

/** One row down/up, clamped at the ends (Home/End use first/last). */
export function moveSelection(selection: Selection | null, rows: SearchHit[], delta: number): Selection | null {
  if (!rows.length) return null
  const from = selection ? selection.index : -1
  const index = Math.min(Math.max(from + delta, 0), rows.length - 1)
  return { key: hitKey(rows[index]!), index }
}

/** The row Enter should act on, resolved against what is rendered right now. */
export function activeHit(selection: Selection | null, rows: SearchHit[]): SearchHit | null {
  if (!selection || !rows.length) return null
  return rows.find((hit) => hitKey(hit) === selection.key) ?? null
}
