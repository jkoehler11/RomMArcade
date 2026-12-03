<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { useConfirm } from 'primevue/useconfirm'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { RomDetail, SaveRow, SavesResponse, SaveSlot } from '@/api/types'
import { useRomActions } from '@/composables/useRomActions'
import { useToasts } from '@/composables/useToasts'
import { fmtBytes } from '@/lib/format'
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
  else void act(`use-${save.id}`, () => api.restoreSave(props.rom.id, save.id, false), `This machine now uses ${save.file_name}`)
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
</script>

<template>
  <div class="saves-section">
    <p v-if="savesQuery.isPending.value" class="note">Reading saves…</p>

    <div v-else-if="!supported" class="bios-banner">
      <AppIcon name="info" />
      <div class="txt">
        <b>Save sync is not available for this game</b>
        <div>{{ data?.reason || 'This platform has no save folder EmuLibrary can name.' }}</div>
      </div>
    </div>

    <template v-else>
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
            <button class="btn small primary" type="button" :disabled="!installed || busy.startsWith('use')" :title="installed ? 'Restore this save here, make it the synced save, and launch the game' : 'Install the game first'" @click="useSave(save, true)">
              <AppIcon name="play" :size="14" /> Use &amp; play
            </button>
            <button class="btn small" type="button" :disabled="busy.startsWith('use')" title="Restore this save here and sync from it, without launching" @click="useSave(save, false)">
              <AppIcon name="download" :size="14" /> Use
            </button>
            <a class="icon-btn" :href="`/api/saves/${save.id}/download`" title="Download to this computer"><AppIcon name="download" :size="14" /></a>
            <button class="icon-btn" :class="{ on: save.favorite, star: true }" type="button" :title="save.favorite ? 'Remove from favourites' : 'Add to favourites'" @click="act(`fav-${save.id}`, () => api.saveFavorite(save.id, !save.favorite))">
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
      <p v-else class="note">RomM holds no save versions for this game yet.</p>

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
  </div>
</template>

<style scoped>
.saves-head { display: flex; gap: 16px; align-items: flex-start; flex-wrap: wrap; padding: 12px 0 16px; border-bottom: 1px solid var(--line-soft); }
.saves-title { display: flex; align-items: center; gap: 8px; font-weight: 700; font-size: 16px; }
.save-list-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 18px 0 8px; }
.save-list-head h3 { margin: 0; font-size: 14px; font-family: var(--mono); letter-spacing: .06em; text-transform: uppercase; color: var(--muted-2); }
.save-list { display: grid; gap: 6px; }
.save-row { display: grid; grid-template-columns: 20px minmax(0,1fr) auto; gap: 10px; align-items: center; padding: 10px 12px; border: 1px solid var(--line-soft); border-radius: 10px; background: rgba(10,13,24,.35); }
.save-row.current { border-color: rgba(57,230,255,.3); }
.save-row.fav { border-color: rgba(255,200,87,.25); }
.save-main { min-width: 0; }
.save-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.save-title .n { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 46ch; }
.save-meta { display: flex; gap: 12px; font-family: var(--mono); font-size: 11.5px; color: var(--muted-2); margin-top: 4px; }
.acts { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; justify-content: flex-end; }
.dialog-stack { display: grid; gap: 12px; }
</style>
