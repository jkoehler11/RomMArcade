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
const props = withDefaults(defineProps<{ heading?: string; remind?: boolean }>(), { heading: 'Updates', remind: true })
const info = computed(() => updates.info.value)
const job = computed(() => info.value?.job ?? null)

const actionLabel = computed(() => {
  // A rebuild is the same version built again: "Install update" reads as a
  // different release, and on Windows "Run installer" does not tell that cohort
  // they already have this version.  The label names the build being offered,
  // not "this build" — the chip above already says NEWER BUILD, and the one
  // thing the user is not being asked for is the copy they are running.  Said
  // before the platform branches because it is the more specific fact.
  if (info.value?.rebuild) return 'Install the newer build'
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
const pct = computed(() => Math.max(0, Math.min(100, Math.round(Number(job.value?.progress || 0) * 100))))
// The previous Windows in-app update's helper result, read once on boot (#398).
// Its title, text and detail are ux's copy verbatim.
const failed = computed(() => info.value?.failed_update ?? null)
const failedDetail = computed(() => {
  const f = failed.value
  if (!f) return ''
  const code = typeof f.exit === 'number' ? `Setup exit code ${f.exit}` : 'Setup exit code unknown'
  return `${code} · installer log: ${f.log}`
})
const installerUrl = computed(() => info.value?.asset?.url || releaseUrl.value)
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
          Version {{ shownVersionLine }} on this machine{{ info?.latest ? ` · latest release ${versionLine(info.latest, info.build)}` : '' }}.
        </p>
        <!-- The chip's own explanation, where the question is.  Below this are
             the notes and the button; `install_note` stays under the button,
             because it describes the action rather than the state. -->
        <p v-if="info?.state_note" class="hint state-note">{{ info.state_note }}</p>
      </div>
      <span
        class="chip"
        :class="info?.available ? 'warn' : info?.ahead ? '' : info?.latest ? 'ok' : ''"
      >
        {{ info?.rebuild ? 'Newer build' : info?.available ? 'Update available' : info?.ahead ? 'Ahead of GitHub' : info?.latest ? 'Up to date' : 'Not checked yet' }}
      </span>
    </div>

    <Banner
      v-if="failed && !updates.failedHidden.value"
      tone="warn"
      :title="`The update to ${failed.to} didn't finish`"
      :text="`Setup exited before it finished installing ${failed.to}, so RomMArcade reopened on ${failed.from}. Try again, or run the installer yourself.`"
      :detail="failedDetail"
    >
      <template #action>
        <div class="row">
          <button class="btn small primary" type="button" @click="updates.install()"><AppIcon name="download" /> Try again</button>
          <a class="btn small ghost" :href="installerUrl" target="_blank" rel="noopener noreferrer">Download installer</a>
          <button class="btn small ghost" type="button" @click="updates.hideFailed()">Hide</button>
        </div>
      </template>
    </Banner>

    <template v-if="updates.jobActive.value && job">
      <p class="update-state">{{ job.message || 'Working…' }}</p>
      <div class="update-progress">
        <i :style="{ width: `${job.status === 'downloading' ? Math.max(4, pct) : 100}%` }" />
      </div>
      <p class="hint">
        <template v-if="job.status === 'restarting'">
          <template v-if="info?.install_kind === 'windows'">Setup usually takes about a minute. If it can't finish, RomMArcade reopens on {{ info?.current || '' }} and says so here.</template>
          <template v-else>The window reopens by itself once the new copy starts. This page reloads when it does.</template>
        </template>
        <template v-else-if="job.status === 'downloading'">{{ pct }}%<template v-if="job.total"> · {{ fmtBytes(job.received) }} of {{ fmtBytes(job.total) }}</template></template>
        <template v-else-if="info?.install_kind === 'android'">Android may ask you to confirm. RomMArcade closes while it is replaced; open it again afterwards.</template>
        <template v-else>Replacing the files…</template>
      </p>
    </template>

    <template v-else-if="job?.status === 'done'">
      <Banner tone="ok" :text="job.message || 'The update is installed.'">
        <template #action>
          <div class="row">
            <a class="btn small" :href="releaseUrl" target="_blank" rel="noopener noreferrer">Release notes <AppIcon name="external" /></a>
            <button v-if="!job.restart_required" class="btn small" type="button" @click="reload"><AppIcon name="refresh" /> Reload</button>
          </div>
        </template>
      </Banner>
      <p v-if="job.restart_required" class="hint">
        RomMArcade can't restart itself here, so this page is still the old build. Start it again the same way you started it.
      </p>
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

    <template v-else-if="info?.available">
      <!-- No placeholder: an empty body can mean the release notes held nothing
           but the identity line, which the formatter now drops, so the card
           cannot tell "no notes" from "nothing but the stamp" and should say
           neither. -->
      <pre v-if="info.notes" class="update-notes">{{ info.notes }}</pre>
      <div class="row" style="margin-top:14px">
        <!-- No asset, no action: the release has nothing for this platform, and
             a greyed button would contradict the sentence above it.  The other
             `can_install: false` cases keep theirs — an unwritable folder or a
             source checkout is fixable, and the note names the fix. -->
        <button v-if="info.asset" class="btn primary" type="button" :disabled="!info.can_install" @click="updates.install()">
          <AppIcon name="download" /> {{ actionLabel }}
        </button>
        <a class="btn small ghost" :href="releaseUrl" target="_blank" rel="noopener noreferrer">Release notes <AppIcon name="external" /></a>
        <button v-if="props.remind" class="btn small ghost" type="button" @click="updates.dismiss(!info.dismissed)">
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
        :detail="info?.error_detail || ''"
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

    <!-- The hint describes the button, so it belongs to the states that have
         one: `Up to date`, `Ahead of GitHub` and the two unchecked states have
         no primary action, and "Replaces this AppImage" beside "Up to date" is
         the same orphan sentence @ux removed from the no-build state. -->
    <p v-if="info?.install_note && info?.available" class="hint">{{ info.install_note }}</p>
    <p v-if="info?.checked_at" class="hint">Last checked {{ timeAgo(info.checked_at) }}.</p>
  </div>
</template>
