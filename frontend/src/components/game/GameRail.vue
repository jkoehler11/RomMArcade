<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useQueryClient } from '@tanstack/vue-query'
import { useConfirm } from 'primevue/useconfirm'
import Select from 'primevue/select'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { PlatformMapping, RomDetail } from '@/api/types'
import { usePinnedGames } from '@/composables/usePinnedGames'
import { useRomActions } from '@/composables/useRomActions'
import { useRomWrites } from '@/composables/useRomWrites'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { fmtBytes } from '@/lib/format'
import { gameState, romRoute } from '@/lib/rom'
import AppIcon from '../ui/AppIcon.vue'
import EmulatorNameIcon from '../ui/EmulatorNameIcon.vue'
import PlatformNameIcon from '../ui/PlatformNameIcon.vue'

/**
 * The game page's right rail: what you can do with this game, then what is true
 * about the file.
 *
 * Both halves used to live in the hero, where six buttons shared a row with the
 * title and eight facts sat in a grid at the bottom of the Overview.  The rail
 * puts the one action that matters at the top of the column and keeps the facts
 * beside the thing they describe, so switching tabs never moves Play and no tab
 * has to repeat the file's details.
 */
const props = defineProps<{
  rom: RomDetail
  platformSlug: string
  saveNote?: { text: string; synced?: boolean; title?: string } | null
}>()

const route = useRoute()
const router = useRouter()
const confirm = useConfirm()
const queryClient = useQueryClient()
const actions = useRomActions()
const writes = useRomWrites()
const pins = usePinnedGames()
const status = useStatusStore()
const toasts = useToasts()

const state = computed(() => gameState(props.rom))
const mapping = computed<PlatformMapping>(() => props.rom.mapping || {})
const emuOn = computed(() => mapping.value.enabled !== false)
/** The hero's button already installs without playing when nothing can launch yet. */
const installOnlyOffered = computed(() => !state.value.installed && !state.value.installing
  && Boolean(mapping.value.path && mapping.value.launcher) && (state.value.canPlay || !emuOn.value))
const launcherName = computed(() => mapping.value.launcher_name || mapping.value.launcher || 'Emulator')
/**
 * Favorites are a collection in RomM, so the star is its own little write:
 * flip it optimistically only after RomM answers, and refresh the game so a
 * reload agrees with what the row now says.
 */
const favorite = ref(Boolean(props.rom.favorite))
const starBusy = ref(false)
watch(() => props.rom.favorite, (value) => { favorite.value = Boolean(value) })
/**
 * Play Next is a RomM collection, not a flag: queuing a game puts it in it,
 * and the queue is created on the first press.  Like the star, the button only
 * flips once RomM has answered, so a failed write never leaves a game looking
 * queued.
 */
const queued = ref(Boolean(props.rom.play_next))
const queueBusy = ref(false)
watch(() => props.rom.play_next, (value) => { queued.value = Boolean(value) })
/** Pins are local sidebar shortcuts, not RomM collections. */
const pinned = computed(() => pins.isPinned(props.rom.id))
function togglePin(): void {
  const next = pins.toggle(props.rom)
  toasts.toast(
    next ? `${props.rom.name} pinned to the sidebar` : `${props.rom.name} unpinned from the sidebar`,
    'good',
    3500,
  )
}
/** A Steam-matched game can be opened in the Steam client instead of an emulator. */
const steamLink = computed(() => (props.rom.steam_id ? `steam://rungameid/${props.rom.steam_id}` : ''))
const activeTab = computed(() => String(route.params.tab || 'overview'))
/**
 * "Manage emulator" from a game opens the Emulators page already inspecting
 * this game's platform, so the person lands on the emulator that runs it
 * rather than on whichever platform the page would otherwise default to.
 */
const emulatorsRoute = computed(() => ({
  path: '/emulators',
  query: props.platformSlug ? { platform: props.platformSlug } : {},
}))
const rommUrl = computed(() => status.server.value.url
  ? `${status.server.value.url}/rom/${encodeURIComponent(String(props.rom.id))}`
  : '')

const RELEASE_LABELS: Record<string, string> = {
  hack: 'Hack',
  translation: 'Translation',
  prototype: 'Prototype',
  demo: 'Demo',
  mod: 'Mod',
  update: 'Update',
  dlc: 'DLC',
  patch: 'Patch',
}
const releaseLabel = computed(() => RELEASE_LABELS[String(props.rom.release_type || '').toLowerCase()] || '')
const installPath = computed(() => props.rom.target || '')
const gameFolder = computed(() => mapping.value.dir || '')
const genreText = computed(() => (props.rom.genres || []).filter(Boolean).join(', '))

