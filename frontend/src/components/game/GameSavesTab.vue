<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { useConfirm } from 'primevue/useconfirm'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import { machineId } from '@/api/machine'
import type {
  RomDetail,
  SaveChannel,
  SaveRow,
  SaveSnapshot,
  SavesResponse,
  SaveSlot,
  SnapshotHistoryResponse,
} from '@/api/types'
import { useRomActions } from '@/composables/useRomActions'
import { useToasts } from '@/composables/useToasts'
import { fmtBytes, shortDate } from '@/lib/format'
import { isAndroidShell } from '@/lib/tauri'
import { saveArtifactDate, saveArtifactEmulator, saveArtifactName, saveArtifactSize } from '@/lib/saveArtifact'
import AppIcon from '../ui/AppIcon.vue'
import EmptyState from '../ui/EmptyState.vue'

const props = defineProps<{ rom: RomDetail }>()
const confirm = useConfirm()
const toasts = useToasts()
const queryClient = useQueryClient()
const actions = useRomActions()
const selected = ref<Set<number>>(new Set())
const busy = ref('')
const dialog = ref<'rename' | 'labels' | 'slot' | ''>('')
const dialogValue = ref('')
const seedSlot = ref(true)
const target = ref<SaveRow | null>(null)

const savesQuery = useQuery({
  queryKey: computed(() => keys.romSaves(props.rom.id)),
  queryFn: () => api.romSaves(props.rom.id),
  staleTime: 10_000,
})

const data = computed(() => savesQuery.data.value as SavesResponse | undefined)
const server = computed(() => data.value?.server || [])
const local = computed(() => data.value?.local || [])
const slots = computed<SaveSlot[]>(() => data.value?.slots || [])
const supported = computed(() => data.value?.supported !== false)
const installed = computed(() => Boolean(props.rom.installed))

// Dolphin on Android keeps its saves in Android/data, which Android 11+ hides
// from other apps. Its own DocumentsProvider lets the player grant the folder
// once; RomMArcade then mirrors it somewhere EmuLibrary can read.
const android = computed(() => isAndroidShell() && !machineId.value)
const dolphin = computed(() => android.value && String(data.value?.emulator || '').toLowerCase().includes('dolphin'))
const dolphinConnected = ref(false)
const dolphinBusy = ref(false)

async function dolphinInvoke<T>(name: string): Promise<T> {
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke<T>(name)
}

async function loadDolphin(): Promise<void> {
  if (!dolphin.value) return
  try {
    const status = await dolphinInvoke<{ connected?: boolean }>('core_dolphin_status')
    dolphinConnected.value = Boolean(status?.connected)
  } catch {
    dolphinConnected.value = false
  }
}

async function connectDolphin(): Promise<void> {
  if (dolphinBusy.value) return
  dolphinBusy.value = true
  try {
    const out = await dolphinInvoke<{ connected?: boolean; cancelled?: boolean }>('core_dolphin_connect')
    if (out?.cancelled) return
    dolphinConnected.value = Boolean(out?.connected)
    if (dolphinConnected.value) {
      toasts.toast('Dolphin saves connected', 'good')
      await refresh()
    }
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    dolphinBusy.value = false
  }
}

onMounted(() => { void loadDolphin() })
watch(dolphin, (on) => { if (on) void loadDolphin() })

// RomM 5.5 files each playthrough as a channel holding a current save plus a
// snapshot history. The channels are listed here; a channel's history is read
// the first time it is opened, because it costs a request per channel.
const channels = computed<SaveChannel[]>(() => data.value?.channels || [])
const channelsSupported = computed(() => data.value?.channels_supported === true)
const limits = computed(() => data.value?.limits || {})
const histories = ref<Record<string, SnapshotHistoryResponse | null>>({})
const opening = ref('')
const forkTarget = ref<{ channel: SaveChannel; snapshot: SaveSnapshot } | null>(null)
const forkLabel = ref('')

