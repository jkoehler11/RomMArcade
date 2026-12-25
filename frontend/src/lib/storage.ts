import { useLocalStorage } from '@vueuse/core'

/** Keys are namespaced under the product, like the original `rommarcade.*`. */
export const STORAGE_KEYS = {
  sort: 'rommarcade.sort',
  view: 'rommarcade.view',
  genres: 'rommarcade.genres',
  catalog: 'rommarcade.catalog',
  pinned: 'rommarcade.pinned',
  similarSource: 'rommarcade.similar.source',
  virtualKind: 'rommarcade.virtualKind',
  player: 'rommarcade.player',
  queue: 'rommarcade.player.queue',
  whatsNew: 'rommarcade.whatsNew.dismissed',
  appTheme: 'rommarcade.appTheme',
} as const

export type ViewMode = 'grid' | 'list'
export type SimilarSource = 'romm' | 'igdb'

/** Layout is per shelf and per browser, and stays put across reloads. */
export function useViewMode(key: string, fallback: ViewMode = 'grid') {
  const store = useLocalStorage<Record<string, ViewMode>>(STORAGE_KEYS.view, {})
  const mode = computed<ViewMode>(() => store.value[key] ?? fallback)
  function setMode(next: ViewMode): void {
    store.value = { ...store.value, [key]: next }
  }
  return { mode, setMode }
}

export function useSortKey(key: string, fallback = 'name') {
  const store = useLocalStorage<Record<string, string>>(STORAGE_KEYS.sort, {})
  const sort = computed(() => store.value[key] ?? fallback)
  function setSort(next: string): void {
    store.value = { ...store.value, [key]: next }
  }
  return { sort, setSort }
}

/**
 * The genre pills a page keeps picked.  Like the layout and the sort, the
 * choice belongs to the shelf and the browser: coming back to a platform
 * should not silently show the whole library again.
 */
export function useGenreKeys(key: string) {
  const store = useLocalStorage<Record<string, string[]>>(STORAGE_KEYS.genres, {})
  const genres = computed<string[]>(() => store.value[key] ?? [])
  function setGenres(next: string[]): void {
    store.value = { ...store.value, [key]: next }
  }
  return { genres, setGenres }
}

export function useSimilarSource() {
  const source = useLocalStorage<SimilarSource>(STORAGE_KEYS.similarSource, 'romm')
  return source
}

interface CatalogFilters {
  platforms: string[]
  genres: string[]
  sort: string
}

/** What a browser may hold: before several could be picked, each was one string. */
type StoredCatalog = Partial<CatalogFilters> & { platform?: string; genre?: string }

/**
 * The catalog's filter state: platforms, genres and sort, per browser.  Like
 * the platform shelf's pills, the choice survives a reload and a trip to a game
 * page and back.  Changing the platforms keeps the genres: both are on screen
 * as pills, so an empty grid says why and either can be taken off.
 */
export function useCatalogFilters() {
  const store = useLocalStorage<StoredCatalog>(STORAGE_KEYS.catalog, {})
  const list = (many?: string[], one?: string): string[] => many ?? (one ? [one] : [])
  const platforms = computed(() => list(store.value.platforms, store.value.platform))
  const genres = computed(() => list(store.value.genres, store.value.genre))
  const sort = computed(() => store.value.sort || 'name')
  function save(change: Partial<CatalogFilters>): void {
    store.value = { platforms: platforms.value, genres: genres.value, sort: sort.value, ...change }
  }
  return {
    platforms,
    genres,
    sort,
    setPlatforms: (next: string[]) => save({ platforms: next }),
    setGenres: (next: string[]) => save({ genres: next }),
    setSort: (next: string) => save({ sort: next }),
    clearFilters: () => save({ platforms: [], genres: [] }),
  }
}

import { computed } from 'vue'
