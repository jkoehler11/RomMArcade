import { createGlobalState } from '@vueuse/core'
import { computed, ref, watch } from 'vue'
import { api } from '@/api/client'
import type { EmulationJob, EmulatorUpdates, UpdateInfo } from '@/api/types'
import { sinceLabel } from '@/lib/format'
import { useStatusStore } from '@/composables/useStatus'
import { toast } from '@/composables/useToasts'

const ACTIVE = ['downloading', 'installing', 'restarting']
const RESTARTS = ['appimage', 'bundle', 'windows']

export function isTerminalJob(job: EmulationJob | null | undefined): boolean {
  return !job || ['succeeded', 'failed', 'canceled', 'cancelled'].includes(job.state)
}

export async function watchEmulationJob(
  id: string,
  onTick?: (job: EmulationJob) => void,
): Promise<EmulationJob | null> {
  // A self-update restarts the service under a running job, so one unanswered
  // poll is not the end of the job.  Only give up when the service stays away.
  let misses = 0
  for (;;) {
    let job: EmulationJob | null = null
    try {
      job = (await api.emulationJob(id)).job
      misses = 0
    } catch {
      if (++misses > 30) return null
      await new Promise((resolve) => setTimeout(resolve, 1000))
      continue
    }
    onTick?.(job)
    if (isTerminalJob(job)) return job
    await new Promise((resolve) => setTimeout(resolve, 900))
  }
}

/**
 * The top-right button answers two questions at once: is RomMArcade current,
 * and is an emulator EmuLibrary installed behind its upstream release?
 */
