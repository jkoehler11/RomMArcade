<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive } from 'vue'
import { useLocalStorage } from '@vueuse/core'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useUploadsStore } from '@/composables/useUploads'
import { fmtBytes, fmtSpeed, installLabel } from '@/lib/format'
import { SteadyRate } from '@/lib/speed'
import AppIcon from '../ui/AppIcon.vue'

const downloads = useDownloadsStore()
const uploads = useUploadsStore()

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
const activeDownloads = computed(() =>
  rows.value.filter((job) => ['queued', 'downloading', 'extracting'].includes(job.status)).length,
)
const activeUploads = computed(() =>
  uploadRows.value.filter((item) => ['queued', 'uploading', 'processing', 'scanning'].includes(item.state)).length,
)
const count = computed(() => activeDownloads.value + activeUploads.value)

function hide(keys: string[]): void {
  const next = new Set(hiddenKeys.value)
  for (const key of keys) next.add(key)
  // Keep the list bounded; ids are small and the oldest are no longer useful.
  hiddenKeys.value = [...next].slice(-200)
}

function hideAll(): void {
  hide([
    ...rows.value.map((job) => `d:${job.id}`),
    ...uploadRows.value.map((item) => `u:${item.id}`),
  ])
}

function dismissDownload(id: string): void {
  hide([`d:${id}`])
  downloads.jobs.value = downloads.jobs.value.filter((entry) => entry.id !== id)
}

function dismissUpload(item: (typeof uploads.items.value)[number]): void {
  hide([`u:${item.id}`])
  uploads.dismiss(item)
}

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

function uploadNote(item: (typeof uploads.items.value)[number]): string {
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
  <aside v-if="visible" class="tray" aria-label="Downloads">
    <div class="tray-head">
      <AppIcon name="download" :size="16" />
      Downloads
      <span v-if="count" class="count">{{ count }}</span>
      <button
        class="icon-btn small"
        type="button"
        title="Hide these transfers"
        aria-label="Hide"
        @click="hideAll"
      >
        <AppIcon name="close" :size="15" />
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
        <div class="note">{{ job.status === 'extracting' ? 'Extracting' : '' }}{{ downloadNote(job) }}</div>
      </div>

      <div
        v-for="item in uploadRows"
        :key="`u-${item.id}`"
        class="job"
        :class="item.state === 'error' ? 'error' : item.state === 'done' ? 'done' : item.state === 'processing' ? 'processing' : ''"
      >
        <div class="job-top">
          <span class="job-name" :title="item.name">{{ item.name }}</span>
          <span class="job-pct">
            {{ item.state === 'uploading' || item.state === 'processing' ? `${Math.round(item.percent)}%` : item.state === 'scanning' ? 'Scanning' : item.state === 'done' ? 'Done' : item.state === 'error' ? 'Failed' : item.state === 'canceled' ? 'Canceled' : 'Queued' }}
          </span>
          <button
            v-if="['queued', 'uploading'].includes(item.state)"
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
</template>
