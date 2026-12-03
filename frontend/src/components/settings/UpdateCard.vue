<script setup lang="ts">
import { computed } from 'vue'
import { useStatusStore } from '@/composables/useStatus'
import { useUpdatesStore } from '@/composables/useUpdates'
import { fmtBytes, sinceLabel, timeAgo } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'

const updates = useUpdatesStore()
const status = useStatusStore()
const info = computed(() => updates.info.value)
const job = computed(() => info.value?.job ?? null)

const actionLabel = computed(() => {
  if (info.value?.install_kind === 'macos') return 'Download installer'
  if (info.value?.install_kind === 'windows') return 'Run installer'
  return 'Install update'
})
const releaseUrl = computed(() => info.value?.url || 'https://github.com/jkoehler11/RomMArcade/releases')
const pct = computed(() => Math.max(0, Math.min(100, Math.round(Number(job.value?.progress || 0) * 100))))
function reload(): void {
  location.reload()
}
</script>

<template>
  <div class="card update-card">
    <div class="card-head">
      <div class="grow">
        <h3>Updates</h3>
        <p class="sub">
          RomMArcade {{ info?.current || status.status.value?.version || '—' }} on this machine{{ info?.latest ? ` · latest release ${info.latest}` : '' }}.
        </p>
      </div>
      <span
        class="chip"
        :class="info?.available ? 'warn' : info?.ahead ? '' : info?.latest ? 'ok' : ''"
      >
        {{ info?.available ? 'Update available' : info?.ahead ? 'Ahead of GitHub' : info?.latest ? 'Up to date' : 'Not checked yet' }}
      </span>
    </div>

    <template v-if="updates.jobActive.value && job">
      <p class="update-state">{{ job.message || 'Working…' }}</p>
      <div class="update-progress">
        <i :style="{ width: `${job.status === 'downloading' ? Math.max(4, pct) : 100}%` }" />
      </div>
      <p class="hint">
        <template v-if="job.status === 'restarting'">The window reopens by itself once the new copy starts. This page reloads when it does.</template>
        <template v-else-if="job.status === 'downloading'">{{ pct }}%<template v-if="job.total"> · {{ fmtBytes(job.received) }} of {{ fmtBytes(job.total) }}</template></template>
        <template v-else>Replacing the files…</template>
      </p>
    </template>

    <template v-else-if="job?.status === 'done'">
      <p class="update-state good">{{ job.message || 'The update is installed.' }}</p>
      <div class="row" style="margin-top:12px">
        <a class="btn small" :href="releaseUrl" target="_blank" rel="noopener noreferrer">Release notes <AppIcon name="external" /></a>
        <button class="btn small" type="button" @click="reload"><AppIcon name="refresh" /> Reload</button>
      </div>
    </template>

    <template v-else-if="job?.status === 'error'">
      <p class="update-state bad">{{ job.error || 'The update failed.' }}</p>
      <div class="row" style="margin-top:12px">
        <button class="btn small" type="button" @click="updates.install()"><AppIcon name="download" /> Try again</button>
        <a class="btn small ghost" :href="releaseUrl" target="_blank" rel="noopener noreferrer">Release notes</a>
      </div>
    </template>

    <template v-else-if="info?.available">
      <pre class="update-notes">{{ info.notes || 'This release has no notes.' }}</pre>
      <div class="row" style="margin-top:14px">
        <button class="btn primary" type="button" :disabled="!info.can_install" @click="updates.install()">
          <AppIcon name="download" /> {{ actionLabel }}
        </button>
        <a class="btn small ghost" :href="releaseUrl" target="_blank" rel="noopener noreferrer">Release notes <AppIcon name="external" /></a>
        <button class="btn small ghost" type="button" @click="updates.dismiss(!info.dismissed)">
          {{ info.dismissed ? 'Show the notice again' : 'Remind me later' }}
        </button>
      </div>
      <p v-if="info.asset" class="hint">{{ info.asset.name }}<template v-if="info.asset.size"> · {{ fmtBytes(info.asset.size) }}</template></p>
    </template>

    <template v-else>
      <p class="sub" style="margin-top:4px;line-height:1.6">
        <template v-if="info?.error">{{ info.error }}</template>
        <template v-else-if="info?.ahead">This copy is newer than the latest published release, so there is nothing to install.</template>
        <template v-else>RomMArcade looks at GitHub once every few hours and says so when a newer release appears.</template>
      </p>
      <div class="row" style="margin-top:14px">
        <button class="btn small" type="button" :disabled="updates.checking.value" @click="updates.check({ force: true })">
          <AppIcon name="refresh" /> Check now
        </button>
        <a class="btn small ghost" :href="releaseUrl" target="_blank" rel="noopener noreferrer">Release notes</a>
      </div>
    </template>

    <p v-if="info?.install_note" class="hint">{{ info.install_note }}</p>
    <p v-if="info?.checked_at" class="hint">Last checked {{ timeAgo(info.checked_at) }}<template v-if="info.latest"> · {{ sinceLabel(info.checked_at) }}</template>.</p>
  </div>
</template>