export const useUpdatesStore = createGlobalState(() => {
  const statusStore = useStatusStore()
  const checking = ref(false)
  const error = ref('')
  const emulatorUpdates = ref<EmulatorUpdates | null>(null)
  const emulatorUpdatesLoading = ref(false)
  // "Hide" on the failed-update banner lasts for this session, and one flag
  // covers both places the card appears (the updates sheet and About).
  const failedHidden = ref(false)

  const info = computed<UpdateInfo | null>(() => statusStore.status.value?.update ?? null)
  const jobActive = computed(() => Boolean(info.value?.job && ACTIVE.includes(info.value.job.status)))
  // Two answers describe the same thing: the list this window last loaded and
  // the count in the status snapshot.  The newer one wins, or the pill keeps
  // claiming an update the dialog no longer lists (and the other way round).
  const emulatorCount = computed(() => {
    const snapshot = statusStore.status.value?.emulator_updates
    const loaded = emulatorUpdates.value
    const snapshotAt = snapshot?.checked_at || ''
    const loadedAt = loaded?.checked_at || ''
    if (loaded && (!snapshotAt || loadedAt >= snapshotAt)) return loaded.updates?.length ?? 0
    return Number(snapshot?.count ?? 0)
  })

  // The Updates destination carries the number of things waiting: the app
  // release itself when there is one, plus every emulator behind its channel.
  // It counts an app update even after "Remind me later" - the badge says an
  // update exists, not that the notice was dismissed.
  const appUpdateCount = computed(() => (info.value?.available ? 1 : 0))
  const availableCount = computed(() => appUpdateCount.value + emulatorCount.value)
  const badgeTitle = computed(() => {
    const parts: string[] = []
    if (appUpdateCount.value) {
      parts.push(`RomMArcade ${info.value?.latest ? `${info.value.latest} ` : ''}update`)
    }
    if (emulatorCount.value) {
      parts.push(`${emulatorCount.value} emulator update${emulatorCount.value === 1 ? '' : 's'}`)
    }
    return parts.join(' · ')
  })

  function apply(next: UpdateInfo): void {
    if (statusStore.status.value) statusStore.status.value.update = next
  }

  // The service downloads an update on a worker thread and writes its bytes
  // into `job`; one install response is only the 0% first frame.  Follow the
  // job while it is active so the modal and the Updates tab show real
  // progress (and so a failure or a finished download lands without a reload).
  let following = false
  async function followJob(): Promise<void> {
    if (following) return
    following = true
    try {
      while (jobActive.value) {
        await new Promise((resolve) => setTimeout(resolve, 900))
        try {
          apply((await api.update()).update)
        } catch {
          // The service is restarting under the job; waitForRestart owns the
          // reload and the next poll can try again.
        }
      }
    } finally {
      following = false
    }
  }
  watch(jobActive, (active) => {
    if (active) void followJob()
  }, { immediate: true })

  function hideFailed(): void {
    failedHidden.value = true
  }

  async function check({ force = true, quiet = false } = {}): Promise<void> {
    if (checking.value) return
    checking.value = true
    try {
      const result = await api.checkUpdate(force)
      apply(result.update)
      error.value = ''
      const current = info.value
      if (!quiet) {
        if (current?.available && !current.dismissed) {
          toast(`RomMArcade ${current.latest} is available. Open Updates to install it.`, 'info', 6000)
        } else {
          toast(current?.error ? `Update check failed: ${current.error}` : 'RomMArcade is up to date',
            current?.error ? 'bad' : 'good', 5000)
        }
      }
    } catch (err) {
      error.value = err instanceof Error ? err.message : String(err)
      if (!quiet) toast(`Update check failed: ${error.value}`, 'bad', 6000)
    } finally {
      checking.value = false
    }
  }

  async function install(): Promise<void> {
    const current = info.value
    const startedAt = statusStore.status.value?.started
    try {
      const result = await api.installUpdate()
      apply(result.update)
      // A bundle or AppImage restarts the service; wait for it to come back.
      if (current && RESTARTS.includes(current.install_kind || '')) {
        void waitForRestart(startedAt)
      }
    } catch (err) {
      toast(err instanceof Error ? err.message : String(err), 'bad')
    }
  }

  async function waitForRestart(startedBefore: number | undefined): Promise<void> {
    const began = Date.now()
    let wentDown = false
    while (Date.now() - began < 120_000) {
      await new Promise((resolve) => setTimeout(resolve, 800))
      let probe: { started?: number } | null = null
      try {
        probe = await api.status()
      } catch {
        wentDown = true
        continue
      }
      if (wentDown || (startedBefore && probe.started && probe.started !== startedBefore)) {
        location.reload()
        return
      }
      if (Date.now() - began > 15_000) break
    }
  }

  async function dismiss(dismissed: boolean): Promise<void> {
    const current = info.value
    try {
      const result = await api.dismissUpdate(dismissed ? current?.latest || '' : '')
      apply(result.update)
    } catch (err) {
      toast(err instanceof Error ? err.message : String(err), 'bad')
    }
  }

  async function loadEmulatorUpdates(force = false): Promise<void> {
    emulatorUpdatesLoading.value = true
    try {
      emulatorUpdates.value = await api.emulatorUpdates(force)
    } catch (err) {
      emulatorUpdates.value = {
        updates: [], manual: [], system: [],
        error: err instanceof Error ? err.message : String(err),
      }
    } finally {
      emulatorUpdatesLoading.value = false
    }
    if (statusStore.status.value) {
      const list = emulatorUpdates.value?.updates || []
      statusStore.status.value.emulator_updates = {
        checked: true,
        count: list.length,
        checked_at: emulatorUpdates.value?.checked_at || '',
        error: emulatorUpdates.value?.error || '',
      }
    }
  }

  async function startEmulatorUpdate(
    emulator: string,
    appId = '',
    onTick?: (job: EmulationJob) => void,
  ): Promise<EmulationJob | null> {
    const result = await api.updateEmulator({ emulator, app_id: appId })
    // Report the job the moment it exists: the row it came from has to show
    // progress (and stop taking clicks) while the download runs, not after it.
    onTick?.(result.job)
    const job = await watchEmulationJob(result.job.id, onTick)
    // Whatever happened to the polling, the machine changed: re-read it.
    await loadEmulatorUpdates(true).catch(() => undefined)
    return job
  }

  const label = computed(() => {
    const current = info.value
    const job = current?.job
    if (jobActive.value && job) {
      if (job.status === 'downloading') return `Updating ${Math.max(1, Math.round(Number(job.progress) || 0))}%`
      if (job.status === 'installing') return 'Installing…'
      if (job.status === 'restarting' && current?.install_kind === 'windows') return 'Updating…'
      return 'Restarting…'
    }
    if (checking.value) return 'Checking…'
    if (current?.available && !current.dismissed) {
      return emulatorCount.value ? `Updates · ${emulatorCount.value + 1}` : `Update ${current.latest}`
    }
    if (emulatorCount.value) return `${emulatorCount.value} emulator update${emulatorCount.value === 1 ? '' : 's'}`
    if (current?.error || error.value) return 'Check failed'
    if (current?.checked_at) return 'Up to date'
    return 'Check for updates'
  })

  const glyph = computed<'refresh' | 'download' | 'alert' | 'check' | ''>(() => {
    const current = info.value
    if (jobActive.value || checking.value) return ''
    if (current?.available && !current.dismissed) return 'download'
    if (emulatorCount.value) return 'download'
    if (current?.error || error.value) return 'alert'
    if (current?.checked_at) return 'check'
    return 'refresh'
  })

  const classes = computed(() => {
    const current = info.value
    if (jobActive.value) return ['busy']
    if (checking.value) return ['busy']
    if (current?.available && !current.dismissed) return ['hot']
    if (emulatorCount.value) return ['hot']
    if (current?.error || error.value) return ['warn']
    if (current?.checked_at) return ['current']
    return ['quiet']
  })

  const title = computed(() => {
    const current = info.value
    if (jobActive.value) return current?.job?.message || 'An update is being installed.'
    if (checking.value) return 'Asking GitHub for the newest release…'
    if (current?.available && !current.dismissed) {
      return `RomMArcade ${current.latest} is available`
        + (emulatorCount.value ? `, and ${emulatorCount.value} emulator update${emulatorCount.value === 1 ? '' : 's'}` : '')
        + '. Click to review them.'
    }
    if (current?.error || error.value) {
      const msg = String(current?.error || error.value).replace(/\.$/, '')
      return `${msg}. Click to try again.`
    }
    if (current?.checked_at) return `RomMArcade ${current.current || ''} is the newest release. Checked ${sinceLabel(current.checked_at)}. Click to check again.`
    return 'Ask GitHub for the newest release'
  })

  return {
    checking,
    error,
    info,
    emulatorUpdates,
    emulatorUpdatesLoading,
    emulatorCount,
    availableCount,
    badgeTitle,
    jobActive,
    label,
    glyph,
    classes,
    title,
    check,
    install,
    dismiss,
    loadEmulatorUpdates,
    startEmulatorUpdate,
    apply,
    failedHidden,
    hideFailed,
  }
})