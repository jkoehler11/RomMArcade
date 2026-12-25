<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { useConfirm } from 'primevue/useconfirm'
import Dialog from 'primevue/dialog'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { RomDetail, ServerState, StatesResponse } from '@/api/types'
import { useToasts } from '@/composables/useToasts'
import { fmtBytes, timeAgo } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'

const props = defineProps<{ rom: RomDetail }>()
const confirm = useConfirm()
const toasts = useToasts()
const queryClient = useQueryClient()
const selected = ref<Set<number>>(new Set())
const expanded = ref(false)
const busy = ref('')
const shotOpen = ref(false)
const shotUrl = ref('')

const statesQuery = useQuery({
  queryKey: computed(() => keys.romStates(props.rom.id)),
  queryFn: () => api.romStates(props.rom.id, { fresh: true }),
  staleTime: 15_000,
})

const data = computed(() => statesQuery.data.value as StatesResponse | undefined)
const local = computed(() => data.value?.local || [])
const server = computed(() => (data.value?.server || []) as Array<ServerState & { screenshot?: { id: number; updated_at?: string }; labels?: string[] }>)
const shown = computed(() => (expanded.value ? server.value : server.value.slice(0, 8)))
const installed = computed(() => Boolean(props.rom.installed))

async function refresh(): Promise<void> {
  await queryClient.invalidateQueries({ queryKey: keys.romStates(props.rom.id) })
}

async function act(key: string, run: () => Promise<unknown>, message = ''): Promise<void> {
  busy.value = key
  try {
    await run()
    if (message) toasts.toast(message, 'good')
    await refresh()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = ''
  }
}

function toggle(id: number): void {
  const next = new Set(selected.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selected.value = next
}

function selectAll(): void {
  if (selected.value.size === server.value.length) selected.value = new Set()
  else {
    selected.value = new Set(server.value.map((state) => Number(state.id)))
    expanded.value = true
  }
}

function removeState(state: ServerState): void {
  confirm.require({
    message: 'It is removed from RomM. The local state file and backups are not touched.',
    header: `Delete ${state.file_name || 'this save state'}?`,
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Delete',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: () => void act(`delete-${state.id}`, () => api.deleteStates([state.id]), 'Deleted save state from RomM'),
  })
}

function deleteSelected(): void {
  const ids = [...selected.value]
  if (!ids.length) return
  const names = ids.map((id) => server.value.find((state) => Number(state.id) === id)?.file_name).filter(Boolean)
  confirm.require({
    message: `The selected save state${ids.length === 1 ? '' : 's'} will be removed from RomM. Local state files and backups are not touched: ${names.slice(0, 8).join(', ')}${names.length > 8 ? ` and ${names.length - 8} more` : ''}.`,
    header: `Delete ${ids.length} save state${ids.length === 1 ? '' : 's'}?`,
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: `Delete ${ids.length}`,
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      await act('bulk', () => api.deleteStates(ids), `Deleted ${ids.length} save state${ids.length === 1 ? '' : 's'} from RomM`)
      selected.value = new Set()
    },
  })
}

function openShot(state: ServerState & { screenshot?: { id: number; updated_at?: string } }): void {
  if (!state.screenshot) return
  shotUrl.value = `/api/state-screenshot/${state.screenshot.id}?v=${encodeURIComponent(state.screenshot.updated_at || '')}`
  shotOpen.value = true
}

function playState(state: ServerState): void {
  if (!installed.value) {
    toasts.toast('Install the game first, then play from this state.', 'info')
    return
  }
  void act(`play-${state.id}`, () => api.playRomState(props.rom.id, state.id), `Launching ${props.rom.name} from ${state.file_name}`)
}
</script>

