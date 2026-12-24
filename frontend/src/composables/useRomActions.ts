import { useQueryClient } from '@tanstack/vue-query'
import { createGlobalState } from '@vueuse/core'
import { ref, watch } from 'vue'
import { api, ApiError } from '@/api/client'
import { machineId, machineLabel, machineName } from '@/api/machine'
import type { Rom } from '@/api/types'
import { keys } from '@/api/keys'
import { useDownloadsStore } from '@/composables/useDownloads'
import { toast } from '@/composables/useToasts'
import { gameState } from '@/lib/rom'

export interface PlayError {
  romId: number
  message: string
  at: number
  /** An Android app to open to fix it: RetroArch, when a core is missing. */
  openApp?: string
  openAppName?: string
  /** Android needs "All files access" before the game can move to shared storage. */
  needsStorageAccess?: boolean
  /** The emulator's own folder must be connected first (Dolphin on Android). */
  emulatorFiles?: { emulator: string; name: string }
}

export interface UpdatePrompt {
  romId: number
  pending: Record<string, unknown>
}

/** The save on the machine is another RomM account's: `me` is empty when RomM doesn't name this one. */
export interface SaveOwnerPrompt {
  romId: number
  owner: string
  me: string
}

/**
 * Install and play are one story told from every shelf: a card, a hero, a
 * game page and the kiosk all press the same two verbs.  This keeps the
 * pending-install handoff, the busy spinner set and the "the game did not
 * start" message in one place instead of copying them into each view.
 */
