<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import type { InstallJob } from '@/api/types'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useUploadsStore, type UploadItem } from '@/composables/useUploads'
import { fmtBytes, fmtSpeed, installLabel } from '@/lib/format'
import type { IconName } from '@/components/ui/icons'
import AppIcon from '@/components/ui/AppIcon.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import PageHeader from '@/components/ui/PageHeader.vue'

/**
 * The Activities page: both transfer queues this machine runs — installs and
 * firmware downloads, plus uploads sent from a platform's Upload game sheet.
 * Rows live for the run that started them (unfinished downloads resume on the
 * next launch; interrupted uploads stay so their file can be chosen again).
 */
const downloads = useDownloadsStore()
const uploads = useUploadsStore()
const router = useRouter()
const refreshing = ref(false)
const cancelling = ref('')
const clearing = ref(false)

const ACTIVE_DOWNLOAD = ['queued', 'downloading', 'verifying', 'extracting']
const ACTIVE_UPLOAD = ['queued', 'uploading', 'processing', 'scanning']

const jobs = computed<InstallJob[]>(() => downloads.jobs.value || [])
const uploadItems = computed<UploadItem[]>(() => uploads.items.value || [])
const hasAny = computed(() => jobs.value.length > 0 || uploadItems.value.length > 0)

const activeDownloads = computed(() => jobs.value.filter((job) => ACTIVE_DOWNLOAD.includes(job.status)))
const recentDownloads = computed(() => jobs.value.filter((job) => !ACTIVE_DOWNLOAD.includes(job.status)))
const activeUploads = computed(() => uploadItems.value.filter((item) => ACTIVE_UPLOAD.includes(item.state)))
const recentUploads = computed(() => uploadItems.value.filter((item) => !ACTIVE_UPLOAD.includes(item.state)))

const activeCount = computed(() => activeDownloads.value.length + activeUploads.value.length)
const doneCount = computed(() =>
  jobs.value.filter((job) => job.status === 'done').length
  + uploadItems.value.filter((item) => item.state === 'done').length,
)
const failedCount = computed(() =>
  jobs.value.filter((job) => job.status === 'error').length
  + uploadItems.value.filter((item) => item.state === 'error').length,
)

const sub = computed(() => {
  if (!hasAny.value) return 'Installs, firmware and uploads appear here while they run.'
  const parts = [`${activeCount.value} in progress`]
  if (doneCount.value) parts.push(`${doneCount.value} completed`)
  if (failedCount.value) parts.push(`${failedCount.value} failed`)
  return `${parts.join(' · ')} · kept for this run of the app`
})

function percent(job: InstallJob): number {
  if (job.status === 'done') return 100
  return Math.max(0, Math.min(100, Math.round(Number(job.progress || 0) * 100)))
}

function statusLabel(job: InstallJob): string {
  if (job.status === 'downloading') return `${percent(job)}%`
  if (job.status === 'extracting') return 'Extracting'
  if (job.status === 'verifying') return 'Verifying'
  if (job.status === 'queued') return 'Queued'
  if (job.status === 'done') return 'Done'
  if (job.status === 'error') return 'Failed'
  if (job.status === 'canceled') return 'Canceled'
  return installLabel(job)
}

function statusClass(job: InstallJob): string {
  if (job.status === 'done') return 'done'
  if (job.status === 'error') return 'error'
  if (job.status === 'canceled') return 'canceled'
  if (job.status === 'queued') return 'queued'
  return 'active'
}

function detailLine(job: InstallJob): string {
  if (job.status === 'downloading') {
    const speed = fmtSpeed(job.speed)
    return `${fmtBytes(job.received || 0)} of ${fmtBytes(job.total || 0)}${speed ? ` · ${speed}` : ''}`
  }
  if (job.status === 'extracting') return 'Extracting the archive'
  if (job.status === 'verifying') return 'Checking the downloaded file'
  if (job.status === 'queued') return job.platform ? `Waiting to start · ${job.platform}` : 'Waiting to start'
  if (job.status === 'done') return job.message || (job.kind === 'bios' ? 'Saved to the BIOS folder' : 'Installed')
  if (job.status === 'canceled') return 'Canceled before it finished'
  return job.error || 'The download failed'
}