const emulatorOptions = computed(() => {
  const rows = (mapping.value.emulators || []).map((row) => ({
    label: `${row.name}${row.installed ? '' : ' (not installed)'}`,
    value: row.id,
  }))
  return [{ label: 'Automatic', value: 'auto' }, ...rows]
})
const chosenEmulator = computed(() => mapping.value.emulator_choice || 'auto')

async function toggleFavorite(): Promise<void> {
  if (starBusy.value) return
  starBusy.value = true
  const next = !favorite.value
  const ok = await writes.setFavorite(props.rom, next)
  if (ok) favorite.value = next
  starBusy.value = false
}

async function togglePlayNext(): Promise<void> {
  if (queueBusy.value) return
  queueBusy.value = true
  const next = !queued.value
  const result = await writes.setPlayNext(props.rom, next)
  if (result.ok) queued.value = result.queued
  queueBusy.value = false
}

function installOnly(): void {
  void actions.installRom(props.rom, { play: false })
}

function uninstall(): void {
  confirm.require({
    message: 'This removes the installed game from this machine\'s game folder. It cannot be undone from RomMArcade.',
    header: `Uninstall ${props.rom.name}?`,
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Uninstall',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      const ok = await actions.uninstall(props.rom.id, true)
      if (ok) await router.push(romRoute(props.rom))
    },
  })
}

