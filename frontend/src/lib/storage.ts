import { useLocalStorage } from '@vueuse/core'

/** Keys are namespaced under the product, like the original `rommarcade.*`. */
export const STORAGE_KEYS = {
  sort: 'rommarcade.sort',
  view: 'rommarcade.view',
  similarSource: 'rommarcade.similar.source',
  virtualKind: 'rommarcade.virtualKind',
  player: 'rommarcade.player',
  queue: 'rommarcade.player.queue',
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

export function useSimilarSource() {
  const source = useLocalStorage<SimilarSource>(STORAGE_KEYS.similarSource, 'romm')
  return source
}

import { computed } from 'vue'