function kindLabel(job: InstallJob): string {
  return job.kind === 'bios' ? 'BIOS' : 'Game'
}

function clock(ts: number | null | undefined): string {
  if (!ts) return ''
  const date = new Date(Number(ts) * 1000)
  return Number.isNaN(date.getTime())
    ? ''
    : date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function formatClock(ts: number | null | undefined): string {
  if (!ts) return ''
  const date = new Date(Number(ts))
  return Number.isNaN(date.getTime())
    ? ''
    : date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function uploadPercent(item: UploadItem): number {
  if (item.state === 'done') return 100
  return Math.max(0, Math.min(100, Math.round(Number(item.percent || 0))))
}

function uploadStatusLabel(item: UploadItem): string {
  if (item.state === 'uploading') return `${uploadPercent(item)}%`
  if (item.state === 'processing') return 'Processing'
  if (item.state === 'scanning') return 'Scanning'
  if (item.state === 'queued') return 'Queued'
  if (item.state === 'done') return 'Done'
  if (item.state === 'error') return 'Failed'
  if (item.state === 'canceled') return 'Canceled'
  if (item.state === 'interrupted') return 'Interrupted'
  return 'Queued'
}

function uploadStatusClass(item: UploadItem): string {
  if (item.state === 'done') return 'done'
  if (item.state === 'error') return 'error'
  if (item.state === 'canceled') return 'canceled'
  if (item.state === 'interrupted') return 'interrupted'
  if (item.state === 'queued') return 'queued'
  return 'active'
}

function uploadIcon(item: UploadItem): IconName {
  if (item.state === 'done') return 'check'
  if (item.state === 'error' || item.state === 'interrupted') return 'alert'
  return 'upload'
}

function uploadNote(item: UploadItem): string {
  if (item.state === 'interrupted') {
    return `${fmtBytes(item.sent || 0)} of ${fmtBytes(item.size || 0)} sent when the app closed. Add the file again.`
  }
  if (item.state === 'uploading') {
    const speed = fmtSpeed(item.speed)
    return `${fmtBytes(item.sent || 0)} of ${fmtBytes(item.size || 0)}${speed ? ` · ${speed}` : ''}`
  }
  if (item.state === 'processing') return item.message || 'RomM is still processing it'
  if (item.state === 'scanning') return `Scanning ${item.platformLabel}`
  if (item.state === 'queued') return `Waiting to upload · ${item.platformLabel}`
  if (item.state === 'done') return item.message || 'Uploaded'
  if (item.state === 'canceled') return 'Canceled before it finished'
  return item.message || 'The upload failed'
}

function uploadClock(item: UploadItem): string {
  const terminal = ['done', 'error', 'canceled'].includes(item.state)
  return formatClock(terminal ? item.finishedAt || item.startedAt : item.startedAt)
}

function retryUpload(item: UploadItem): void {
  const platform = uploads.forget(item)
  if (platform) void router.push({ path: `/platform/${encodeURIComponent(platform)}`, query: { upload: '1' } })
}

async function refresh(): Promise<void> {
  refreshing.value = true
  try {
    await downloads.refresh()
  } finally {
    refreshing.value = false
  }
}

async function cancel(job: InstallJob): Promise<void> {
  cancelling.value = job.id
  try {
    await downloads.cancel(job.id)
  } finally {
    cancelling.value = ''
  }
}

const clearable = computed(() => jobs.value.filter((job) => ['done', 'canceled'].includes(job.status)).length
  + uploadItems.value.filter((item) => ['done', 'canceled'].includes(item.state)).length)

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

onMounted(() => {
  void refresh()
})
</script>

<template>
  <PageHeader eyebrow="Transfers" title="Activities" :sub="sub">
    <template #actions>
      <button class="btn small" type="button" :disabled="refreshing" @click="refresh">
        <AppIcon name="refresh" :size="14" /> Refresh
      </button>
      <button
        class="btn small"
        type="button"
        :disabled="clearing || !clearable"
        :title="clearable ? 'Remove completed and canceled transfers from this list' : 'Nothing finished or canceled to clear'"
        @click="clearAll"
      >
        <AppIcon name="trash" :size="14" /> {{ clearing ? 'Clearing…' : 'Clear All' }}
      </button>
    </template>
  </PageHeader>

  <EmptyState
    v-if="!hasAny"
    glyph="download"
    title="No activity yet"
    body="Install a game from its page or the Library, fetch BIOS files from a platform, or upload games from a platform page. Transfers appear here while they run."
  >
    <div class="row">
      <RouterLink class="btn primary" to="/library"><AppIcon name="cart" /> Browse the Library</RouterLink>
      <RouterLink class="btn ghost" to="/installed"><AppIcon name="check" /> Installed games</RouterLink>
    </div>
  </EmptyState>

  <template v-else>
    <div class="info-cards dl-summary" role="group" aria-label="Activity counts">
      <div class="info-card">
        <span class="k">In progress</span>
        <span class="v">{{ activeCount }}</span>
      </div>
      <div class="info-card">
        <span class="k">Completed</span>
        <span class="v">{{ doneCount }}</span>
      </div>
      <div class="info-card">
        <span class="k">Failed</span>
        <span class="v">{{ failedCount }}</span>
      </div>
    </div>

    <section v-if="activeCount" class="dl-section" aria-label="Activity in progress">
      <h2 class="dl-heading">In progress</h2>
      <div class="dl-list">
        <article v-for="job in activeDownloads" :key="`d-${job.id}`" class="dl-row" :class="statusClass(job)">
          <span class="dl-art" aria-hidden="true">
            <AppIcon :name="job.kind === 'bios' ? 'chip' : 'cart'" :size="18" />
          </span>
          <div class="dl-main">
            <div class="dl-title-row">
              <span class="dl-name" :title="job.name">{{ job.name || (job.kind === 'bios' ? 'BIOS file' : 'Game') }}</span>
              <span class="dl-status" :class="statusClass(job)">{{ statusLabel(job) }}</span>
            </div>
            <p class="dl-meta">
              {{ kindLabel(job) }}<template v-if="job.platform"> · {{ job.platform }}</template>
              <template v-if="job.total"> · {{ fmtBytes(job.total) }}</template>
              <template v-if="job.started_at"> · started {{ clock(job.started_at) }}</template>
            </p>
            <div
              class="dl-bar"
              role="progressbar"
              :aria-valuenow="percent(job)"
              aria-valuemin="0"
              aria-valuemax="100"
              :aria-label="`${job.name || 'Download'} progress`"
            >
              <i :style="{ width: `${Math.max(2, percent(job))}%` }" />
            </div>
            <p class="dl-note">{{ detailLine(job) }}</p>
          </div>
          <div class="dl-actions">
            <button
              class="btn small"
              type="button"
              :disabled="cancelling === job.id"
              @click="cancel(job)"
            >
              <AppIcon name="close" :size="12" />
              {{ cancelling === job.id ? 'Canceling…' : 'Cancel' }}
            </button>
            <RouterLink v-if="job.rom_id" class="btn small ghost" :to="`/game/${job.rom_id}`">
              Game page
            </RouterLink>
          </div>
        </article>

        <article v-for="item in activeUploads" :key="`u-${item.id}`" class="dl-row" :class="uploadStatusClass(item)">
          <span class="dl-art" aria-hidden="true">
            <AppIcon :name="uploadIcon(item)" :size="18" />
          </span>
          <div class="dl-main">
            <div class="dl-title-row">
              <span class="dl-name" :title="item.name">{{ item.name }}</span>
              <span class="dl-status" :class="uploadStatusClass(item)">{{ uploadStatusLabel(item) }}</span>
            </div>
            <p class="dl-meta">
              Upload<template v-if="item.platformLabel"> · {{ item.platformLabel }}</template>
              <template v-if="item.size"> · {{ fmtBytes(item.size) }}</template>
              <template v-if="item.startedAt"> · started {{ uploadClock(item) }}</template>
            </p>
            <div
              class="dl-bar"
              role="progressbar"
              :aria-valuenow="uploadPercent(item)"
              aria-valuemin="0"
              aria-valuemax="100"
              :aria-label="`${item.name} upload progress`"
            >
              <i :style="{ width: `${Math.max(2, uploadPercent(item))}%` }" />
            </div>
            <p class="dl-note">{{ uploadNote(item) }}</p>
          </div>
          <div class="dl-actions">
            <button
              v-if="['queued', 'uploading'].includes(item.state)"
              class="btn small"
              type="button"
              @click="uploads.cancel(item)"
            >
              <AppIcon name="close" :size="12" /> Cancel
            </button>
            <RouterLink
              v-if="item.platform"
              class="btn small ghost"
              :to="`/platform/${encodeURIComponent(item.platform)}`"
            >
              Platform page
            </RouterLink>
          </div>
        </article>
      </div>
    </section>

    <section
      v-if="recentDownloads.length || recentUploads.length"
      class="dl-section"
      aria-label="Recent activity"
    >
      <h2 class="dl-heading">Recent</h2>
      <div class="dl-list">
        <article
          v-for="job in recentDownloads"
          :key="`d-${job.id}`"
          class="dl-row"
          :class="statusClass(job)"
        >
          <span class="dl-art" aria-hidden="true">
            <AppIcon :name="job.kind === 'bios' ? 'chip' : job.status === 'done' ? 'check' : 'alert'" :size="18" />
          </span>
          <div class="dl-main">
            <div class="dl-title-row">
              <span class="dl-name" :title="job.name">{{ job.name || (job.kind === 'bios' ? 'BIOS file' : 'Game') }}</span>
              <span class="dl-status" :class="statusClass(job)">{{ statusLabel(job) }}</span>
            </div>
            <p class="dl-meta">
              {{ kindLabel(job) }}<template v-if="job.platform"> · {{ job.platform }}</template>
              <template v-if="job.total"> · {{ fmtBytes(job.total) }}</template>
              <template v-if="job.finished_at || job.started_at"> · {{ clock(job.finished_at || job.started_at) }}</template>
            </p>
            <p class="dl-note">{{ detailLine(job) }}</p>
          </div>
          <div class="dl-actions">
            <RouterLink v-if="job.rom_id" class="btn small ghost" :to="`/game/${job.rom_id}`">
              Game page
            </RouterLink>
          </div>
        </article>

        <article v-for="item in recentUploads" :key="`u-${item.id}`" class="dl-row" :class="uploadStatusClass(item)">
          <span class="dl-art" aria-hidden="true">
            <AppIcon :name="uploadIcon(item)" :size="18" />
          </span>
          <div class="dl-main">
            <div class="dl-title-row">
              <span class="dl-name" :title="item.name">{{ item.name }}</span>
              <span class="dl-status" :class="uploadStatusClass(item)">{{ uploadStatusLabel(item) }}</span>
            </div>
            <p class="dl-meta">
              Upload<template v-if="item.platformLabel"> · {{ item.platformLabel }}</template>
              <template v-if="item.size"> · {{ fmtBytes(item.size) }}</template>
              <template v-if="item.startedAt || item.finishedAt"> · {{ uploadClock(item) }}</template>
            </p>
            <p class="dl-note">{{ uploadNote(item) }}</p>
          </div>
          <div class="dl-actions">
            <button
              v-if="item.state === 'interrupted'"
              class="btn small"
              type="button"
              @click="retryUpload(item)"
            >
              <AppIcon name="upload" :size="12" /> Add again
            </button>
            <RouterLink
              v-if="item.platform"
              class="btn small ghost"
              :to="`/platform/${encodeURIComponent(item.platform)}`"
            >
              Platform page
            </RouterLink>
          </div>
        </article>
      </div>
    </section>

    <p class="dl-foot">
      Unfinished downloads resume the next time RomMArcade starts, and interrupted uploads stay
      listed so you can choose their file again. Finished and failed rows stay for this run.
    </p>
  </template>
</template>

<style scoped>
.dl-summary { margin-bottom: 22px; }
.dl-section { margin-top: 24px; }
.dl-heading {
  margin: 0 0 10px; font-family: var(--mono); font-size: 11.5px; font-weight: 700;
  letter-spacing: .12em; text-transform: uppercase; color: var(--muted-2);
}
.dl-list { display: grid; gap: 10px; }
.dl-row {
  display: grid; grid-template-columns: 44px minmax(0, 1fr) auto; align-items: start; gap: 14px;
  padding: 14px 16px; border: 1px solid var(--line-soft); border-radius: 12px;
  background: color-mix(in srgb, var(--bg) 30%, transparent);
}
.dl-row.done { border-color: color-mix(in srgb, var(--green) 20%, transparent); }
.dl-row.error { border-color: color-mix(in srgb, var(--red) 28%, transparent); }
.dl-row.interrupted { border-color: color-mix(in srgb, var(--amber) 28%, transparent); }
.dl-art {
  width: 44px; height: 44px; display: grid; place-items: center; border-radius: 10px;
  border: 1px solid var(--line-soft); background: color-mix(in srgb, var(--cyan) 6%, transparent); color: var(--cyan);
}
.dl-row.done .dl-art { color: var(--green); background: color-mix(in srgb, var(--green) 8%, transparent); }
.dl-row.error .dl-art { color: var(--red); background: color-mix(in srgb, var(--red) 8%, transparent); }
.dl-row.interrupted .dl-art { color: var(--amber); background: color-mix(in srgb, var(--amber) 8%, transparent); }
.dl-main { min-width: 0; display: grid; gap: 6px; }
.dl-title-row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-width: 0; }
.dl-name { font-weight: 650; font-size: 15px; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
.dl-status {
  display: inline-flex; align-items: center; height: 22px; padding: 0 8px; border-radius: 7px;
  border: 1px solid var(--line); background: color-mix(in srgb, var(--text) 4%, transparent);
  font-family: var(--mono); font-size: 11px; letter-spacing: .04em; color: var(--muted);
  text-transform: uppercase;
}
.dl-status.active { color: var(--cyan); border-color: color-mix(in srgb, var(--cyan) 35%, transparent); background: color-mix(in srgb, var(--cyan) 8%, transparent); }
.dl-status.done { color: var(--green); border-color: color-mix(in srgb, var(--green) 30%, transparent); background: color-mix(in srgb, var(--green) 8%, transparent); }
.dl-status.error { color: var(--red); border-color: color-mix(in srgb, var(--red) 35%, transparent); background: color-mix(in srgb, var(--red) 8%, transparent); }
.dl-status.interrupted { color: var(--amber); border-color: color-mix(in srgb, var(--amber) 35%, transparent); background: color-mix(in srgb, var(--amber) 8%, transparent); }
.dl-meta { margin: 0; font-family: var(--mono); font-size: 11.5px; color: var(--muted); letter-spacing: .02em; }
.dl-bar { height: 5px; border-radius: 8px; background: color-mix(in srgb, var(--text) 10%, transparent); overflow: hidden; }
.dl-bar i { display: block; height: 100%; border-radius: inherit; background: var(--cyan); transition: width .2s linear; }
.dl-note { margin: 0; color: var(--muted); font-size: 13px; line-height: 1.4; }
.dl-row.error .dl-note { color: color-mix(in srgb, var(--red) 60%, var(--text)); }
.dl-actions { display: flex; flex-wrap: wrap; gap: 6px; justify-content: flex-end; }
.dl-foot { margin: 24px 0 0; color: var(--muted-2); font-size: 12.5px; }
@media (max-width: 620px) {
  .dl-row { grid-template-columns: 40px minmax(0, 1fr); }
  .dl-art { width: 40px; height: 40px; }
  .dl-actions { grid-column: 1 / -1; justify-content: flex-start; padding-left: 54px; }
}
</style>
