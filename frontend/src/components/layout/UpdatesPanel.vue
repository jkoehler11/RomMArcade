<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ApiError } from '@/api/client'
import type { EmulationJob, EmulatorUpdateRow } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useUpdatesStore } from '@/composables/useUpdates'
import { useToasts } from '@/composables/useToasts'
import { timeAgo } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'
import EmulatorNameIcon from '../ui/EmulatorNameIcon.vue'
import Banner from '../ui/Banner.vue'
import UpdateCard from '../settings/UpdateCard.vue'

const updates = useUpdatesStore()
const status = useStatusStore()
const { toast } = useToasts()
const jobs = reactive<Record<string, EmulationJob>>({})
const busy = ref('')
const loading = computed(() => updates.emulatorUpdatesLoading.value)

const rows = computed<EmulatorUpdateRow[]>(() => updates.emulatorUpdates.value?.updates || [])
const manual = computed(() => updates.emulatorUpdates.value?.manual || [])
const system = computed(() => updates.emulatorUpdates.value?.system || [])
const failed = computed(() => updates.emulatorUpdates.value?.failed || [])
// Four rows that all say "the distribution owns it" are one message, not four:
// collect the builds that share a reason under it.
function groupByReason(list: EmulatorUpdateRow[], fallback: string): { reason: string; names: string[] }[] {
  const groups: { reason: string; names: string[] }[] = []
  for (const row of list) {
    const reason = String(row.reason || fallback)
    const label = String(row.name || row.emulator)
    const group = groups.find((entry) => entry.reason === reason)
    if (group) group.names.push(label)
    else groups.push({ reason, names: [label] })
  }
  return groups
}
const manualGroups = computed(() => groupByReason(manual.value, 'its own installer owns the update'))
const systemGroups = computed(() => groupByReason(system.value, 'the distribution owns the update'))

// A release feed that could not be read is a failed check, not an ownership
// banner: the code picks the sentence, the affected emulators are named once
// per code, and the machine text stays in the Details disclosure (#505).
function feedUnreadable(names: string): string {
  return `Couldn't read the update feed for ${names}. GitHub didn't answer. Check the connection, then press Check now.`
}
const FAILED_COPY: Record<string, (names: string) => string> = {
  feed_unreadable: feedUnreadable,
  rate_limited: (names) => `GitHub rate-limited the check for ${names}. Try again in a few minutes.`,
  no_release: (names) => `${names} has no published release on GitHub.`,
}
interface FailedGroup {
  reason_code: string
  names: string[]
  details: string[]
}
const failedGroups = computed<FailedGroup[]>(() => {
  const groups: FailedGroup[] = []
  for (const row of failed.value) {
    const code = String(row.reason_code || 'feed_unreadable')
    const label = String(row.name || row.emulator)
    const detail = typeof row.detail === 'string' ? row.detail : ''
    let group = groups.find((entry) => entry.reason_code === code)
    if (!group) {
      group = { reason_code: code, names: [], details: [] }
      groups.push(group)
    }
    if (!group.names.includes(label)) group.names.push(label)
    if (detail) group.details.push(`${label}: ${detail}`)
  }
  return groups
})
function failedSentence(group: FailedGroup): string {
  return (FAILED_COPY[group.reason_code] ?? feedUnreadable)(group.names.join(', '))
}
// The check payload's top-level error is machine text (a Flatpak or API
// failure): it belongs under Details, never as the visible sentence (#521).
const error = computed(() => updates.emulatorUpdates.value?.error || '')
// A list that was never loaded is not an answer: without this the page says
// "everything is on its latest release" on the way in, then fills in.
const checked = computed(() => Boolean(updates.emulatorUpdates.value))

onMounted(() => {
  if (!updates.emulatorUpdates.value && !loading.value) void updates.loadEmulatorUpdates(false)
})

// A row that is gone has nothing left to report: drop its job with it.
watch(rows, (list) => {
  const live = new Set(list.map((row) => row.emulator))
  for (const emulator of Object.keys(jobs)) {
    if (!live.has(emulator)) delete jobs[emulator]
  }
})

function jobError(job: EmulationJob): string {
  return typeof job.error === 'string' ? job.error : job.error?.message || 'The update failed.'
}

function jobFor(row: EmulatorUpdateRow): EmulationJob | undefined {
  return jobs[row.emulator]
}

function jobActive(job: EmulationJob | undefined): boolean {
  return Boolean(job && !['succeeded', 'failed', 'canceled', 'cancelled'].includes(job.state))
}

async function update(row: EmulatorUpdateRow): Promise<void> {
  busy.value = row.emulator
  jobs[row.emulator] = { id: '', state: 'queued', phase: 'Queued', progress: 0 }
  try {
    const result = await updates.startEmulatorUpdate(
      row.emulator,
      row.app_id || row.path || '',
      (job) => {
        jobs[row.emulator] = job
      },
    )
    if (result) jobs[row.emulator] = result
    if (result?.state === 'succeeded') {
      toast(`${row.name || row.emulator} updated`, 'good')
      await status.refreshStatus()
      await updates.loadEmulatorUpdates(true)
    } else if (result?.state === 'failed') {
      const detail = typeof result.error === 'string' ? result.error : result.error?.message
      toast(`${row.name || row.emulator} update failed${detail ? `: ${detail}` : ''}`, 'bad', 7000)
    } else if (!result) {
      // The service went away mid-job (a restart, a closed window): the list
      // already reloaded, so show what the machine says now instead of a stale
      // row that would only fail if it were clicked again.
      delete jobs[row.emulator]
    }
  } catch (err) {
    const name = row.name || row.emulator
    const already = err instanceof ApiError
      && (err.payload.code === 'ALREADY_UP_TO_DATE' || (err.status === 409 && /already/i.test(err.message)))
    if (already) {
      delete jobs[row.emulator]
      toast(`${name} was already up to date`, 'info', 5000)
      await updates.loadEmulatorUpdates(true)
    } else {
      delete jobs[row.emulator]
      toast(err instanceof Error ? err.message : String(err), 'bad')
    }
  } finally {
    busy.value = ''
  }
}

