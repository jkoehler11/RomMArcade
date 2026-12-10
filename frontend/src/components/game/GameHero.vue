<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useQueryClient } from '@tanstack/vue-query'
import { useConfirm } from 'primevue/useconfirm'
import Select from 'primevue/select'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { PlatformMapping, RomDetail } from '@/api/types'
import { useRomActions } from '@/composables/useRomActions'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { fmtBytes, installLabel } from '@/lib/format'
import { gameState, playBlocker, romRoute } from '@/lib/rom'
import AppIcon from '../ui/AppIcon.vue'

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
const status = useStatusStore()
const toasts = useToasts()

const state = computed(() => gameState(props.rom))
const mapping = computed<PlatformMapping>(() => props.rom.mapping || {})
const emuOn = computed(() => mapping.value.enabled !== false)
const blocker = computed(() => playBlocker(mapping.value))
const canPlay = computed(() => blocker.value === '')
const missingEmulator = computed(() => emuOn.value && blocker.value === 'emulator')
const missingCore = computed(() => emuOn.value && blocker.value === 'core')
const launcherName = computed(() => mapping.value.launcher_name || mapping.value.launcher || 'Emulator')
const coreNames = computed(() => (mapping.value.core_missing || []).join(', '))
const playHint = computed(() => {
  if (blocker.value === 'emulator') return `Install ${launcherName.value} first`
  if (blocker.value === 'core') {
    return coreNames.value
      ? `Install the ${coreNames.value} core for ${launcherName.value} first`
      : `Install a core for ${launcherName.value} first`
  }
  return 'No emulator is mapped for this platform'
})
const busy = computed(() => actions.isBusy(props.rom.id))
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
const company = computed(() => String(props.rom.platform_company || ''))
const companyHref = computed(() => `/company/${encodeURIComponent(company.value)}`)
const versions = computed(() => props.rom.versions || [])
/** RomM 5.5 classifies a ROM by its release type; only the unusual ones are worth a chip. */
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

async function toggleFavorite(): Promise<void> {
  if (starBusy.value) return
  starBusy.value = true
  const next = !favorite.value
  try {
    await api.setFavorite(props.rom.id, next)
    favorite.value = next
    toasts.toast(next ? `${props.rom.name} added to Favorites` : `${props.rom.name} removed from Favorites`, 'good', 3500)
    await queryClient.invalidateQueries({ queryKey: keys.rom(props.rom.id) })
    await queryClient.invalidateQueries({ queryKey: keys.collections })
    await queryClient.invalidateQueries({ queryKey: keys.romsRoot })
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad', 7000)
  } finally {
    starBusy.value = false
  }
}

async function togglePlayNext(): Promise<void> {
  if (queueBusy.value) return
  queueBusy.value = true
  const next = !queued.value
  try {
    const result = await api.setPlayNext(props.rom.id, next)
    queued.value = result.queued
    if (next) {
      toasts.toast(
        result.created
          ? `Play Next created; ${props.rom.name} is first in the queue`
          : `${props.rom.name} added to Play Next`,
        'good',
        3500,
      )
    } else {
      toasts.toast(`${props.rom.name} removed from Play Next`, 'good', 3500)
    }
    await queryClient.invalidateQueries({ queryKey: keys.rom(props.rom.id) })
    await queryClient.invalidateQueries({ queryKey: keys.collections })
    await queryClient.invalidateQueries({ queryKey: keys.romsRoot })
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad', 7000)
  } finally {
    queueBusy.value = false
  }
}

const emulatorOptions = computed(() => {
  const rows = (mapping.value.emulators || []).map((row) => ({
    label: `${row.name}${row.installed ? '' : ' (not installed)'}`,
    value: row.id,
  }))
  return [{ label: 'Automatic', value: 'auto' }, ...rows]
})
const chosenEmulator = computed(() => mapping.value.emulator_choice || 'auto')

function install(play: boolean): void {
  void actions.installRom(props.rom, { play })
}