<template>
  <div class="states-section">
    <p v-if="statesQuery.isPending.value" class="note">Reading save states…</p>
    <template v-else>
      <div class="saves-head">
        <div class="grow">
          <div class="saves-title">Save states <span class="chip">manual</span></div>
          <p class="note">
            <template v-if="data?.root">
              Save states are emulator snapshots, so they are not synced automatically. Play copies one into
              {{ data.root }} under this game's state name, then launches the game with that state. The previous
              state is backed up. Don't use a state moves the local files into that backup folder, so the emulator
              starts without one.
            </template>
            <template v-else>Save states are emulator snapshots, so they are not synced automatically.</template>
          </p>
          <p v-if="data?.supported === false" class="note">{{ data.reason || 'No save-state folder is known for this platform.' }}</p>
        </div>
        <button v-if="local.length" class="btn small" type="button" :disabled="busy === 'clear'" title="Move this game's local state files into RomMArcade's backup folder so the emulator starts without one" @click="act('clear', () => api.clearStates(props.rom.id), 'Save state cleared; this game will start without it')">
          <AppIcon name="trash" /> Don't use a state
        </button>
      </div>

      <div class="save-list-head"><h3>On this machine · {{ local.length }}</h3></div>
      <div v-if="local.length" class="save-list">
        <div v-for="state in local" :key="state.name" class="save-row">
          <span class="pick" />
          <div class="save-main">
            <div class="save-title">
              <span class="n mono" :title="state.path">{{ state.name }}</span>
              <span class="chip">local</span>
            </div>
            <div class="save-meta"><span>{{ fmtBytes(Number(state.size) || 0) }}</span><span>{{ state.mtime ? timeAgo(state.mtime) : '' }}</span></div>
          </div>
          <div class="acts">
            <button class="btn small" type="button" :disabled="busy === `upload-${state.name}`" @click="act(`upload-${state.name}`, () => api.uploadLocalState(props.rom.id, state.name), `Uploaded ${state.name}`)">
              <AppIcon name="upload" :size="14" /> Upload
            </button>
          </div>
        </div>
      </div>
      <p v-else class="note">No save state for this game on this machine yet.</p>

      <div class="save-list-head">
        <h3>On RomM · {{ server.length }}</h3>
        <div v-if="server.length" class="row">
          <button class="btn small ghost" type="button" @click="selectAll">{{ selected.size === server.length && server.length ? 'Clear selection' : 'Select all' }}</button>
          <button v-if="selected.size" class="btn small danger" type="button" :disabled="busy === 'bulk'" @click="deleteSelected">
            <AppIcon name="trash" /> Delete selected · {{ selected.size }}
          </button>
        </div>
      </div>
      <p v-if="data?.error" class="note">{{ data.error }}</p>
      <p v-else-if="!server.length" class="note">No save states for this game on RomM yet. Upload one from this machine, or save one in the emulator and refresh.</p>
      <div v-else class="save-list">
        <div v-for="state in shown" :key="state.id" class="save-row">
          <input type="checkbox" class="pick" :checked="selected.has(Number(state.id))" :aria-label="`Select ${state.file_name}`" @change="toggle(Number(state.id))">
          <button v-if="state.screenshot" class="shot-btn" type="button" :title="state.screenshot.updated_at ? `Open screenshot from ${timeAgo(state.screenshot.updated_at)}` : 'Open screenshot'" @click="openShot(state)">
            <img class="state-shot" :src="`/api/state-screenshot/${state.screenshot.id}?v=${encodeURIComponent(state.screenshot.updated_at || '')}`" alt="" loading="lazy">
          </button>
          <div v-else class="state-shot empty" title="RomM has no screenshot for this save state">—</div>
          <div class="save-main">
            <div class="save-title">
              <span class="n mono" :title="state.file_name">{{ state.file_name || 'state' }}</span>
              <span class="chips">
                <span v-if="state.emulator" class="chip">{{ state.emulator }}</span>
                <span v-if="state.core" class="chip">{{ state.core }}</span>
                <span v-if="state.here" class="chip ok"><AppIcon name="check" :size="11" /> here</span>
                <span v-for="label in state.labels || []" :key="label" class="chip">{{ label }}</span>
              </span>
            </div>
            <div class="save-meta">
              <span>{{ state.emulator || 'unknown emulator' }}</span>
              <span>{{ fmtBytes(Number(state.size) || 0) }}</span>
              <span>{{ state.updated_at ? timeAgo(state.updated_at) : '' }}</span>
            </div>
          </div>
          <div class="acts">
            <button class="btn small primary" type="button" :disabled="!installed" :title="installed ? `Play this game from ${state.file_name}` : 'Install the game first'" @click="playState(state)">
              <AppIcon name="play" :size="14" /> Play
            </button>
            <button class="icon-btn danger" type="button" :aria-label="`Delete ${state.file_name} from RomM`" @click="removeState(state)">
              <AppIcon name="trash" :size="14" />
            </button>
          </div>
        </div>
      </div>
      <button v-if="server.length > 8" class="btn small ghost" type="button" style="margin-top:10px" @click="expanded = !expanded">
        {{ expanded ? 'Show first 8' : `Show all ${server.length} save states` }}
      </button>
    </template>

    <Dialog v-model:visible="shotOpen" modal header="Save-state screenshot" :style="{ width: 'min(820px, calc(100vw - 28px))' }" :draggable="false">
      <img class="state-shot-full" :src="shotUrl" alt="Save-state screenshot">
    </Dialog>
  </div>
</template>

<style scoped>
.saves-head { display: flex; gap: 16px; align-items: flex-start; flex-wrap: wrap; padding: 12px 0 16px; border-bottom: 1px solid var(--line-soft); }
.saves-title { display: flex; align-items: center; gap: 8px; font-weight: 700; font-size: 16px; }
.save-list-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 18px 0 8px; }
.save-list-head h3 { margin: 0; font-size: 14px; font-family: var(--mono); letter-spacing: .06em; text-transform: uppercase; color: var(--muted-2); }
.save-list { display: grid; gap: 6px; container-type: inline-size; }
.save-row { display: grid; grid-template-columns: 20px auto minmax(0,1fr) auto; gap: 10px; align-items: center; padding: 10px 12px; border: 1px solid var(--line-soft); border-radius: 10px; background: color-mix(in srgb, var(--bg) 35%, transparent); }
.save-main { min-width: 0; }
.save-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.save-title .n { flex: 1 1 18ch; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 46ch; }
.save-meta { display: flex; gap: 12px; font-family: var(--mono); font-size: 11.5px; color: var(--muted-2); margin-top: 4px; }
.acts { display: flex; align-items: center; gap: 4px; }
@container (max-width: 560px) {
  .save-row { grid-template-columns: 20px auto minmax(0,1fr); }
  .save-row .acts { grid-column: 2 / -1; justify-content: flex-start; }
}
.state-shot { width: 64px; height: 40px; object-fit: cover; border-radius: 6px; border: 1px solid var(--line); }
/* `.empty` is also the page-wide panel, 300px tall at least. */
.state-shot.empty { display: grid; min-height: 0; padding: 0; place-items: center; color: var(--muted-2); background: var(--panel-2); }
.shot-btn { padding: 0; border: 0; background: none; cursor: pointer; }
.state-shot-full { width: 100%; border-radius: 10px; }
</style>
