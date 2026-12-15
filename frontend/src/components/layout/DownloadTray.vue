<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useLocalStorage } from '@vueuse/core'
import { useRouter } from 'vue-router'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useUploadsStore } from '@/composables/useUploads'
import { fmtBytes, fmtSpeed, installLabel } from '@/lib/format'
import { SteadyRate } from '@/lib/speed'
import AppIcon from '../ui/AppIcon.vue'

const downloads = useDownloadsStore()
const uploads = useUploadsStore()
const router = useRouter()

/**
 * The tray is app-wide, so a dismissal has to outlive the row it dismissed.
 * Hiding only the rows currently drawn lets the next pulse put finished jobs
 * straight back, and a reload brings them back too. Keep the dismissed ids in
 * local storage; a new transfer has a new id and still gets its own row.
 */
const hiddenKeys = useLocalStorage<string[]>('rommarcade:hidden-transfers', [])
const hidden = computed(() => new Set(hiddenKeys.value))
const rows = computed(() => downloads.jobs.value.filter((job) => !hidden.value.has(`d:${job.id}`)))
const uploadRows = computed(() => uploads.items.value.filter((item) => !hidden.value.has(`u:${item.id}`)))

/**
 * Two kinds of "close".  With nothing running the tray is dismissed outright.
 * With a transfer still going it folds into a pill instead: the bytes keep
 * moving, but nobody is left staring at a panel they asked to put away, and a
 * click on the pill brings it back.  A new transfer opens the tray again so
 * work never starts out hidden.
 */
const minimized = ref(false)
const liveKeys = computed(() => [
  ...downloads.jobs.value.map((job) => `d:${job.id}`),
  ...uploads.items.value.map((item) => `u:${item.id}`),
])

/**
 * Speed is sampled once a second and the label only changes when a three-second
 * window closes (the mean of what it saw). Progress and byte counts stay live;
 * the rate is what used to repaint on every chunk and flicker.
 */
const steady = new SteadyRate(3000)
const shownSpeeds = reactive<Record<string, number>>({})
let sampler = 0

function sampleSpeeds(): void {
  const live = new Set<string>()
  for (const job of rows.value) {
    if (job.status !== 'downloading') continue
    const key = `d:${job.id}`
    live.add(key)
    const rate = steady.push(key, job.speed)
    if (rate !== undefined) shownSpeeds[key] = Math.round(rate)
  }
  for (const item of uploadRows.value) {
    if (item.state !== 'uploading') continue
    const key = `u:${item.id}`
    live.add(key)
    const rate = steady.push(key, item.speed)
    if (rate !== undefined) shownSpeeds[key] = Math.round(rate)
  }
  steady.keep(live)
  for (const key of Object.keys(shownSpeeds)) {
    if (!live.has(key)) delete shownSpeeds[key]
  }
}

onMounted(() => {
  sampleSpeeds()
  sampler = window.setInterval(sampleSpeeds, 1000)
})
onBeforeUnmount(() => window.clearInterval(sampler))

const visible = computed(() => rows.value.length + uploadRows.value.length > 0)
/**
 * What is moving, one line per state, in pipeline order: running work first,
 * waiting work last.  A bare total said "2 transfers" whether both were
 * downloading or one was queued behind it, which is the question the pill is
 * there to answer.
 */
const STATUS_ORDER = ['downloading', 'uploading', 'extracting', 'processing', 'scanning', 'queued'] as const
const ACTIVE_DOWNLOAD = ['queued', 'downloading', 'extracting']
const ACTIVE_UPLOAD = ['queued', 'uploading', 'processing', 'scanning']
const breakdown = computed(() => {
  const counts = new Map<string, number>()
  const bump = (status: string): void => { counts.set(status, (counts.get(status) || 0) + 1) }
  for (const job of rows.value) {
    if (ACTIVE_DOWNLOAD.includes(job.status)) bump(job.status)
  }
  for (const item of uploadRows.value) {
    if (ACTIVE_UPLOAD.includes(item.state)) bump(item.state)
  }
  return STATUS_ORDER
    .filter((status) => counts.has(status))
    .map((status) => ({ status, count: counts.get(status) || 0 }))
})
const count = computed(() => breakdown.value.reduce((total, row) => total + row.count, 0))
const summary = computed(() => breakdown.value.map((row) => `${row.count} ${row.status}`).join(' · '))

