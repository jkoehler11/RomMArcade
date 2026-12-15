import { createGlobalState, useLocalStorage } from '@vueuse/core'
import { computed } from 'vue'
import type { Rom } from '@/api/types'
import { STORAGE_KEYS } from '@/lib/storage'

/** The small snapshot the sidebar needs to draw a pinned game. */
export interface PinnedGame {
  id: number
  name: string
  platform_fs_slug: string
  platform_name: string
  cover: boolean
}

function snapshot(rom: Rom): PinnedGame {
  return {
    id: Number(rom.id),
    name: String(rom.name || 'Untitled'),
    platform_fs_slug: String(rom.platform_fs_slug || ''),
    platform_name: String(rom.platform_name || ''),
    cover: Boolean(rom.cover),
  }
}

/**
 * Games pinned to the sidebar, in the order they were pinned (newest last, so
 * the list grows downward under the nav).  One reactive store for the menu that
 * writes it and the sidebar section that reads it; the list lives in this
 * browser's localStorage, like the other view preferences.
 */
export const usePinnedGames = createGlobalState(() => {
  const stored = useLocalStorage<PinnedGame[]>(STORAGE_KEYS.pinned, [])
  const pinned = computed<PinnedGame[]>(() => (Array.isArray(stored.value)
    ? stored.value.filter((entry) => entry && Number(entry.id) > 0 && Boolean(entry.name))
    : []))

  function isPinned(id: number): boolean {
    return pinned.value.some((entry) => Number(entry.id) === Number(id))
  }

  function pin(rom: Rom): void {
    if (isPinned(rom.id)) return
    stored.value = [...pinned.value, snapshot(rom)]
  }

  function unpin(id: number): void {
    stored.value = pinned.value.filter((entry) => Number(entry.id) !== Number(id))
  }

  /** Returns the new state: true when the game ended up pinned. */
  function toggle(rom: Rom): boolean {
    if (isPinned(rom.id)) {
      unpin(rom.id)
      return false
    }
    pin(rom)
    return true
  }

  return { pinned, isPinned, pin, unpin, toggle }
})