async function checkNow(): Promise<void> {
  try {
    await updates.loadEmulatorUpdates(true)
  } catch (err) {
    toast(err instanceof Error ? err.message : String(err), 'bad')
  }
}
</script>

<template>
  <div class="updates-sheet">
    <UpdateCard heading="RomMArcade" />

    <section class="updates-section">
      <div class="card-head">
        <div class="grow">
          <h3>Emulators</h3>
          <p class="sub">EmuLibrary's inventory, compared with each emulator's own release channel.</p>
        </div>
        <button class="btn small" type="button" :disabled="loading" @click="checkNow">
          <AppIcon name="refresh" /> Check now
        </button>
      </div>

      <Banner
        v-if="loading && !rows.length"
        tone="info"
        compact
        text="Checking the installed emulators…"
      />
      <Banner
        v-else-if="!checked"
        tone="info"
        compact
        text="Not checked yet. The first look at your emulators takes a moment."
      />
      <Banner
        v-else-if="error && !rows.length"
        tone="bad"
        compact
        text="Couldn't check the installed emulators for updates. Check the connection, then press Check now."
        :detail="error"
      />
      <Banner
        v-else-if="!rows.length && (manual.length || !failedGroups.length)"
        :tone="manual.length ? 'info' : 'ok'"
        compact
        :text="manual.length
          ? 'Nothing here can be updated from RomMArcade. Update the builds named below the way you installed them.'
          : 'Every emulator EmuLibrary installed is on its latest release.'"
      />
      <Banner
        v-if="error && rows.length"
        tone="bad"
        compact
        text="Couldn't check the installed emulators for updates. The list below is what was found before it."
        :detail="error"
      />
      <Banner
        v-for="group in failedGroups"
        :key="group.reason_code"
        tone="bad"
        compact
        :text="failedSentence(group)"
        :detail="group.details.join('\n')"
      />

      <div v-for="row in rows" :key="row.emulator" class="update-row">
        <div class="grow">
          <div class="t name-line"><EmulatorNameIcon :id="row.emulator" :name="row.name" :size="18" /><span>{{ row.name || row.emulator }}</span></div>
          <div class="s">
            {{ row.kind === 'appimage' ? 'AppImage' : row.kind }}<template v-if="row.scope && row.kind === 'flatpak'"> · {{ row.scope }}</template>
            · {{ row.current_version && row.latest_version ? `${row.current_version} → ${row.latest_version}` : row.latest_version ? `installed build → ${row.latest_version}` : 'a newer release is published' }}<template v-if="row.asset"> · {{ row.asset }}</template>
          </div>
          <div v-if="row.published_at" class="s">Released {{ timeAgo(row.published_at) }}</div>
          <div
            v-if="jobActive(jobFor(row))"
            class="update-progress"
          >
            <i :style="{ width: `${Math.max(4, Number(jobFor(row)!.progress || 0))}%` }" />
          </div>
          <Banner
            v-if="jobFor(row)?.state === 'failed'"
            tone="bad"
            compact
            :text="jobError(jobFor(row)!)"
          />
        </div>
        <span v-if="jobFor(row)?.state === 'succeeded'" class="chip ok">Updated</span>
        <span
          v-else-if="jobActive(jobFor(row))"
          class="chip"
        >
          {{ jobFor(row)!.phase || `${Math.round(Number(jobFor(row)!.progress || 0))}%` }}
        </span>
        <button
          v-else
          class="btn small primary"
          type="button"
          :disabled="busy === row.emulator"
          @click="update(row)"
        >
          <AppIcon name="download" /> Update
        </button>
      </div>

      <Banner v-if="manualGroups.length" tone="info" compact title="Updated outside RomMArcade">
        <div v-for="group in manualGroups" :key="group.reason" class="s">
          {{ group.names.join(', ') }}: {{ group.reason }}
        </div>
      </Banner>
      <Banner v-if="systemGroups.length" tone="info" compact title="System installs">
        <div v-for="group in systemGroups" :key="group.reason" class="s">
          {{ group.names.join(', ') }}: {{ group.reason }}
        </div>
      </Banner>
    </section>
  </div>
</template>

<style scoped>
.updates-sheet { display: grid; gap: 26px; }
.updates-section { display: grid; gap: 10px; }
.updates-section .card-head { margin: 0; }
/* The list boxes carry one line per build: name the kind of build in the
   title, then keep each row short enough to scan. */
.updates-sheet :deep(.bios-banner b) { display: block; margin-bottom: 3px; }
.updates-sheet :deep(.bios-banner .s) { color: var(--muted); font-size: 12.5px; line-height: 1.45; margin-top: 3px; }
</style>