function play(): void {
  void actions.playRom(props.rom.id)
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

function changeVersion(value: number): void {
  void router.push(`/game/${value}/${activeTab.value}`)
}

async function chooseEmulator(value: string): Promise<void> {
  const emulator = value === 'auto' ? '' : value
  try {
    await api.emulationChooseEmulator(props.platformSlug, emulator)
    await queryClient.invalidateQueries({ queryKey: keys.rom(props.rom.id) })
    await queryClient.invalidateQueries({ queryKey: keys.platforms })
    await queryClient.invalidateQueries({ queryKey: keys.emulationPlatform(props.platformSlug) })
    toasts.toast(value ? 'Emulator choice saved for this platform' : 'EmuLibrary picks the emulator again', 'good', 3500)
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}
</script>

<template>
  <nav class="breadcrumbs" aria-label="Breadcrumb">
    <RouterLink to="/platforms">Platforms</RouterLink>
    <span class="sep" aria-hidden="true">/</span>
    <template v-if="company">
      <RouterLink :to="companyHref">{{ company }}</RouterLink>
      <span class="sep" aria-hidden="true">/</span>
    </template>
    <RouterLink v-if="platformSlug" :to="`/platform/${encodeURIComponent(platformSlug)}`">
      {{ rom.platform_name || platformSlug }}
    </RouterLink>
    <span v-else>{{ rom.platform_name || 'Platform' }}</span>
    <span class="sep" aria-hidden="true">/</span>
    <span aria-current="page">{{ rom.name }}</span>
  </nav>

  <div class="game-hero">
    <div class="art">
      <img v-if="rom.cover" :src="`/api/cover/${rom.id}?size=large`" alt="" loading="eager">
      <div v-else class="cover-fallback"><AppIcon name="cart" :size="34" /><div class="name">{{ rom.name }}</div></div>
    </div>
    <div>
      <p class="eyebrow">{{ rom.platform_name || 'Game' }}</p>
      <h1 class="game-title">{{ rom.name }}</h1>

      <div v-if="versions.length > 1" class="version-pick">
        <span>Version</span>
        <Select
          :model-value="rom.id"
          :options="versions"
          option-label="file_name"
          option-value="id"
          style="min-width:240px"
          @update:model-value="changeVersion"
        />
      </div>

      <div class="game-meta">
        <span v-if="rom.size" class="chip">{{ fmtBytes(rom.size) }}</span>
        <span v-if="rom.has_multiple_files" class="chip">Multi-file</span>
        <span v-if="versions.length > 1" class="chip">{{ versions.length }} versions</span>
        <span v-if="state.installed" class="chip ok"><AppIcon name="check" :size="12" /> On this machine</span>
        <span v-else class="chip">Cloud</span>
        <span v-if="rom.release_year" class="chip">{{ rom.release_year }}</span>
        <span v-if="releaseLabel" class="chip warn">{{ releaseLabel }}</span>
        <span v-if="rom.version" class="chip">v{{ rom.version }}</span>
      </div>

      <div class="game-actions">
        <template v-if="!emuOn">
          <RouterLink class="btn" :to="emulatorsRoute"><AppIcon name="settings" /> Turn on emulation</RouterLink>
          <button v-if="state.installed" class="btn danger" type="button" @click="uninstall"><AppIcon name="trash" /> Uninstall</button>
        </template>
        <template v-else-if="state.installing">
          <button class="btn primary installing" type="button" disabled>
            <span class="spinner" /> {{ installLabel(state.job) }}
          </button>
        </template>
        <template v-else-if="state.installed">
          <button class="btn primary" type="button" :disabled="!canPlay || busy" :title="!canPlay ? playHint : 'Play'" @click="play">
            <span v-if="busy" class="spinner" />
            <AppIcon v-else name="play" />
            {{ busy ? 'Syncing saves…' : 'Play' }}
          </button>
          <button class="btn danger" type="button" @click="uninstall"><AppIcon name="trash" /> Uninstall</button>
        </template>
        <template v-else-if="mapping.path && mapping.launcher">
          <button v-if="missingEmulator || missingCore" class="btn primary" type="button" @click="install(false)"><AppIcon name="download" /> Install game</button>
          <template v-else>
            <button class="btn primary" type="button" @click="install(true)"><AppIcon name="download" /> Install &amp; play</button>
            <button class="btn" type="button" @click="install(false)">Install only</button>
          </template>
        </template>
        <template v-else-if="mapping.path">
          <button class="btn primary" type="button" @click="install(false)"><AppIcon name="download" /> Install game</button>
        </template>
        <RouterLink v-else class="btn" :to="emulatorsRoute"><AppIcon name="settings" /> Manage emulator</RouterLink>

        <RouterLink
          v-if="emuOn && mapping.path"
          class="btn ghost"
          :to="emulatorsRoute"
          title="Install, update and configure the emulator that runs this platform"
        >
          <AppIcon name="settings" :size="15" /> Manage emulator
        </RouterLink>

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

        <a v-if="rommUrl" class="btn ghost" :href="rommUrl" target="_blank" rel="noopener noreferrer">
          Open in RomM <AppIcon name="external" />
        </a>
        <a v-if="steamLink" class="btn ghost" :href="steamLink" title="Open this game in the Steam client">
          Open in Steam <AppIcon name="external" />
        </a>
      </div>

      <div v-if="saveNote" class="play-save" :title="saveNote.title || ''">
        <AppIcon name="clock" :size="15" />
        <span>{{ saveNote.text }}</span>
        <span v-if="saveNote.synced" class="chip ok"><AppIcon name="check" :size="12" /> Synced</span>
      </div>

      <div class="play-via">
        <AppIcon name="cart" :size="15" />
        <template v-if="!emuOn">
          Emulator management is off. You can still browse.
        </template>
        <span v-else-if="mapping.launcher" class="play-via-line">
          Launches through EmuLibrary ·
          <Select
            v-if="emulatorOptions.length > 1"
            :model-value="chosenEmulator"
            :options="emulatorOptions"
            option-label="label"
            option-value="value"
            size="small"
            style="min-width:180px"
            @update:model-value="chooseEmulator"
          />
          <b v-else>{{ launcherName }}</b>
          <template v-if="mapping.core"> · {{ mapping.core }}</template>
        </span>
        <template v-else>EmuLibrary picks the emulator when you play</template>
      </div>
    </div>
  </div>
</template>