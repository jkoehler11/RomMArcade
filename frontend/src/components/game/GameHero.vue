<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Select from 'primevue/select'
import type { PlatformMapping, RomDetail } from '@/api/types'
import { useGameMenu } from '@/composables/useGameMenu'
import { useRomActions } from '@/composables/useRomActions'
import { installLabel } from '@/lib/format'
import { emulatorIconId } from '@/lib/emulatorIcons'
import { gameState, playBlocker } from '@/lib/rom'
import AppIcon from '../ui/AppIcon.vue'
import EmulatorNameIcon from '../ui/EmulatorNameIcon.vue'
import PlatformNameIcon from '../ui/PlatformNameIcon.vue'

/**
 * The top of the game page: where this game sits in the library, what it is
 * called, and the one choice that changes which file the rest of the page is
 * about (its version).
 *
 * Actions and facts are not here.  They live in the rail beside the tabs, so
 * the hero stays a heading and a cover instead of a strip of six buttons that
 * pushes the tab strip below the fold.
 */
const props = defineProps<{
  rom: RomDetail
  platformSlug: string
}>()

const route = useRoute()
const router = useRouter()
const actions = useRomActions()
const menu = useGameMenu()

const state = computed(() => gameState(props.rom))
// A game's own wide banner is the page's backdrop when RomM or a screenshot
// supplies one; if the proxy cannot load it the blurred cover aura takes over.
const heroFailed = ref(false)
watch(() => props.rom.id, () => { heroFailed.value = false })
const heroUrl = computed(() => (props.rom.hero && !heroFailed.value ? props.rom.hero : ''))
const mapping = computed<PlatformMapping>(() => props.rom.mapping || {})
const emuOn = computed(() => mapping.value.enabled !== false)
const blocker = computed(() => playBlocker(mapping.value))
const canPlay = computed(() => blocker.value === '')
const missingEmulator = computed(() => emuOn.value && blocker.value === 'emulator')
const missingCore = computed(() => emuOn.value && blocker.value === 'core')
const busy = computed(() => actions.isBusy(props.rom.id))
const launcherName = computed(() => mapping.value.launcher_name || mapping.value.launcher || 'Emulator')
const hasEmulatorIcon = computed(() => Boolean(
  emulatorIconId(mapping.value.launcher) || emulatorIconId(launcherName.value),
))
const emulatorName = computed(() => `Plays with ${launcherName.value}`)
const emulatorTitle = computed(() => (
  mapping.value.emulator_choice
    ? emulatorName.value
    : `Plays with ${launcherName.value} (Automatic)`
))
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
const installable = computed(() => Boolean(mapping.value.path && mapping.value.launcher))
const emulatorsRoute = computed(() => ({
  path: '/emulators',
  query: props.platformSlug ? { platform: props.platformSlug } : {},
}))

const company = computed(() => String(props.rom.platform_company || ''))
const companyHref = computed(() => `/company/${encodeURIComponent(company.value)}`)
const versions = computed(() => props.rom.versions || [])
/**
 * RomM 5.5 classifies a ROM by its release type.  A hack, a translation or a
 * prototype is worth saying out loud at the top of the page; a plain game file
 * is not, so only the unusual ones get a chip.  Size, year, version and where
 * the file lives are facts about the file and belong in the rail.
 */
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
const genreText = computed(() => (props.rom.genres || []).filter(Boolean).join(' · '))
const activeTab = computed(() => String(route.params.tab || 'overview'))

function changeVersion(value: number): void {
  void router.push(`/game/${value}/${activeTab.value}`)
}

function install(play: boolean): void {
  void actions.installRom(props.rom, { play })
}

function cancelInstall(): void {
  const id = state.value.job?.id
  if (id) void actions.cancelInstall(id)
}

function play(): void {
  void actions.playRom(props.rom.id)
}

