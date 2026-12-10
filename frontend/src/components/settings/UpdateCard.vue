<script setup lang="ts">
import { computed } from 'vue'
import { useStatusStore } from '@/composables/useStatus'
import { useUpdatesStore } from '@/composables/useUpdates'
import { fmtBytes, timeAgo, versionLine } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'
import Banner from '../ui/Banner.vue'

const updates = useUpdatesStore()
const status = useStatusStore()
// The Updates dialog names this card for the app it updates; the About tab,
// where it is the only card, keeps the plain title.
const props = withDefaults(defineProps<{ heading?: string }>(), { heading: 'Updates' })
const info = computed(() => updates.info.value)
const job = computed(() => info.value?.job ?? null)

const actionLabel = computed(() => {
  if (info.value?.install_kind === 'macos') return 'Download installer'
  if (info.value?.install_kind === 'windows') return 'Run installer'
  return 'Install update'
})
const releaseUrl = computed(() => info.value?.url || 'https://github.com/jkoehler11/RomMArcade/releases')
// The running build is `status`; only when the card is naming that same version
// does the stamp belong beside it.  Rendered through the same helper About uses,
// so one panel cannot show one value in two formats.
const shownVersion = computed(() => info.value?.current || status.status.value?.version || '')
const shownBuild = computed(() => (
  shownVersion.value === (status.status.value?.version || '') ? status.status.value?.build || '' : ''
))
const shownVersionLine = computed(() => versionLine(shownVersion.value, shownBuild.value))

/**
 * One state, one chip.  A verdict computed for another binary (`stale`) or one
 * being replaced right now (`checking`) is not a verdict — those two win over
 * `available` and `ahead`, which is why this is a function with an explicit
 * order rather than a chain of ternaries that the next state would be read
 * wrong in.
 */
const chip = computed<{ text: string; tone: string }>(() => {
  if (updates.jobActive.value) return { text: 'Installing…', tone: 'warn' }
  const current = info.value
  if (current?.checking) return { text: 'Checking…', tone: '' }
  if (current?.stale) return { text: 'Not checked yet', tone: '' }
  if (!current?.latest) return { text: 'Not checked yet', tone: '' }
  if (current.rebuild) return { text: 'Newer build', tone: 'warn' }
  if (current.available) return { text: 'Update available', tone: 'warn' }
  if (current.ahead) return { text: 'This build is newer than the latest release', tone: '' }
  return { text: 'Up to date', tone: 'ok' }
})
const pct = computed(() => Math.max(0, Math.min(100, Math.round(Number(job.value?.progress || 0) * 100))))
function reload(): void {
  location.reload()
}
</script>

<template>
  <div class="card update-card">
    <div class="card-head">
      <div class="grow">
        <h3>{{ props.heading }}</h3>
        <p class="sub">
          Version {{ shownVersionLine }} on this machine{{ info?.latest ? ` · latest release ${info.latest}` : '' }}.
        </p>
      </div>
      <span class="chip" :class="chip.tone" :data-state="chip.text">
        {{ chip.text }}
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
      <Banner tone="ok" :text="job.message || 'The update is installed.'">
        <template #action>
          <div class="row">
            <a class="btn small" :href="releaseUrl" target="_blank" rel="noopener noreferrer">Release notes <AppIcon name="external" /></a>
            <button class="btn small" type="button" @click="reload"><AppIcon name="refresh" /> Reload</button>
          </div>
        </template>
      </Banner>
    </template>

    <template v-else-if="job?.status === 'error'">
      <Banner tone="bad" :text="job.error || 'The update failed.'">
        <template #action>
          <div class="row">
            <button class="btn small" type="button" @click="updates.install()"><AppIcon name="download" /> Try again</button>
            <a class="btn small ghost" :href="releaseUrl" target="_blank" rel="noopener noreferrer">Release notes</a>
          </div>
        </template>
      </Banner>
    </template>

    <template v-else-if="info?.available && !info.stale && !info.checking">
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
      <Banner
        :tone="info?.error ? 'bad' : 'info'"
        :text="info?.error
          || (info?.ahead
            ? 'This copy is newer than the latest published release, so there is nothing to install.'
            : 'RomMArcade looks at GitHub once every few hours and says so when a newer release appears.')"
      >
        <template #action>
          <div class="row">
            <button class="btn small" type="button" :disabled="updates.checking.value" @click="updates.check({ force: true })">
              <AppIcon name="refresh" /> Check now
            </button>
            <a class="btn small ghost" :href="releaseUrl" target="_blank" rel="noopener noreferrer">Release notes</a>
          </div>
        </template>
      </Banner>
    </template>

    <p v-if="info?.install_note" class="hint">{{ info.install_note }}</p>
    <p v-if="info?.checked_at" class="hint">Last checked {{ timeAgo(info.checked_at) }}.</p>
  </div>
</template>
