import type { RomList } from '@/api/types'

/**
 * The offset that loads the next page of a shelf, or undefined when every game
 * is already on screen.
 *
 * "Load more" on a platform page used to refetch the same first page, so a
 * system with more games than one page (SNES, Genesis, arcade sets) never grew:
 * the button looked dead because the answer was a page the view already had.
 */
export function nextRomOffset(pages: RomList[]): number | undefined {
  const loaded = pages.reduce((count, page) => count + (page.items?.length || 0), 0)
  const total = Number(pages[pages.length - 1]?.total || 0)
  if (!loaded || !total) return undefined
  return loaded < total ? loaded : undefined
}