const slotOptions = computed(() => [
  { label: 'autosave (default)', value: 'autosave' },
  ...slots.value.filter((slot) => slot.slot && slot.slot !== 'autosave').map((slot) => ({
    label: `${slot.slot} · ${slot.count} version${slot.count === 1 ? '' : 's'}`,
    value: slot.slot as string,
  })),
])

async function refresh(): Promise<void> {
  await queryClient.invalidateQueries({ queryKey: keys.romSaves(props.rom.id) })
  await queryClient.invalidateQueries({ queryKey: keys.rom(props.rom.id) })
}

function withBusy(key: string, value: boolean): void {
  busy.value = value ? key : ''
}

async function act(key: string, run: () => Promise<unknown>, message = ''): Promise<void> {
  withBusy(key, true)
  try {
    await run()
    if (message) toasts.toast(message, 'good')
    await refresh()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    withBusy(key, false)
  }
}

function useSave(save: SaveRow, play: boolean): void {
  if (play && !installed.value) {
    toasts.toast('Install the game first, then use this save.', 'info')
    return
  }
  if (play) void actions.restoreAndPlay(props.rom.id, save.id)
  else void act(`use-${save.id}`, () => api.restoreSave(props.rom.id, save.id), `This machine now uses ${save.file_name}`)
}

function toggle(save: SaveRow): void {
  const next = new Set(selected.value)
  const id = Number(save.id)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selected.value = next
}

function selectAll(): void {
  selected.value = new Set(server.value.map((save) => Number(save.id)))
}

function openRename(save: SaveRow): void {
  target.value = save
  dialogValue.value = save.file_name
  dialog.value = 'rename'
}

function openLabels(save: SaveRow): void {
  target.value = save
  dialogValue.value = (save.labels || []).join(', ')
  dialog.value = 'labels'
}

function openSlot(): void {
  dialogValue.value = ''
  seedSlot.value = true
  dialog.value = 'slot'
}

async function saveDialog(): Promise<void> {
  const value = dialogValue.value.trim()
  if (!value) return
  if (dialog.value === 'rename' && target.value) {
    await act('dialog', () => api.renameSave(target.value!.id, value), 'Save renamed')
  } else if (dialog.value === 'labels' && target.value) {
    const labels = value.split(',').map((label) => label.trim()).filter(Boolean)
    await act('dialog', () => api.saveLabels(target.value!.id, labels), 'Labels saved')
  } else if (dialog.value === 'slot') {
    await act('dialog', () => api.createSaveSlot(props.rom.id, value, seedSlot.value), `Slot ${value} is ready`)
  }
  dialog.value = ''
}

function removeSave(save: SaveRow): void {
  confirm.require({
    message: `${save.file_name} is removed from RomM. Other versions in the slot stay, and the save on this machine is not touched.`,
    header: 'Delete this save?',
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Delete save',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: () => void act(`delete-${save.id}`, () => api.deleteSave(save.id), 'Save deleted from RomM'),
  })
}

function deleteSelected(): void {
  const ids = [...selected.value]
  if (!ids.length) return
  const names = ids.map((id) => server.value.find((save) => Number(save.id) === id)?.file_name).filter(Boolean)
  confirm.require({
    message: `Delete ${ids.length} save version${ids.length === 1 ? '' : 's'} from RomM? ${names.join(', ')}. Files on this machine and RomMArcade's backups are left alone.`,
    header: `Delete ${ids.length} save${ids.length === 1 ? '' : 's'}?`,
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Delete selected',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      await act('bulk', () => api.deleteSaves(ids), `${ids.length} save version${ids.length === 1 ? '' : 's'} deleted`)
      selected.value = new Set()
    },
  })
}

async function changeSlot(value: string): Promise<void> {
  await act('slot', () => api.setSaveSlot(props.rom.id, value), `This machine now syncs on ${value}`)
}

async function uploadLocal(name: string): Promise<void> {
  await act(`upload-${name}`, () => api.uploadLocalSave(props.rom.id, name), `${name} uploaded to RomM`)
}

