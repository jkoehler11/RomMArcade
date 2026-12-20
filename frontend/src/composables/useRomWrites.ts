import { createGlobalState } from '@vueuse/core'
import { useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { Rom } from '@/api/types'
import { useToasts } from '@/composables/useToasts'

export interface PlayNextWrite {
  ok: boolean
  queued: boolean
  created: boolean
}

/**
 * The two small collection writes every surface shares: the star on the game
 * page, the card menu, the rail.  Each flips only after RomM answers, so a
 * failed write never leaves the UI claiming a state the server does not have.
 * The lists behind them refresh on their own time: the control is free at once.
 */
export const useRomWrites = createGlobalState(() => {
  const queryClient = useQueryClient()
  const toasts = useToasts()

  async function setFavorite(rom: Rom, next: boolean): Promise<boolean> {
    try {
      await api.setFavorite(rom.id, next)
      toasts.toast(next ? `${rom.name} added to Favorites` : `${rom.name} removed from Favorites`, 'good', 3500)
      void queryClient.invalidateQueries({ queryKey: keys.rom(rom.id) })
      void queryClient.invalidateQueries({ queryKey: keys.collections })
      void queryClient.invalidateQueries({ queryKey: keys.romsRoot })
      return true
    } catch (error) {
      toasts.toast(error instanceof Error ? error.message : String(error), 'bad', 7000)
      return false
    }
  }

  async function setPlayNext(rom: Rom, next: boolean): Promise<PlayNextWrite> {
    try {
      const result = await api.setPlayNext(rom.id, next)
      if (next) {
        toasts.toast(
          result.created
            ? `Play Next created; ${rom.name} is first in the queue`
            : `${rom.name} added to Play Next`,
          'good',
          3500,
        )
      } else {
        toasts.toast(`${rom.name} removed from Play Next`, 'good', 3500)
      }
      void queryClient.invalidateQueries({ queryKey: keys.rom(rom.id) })
      void queryClient.invalidateQueries({ queryKey: keys.collections })
      void queryClient.invalidateQueries({ queryKey: keys.romsRoot })
      return { ok: true, queued: Boolean(result.queued), created: Boolean(result.created) }
    } catch (error) {
      toasts.toast(error instanceof Error ? error.message : String(error), 'bad', 7000)
      return { ok: false, queued: false, created: false }
    }
  }

  return { setFavorite, setPlayNext }
})