function hide(keys: string[]): void {
  // Only a transfer that still exists needs a remembered id.  Keeping keys for
  // rows the store has already dropped let the list grow without bound, and a
  // length cap on top of that pushed live ids back out -- a large upload whose
  // "close" re-drew its first rows forever.
  const live = new Set(liveKeys.value)
  const next = new Set(hiddenKeys.value.filter((key) => live.has(key)))
  for (const key of keys) next.add(key)
  hiddenKeys.value = [...next]
}

function hideAll(): void {
  hide([
    ...rows.value.map((job) => `d:${job.id}`),
    ...uploadRows.value.map((item) => `u:${item.id}`),
  ])
}

/** The head's x: dismiss when the tray is idle, fold it into the pill when not. */
function close(): void {
  if (count.value) {
    minimized.value = true
    return
  }
  minimized.value = false
  hideAll()
}

function dismissDownload(id: string): void {
  hide([`d:${id}`])
  downloads.jobs.value = downloads.jobs.value.filter((entry) => entry.id !== id)
}

function dismissUpload(item: (typeof uploads.items.value)[number]): void {
  hide([`u:${item.id}`])
  uploads.dismiss(item)
}

/** Finished and canceled transfers only: active work and failures stay put. */
const clearable = computed(() =>
  rows.value.filter((job) => ['done', 'canceled'].includes(job.status)).length
  + uploadRows.value.filter((item) => ['done', 'canceled'].includes(String(item.state))).length,
)
const clearing = ref(false)

async function clearAll(): Promise<void> {
  if (!clearable.value) return
  clearing.value = true
  try {
    uploads.clearFinished()
    await downloads.clearFinished()
  } finally {
    clearing.value = false
  }
}

// A transfer that starts while the tray is folded away opens it: new work is
// worth showing, and no transfer should ever begin life hidden behind a pill.
watch(liveKeys, (now, before) => {
  if (!minimized.value) return
  if (now.some((key) => !before.includes(key))) minimized.value = false
})

function downloadNote(job: (typeof downloads.jobs.value)[number]): string {
  if (job.status === 'downloading') {
    const speed = shownSpeeds[`d:${job.id}`] || 0
    return `${fmtBytes(job.received || 0)} of ${fmtBytes(job.total || 0)}${speed ? ` · ${fmtSpeed(speed)}` : ''}`
  }
  if (job.status === 'extracting') return 'Extracting the archive'
  if (job.status === 'queued') return job.platform ? `Queued · ${job.platform}` : 'Queued'
  if (job.status === 'done') return job.message || 'Installed'
  if (job.status === 'canceled') return 'Canceled'
  return job.error || 'The install failed'
}

/** An interrupted row cannot continue by itself: the file was in the browser. */
function resumeUpload(item: (typeof uploads.items.value)[number]): void {
  const platform = uploads.forget(item)
  if (platform) void router.push({ path: `/platform/${encodeURIComponent(platform)}`, query: { upload: '1' } })
}

function uploadNote(item: (typeof uploads.items.value)[number]): string {
  if (item.state === 'interrupted') {
    const size = fmtBytes(item.size)
    return `${fmtBytes(item.sent || 0)} of ${size} sent when the app closed. Add the file again.`
  }
  if (item.state === 'uploading') {
    const speed = shownSpeeds[`u:${item.id}`] || 0
    return `${fmtBytes(item.sent || 0)} of ${fmtBytes(item.size)}${speed ? ` · ${fmtSpeed(speed)}` : ''}`
  }
  if (item.state === 'processing') return item.message || 'RomM is still processing it'
  if (item.state === 'scanning') return `Scanning ${item.platformLabel}`
  if (item.state === 'queued') return `Queued · ${item.platformLabel}`
  if (item.state === 'done') return item.message || 'Uploaded'
  if (item.state === 'canceled') return 'Canceled'
  return item.message || 'The upload failed'
}
</script>