async function bind(artifact: { id: string; name?: string }): Promise<void> {
  await act(`bind-${artifact.id}`, () => api.bindSaves(props.rom.id, [artifact.id]), 'Save paired with this game')
}

// -- save channels (RomM 5.5) -------------------------------------------

function limitNote(): string {
  const keep = limits.value.retention
  const days = limits.value.branch_days
  const parts: string[] = []
  if (keep) parts.push(`Keeps each channel's newest ${keep} snapshots plus any pinned`)
  if (days) parts.push(`an unpinned branch lasts ${days} days`)
  return parts.join(' · ')
}

function historyOf(channel: SaveChannel): SnapshotHistoryResponse | null {
  return histories.value[channel.id] ?? null
}

async function toggleChannel(channel: SaveChannel): Promise<void> {
  if (histories.value[channel.id]) {
    delete histories.value[channel.id]
    histories.value = { ...histories.value }
    return
  }
  await loadHistory(channel)
}

async function loadHistory(channel: SaveChannel, more = false): Promise<void> {
  const loaded = histories.value[channel.id]
  opening.value = channel.id
  try {
    const page = (await api.romSaveChannels(
      props.rom.id,
      channel.id,
      more && loaded?.cursor ? String(loaded.cursor) : '',
    )) as SnapshotHistoryResponse
    const rows = more && loaded ? [...loaded.snapshots, ...page.snapshots] : page.snapshots
    histories.value = {
      ...histories.value,
      [channel.id]: { ...page, snapshots: rows, more: page.more && rows.length < (page.channel.snapshot_count || rows.length) },
    }
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    opening.value = ''
  }
}

async function snapshotAct(
  channel: SaveChannel,
  snapshot: SaveSnapshot,
  op: 'restore' | 'fork' | 'pin' | 'unpin',
  message: string,
): Promise<void> {
  await act(`snap-${op}-${snapshot.id}`, () => api.snapshotAction(props.rom.id, {
    op,
    channel_id: channel.id,
    snapshot_id: snapshot.id,
  }), message)
  // The moved head is part of the history we keep in this tab; re-read it.
  await loadHistory(channel)
}

function restoreSnapshot(channel: SaveChannel, snapshot: SaveSnapshot): void {
  if (snapshot.id === channel.current_snapshot_id) return
  confirm.require({
    message: `${shortDate(snapshot.created_at) || 'This snapshot'} becomes the current save of ${channel.label}. The snapshot that is current now stays in the history.`,
    header: 'Make this snapshot current?',
    icon: 'pi pi-history',
    acceptLabel: 'Restore',
    rejectLabel: 'Cancel',
    accept: () => void snapshotAct(channel, snapshot, 'restore', 'Snapshot restored as the channel\'s current save'),
  })
}

function togglePin(channel: SaveChannel, snapshot: SaveSnapshot): void {
  const pinning = !snapshot.is_pinned
  void snapshotAct(
    channel,
    snapshot,
    pinning ? 'pin' : 'unpin',
    pinning ? 'Pinned. RomM keeps it even past the channel limit.' : 'Unpinned',
  )
}

function startFork(channel: SaveChannel, snapshot: SaveSnapshot): void {
  forkTarget.value = { channel, snapshot }
  forkLabel.value = `${channel.label} fork`
}

async function saveFork(): Promise<void> {
  const target = forkTarget.value
  const label = forkLabel.value.trim()
  if (!target || !label) return
  withBusy('fork', true)
  try {
    await api.snapshotAction(props.rom.id, {
      op: 'fork',
      channel_id: target.channel.id,
      snapshot_id: target.snapshot.id,
      label,
    })
    toasts.toast(`Forked into ${label}`, 'good')
    forkTarget.value = null
    await refresh()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    withBusy('fork', false)
  }
}

function useSnapshot(snapshot: SaveSnapshot): void {
  if (!snapshot.save_id) {
    toasts.toast('That snapshot has no save file to restore.', 'info')
    return
  }
  void act(
    `use-snap-${snapshot.id}`,
    () => api.restoreSave(props.rom.id, snapshot.save_id),
    `This machine now uses the snapshot from ${shortDate(snapshot.created_at) || 'RomM'}`,
  )
}