async function chooseEmulator(value: string): Promise<void> {
  const emulator = value === 'auto' ? '' : value
  try {
    await api.emulationChooseEmulator(props.platformSlug, emulator)
    await queryClient.invalidateQueries({ queryKey: keys.rom(props.rom.id) })
    await queryClient.invalidateQueries({ queryKey: keys.platforms })
    await queryClient.invalidateQueries({ queryKey: keys.emulationPlatform(props.platformSlug) })
    toasts.toast(emulator ? 'Emulator choice saved for this platform' : 'EmuLibrary picks the emulator again', 'good', 3500)
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}
void activeTab
</script>

<template>
  <div class="rail-stack">
  <section class="rail-card rail-action-card" aria-label="Game actions">
    <div class="rail-actions">
      <button
        v-if="installOnlyOffered"
        class="btn wide"
        type="button"
        @click="installOnly"
      >
        <AppIcon name="download" /> Install only
      </button>

      <button
        class="btn star"
        :class="{ on: favorite }"
        type="button"
        :disabled="starBusy"
        :aria-pressed="favorite"
        :title="favorite ? 'Remove from Favorites' : 'Add to Favorites'"
        @click="toggleFavorite"
      >
        <span v-if="starBusy" class="spinner" />
        <AppIcon v-else name="star" :size="16" />
        {{ favorite ? 'Favorited' : 'Favorite' }}
      </button>

      <button
        class="btn queue"
        :class="{ on: queued }"
        type="button"
        :disabled="queueBusy"
        :aria-pressed="queued"
        :title="queued ? 'Remove from Play Next' : 'Queue this game in the Play Next collection'"
        @click="togglePlayNext"
      >
        <span v-if="queueBusy" class="spinner" />
        <AppIcon v-else :name="queued ? 'check' : 'plus'" :size="15" />
        {{ queued ? 'In Play Next' : 'Play next' }}
      </button>

      <button
        class="btn pin"
        :class="{ on: pinned }"
        type="button"
        :aria-pressed="pinned"
        :title="pinned ? 'Remove from the sidebar pins' : 'Keep this game in the sidebar'"
        @click="togglePin"
      >
        <AppIcon name="pin" :size="15" />
        {{ pinned ? 'Pinned to sidebar' : 'Pin to sidebar' }}
      </button>

      <button v-if="state.installed" class="btn danger wide" type="button" @click="uninstall">
        <AppIcon name="trash" /> Uninstall
      </button>

      <RouterLink
        v-if="emuOn && mapping.path"
        class="btn ghost wide"
        :to="emulatorsRoute"
        title="Install, update and configure the emulator that runs this platform"
      >
        <AppIcon name="settings" :size="15" /> Manage emulator
      </RouterLink>

      <a v-if="rommUrl" class="btn ghost wide" :href="rommUrl" target="_blank" rel="noopener noreferrer">
        Open in RomM <AppIcon name="external" :size="14" />
      </a>
      <a v-if="steamLink" class="btn ghost wide" :href="steamLink" title="Open this game in the Steam client">
        Open in Steam <AppIcon name="external" :size="14" />
      </a>
    </div>
  </section>

  <section class="rail-card rail-info-card" aria-label="Save and file details">
    <div v-if="saveNote" class="rail-line rail-save" :title="saveNote.title || ''">
      <AppIcon name="clock" :size="14" />
      <span>{{ saveNote.text }}</span>
      <span v-if="saveNote.synced" class="chip ok"><AppIcon name="check" :size="11" /> Synced</span>
    </div>

    <div class="rail-line">
      <AppIcon name="cart" :size="14" />
      <template v-if="!emuOn">Emulator management is off. You can still browse.</template>
      <span v-else-if="mapping.launcher" class="play-via-line">
        <Select
          v-if="emulatorOptions.length > 1"
          :model-value="chosenEmulator"
          :options="emulatorOptions"
          option-label="label"
          option-value="value"
          size="small"
          style="min-width:150px"
          @update:model-value="chooseEmulator"
        >
          <template #value="{ value: selected }">
            <span class="name-line">
              <template v-if="selected && selected !== 'auto'">
                <EmulatorNameIcon :id="selected" :size="16" />
                <span>{{ emulatorOptions.find((entry) => entry.value === selected)?.label || selected }}</span>
              </template>
              <template v-else>
                <EmulatorNameIcon v-if="mapping.launcher" :id="mapping.launcher" :name="launcherName" :size="16" />
                <span>Automatic<template v-if="mapping.launcher"> · {{ launcherName }}</template></span>
              </template>
            </span>
          </template>
          <template #option="{ option }">
            <span class="name-line">
              <EmulatorNameIcon v-if="option.value !== 'auto'" :id="option.value" :size="16" />
              <span>{{ option.label }}</span>
            </span>
          </template>
        </Select>
        <b v-else class="name-line">
          <EmulatorNameIcon :id="mapping.launcher" :name="launcherName" :size="16" />
          <span>{{ launcherName }}</span>
        </b>
        <template v-if="mapping.core"> · {{ mapping.core }}</template>
      </span>
      <template v-else>EmuLibrary picks the emulator when you play</template>
    </div>

    <div class="rail-divider" />

    <p class="rail-title">This file</p>
    <dl class="rail-facts">
      <div class="rail-fact">
        <dt class="k">Platform</dt>
        <dd class="v">
          <span class="name-line">
            <PlatformNameIcon :slug="rom.platform_fs_slug || platformSlug" :size="16" />
            <span>{{ rom.platform_name || rom.platform_fs_slug || 'Unknown' }}</span>
          </span>
        </dd>
      </div>
      <div v-if="genreText" class="rail-fact"><dt class="k">Genre</dt><dd class="v">{{ genreText }}</dd></div>
      <div v-if="rom.release_year" class="rail-fact"><dt class="k">Year</dt><dd class="v">{{ rom.release_year }}</dd></div>
      <div class="rail-fact"><dt class="k">Size</dt><dd class="v">{{ rom.size ? fmtBytes(rom.size) : 'Unknown' }}</dd></div>
      <div v-if="rom.version" class="rail-fact"><dt class="k">Version</dt><dd class="v">{{ rom.version }}</dd></div>
      <div v-if="releaseLabel" class="rail-fact"><dt class="k">Release</dt><dd class="v">{{ releaseLabel }}</dd></div>
      <div class="rail-fact"><dt class="k">Here</dt><dd class="v">{{ state.installed ? 'Installed' : 'In RomM only' }}</dd></div>
      <div class="rail-fact"><dt class="k">Files</dt><dd class="v">{{ (rom.files || []).length }}</dd></div>
      <div class="rail-fact"><dt class="k">File</dt><dd class="v mono">{{ rom.target_name || rom.file_name || 'None' }}</dd></div>
      <div v-if="gameFolder" class="rail-fact"><dt class="k">Folder</dt><dd class="v mono">{{ gameFolder }}{{ mapping.exists ? '' : ' · created on install' }}</dd></div>
      <div v-if="installPath" class="rail-fact path"><dt class="k">Path</dt><dd class="v mono">{{ installPath }}</dd></div>
    </dl>
  </section>
  </div>
</template>
