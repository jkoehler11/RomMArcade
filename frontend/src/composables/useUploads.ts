import { useQueryClient } from '@tanstack/vue-query'
import { createGlobalState } from '@vueuse/core'
import { computed, markRaw, reactive, ref, watch } from 'vue'
import { api } from '@/api/client'
import type { Platform } from '@/api/types'
import { keys } from '@/api/keys'
import { useKept } from '@/lib/kept'
import { SpeedMeter } from '@/lib/speed'
import { toast } from '@/composables/useToasts'

export type UploadState = 'queued' | 'uploading' | 'processing' | 'scanning' | 'done' | 'error' | 'canceled' | 'interrupted'

export interface UploadItem {
  id: string
  /** Null for a row restored from a previous session: the bytes are gone. */
  file: File | null
  name: string
  size: number
  percent: number
  sent: number
  speed: number
  state: UploadState
  platform: string
  platformLabel: string
  message: string
  startedAt: number
  finishedAt: number
  meter: SpeedMeter
  request: XMLHttpRequest | null
}

const SCAN_DONE = ['finished', 'complete', 'completed', 'success', 'succeeded']
const SCAN_FAILED = ['failed', 'error', 'stopped', 'canceled', 'cancelled']
const LIVE_STATES = ['queued', 'uploading', 'processing', 'scanning']

/**
 * What an unfinished upload looks like on disk, so a closed app does not forget
 * it.  The file itself cannot be stored: the bytes live in the browser's File
 * handle, and that handle does not survive the window.  So the record says what
 * was being sent and how far it got, and the tray offers the file again.
 */
interface PendingUpload {
  id: string
  name: string
  size: number
  sent: number
  platform: string
  platformLabel: string
  startedAt: number
}

let sequence = 0
/**
 * Upload ids live in local storage for as long as the tray remembers a
 * dismissal, but the counter restarts with the page.  Prefixing the run keeps
 * yesterday's `up-3` from hiding this session's third upload.
 */
const run = Date.now().toString(36)

/**
 * Uploads are background transfers, not modal tasks: closing the sheet hands
 * the rows to the Activities tray and the transfer keeps going.  The queue is
 * therefore owned here, above both surfaces, and the sheet only draws it.
 */