function downloadHref(snapshot: SaveSnapshot): string {
  const core = data.value?.core || ''
  return core
    ? `/api/saves/${snapshot.save_id}/download?core=${encodeURIComponent(core)}`
    : `/api/saves/${snapshot.save_id}/download`
}
</script>

<template>
  <div class="saves-section">
    <p v-if="savesQuery.isPending.value" class="note">Reading saves…</p>

    <template v-else>
      <div v-if="dolphin" class="bios-banner dolphin-banner" :class="{ ok: dolphinConnected }">
        <AppIcon :name="dolphinConnected ? 'check' : 'info'" />
        <div class="txt">
          <b>{{ dolphinConnected ? 'Dolphin saves are connected' : 'Dolphin keeps its saves in a private folder' }}</b>
          <div v-if="!dolphinConnected">
            Android hides Dolphin's Android/data folder from other apps. Connect it once: open the picker's
            menu (☰), choose <b>Dolphin Emulator</b>, then <b>Use this folder</b>. RomMArcade will then read new
            saves and push restored ones back before Play.
          </div>
          <div v-else>
            RomMArcade mirrors Dolphin's saves folder. New saves from Dolphin show here after you return, and a
            restored save is pushed into Dolphin before Play.
          </div>
        </div>
        <button
          class="btn small"
          :class="{ primary: !dolphinConnected }"
          type="button"
          :disabled="dolphinBusy"
          @click="connectDolphin"
        >
          {{ dolphinBusy ? 'Waiting for picker…' : dolphinConnected ? 'Reconnect' : 'Connect Dolphin saves' }}
        </button>
      </div>

      <div v-if="!supported" class="bios-banner">
        <AppIcon name="info" />
        <div class="txt">
          <b>Save sync is not available for this game</b>
          <div>{{ data?.reason || 'This platform has no save folder EmuLibrary can name.' }}</div>
        </div>
      </div>

      <template v-if="supported">
      <div class="saves-head">
        <div class="grow">
          <div class="saves-title">
            Save sync
            <span class="chip" :class="data?.synced ? 'ok' : ''">
              <AppIcon v-if="data?.synced" name="check" :size="12" />
              {{ data?.synced ? 'Synced' : 'Not in step' }}
            </span>
          </div>
          <p class="note">
            {{ data?.provider === 'emulibrary' ? 'EmuLibrary reads the emulator\'s own save folder.' : 'The provider reads local saves.' }}
            <template v-if="data?.root"> · {{ data.root }}</template>
          </p>
        </div>
        <div class="row" style="align-items:center;gap:8px">
          <span class="note">Sync slot</span>
          <Select
            :model-value="data?.slot || 'autosave'"
            :options="slotOptions"
            option-label="label"
            option-value="value"
            style="min-width:200px"
            :disabled="busy === 'slot'"
            @update:model-value="changeSlot"
          />
          <button class="btn small" type="button" @click="openSlot"><AppIcon name="plus" /> New slot</button>
        </div>
      </div>

      <template v-if="channelsSupported">
        <div class="save-list-head">
          <h3>Save channels · {{ channels.length }}</h3>
          <span v-if="limitNote()" class="note">{{ limitNote() }}</span>
        </div>
        <div v-if="channels.length" class="chan-list">
          <div v-for="channel in channels" :key="channel.id" class="chan" :class="{ open: Boolean(historyOf(channel)) }">
            <button class="chan-head" type="button" :aria-expanded="Boolean(historyOf(channel))" @click="toggleChannel(channel)">
              <span class="chan-chev" :class="{ open: Boolean(historyOf(channel)) }"><AppIcon name="arrow" :size="14" /></span>
              <span class="chan-main">
                <span class="chan-title">
                  <b>{{ channel.label }}</b>
                  <span v-if="channel.is_own" class="chip ok">yours</span>
                  <span v-else class="chip">{{ channel.owner || 'shared' }}</span>
                  <span v-if="channel.is_hardcore" class="chip warn">hardcore</span>
                  <span v-if="channel.is_public" class="chip">public</span>
                </span>
                <span class="save-meta">
                  <span>{{ channel.snapshot_count }} snapshot{{ channel.snapshot_count === 1 ? '' : 's' }}</span>
                  <template v-if="channel.current">
                    <span>{{ channel.current.device || 'a device' }}</span>
                    <span>{{ channel.current.emulator || channel.current.save_emulator || 'unknown emulator' }}</span>
                    <span>{{ fmtBytes(channel.current.size) }}</span>
                    <span :title="channel.current.created_at">{{ shortDate(channel.current.created_at) || 'Date unknown' }}</span>
                  </template>
                  <span v-else>no current save yet</span>
                </span>
              </span>
              <span v-if="opening === channel.id" class="note">Reading…</span>
            </button>
            <div v-if="historyOf(channel)" class="hist">
              <div
                v-for="snap in historyOf(channel)!.snapshots"
                :key="snap.id"
                class="snap-row"
                :class="{ current: snap.id === channel.current_snapshot_id }"
              >
                <div class="save-main">
                  <div class="save-title">
                    <span class="n mono">{{ shortDate(snap.created_at) || snap.created_at }}</span>
                    <span class="chips">
                      <span v-if="snap.id === channel.current_snapshot_id" class="chip ok">current</span>
                      <span v-if="snap.kind === 'branch'" class="chip warn">branch</span>
                      <span v-if="snap.is_pinned" class="chip ok"><AppIcon name="star" :size="11" /> pinned</span>
                      <span v-if="snap.is_hardcore" class="chip warn">hardcore</span>
                    </span>
                  </div>
                  <div class="save-meta">
                    <span>{{ snap.device || 'a device' }}</span>
                    <span>{{ snap.emulator || snap.save_emulator || 'unknown emulator' }}</span>
                    <span>{{ fmtBytes(snap.size) }}</span>
                    <span v-if="snap.state_slots">{{ snap.state_slots }} save state{{ snap.state_slots === 1 ? '' : 's' }}</span>
                  </div>
                </div>
                <div class="acts">
                  <button
                    class="btn small primary"
                    type="button"
                    :disabled="snap.id === channel.current_snapshot_id || busy === `snap-restore-${snap.id}`"
                    :title="snap.id === channel.current_snapshot_id ? 'This snapshot is already the current save' : 'Make this snapshot the channel\'s current save'"
                    @click="restoreSnapshot(channel, snap)"
                  >
                    Restore
                  </button>
                  <button
                    class="btn small"
                    type="button"
                    :disabled="busy === `use-snap-${snap.id}`"
                    title="Write this snapshot's save on this machine"
                    @click="useSnapshot(snap)"
                  >
                    Use
                  </button>
                  <button
                    class="icon-btn star"
                    :class="{ on: snap.is_pinned }"
                    type="button"
                    :title="snap.is_pinned ? 'Unpin' : 'Pin so the channel keeps it past the retention limit'"
                    :aria-pressed="snap.is_pinned"
                    @click="togglePin(channel, snap)"
                  >
                    <AppIcon name="star" :size="14" />
                  </button>
                  <button class="icon-btn" type="button" title="Fork this snapshot into a new channel" @click="startFork(channel, snap)">
                    <AppIcon name="plus" :size="14" />
                  </button>
                  <a class="icon-btn" :href="downloadHref(snap)" title="Download this snapshot's save, converted for this emulator when RomM can"><AppIcon name="download" :size="14" /></a>
                </div>
              </div>
              <p v-if="!historyOf(channel)!.snapshots.length" class="note">This channel holds no snapshots yet.</p>
              <button
                v-if="historyOf(channel)!.more"
                class="btn small ghost"
                type="button"
                :disabled="opening === channel.id"
                @click="loadHistory(channel, true)"
              >
                {{ opening === channel.id ? 'Reading…' : 'Load older snapshots' }}
              </button>
            </div>
          </div>
        </div>
        <p v-else class="note">No save channels yet. The first sync of this game creates one.</p>
      </template>
      </template>

      <div v-if="server.length" class="save-list-head">
        <h3>In RomM · {{ server.length }}</h3>
        <div class="row">
          <button class="btn small ghost" type="button" @click="selectAll">Select all</button>
          <button v-if="selected.size" class="btn small danger" type="button" :disabled="busy === 'bulk'" @click="deleteSelected">
            <AppIcon name="trash" /> Delete selected ({{ selected.size }})
          </button>
        </div>
      </div>
      <div v-if="server.length" class="save-list">
        <div v-for="save in server" :key="save.id" class="save-row" :class="{ fav: save.favorite, current: save.current }">
          <input type="checkbox" class="pick" :checked="selected.has(Number(save.id))" :aria-label="`Select ${save.file_name}`" @change="toggle(save)">
          <div class="save-main">
            <div class="save-title">
              <span class="n mono" :title="save.file_name">{{ save.file_name }}</span>
              <span class="chips">
                <span class="chip">{{ save.slot || 'archive' }}</span>
                <span v-if="save.current" class="chip ok">current</span>
                <span v-if="save.matches_local && save.current" class="chip ok"><AppIcon name="check" :size="11" /> Synced</span>
                <span v-else-if="save.matches_local" class="chip">here</span>
                <span v-if="save.public" class="chip">public</span>
                <span v-for="label in save.labels" :key="label" class="chip">{{ label }}</span>
              </span>
            </div>
            <div class="save-meta">
              <span>{{ save.emulator || 'unknown emulator' }}</span>
              <span>{{ fmtBytes(save.size) }}</span>
              <span :title="String(save.updated_at || '')">{{ saveArtifactDate(save) }}</span>
            </div>
          </div>
          <div class="acts">
            <button v-if="supported" class="btn small primary" type="button" :disabled="!installed || busy.startsWith('use')" :title="installed ? 'Restore this save here, make it the synced save, and launch the game' : 'Install the game first'" @click="useSave(save, true)">
              <AppIcon name="play" :size="14" /> Use &amp; play
            </button>
            <button v-if="supported" class="btn small" type="button" :disabled="busy.startsWith('use')" title="Restore this save here and sync from it, without launching" @click="useSave(save, false)">
              <AppIcon name="download" :size="14" /> Use
            </button>
            <a class="icon-btn" :href="`/api/saves/${save.id}/download`" title="Download to this computer"><AppIcon name="download" :size="14" /></a>
            <button class="icon-btn" :class="{ on: save.favorite, star: true }" type="button" :title="save.favorite ? 'Remove from Favorites' : 'Add to Favorites'" @click="act(`fav-${save.id}`, () => api.saveFavorite(save.id, !save.favorite))">
              <AppIcon name="star" :size="14" />
            </button>
            <button class="icon-btn" type="button" title="Rename" @click="openRename(save)"><AppIcon name="pencil" :size="14" /></button>
            <button class="icon-btn" type="button" title="Labels" @click="openLabels(save)"><AppIcon name="server" :size="14" /></button>
            <button class="icon-btn" type="button" :title="save.public ? 'Make private' : 'Make public'" @click="act(`vis-${save.id}`, () => api.saveVisibility(save.id, !save.public))">
              <AppIcon name="external" :size="14" />
            </button>
            <button class="icon-btn danger" type="button" title="Delete from RomM" @click="removeSave(save)"><AppIcon name="trash" :size="14" /></button>
          </div>
        </div>
      </div>
      <p v-else-if="supported" class="note">RomM holds no save versions for this game yet.</p>
      <p v-if="server.length && !supported" class="note">
        These are RomM's copies: download one to keep it, or manage them here. Restoring one needs an
        emulator folder RomMArcade can read.
      </p>

      <template v-if="supported">
      <template v-if="local.length">
        <div class="save-list-head"><h3>On this machine · {{ local.length }}</h3></div>
        <div class="save-list">
          <div v-for="save in local" :key="save.name" class="save-row">
            <span class="pick" />
            <div class="save-main">
              <div class="save-title">
                <span class="n mono" :title="save.path">{{ save.name }}</span>
                <span class="chips">
                  <span v-if="save.main" class="chip ok">main</span>
                  <span v-if="save.title" class="chip">{{ save.title }}</span>
                  <span v-if="save.dir" class="chip">folder</span>
                </span>
              </div>
              <div class="save-meta">
                <span>{{ fmtBytes(save.size) }}</span>
                <span :title="String(save.mtime || '')">{{ saveArtifactDate(save) }}</span>
              </div>
            </div>
            <div class="acts">
              <button class="btn small" type="button" :disabled="busy === `upload-${save.name}`" @click="uploadLocal(save.name)">
                <AppIcon name="upload" :size="14" /> Upload
              </button>
            </div>
          </div>
        </div>
      </template>

      <template v-if="data?.bindable?.length">
        <div class="save-list-head">
          <h3>Unclaimed saves for this platform · {{ data.bindable.length }}</h3>
        </div>
        <p class="note">These carry no name that matches this game. Pairing is explicit, one click each.</p>
        <div class="save-list">
          <div v-for="artifact in data.bindable" :key="artifact.id" class="save-row">
            <span class="pick" />
            <div class="save-main">
              <div class="save-title"><span class="n mono" :title="artifact.path || artifact.name || ''">{{ saveArtifactName(artifact) }}</span></div>
              <div class="save-meta">
                <span>{{ saveArtifactEmulator(artifact) }}</span>
                <span>{{ fmtBytes(saveArtifactSize(artifact)) }}</span>
                <span :title="String(artifact.mtime || '')">{{ saveArtifactDate(artifact) }}</span>
              </div>
            </div>
            <div class="acts">
              <button class="btn small" type="button" :disabled="busy === `bind-${artifact.id}`" @click="bind(artifact)">This one</button>
            </div>
          </div>
        </div>
      </template>

      <p class="note" style="margin-top:12px">
        Use &amp; play restores a version here, promotes it to this game's sync slot and starts the game.
        Deleting a version removes only RomM's copy; the file on this machine stays.
      </p>
      </template>
    </template>

    <Dialog
      :visible="dialog !== ''"
      modal
      :header="dialog === 'rename' ? 'Rename this save' : dialog === 'labels' ? 'Labels for this save' : 'New sync slot'"
      :style="{ width: 'min(440px, calc(100vw - 28px))' }"
      :draggable="false"
      @update:visible="(open) => { if (!open) dialog = '' }"
    >
      <div class="dialog-stack">
        <p v-if="dialog === 'rename'" class="note">Only the name RomM stores changes; the save itself stays as it is.</p>
        <p v-else-if="dialog === 'labels'" class="note">Comma-separated, so a save can say what it is for.</p>
        <p v-else class="note">A named history of this game's saves. This machine switches to it, so saves go there instead of the old slot.</p>
        <InputText v-model="dialogValue" :placeholder="dialog === 'labels' ? 'before-boss, ending' : dialog === 'slot' ? 'before-boss' : ''" maxlength="450" @keydown.enter="saveDialog" />
        <label v-if="dialog === 'slot'" class="switch"><input v-model="seedSlot" type="checkbox"> <span>Copy the save on this machine into it</span></label>
        <div class="row end">
          <button class="btn ghost" type="button" @click="dialog = ''">Cancel</button>
          <button class="btn primary" type="button" :disabled="!dialogValue.trim() || busy === 'dialog'" @click="saveDialog">
            {{ dialog === 'slot' ? 'Create slot' : 'Save' }}
          </button>
        </div>
      </div>
    </Dialog>

    <Dialog
      :visible="Boolean(forkTarget)"
      modal
      header="Fork this snapshot"
      :style="{ width: 'min(440px, calc(100vw - 28px))' }"
      :draggable="false"
      @update:visible="(open) => { if (!open) forkTarget = null }"
    >
      <div class="dialog-stack">
        <p class="note">
          A new channel starts from {{ forkTarget ? shortDate(forkTarget.snapshot.created_at) || 'this snapshot' : 'this snapshot' }}.
          The channel it came from keeps its own history.
        </p>
        <InputText v-model="forkLabel" placeholder="speedrun, before-boss" maxlength="64" @keydown.enter="saveFork" />
        <div class="row end">
          <button class="btn ghost" type="button" @click="forkTarget = null">Cancel</button>
          <button class="btn primary" type="button" :disabled="!forkLabel.trim() || busy === 'fork'" @click="saveFork">
            {{ busy === 'fork' ? 'Forking…' : 'Fork channel' }}
          </button>
        </div>
      </div>
    </Dialog>
  </div>
