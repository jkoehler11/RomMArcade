import { useQueryClient } from '@tanstack/vue-query'
import { createGlobalState } from '@vueuse/core'
import { computed, ref, watch } from 'vue'
import { api } from '@/api/client'
import { machineId, machineName } from '@/api/machine'
import type { DeeplinkTarget, InstallJob } from '@/api/types'
import { toast } from '@/composables/useToasts'
import { keys } from '@/api/keys'
import { isTauri } from '@/lib/tauri'

const BUSY_MS = 1200
const IDLE_MS = 5000

/**
 * One poll for everything that changes between actions: install jobs and the
 * deep-link queue.  It backs off when the shelf is quiet and stops entirely
 * while the window is hidden.
 */
export const useDownloadsStore = createGlobalState(() => {
  const queryClient = useQueryClient()
  const jobs = ref<InstallJob[]>([])
  const primed = ref(false)
  const seenDone = new Set<string>()
  const seenError = new Set<string>()
  const seenCanceled = new Set<string>()
  const announcedCanceled = new Set<string>()
  let timer: ReturnType<typeof setTimeout> | undefined
  let running = false
  const doneHandlers = new Set<(job: InstallJob) => void>()

  const busy = computed(() =>
    jobs.value.some((job) => ['queued', 'downloading', 'extracting'].includes(job.status)),
  )

  function invalidateAfterInstall(): void {
    void queryClient.invalidateQueries({ queryKey: keys.installs })
    void queryClient.invalidateQueries({ queryKey: keys.platforms })
    void queryClient.invalidateQueries({ queryKey: keys.romsRoot })
    void queryClient.invalidateQueries({ queryKey: keys.romRoot })
  }

  // Another machine's downloads: what it finished before is not news.
  let fresh = false
  watch(machineId, () => {
    jobs.value = []
    for (const set of [seenDone, seenError, seenCanceled, announcedCanceled]) set.clear()
    primed.value = false
    fresh = true
    void refresh()
  }, { flush: 'sync' })

  function settle(next: InstallJob[]): void {
    fresh = false
    for (const job of next) {
      const key = `${job.id}:${job.status}`
      if (job.status === 'done') seenDone.add(key)
      if (job.status === 'error') seenError.add(key)
      if (job.status === 'canceled') seenCanceled.add(key)
    }
  }

  function apply(next: InstallJob[]): void {
    if (fresh) settle(next)
    const hadJobs = jobs.value.length > 0
    jobs.value = next
    for (const job of next) {
      const key = `${job.id}:${job.status}`
      if (job.status === 'done' && !seenDone.has(key)) {
        seenDone.add(key)
        toast(`${job.name || 'Game'} installed${machineName.value ? ` on ${machineName.value}` : ''}`, 'good')
        invalidateAfterInstall()
        for (const handler of doneHandlers) handler(job)
      }
      if (job.status === 'error' && !seenError.has(key)) {
        seenError.add(key)
        toast(job.error || `${job.name || 'Game'} could not be installed`, 'bad', 7000)
      }
      if (job.status === 'canceled') {
        // Cancel is a terminal state like done/error, and the job stays in the
        // list until restart: without remembering it this toasted on every
        // 5 s pulse, forever.
        const key = `${job.id}:${job.status}`
        if (!seenCanceled.has(key)) {
          seenCanceled.add(key)
          if (primed.value) {
            announcedCanceled.add(key)
            toast(`${job.name || 'Install'} cancelled`, 'info')
          }
        }
      }
    }
    // Only the pulse that empties the queue means "the install finished"; an
    // idle tray is the normal state, and invalidating the library on every
    // 5 s pulse threw away the 60 s refetch timer that is meant to do this.
    if (primed.value && hadJobs && !next.length) invalidateAfterInstall()
  }

  async function pollPulse(onDeeplink?: (target: DeeplinkTarget) => void): Promise<void> {
    if (document.hidden) return
    let data
    const asked = machineId.value
    try {
      data = await api.pulse()
    } catch {
      return
    }
    // An answer from the machine picked before is not this one's.
    if (asked === machineId.value) {
      apply(data.downloads || [])
      primed.value = true
    }
    for (const notice of data.phones || []) {
      if (notice.action === 'uninstall') {
        toast(`${notice.game || 'A game'} was uninstalled from ${notice.phone}`, 'info', 7000)
        invalidateAfterInstall()
      } else {
        toast(`${notice.phone} no longer manages this machine`, 'info', 7000)
      }
    }
    for (const notice of data.requests || []) {
      const game = notice.game || 'A game'
      if (notice.action === 'install') toast(`${game} was sent from RomM and is downloading`, 'info', 7000)
      else toast(`${game} was sent from RomM, but it can't be installed here. ${notice.reason || ''}`.trim(), 'bad', 9000)
    }
    if (data.deeplink && onDeeplink) onDeeplink(data.deeplink)
    // The desktop shell keeps its own URL queue in the Rust core (the sidecar
    // pulse's deeplink is always empty in a Tauri window), so ask it too.
    if (isTauri()) {
      try {
        const link = await api.deeplink()
        if (link.target && onDeeplink) onDeeplink(link.target)
      } catch {
        /* the next pulse retries */
      }
    }
  }

  function schedule(onDeeplink?: (target: DeeplinkTarget) => void): void {
    clearTimeout(timer)
    const delay = busy.value ? BUSY_MS : IDLE_MS
    timer = setTimeout(async () => {
      await pollPulse(onDeeplink)
      if (running) schedule(onDeeplink)
    }, delay)
  }

  function start(onDeeplink?: (target: DeeplinkTarget) => void): void {
    if (running) return
    running = true
    schedule(onDeeplink)
  }

  function stop(): void {
    running = false
    clearTimeout(timer)
  }

  /** Draw the tray immediately after an install starts, without waiting a tick. */
  async function refresh(): Promise<void> {
    const asked = machineId.value
    try {
      const next = (await api.downloads()).downloads || []
      if (asked === machineId.value) apply(next)
    } catch {
      /* the next poll will retry */
    }
  }

  async function cancel(id: string): Promise<void> {
    try {
      const name = jobs.value.find((job) => job.id === id)?.name || ''
      await api.cancelDownload(id)
      // Claim the announcement before refresh() applies the canceled row, so
      // the poll path cannot toast the same cancel a second time.
      const key = `${id}:canceled`
      const alreadyAnnounced = announcedCanceled.has(key)
      seenCanceled.add(key)
      announcedCanceled.add(key)
      await refresh()
      if (!alreadyAnnounced) toast(`${name || 'Install'} cancelled`, 'info')
    } catch (error) {
      toast(error instanceof Error ? error.message : String(error), 'bad')
    }
  }

  /** Drop completed and canceled rows on the server and in this store. */
  async function clearFinished(): Promise<number> {
    try {
      const removed = jobs.value
        .filter((job: InstallJob) => ['done', 'canceled'].includes(job.status))
        .map((job: InstallJob) => job.id)
      const result = await api.clearDownloads()
      apply(result.downloads || [])
      for (const id of removed) {
        for (const set of [seenDone, seenError, seenCanceled, announcedCanceled]) {
          for (const key of [...set]) {
            if (key.startsWith(`${id}:`)) set.delete(key)
          }
        }
      }
      return Number(result.cleared ?? removed.length) || 0
    } catch (error) {
      toast(error instanceof Error ? error.message : String(error), 'bad')
      return 0
    }
  }

  return { jobs, busy, apply, pollPulse, start, stop, refresh, cancel, clearFinished, onJobDone }

  function onJobDone(handler: (job: InstallJob) => void): () => void {
    doneHandlers.add(handler)
    return () => doneHandlers.delete(handler)
  }
})