<template>
  <aside v-if="visible && !minimized" class="tray" aria-label="Activities">
    <div class="tray-head">
      <AppIcon name="download" :size="16" />
      Activities
      <!-- One chip per state: a single chip had to be shortened to fit and then
           stopped saying what the panel is there to answer. -->
      <span v-for="row in breakdown" :key="row.status" class="count">{{ row.count }} {{ row.status }}</span>
      <button
        class="btn small ghost"
        type="button"
        :disabled="clearing || !clearable"
        :title="clearable ? 'Remove completed and cancelled transfers from this list' : 'Nothing finished or cancelled to clear'"
        @click="clearAll"
      >
        {{ clearing ? 'Clearing…' : 'Clear All' }}
      </button>
      <button
        class="icon-btn small"
        type="button"
        :title="count ? 'Minimize; transfers keep running' : 'Hide these transfers'"
        :aria-label="count ? 'Minimize the activities panel' : 'Hide these transfers'"
        @click="close"
      >
        <AppIcon :name="count ? 'minus' : 'close'" :size="15" />
      </button>
    </div>
    <div class="jobs">
      <div
        v-for="job in rows"
        :key="`d-${job.id}`"
        class="job"
        :class="job.status === 'error' ? 'error' : job.status === 'done' ? 'done' : ''"
      >
        <div class="job-top">
          <span class="job-name" :title="job.name">{{ job.name || 'Game' }}</span>
          <span class="job-pct">{{ job.status === 'downloading' ? `${Math.round(Number(job.progress || 0) * 100)}%` : job.status === 'done' ? 'Done' : job.status === 'error' ? 'Failed' : installLabel(job) }}</span>
          <button
            v-if="['queued', 'downloading', 'extracting'].includes(job.status)"
            class="x"
            type="button"
            title="Cancel"
            aria-label="Cancel"
            @click="downloads.cancel(job.id)"
          >
            <AppIcon name="close" :size="13" />
          </button>
          <button
            v-else
            class="x"
            type="button"
            title="Dismiss"
            aria-label="Dismiss"
            @click="dismissDownload(job.id)"
          >
            <AppIcon name="close" :size="13" />
          </button>
        </div>
        <div class="bar"><i :style="{ width: `${job.status === 'downloading' ? Math.max(2, Number(job.progress || 0) * 100) : job.status === 'done' ? 100 : 0}%` }" /></div>
        <div class="note">{{ downloadNote(job) }}</div>
      </div>

      <div
        v-for="item in uploadRows"
        :key="`u-${item.id}`"
        class="job"
        :class="item.state === 'error' ? 'error' : item.state === 'done' ? 'done' : item.state === 'processing' ? 'processing' : item.state === 'interrupted' ? 'interrupted' : ''"
      >
        <div class="job-top">
          <span class="job-name" :title="item.name">{{ item.name }}</span>
          <span class="job-pct">
            {{ item.state === 'uploading' || item.state === 'processing' ? `${Math.round(item.percent)}%` : item.state === 'scanning' ? 'Scanning' : item.state === 'done' ? 'Done' : item.state === 'error' ? 'Failed' : item.state === 'canceled' ? 'Canceled' : item.state === 'interrupted' ? 'Interrupted' : 'Queued' }}
          </span>
          <button
            v-if="item.state === 'interrupted'"
            class="btn small"
            type="button"
            title="Open this platform's upload sheet and choose the file again"
            @click="resumeUpload(item)"
          >
            Add again
          </button>
          <button
            v-else-if="['queued', 'uploading'].includes(item.state)"
            class="x"
            type="button"
            title="Cancel upload"
            aria-label="Cancel upload"
            @click="uploads.cancel(item)"
          >
            <AppIcon name="close" :size="13" />
          </button>
          <button
            v-else
            class="x"
            type="button"
            title="Dismiss"
            aria-label="Dismiss"
            @click="dismissUpload(item)"
          >
            <AppIcon name="close" :size="13" />
          </button>
        </div>
        <div class="bar"><i :style="{ width: `${item.percent}%` }" /></div>
        <div class="note">{{ uploadNote(item) }}</div>
      </div>
    </div>
  </aside>

  <button
    v-else-if="visible"
    class="tray-pill"
    :class="{ live: count > 0 }"
    type="button"
    title="Show the activities panel"
    aria-label="Show the activities panel"
    @click="minimized = false"
  >
    <AppIcon name="download" :size="15" />
    <span class="pill-label">{{ count ? summary : 'Activities' }}</span>
    <span v-if="count" class="pill-dot" aria-hidden="true" />
  </button>
</template>