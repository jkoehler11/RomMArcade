<script setup lang="ts">
import { computed } from 'vue'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useUploadsStore } from '@/composables/useUploads'
import { fmtBytes, fmtSpeed, installLabel } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'

const downloads = useDownloadsStore()
const uploads = useUploadsStore()

const visible = computed(() => downloads.jobs.value.length + uploads.items.value.length > 0)
const activeDownloads = computed(() =>
  downloads.jobs.value.filter((job) => ['queued', 'downloading', 'extracting'].includes(job.status)).length,
)
const activeUploads = computed(() =>
  uploads.items.value.filter((item) => ['queued', 'uploading', 'scanning'].includes(item.state)).length,
)
const count = computed(() => activeDownloads.value + activeUploads.value)

function downloadNote(job: (typeof downloads.jobs.value)[number]): string {
  if (job.status === 'downloading') {
    return `${fmtBytes(job.received || 0)} of ${fmtBytes(job.total || 0)}${job.speed ? ` · ${fmtSpeed(job.speed)}` : ''}`
  }
  if (job.status === 'extracting') return 'Extracting the archive'
  if (job.status === 'queued') return job.platform ? `Queued · ${job.platform}` : 'Queued'
  if (job.status === 'done') return job.message || 'Installed'
  if (job.status === 'canceled') return 'Canceled'
  return job.error || 'The install failed'
}

function uploadNote(item: (typeof uploads.items.value)[number]): string {
  if (item.state === 'uploading') {
    return `${fmtBytes(item.sent || 0)} of ${fmtBytes(item.size)}${item.speed ? ` · ${fmtSpeed(item.speed)}` : ''}`
  }
  if (item.state === 'scanning') return `Scanning ${item.platformLabel}`
  if (item.state === 'queued') return `Queued · ${item.platformLabel}`
  if (item.state === 'done') return 'Uploaded'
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
        title="Hide finished transfers"
        aria-label="Hide"
        @click="downloads.jobs.value = downloads.jobs.value.filter((job) => ['queued', 'downloading', 'extracting'].includes(job.status)); uploads.items.value = uploads.items.value.filter((item) => ['queued', 'uploading', 'scanning'].includes(item.state))"
      >
        <AppIcon name="close" :size="15" />
      </button>
    </div>
    <div class="jobs">
      <div
        v-for="job in downloads.jobs.value"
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
            @click="downloads.jobs.value = downloads.jobs.value.filter((entry) => entry.id !== job.id)"
          >
            <AppIcon name="close" :size="13" />
          </button>
        </div>
        <div class="bar"><i :style="{ width: `${job.status === 'downloading' ? Math.max(2, Number(job.progress || 0) * 100) : job.status === 'done' ? 100 : 0}%` }" /></div>
        <div class="note">{{ job.status === 'extracting' ? 'Extracting' : '' }}{{ downloadNote(job) }}</div>
      </div>

      <div
        v-for="item in uploads.items.value"
        :key="`u-${item.id}`"
        class="job"
        :class="item.state === 'error' ? 'error' : item.state === 'done' ? 'done' : ''"
      >
        <div class="job-top">
          <span class="job-name" :title="item.name">{{ item.name }}</span>
          <span class="job-pct">
            {{ item.state === 'uploading' ? `${Math.round(item.percent)}%` : item.state === 'scanning' ? 'Scanning' : item.state === 'done' ? 'Done' : item.state === 'error' ? 'Failed' : item.state === 'canceled' ? 'Canceled' : 'Queued' }}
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
            @click="uploads.dismiss(item)"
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