export const useUploadsStore = createGlobalState(() => {
  const queryClient = useQueryClient()
  const pending = useKept<PendingUpload[]>('rommarcade:pending-uploads', [])
  const items = ref<UploadItem[]>(restore() as UploadItem[])

  /** Unfinished uploads from a previous session, as "interrupted" rows. */
  function restore(): UploadItem[] {
    return (pending.value || []).map((row) => reactive({
      id: row.id,
      file: null,
      name: row.name,
      size: row.size,
      percent: row.size ? Math.min(100, (row.sent / row.size) * 100) : 0,
      sent: row.sent,
      speed: 0,
      state: 'interrupted' as UploadState,
      platform: row.platform,
      platformLabel: row.platformLabel,
      message: 'Interrupted when the app closed',
      startedAt: row.startedAt,
      finishedAt: 0,
      meter: markRaw(new SpeedMeter()),
      request: null,
    }))
  }

  // Only state changes are written: progress arrives in bursts, and a write per
  // chunk would put local storage on the upload's hot path.
  watch(
    () => items.value.map((item) => `${item.id}:${item.state}`).join('|'),
    () => {
      pending.value = items.value
        .filter((item) => LIVE_STATES.includes(item.state))
        .map((item) => ({
          id: item.id,
          name: item.name,
          size: item.size,
          sent: item.sent,
          platform: item.platform,
          platformLabel: item.platformLabel,
          startedAt: item.startedAt,
        }))
    },
  )

  const active = computed(() => items.value.some((item) => LIVE_STATES.includes(item.state)))

  /** Drop an interrupted row and hand back the platform it belonged to. */
  function forget(item: UploadItem): string {
    items.value = items.value.filter((entry) => entry !== item)
    return item.platform
  }

  function makeItem(file: File, platform: Platform): UploadItem {
    return reactive({
      id: `up-${run}-${++sequence}`,
      file,
      name: file.name,
      size: file.size,
      percent: 0,
      sent: 0,
      speed: 0,
      state: 'queued' as UploadState,
      platform: platform.fs_slug || platform.slug,
      platformLabel: platform.display_name || platform.name || platform.fs_slug || 'this platform',
      message: '',
      startedAt: 0,
      finishedAt: 0,
      meter: markRaw(new SpeedMeter()),
      request: null,
    })
  }

  function queueFor(platform: Platform, files: File[]): UploadItem[] {
    const queued = files.map((file) => makeItem(file, platform))
    items.value = [
      ...items.value.filter((item) => !['done', 'error', 'canceled', 'interrupted'].includes(item.state)),
      ...queued,
    ]
    return queued
  }

  function addToQueue(queue: UploadItem[], files: File[], platform: Platform): void {
    for (const file of files) {
      if (queue.some((item) => item.name === file.name && item.size === file.size)) continue
      const item = makeItem(file, platform)
      queue.push(item)
      items.value = [...items.value, item]
    }
  }

  function remove(item: UploadItem, queue?: UploadItem[]): void {
    if (queue) {
      const at = queue.indexOf(item)
      if (at >= 0) queue.splice(at, 1)
    }
    items.value = items.value.filter((entry) => entry !== item)
  }

  function cancel(item: UploadItem): void {
    if (!['queued', 'uploading'].includes(item.state)) return
    item.state = 'canceled'
    item.finishedAt = Date.now()
    try {
      item.request?.abort()
    } catch {
      /* the request may have finished between the click and the abort */
    }
  }

  function dismiss(item: UploadItem): void {
    items.value = items.value.filter((entry) => entry !== item)
  }

  /** Drop finished and canceled uploads; failed and live rows stay. */
  function clearFinished(): void {
    items.value = items.value.filter((entry: UploadItem) => !['done', 'canceled'].includes(entry.state))
  }

  function send(item: UploadItem): Promise<Record<string, unknown>> {
    return new Promise((resolve, reject) => {
      const request = new XMLHttpRequest()
      item.request = request
      request.open(
        'POST',
        `/api/platforms/${encodeURIComponent(item.platform)}/upload?name=${encodeURIComponent(item.name)}`,
      )
      request.setRequestHeader('Content-Type', 'application/octet-stream')
      request.upload.addEventListener('progress', (event) => {
        if (!event.lengthComputable || item.state === 'canceled') return
        item.percent = Math.min(100, (event.loaded / event.total) * 100)
        item.sent = event.loaded
        item.size = event.total || item.size
        // A trailing window, not the gap since the last event: upload progress
        // arrives in bursts and a per-event delta reads as several times the
        // link's real rate.
        item.speed = item.meter.push(event.loaded, performance.now())
      })
      // The body is on this machine.  What follows is the service writing it to
      // RomM and waiting for /complete to assemble the chunks, which for a big
      // ROM runs for minutes with nothing to report.  Say 100% and call it
      // processing instead of squatting on 99% until the answer arrives.
      request.upload.addEventListener('load', () => {
        if (item.state !== 'uploading') return
        item.percent = 100
        item.sent = item.size
        item.speed = 0
        item.state = 'processing'
        item.message = 'RomM is still processing it'
      })
      request.addEventListener('load', () => {
        item.request = null
        if (request.status >= 200 && request.status < 300) {
          let payload: Record<string, unknown> = {}
          try {
            payload = JSON.parse(request.responseText || '{}') as Record<string, unknown>
          } catch {
            payload = {}
          }
          resolve(payload)
        } else {
          let message = `Upload failed (${request.status})`
          try {
            message = String((JSON.parse(request.responseText) as { error?: string }).error || message)
          } catch {
            /* keep the status text */
          }
          reject(new Error(message))
        }
      })
      request.addEventListener('error', () => {
        item.request = null
        reject(new Error('The upload connection dropped.'))
      })
      request.addEventListener('abort', () => {
        item.request = null
        reject(new Error('Cancelled.'))
      })
      request.send(item.file)
    })
  }

  async function waitForScan(platform: Platform, tasks: string[], scanError: string): Promise<void> {
    const label = platform.display_name || platform.name || platform.fs_slug
    if (scanError) {
      toast(`RomM could not queue the scan: ${scanError}. The files are on the server; the next scan will find them.`, 'bad', 9000)
    }
    for (const task of tasks) {
      const began = Date.now()
      while (Date.now() - began < 15 * 60 * 1000) {
        let status = ''
        try {
          const payload = (await api.scanTask(task)).task || {}
          status = String(payload.status || payload.state || '').toLowerCase()
        } catch {
          break
        }
        if (SCAN_DONE.includes(status)) break
        if (SCAN_FAILED.includes(status)) {
          toast(`RomM's scan of ${label} stopped: ${status}`, 'bad', 7000)
          break
        }
        await new Promise((resolve) => setTimeout(resolve, 1500))
      }
    }
    await queryClient.invalidateQueries({ queryKey: keys.romsRoot })
    await queryClient.invalidateQueries({ queryKey: keys.platforms })
    await queryClient.invalidateQueries({ queryKey: keys.roms({ platform: platform.fs_slug || platform.slug, fresh: 1 }) })
  }

  /**
   * Upload the queue one file at a time.  `onProgress` lets the open sheet say
   * "2 of 5 uploaded"; the tray reads the same items without a callback.
   */
  async function uploadAll(
    queue: UploadItem[],
    platform: Platform,
    onProgress?: (done: number, total: number, failed: number) => void,
  ): Promise<{ uploaded: number; failed: number; skipped: number }> {
    let uploaded = 0
    let present = 0
    let failed = 0
    let skipped = 0
    const scanTasks: string[] = []
    let scanError = ''
    for (const item of [...queue]) {
      if (item.state === 'done') {
        uploaded += 1
        continue
      }
      if (item.state === 'canceled') {
        skipped += 1
        continue
      }
      item.state = 'uploading'
      item.percent = 0
      item.sent = 0
      item.speed = 0
      item.message = ''
      item.meter.reset()
      item.startedAt = Date.now()
      try {
        // Ask first: RomM refuses a duplicate name at upload/start, and a
        // refusal that arrives while the browser is still writing the body
        // reaches it as a dropped connection.  A file that is already there
        // needs a scan, not a second transfer.
        const check = await api.checkUpload(item.platform, item.name, item.size)
        if (check.exists) {
          item.state = 'scanning'
          item.percent = 100
          item.sent = item.size
          item.message = 'Already on the server'
          if (check.scan_task) scanTasks.push(String(check.scan_task))
          if (check.scan_error) scanError = String(check.scan_error)
          present += 1
          uploaded += 1
          onProgress?.(uploaded, queue.length, failed)
          continue
        }
        const answer = await send(item)
        item.message = ''
        item.state = 'scanning'
        item.percent = 100
        item.sent = item.size
        if (answer.scan_task) scanTasks.push(String(answer.scan_task))
        if (answer.scan_error) scanError = String(answer.scan_error)
        uploaded += 1
      } catch (error) {
        if ((item.state as UploadState) === 'canceled') {
          skipped += 1
        } else {
          item.state = 'error'
          item.message = error instanceof Error ? error.message : String(error)
          failed += 1
        }
      }
      onProgress?.(uploaded, queue.length, failed)
    }
    if (uploaded) {
      const sent = uploaded - present
      const parts = [
        sent ? `${sent} file${sent === 1 ? '' : 's'} uploaded` : '',
        present ? `${present} already on the server` : '',
      ].filter(Boolean)
      toast(
        `${parts.join(', ')}. RomM is scanning ${platform.display_name || platform.name}.`,
        'good',
        6000,
      )
      await waitForScan(platform, scanTasks, scanError)
      for (const item of queue) {
        if (item.state === 'scanning') {
          item.state = 'done'
          item.finishedAt = Date.now()
        }
      }
    } else if (failed || skipped) {
      const first = queue.find((item) => item.state === 'error')
      toast(
        failed
          ? `${failed} upload${failed === 1 ? '' : 's'} failed${first?.message ? `: ${first.message}` : ''}`
          : 'Upload canceled.',
        failed ? 'bad' : 'info',
        9000,
      )
    }
    return { uploaded, failed, skipped }
  }

  return { items, active, forget, queueFor, addToQueue, remove, cancel, dismiss, clearFinished, uploadAll }
})