</template>

<style scoped>
.saves-head { display: flex; gap: 16px; align-items: flex-start; flex-wrap: wrap; padding: 12px 0 16px; border-bottom: 1px solid var(--line-soft); }
.saves-title { display: flex; align-items: center; gap: 8px; font-weight: 700; font-size: 16px; }
.save-list-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 18px 0 8px; }
.save-list-head h3 { margin: 0; font-size: 14px; font-family: var(--mono); letter-spacing: .06em; text-transform: uppercase; color: var(--muted-2); }
.save-list { display: grid; gap: 6px; container-type: inline-size; }
.save-row { display: grid; grid-template-columns: 20px minmax(0,1fr) auto; gap: 10px; align-items: center; padding: 10px 12px; border: 1px solid var(--line-soft); border-radius: 10px; background: color-mix(in srgb, var(--bg) 35%, transparent); }
.save-row.current { border-color: color-mix(in srgb, var(--cyan) 30%, transparent); }
.save-row.fav { border-color: color-mix(in srgb, var(--amber) 25%, transparent); }
.save-main { min-width: 0; }
.save-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.save-title .n { flex: 1 1 18ch; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 46ch; }
.save-meta { display: flex; gap: 12px; font-family: var(--mono); font-size: 11.5px; color: var(--muted-2); margin-top: 4px; }
.acts { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; justify-content: flex-end; }
.dialog-stack { display: grid; gap: 12px; }
.chan-list { display: grid; gap: 8px; }
.chan { border: 1px solid var(--line-soft); border-radius: 10px; background: color-mix(in srgb, var(--bg) 35%, transparent); overflow: hidden; }
.chan.open { border-color: color-mix(in srgb, var(--cyan) 22%, transparent); }
.chan-head { display: grid; grid-template-columns: 18px minmax(0,1fr) auto; align-items: center; gap: 10px; width: 100%; padding: 10px 12px; background: none; border: 0; color: inherit; text-align: left; cursor: pointer; }
.chan-head:hover { background: color-mix(in srgb, var(--text) 3%, transparent); }
.chan-chev { display: inline-flex; transition: transform .15s ease; color: var(--muted-2); }
.chan-chev.open { transform: rotate(90deg); }
.chan-main { display: grid; gap: 2px; min-width: 0; }
.chan-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.hist { display: grid; gap: 6px; padding: 4px 12px 12px 40px; container-type: inline-size; }
.snap-row { display: grid; grid-template-columns: minmax(0,1fr) auto; gap: 10px; align-items: center; padding: 8px 10px; border: 1px solid var(--line-soft); border-radius: 8px; background: color-mix(in srgb, var(--bg) 50%, transparent); }
.snap-row.current { border-color: color-mix(in srgb, var(--cyan) 30%, transparent); }
/* Beside the facts column the buttons covered the badges and the date. */
@container (max-width: 760px) {
  .save-row { grid-template-columns: 20px minmax(0,1fr); }
  .save-row .acts { grid-column: 2; justify-content: flex-start; }
  .snap-row { grid-template-columns: minmax(0,1fr); }
  .snap-row .acts { justify-content: flex-start; }
}
.dolphin-banner .txt b { display: block; margin-bottom: 2px; }
</style>