export const useRomActions = createGlobalState(() => {
  const queryClient = useQueryClient()
  const downloads = useDownloadsStore()
  const busy = ref<Set<number>>(new Set())
  const playError = ref<PlayError | null>(null)
  const updatePrompt = ref<UpdatePrompt | null>(null)
  const saveOwnerPrompt = ref<SaveOwnerPrompt | null>(null)
  const pendingPlay = new Map<number, boolean>()

  // What was waiting to start, or failed to, belongs to the machine left.
  watch(machineId, () => {
    pendingPlay.clear()
    playError.value = null
    updatePrompt.value = null
    saveOwnerPrompt.value = null
  }, { flush: 'sync' })
  const there = () => (machineName.value ? ` on ${machineName.value}` : '')

  downloads.onJobDone((job) => {
    const romId = Number(job.rom_id)
    if (!pendingPlay.has(romId)) return
    const shouldPlay = pendingPlay.get(romId)
    pendingPlay.delete(romId)
    if (shouldPlay) void playRom(romId)
  })

  function setBusy(romId: number, value: boolean): void {
    const next = new Set(busy.value)
    if (value) next.add(Number(romId))
    else next.delete(Number(romId))
    busy.value = next
  }

  function isBusy(romId: number): boolean {
    return busy.value.has(Number(romId))
  }

  async function installRom(rom: Rom, { play = false } = {}): Promise<void> {
    const state = gameState(rom)
    if (state.installed) {
      if (play) await playRom(rom.id)
      return
    }
    try {
      const result = await api.install(rom.id)
      const job = result.download
      if (job?.already) {
        toast(`${job.name || rom.name} is already installed`, 'good')
        if (play) await playRom(rom.id)
        return
      }
      pendingPlay.set(Number(rom.id), play)
      toast(`Installing ${job?.name || rom.name}${there()}`, 'info')
      await downloads.refresh()
    } catch (error) {
      pendingPlay.delete(Number(rom.id))
      toast(error instanceof Error ? error.message : String(error), 'bad')
    }
  }

  async function playRom(romId: number, { allowOutdated = false, claimSaves = false } = {}): Promise<void> {
    setBusy(romId, true)
    try {
      const result = await api.play(romId, false, allowOutdated, false, undefined, claimSaves)
      const saves = (result.saves || {}) as Record<string, number>
      const pulled = Number(saves.downloaded) || 0
      const pushed = Number(saves.uploaded) || 0
      const note = pulled
        ? ` · ${pulled} save${pulled === 1 ? '' : 's'} synced`
        : pushed
          ? ` · ${pushed} save${pushed === 1 ? '' : 's'} uploaded`
          : ''
      const launcher = String(result.launcher || 'the emulator')
      const core = result.core ? ` (${String(result.core)})` : ''
      toast(`Launching ${launcher}${core}${there()}${note}`, 'good')
      playError.value = null
      void queryClient.invalidateQueries({ queryKey: keys.installs })
      void queryClient.invalidateQueries({ queryKey: keys.history })
      void queryClient.invalidateQueries({ queryKey: keys.romSaves(romId) })
      void queryClient.invalidateQueries({ queryKey: keys.romPlaytime(romId) })
    } catch (error) {
      const payload = error instanceof ApiError ? error.payload : {}
      if (payload.needs_emulator_update) {
        updatePrompt.value = { romId, pending: payload.needs_emulator_update as Record<string, unknown> }
      } else if (payload.save_owner) {
        const { name, me } = payload.save_owner as { name?: string; me?: string }
        saveOwnerPrompt.value = { romId: Number(romId), owner: name || 'another account', me: me || '' }
      } else if (payload.save_conflict || payload.save_sync) {
        const detail = payload.save_conflict
          ? 'Saves changed in both places. Nothing was overwritten and the emulator was not started.'
          : 'The save could not be restored, so the emulator was not started on an older save.'
        playError.value = {
          romId: Number(romId),
          message: `${error instanceof Error ? error.message : String(error)} ${detail}`,
          at: Date.now(),
        }
        toast(error instanceof Error ? error.message : String(error), 'bad', 7000)
      } else if (payload.needs_install) {
        playError.value = { romId: Number(romId), message: error instanceof Error ? error.message : String(error), at: Date.now() }
        toast('That game is not installed yet.', 'bad')
      } else {
        const message = error instanceof Error ? error.message : String(error)
        playError.value = { romId: Number(romId), message, at: Date.now() }
        if (typeof payload.open_app === 'string' && payload.open_app) {
          playError.value.openApp = payload.open_app
          playError.value.openAppName = typeof payload.open_app_name === 'string' ? payload.open_app_name : 'the emulator'
        }
        if (payload.needs_storage_access) {
          playError.value.needsStorageAccess = true
        }
        if (typeof payload.needs_emulator_files === 'string' && payload.needs_emulator_files) {
          const name = typeof payload.emulator_name === 'string' && payload.emulator_name
            ? payload.emulator_name
            : 'The emulator'
          playError.value.emulatorFiles = { emulator: payload.needs_emulator_files, name }
        }
        toast(message, 'bad', 7000)
      }
    } finally {
      setBusy(romId, false)
    }
  }

  async function restoreAndPlay(romId: number, saveId: number): Promise<void> {
    try {
      await api.restoreSave(romId, saveId)
      await api.play(romId)
      void queryClient.invalidateQueries({ queryKey: keys.romSaves(romId) })
    } catch (error) {
      const payload = error instanceof ApiError ? error.payload : {}
      if (payload.save_conflict || payload.save_sync) {
        playError.value = {
          romId: Number(romId),
          message: error instanceof Error ? error.message : String(error),
          at: Date.now(),
        }
      }
      toast(error instanceof Error ? error.message : String(error), 'bad')
    }
  }

  async function uninstall(romId: number, removeSaves = true): Promise<boolean> {
    try {
      await api.uninstall(romId, removeSaves)
      toast(`Game removed from ${machineLabel.value}`, 'good')
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: keys.installs }),
        queryClient.invalidateQueries({ queryKey: keys.platforms }),
        queryClient.invalidateQueries({ queryKey: keys.romsRoot }),
        queryClient.invalidateQueries({ queryKey: keys.rom(romId) }),
      ])
      return true
    } catch (error) {
      toast(error instanceof Error ? error.message : String(error), 'bad')
      return false
    }
  }

  async function cancelInstall(jobId: string): Promise<void> {
    await downloads.cancel(jobId)
  }

  async function resetPlaytime(romId: number): Promise<boolean> {
    try {
      await api.resetRomPlaytime(romId)
      void queryClient.invalidateQueries({ queryKey: keys.romPlaytime(romId) })
      void queryClient.invalidateQueries({ queryKey: keys.rom(romId) })
      void queryClient.invalidateQueries({ queryKey: keys.romsRoot })
      void queryClient.invalidateQueries({ queryKey: keys.installs })
      void queryClient.invalidateQueries({ queryKey: keys.history })
      return true
    } catch (error) {
      toast(error instanceof Error ? error.message : String(error), 'bad')
      return false
    }
  }

  function clearPlayError(): void {
    playError.value = null
  }

  return {
    busy,
    playError,
    updatePrompt,
    saveOwnerPrompt,
    installRom,
    cancelInstall,
    playRom,
    restoreAndPlay,
    uninstall,
    resetPlaytime,
    isBusy,
    clearPlayError,
  }
})
