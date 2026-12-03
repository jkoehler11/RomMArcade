<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import Dialog from 'primevue/dialog'
import type { EmulationJob, EmulatorUpdateRow } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useUpdatesStore, watchEmulationJob } from '@/composables/useUpdates'
import { useToasts } from '@/composables/useToasts'
import { timeAgo } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'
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
const error = computed(() => updates.emulatorUpdates.value?.error || '')

function jobError(job: EmulationJob): string {
  return typeof job.error === 'string' ? job.error : job.error?.message || 'The update failed.'
}

function jobFor(row: EmulatorUpdateRow): EmulationJob | undefined {
  return jobs[row.emulator]
}

async function update(row: EmulatorUpdateRow): Promise<void> {
  busy.value = row.emulator
  try {
    const result = await updates.startEmulatorUpdate(row.emulator, row.app_id || row.path || '')
    if (result) jobs[row.emulator] = result
    if (result?.state === 'succeeded') {
      toast(`${row.name || row.emulator} updated`, 'good')
      await status.refreshStatus()
      await updates.loadEmulatorUpdates(true)
    } else if (result?.state === 'failed') {
      const detail = typeof result.error === 'string' ? result.error : result.error?.message
      toast(`${row.name || row.emulator} update failed${detail ? `: ${detail}` : ''}`, 'bad', 7000)
    }
  } catch (err) {
    toast(err instanceof Error ? err.message : String(err), 'bad')
  } finally {
    busy.value = ''
  }
}

async function checkNow(): Promise<void> {
  try {
    updates.emulatorUpdates.value = await (await import('@/api/client')).api.checkEmulatorUpdates()
    await updates.loadEmulatorUpdates(true)
  } catch (err) {
    toast(err instanceof Error ? err.message : String(err), 'bad')
  }
}
</script>

<template>
  <Dialog
    v-model:visible="updates.open.value"
    modal
    :style="{ width: 'min(760px, calc(100vw - 28px))' }"
    header="Updates"
    :draggable="false"
  >
    <div class="updates-sheet">
      <UpdateCard />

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

        <p v-if="loading" class="sub">Checking the installed emulators…</p>
        <p v-else-if="error && !rows.length" class="update-state bad">{{ error }}</p>
        <p v-else-if="!rows.length" class="sub">
          {{ manual.length
            ? 'Nothing here can be updated from RomMArcade; the builds named below are its own business.'
            : 'Every emulator EmuLibrary installed is on its latest release.' }}
        </p>

        <div v-for="row in rows" :key="row.emulator" class="update-row">
          <div class="grow">
            <div class="t">{{ row.name || row.emulator }}</div>
            <div class="s">
              {{ row.kind === 'appimage' ? 'AppImage' : row.kind }}<template v-if="row.scope && row.kind === 'flatpak'"> · {{ row.scope }}</template>
              · {{ row.current_version && row.latest_version ? `${row.current_version} → ${row.latest_version}` : row.latest_version ? `installed build → ${row.latest_version}` : 'a newer release is published' }}<template v-if="row.asset"> · {{ row.asset }}</template>
            </div>
            <div v-if="row.published_at" class="s">Released {{ timeAgo(row.published_at) }}</div>
            <div
              v-if="jobFor(row) && !['succeeded', 'failed', 'canceled'].includes(jobFor(row)!.state)"
              class="update-progress"
            >
              <i :style="{ width: `${Math.max(4, Number(jobFor(row)!.progress || 0))}%` }" />
            </div>
            <div v-if="jobFor(row)?.state === 'failed'" class="update-state bad">
              {{ jobError(jobFor(row)!) }}
            </div>
          </div>
          <span v-if="jobFor(row)?.state === 'succeeded'" class="chip ok">Updated</span>
          <span
            v-else-if="jobFor(row) && !['succeeded', 'failed', 'canceled'].includes(jobFor(row)!.state)"
            class="chip"
          >
            {{ jobFor(row)!.phase || `${Math.round(Number(jobFor(row)!.progress || 0))}%` }}
          </span>
          <button
            v-else
            class="btn small primary"
            type="button"
            :disabled="Boolean(busy)"
            @click="update(row)"
          >
            <AppIcon name="download" /> Update
          </button>
        </div>

        <div v-if="manual.length" class="updates-note">
          <b>Updated outside RomMArcade</b>
          <div v-for="row in manual" :key="`m-${row.emulator}`" class="s">{{ row.name || row.emulator }} — {{ row.reason || 'its own installer owns the update' }}</div>
        </div>
        <div v-if="system.length" class="updates-note">
          <b>System installs</b>
          <div v-for="row in system" :key="`s-${row.emulator}`" class="s">{{ row.name || row.emulator }} — {{ row.reason || 'the distribution owns the update' }}</div>
        </div>
      </section>
    </div>
  </Dialog>
</template>

<style scoped>
.updates-sheet { display: grid; gap: 26px; }
.updates-section { display: grid; gap: 10px; }
.updates-section .card-head { margin: 0; }
.updates-note { display: grid; gap: 5px; padding: 12px 14px; border: 1px solid var(--line-soft); border-radius: 10px; background: rgba(10, 13, 24, .35); }
.updates-note b { font-size: 13px; color: var(--muted); }
</style>
