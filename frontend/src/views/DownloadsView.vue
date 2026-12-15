<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { InstallJob } from '@/api/types'
import { useDownloadsStore } from '@/composables/useDownloads'
import { fmtBytes, fmtSpeed, installLabel } from '@/lib/format'
import AppIcon from '@/components/ui/AppIcon.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import PageHeader from '@/components/ui/PageHeader.vue'

/**
 * The Downloads page: the same install queue the tray watches, with room to
 * read it.  Jobs live for the run that started them (unfinished ones resume on
 * the next launch), so this is a live queue, not a permanent download history.
 */
const downloads = useDownloadsStore()
const refreshing = ref(false)
const cancelling = ref('')

const ACTIVE = ['queued', 'downloading', 'verifying', 'extracting']
const jobs = computed<InstallJob[]>(() => downloads.jobs.value || [])
const active = computed(() => jobs.value.filter((job) => ACTIVE.includes(job.status)))
const recent = computed(() => jobs.value.filter((job) => !ACTIVE.includes(job.status)))
const done = computed(() => jobs.value.filter((job) => job.status === 'done').length)
const failed = computed(() => jobs.value.filter((job) => job.status === 'error').length)

const sub = computed(() => {
  if (!jobs.value.length) return 'Installs and firmware fetched by this machine appear here while they run.'
  const parts = [`${active.value.length} in progress`]
  if (done.value) parts.push(`${done.value} completed`)
  if (failed.value) parts.push(`${failed.value} failed`)
  return `${parts.join(' · ')} · kept for this run of the app`
})

function isActive(job: InstallJob): boolean {
  return ACTIVE.includes(job.status)
}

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

const clearable = computed(() => jobs.value.filter((job: InstallJob) => ['done', 'canceled'].includes(job.status)).length)
const clearing = ref(false)

async function clearAll(): Promise<void> {
  if (!clearable.value) return
  clearing.value = true
  try {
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
  <PageHeader eyebrow="Downloads" title="Downloads" :sub="sub">
    <template #actions>
      <button class="btn small" type="button" :disabled="refreshing" @click="refresh">
        <AppIcon name="refresh" :size="14" /> Refresh
      </button>
      <button
        class="btn small"
        type="button"
        :disabled="clearing || !clearable"
        :title="clearable ? 'Remove completed and cancelled downloads from this list' : 'Nothing finished or cancelled to clear'"
        @click="clearAll"
      >
        <AppIcon name="trash" :size="14" /> {{ clearing ? 'Clearing…' : 'Clear All' }}
      </button>
    </template>
  </PageHeader>

  <EmptyState
    v-if="!jobs.length"
    glyph="download"
    title="Nothing is downloading"
    body="Install a game from its page or the Library, or fetch BIOS files from a platform. Installs appear here while they download and extract."
  >
    <div class="row">
      <RouterLink class="btn primary" to="/library"><AppIcon name="cart" /> Browse the Library</RouterLink>
      <RouterLink class="btn ghost" to="/installed"><AppIcon name="check" /> Installed games</RouterLink>
    </div>
  </EmptyState>

  <template v-else>
    <div class="info-cards dl-summary" role="group" aria-label="Download counts">
      <div class="info-card">
        <span class="k">In progress</span>
        <span class="v">{{ active.length }}</span>
      </div>
      <div class="info-card">
        <span class="k">Completed</span>
        <span class="v">{{ done }}</span>
      </div>
      <div class="info-card">
        <span class="k">Failed</span>
        <span class="v">{{ failed }}</span>
      </div>
    </div>

    <section v-if="active.length" class="dl-section" aria-label="Downloads in progress">
      <h2 class="dl-heading">In progress</h2>
      <div class="dl-list">
        <article v-for="job in active" :key="job.id" class="dl-row" :class="statusClass(job)">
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
              {{ cancelling === job.id ? 'Cancelling…' : 'Cancel' }}
            </button>
            <RouterLink v-if="job.rom_id" class="btn small ghost" :to="`/game/${job.rom_id}`">
              Game page
            </RouterLink>
          </div>
        </article>
      </div>
    </section>

    <section v-if="recent.length" class="dl-section" aria-label="Recent downloads">
      <h2 class="dl-heading">Recent</h2>
      <div class="dl-list">
        <article v-for="job in recent" :key="job.id" class="dl-row" :class="statusClass(job)">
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
      </div>
    </section>

    <p class="dl-foot">
      Unfinished downloads resume the next time RomMArcade starts. Finished and failed rows stay for this run.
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
  background: rgba(10, 13, 24, .3);
}
.dl-row.done { border-color: rgba(85, 242, 164, .2); }
.dl-row.error { border-color: rgba(255, 122, 122, .28); }
.dl-art {
  width: 44px; height: 44px; display: grid; place-items: center; border-radius: 10px;
  border: 1px solid var(--line-soft); background: rgba(52, 242, 232, .06); color: var(--cyan);
}
.dl-row.done .dl-art { color: var(--green); background: rgba(85, 242, 164, .08); }
.dl-row.error .dl-art { color: var(--red); background: rgba(255, 122, 122, .08); }
.dl-main { min-width: 0; display: grid; gap: 6px; }
.dl-title-row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-width: 0; }
.dl-name { font-weight: 650; font-size: 15px; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
.dl-status {
  display: inline-flex; align-items: center; height: 22px; padding: 0 8px; border-radius: 7px;
  border: 1px solid var(--line); background: rgba(255, 255, 255, .04);
  font-family: var(--mono); font-size: 11px; letter-spacing: .04em; color: var(--muted);
  text-transform: uppercase;
}
.dl-status.active { color: var(--cyan); border-color: rgba(52, 242, 232, .35); background: rgba(52, 242, 232, .08); }
.dl-status.done { color: var(--green); border-color: rgba(85, 242, 164, .3); background: rgba(85, 242, 164, .08); }
.dl-status.error { color: var(--red); border-color: rgba(255, 122, 122, .35); background: rgba(255, 122, 122, .08); }
.dl-meta { margin: 0; font-family: var(--mono); font-size: 11.5px; color: var(--muted); letter-spacing: .02em; }
.dl-bar { height: 5px; border-radius: 8px; background: rgba(255, 255, 255, .1); overflow: hidden; }
.dl-bar i { display: block; height: 100%; border-radius: inherit; background: var(--cyan); transition: width .2s linear; }
.dl-note { margin: 0; color: var(--muted); font-size: 13px; line-height: 1.4; }
.dl-row.error .dl-note { color: #ffb3b3; }
.dl-actions { display: flex; flex-wrap: wrap; gap: 6px; justify-content: flex-end; }
.dl-foot { margin: 24px 0 0; color: var(--muted-2); font-size: 12.5px; }
@media (max-width: 620px) {
  .dl-row { grid-template-columns: 40px minmax(0, 1fr); }
  .dl-art { width: 40px; height: 40px; }
  .dl-actions { grid-column: 1 / -1; justify-content: flex-start; padding-left: 54px; }
}
</style>