function openMore(event: MouseEvent): void {
  menu.openFromButton(props.rom, event.currentTarget as HTMLElement, { onGamePage: true })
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
    <RouterLink v-if="platformSlug" class="crumb-name" :to="`/platform/${encodeURIComponent(platformSlug)}`">
      <PlatformNameIcon :slug="rom.platform_fs_slug || platformSlug" :size="16" />
      <span>{{ rom.platform_name || platformSlug }}</span>
    </RouterLink>
    <span v-else class="crumb-name">
      <PlatformNameIcon :slug="rom.platform_fs_slug || platformSlug" :size="16" />
      <span>{{ rom.platform_name || 'Platform' }}</span>
    </span>
    <span class="sep" aria-hidden="true">/</span>
    <span aria-current="page">{{ rom.name }}</span>
  </nav>

  <div class="game-hero" :class="{ 'has-banner': Boolean(heroUrl) }">
    <div v-if="heroUrl" class="hero-aura hero-banner" aria-hidden="true">
      <img :src="heroUrl" alt="" loading="eager" @error="heroFailed = true">
    </div>
    <div v-else-if="rom.cover" class="hero-aura" aria-hidden="true">
      <img :src="`/api/cover/${rom.id}?size=large`" alt="" loading="eager">
    </div>
    <div class="art">
      <img v-if="rom.cover" :src="`/api/cover/${rom.id}?size=large`" alt="" loading="eager">
      <div v-else class="cover-fallback"><div class="mono-plate">{{ (rom.platform_fs_slug || rom.platform_name || 'ROM').toUpperCase() }}</div><div class="name">{{ rom.name }}</div></div>
    </div>
    <div class="game-hero-body">
      <div class="game-hero-info">
        <p class="eyebrow">
          <PlatformNameIcon :slug="rom.platform_fs_slug || platformSlug" :size="18" />
          <span>{{ rom.platform_name || 'Game' }}<template v-if="genreText"> · {{ genreText }}</template></span>
        </p>
        <h1 class="game-title">{{ rom.name }}</h1>
        <p v-if="rom.summary" class="game-hero-summary">{{ rom.summary }}</p>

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

        <div v-if="versions.length > 1 || rom.has_multiple_files || releaseLabel" class="game-meta">
          <span v-if="versions.length > 1" class="chip">{{ versions.length }} versions</span>
          <span v-if="rom.has_multiple_files" class="chip">Multi-file</span>
          <span v-if="releaseLabel" class="chip warn">{{ releaseLabel }}</span>
        </div>
      </div>

      <div class="game-hero-actions">
        <template v-if="!emuOn">
          <RouterLink class="btn primary" :to="emulatorsRoute"><AppIcon name="settings" /> Turn on emulation</RouterLink>
        </template>
        <template v-else-if="state.installing">
          <button class="btn primary installing" type="button" disabled>
            <span class="spinner" /> {{ installLabel(state.job) }}
          </button>
          <button
            class="btn ghost install-cancel"
            type="button"
            :aria-label="`Cancel installing ${rom.name}`"
            @click="cancelInstall"
          >Cancel</button>
        </template>
        <template v-else-if="state.installed">
          <span
            v-if="mapping.launcher"
            class="hero-emulator"
            role="img"
            :aria-label="emulatorName"
            :title="emulatorTitle"
          >
            <EmulatorNameIcon :id="mapping.launcher" :name="launcherName" :size="20" />
            <span v-if="!hasEmulatorIcon" class="hero-emulator-name">{{ launcherName }}</span>
          </span>
          <button
            class="btn primary"
            type="button"
            :disabled="!canPlay || busy"
            :title="!canPlay ? playHint : 'Play'"
            @click="play"
          >
            <span v-if="busy" class="spinner" />
            <AppIcon v-else name="play" />
            {{ busy ? 'Syncing saves…' : 'Play' }}
          </button>
        </template>
        <template v-else-if="installable">
          <button v-if="missingEmulator || missingCore" class="btn primary" type="button" @click="install(false)">
            <AppIcon name="download" /> Install game
          </button>
          <button v-else class="btn primary" type="button" @click="install(true)">
            <AppIcon name="download" /> Install &amp; play
          </button>
        </template>
        <template v-else-if="mapping.path">
          <button class="btn primary" type="button" @click="install(false)">
            <AppIcon name="download" /> Install game
          </button>
        </template>
        <RouterLink v-else class="btn primary" :to="emulatorsRoute">
          <AppIcon name="settings" /> Manage emulator
        </RouterLink>

        <!-- Everything left in this menu is about an installed game. -->
        <button
          v-if="state.installed"
          class="btn hero-more"
          type="button"
          aria-haspopup="menu"
          :aria-label="`More actions for ${rom.name}`"
          title="More actions"
          @click="openMore"
        >
          <AppIcon name="more" :size="16" />
        </button>
      </div>
    </div>
  </div>
</template>
