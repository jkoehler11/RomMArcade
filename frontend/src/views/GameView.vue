<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useQuery } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { RomDetail } from '@/api/types'
import { useDownloadsStore } from '@/composables/useDownloads'
import { usePlatformsQuery, useRomQuery } from '@/composables/queries'
import { useRomActions } from '@/composables/useRomActions'
import { useStatusStore } from '@/composables/useStatus'
import { fmtBytes, shortDate } from '@/lib/format'
import { withInstallJob } from '@/lib/rom'
import AppIcon from '@/components/ui/AppIcon.vue'
import Banner from '@/components/ui/Banner.vue'
import BiosManagerDialog from '@/components/platform/BiosManagerDialog.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import GameAchievementsTab from '@/components/game/GameAchievementsTab.vue'
import GameCollections from '@/components/game/GameCollections.vue'
import GameFilesTab from '@/components/game/GameFilesTab.vue'
import GameHero from '@/components/game/GameHero.vue'
import GameInfoBlock from '@/components/game/GameInfoBlock.vue'
import GameMediaTab from '@/components/game/GameMediaTab.vue'
import GameNotesTab from '@/components/game/GameNotesTab.vue'
import GamePatcherTab from '@/components/game/GamePatcherTab.vue'
import GameSavesTab from '@/components/game/GameSavesTab.vue'
import GameSoundtrackTab from '@/components/game/GameSoundtrackTab.vue'
import GameStatesTab from '@/components/game/GameStatesTab.vue'
import HltbStrip from '@/components/game/HltbStrip.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import PlatformEmulatorsDialog from '@/components/platform/PlatformEmulatorsDialog.vue'
import SimilarGames from '@/components/game/SimilarGames.vue'

const route = useRoute()
const router = useRouter()
const status = useStatusStore()
const downloads = useDownloadsStore()
const actions = useRomActions()
const platformsQuery = usePlatformsQuery()
const id = computed(() => Number(route.params.id || 0))
const romQuery = useRomQuery(id)
const biosOpen = ref(false)
const emulatorsOpen = ref(false)

const rom = computed<RomDetail | null>(() => {
  const base = romQuery.rom.value
  if (!base) return null
  return withInstallJob(base, downloads.jobs.value) as RomDetail
})
const platform = computed(() => platformsQuery.platforms.value.find((entry) => entry.id === rom.value?.platform_id)
  || platformsQuery.platforms.value.find((entry) => (entry.fs_slug || entry.slug) === (rom.value?.platform_fs_slug || '')))
const platformSlug = computed(() => rom.value?.platform_fs_slug || platform.value?.fs_slug || platform.value?.slug || '')
const mapping = computed(() => rom.value?.mapping || {})
const statesEnabled = computed(() => status.config.value?.save_sync?.states_enabled !== false)

const savesQuery = useQuery({
  queryKey: computed(() => keys.romSaves(id.value)),
  queryFn: () => api.romSaves(id.value),
  enabled: computed(() => Boolean(rom.value)),
  staleTime: 15_000,
})

const saveNote = computed(() => {
  const saves = savesQuery.data.value
  if (!rom.value?.installed || !saves) return null
  const lastUsed = saves.playing_at
    || saves.local?.find((save) => save.main)?.mtime
    || saves.local?.[0]?.mtime
    || ''
  if (saves.synced) {
    return {
      text: lastUsed
        ? `This machine and RomM hold the same save; last used ${shortDate(lastUsed)}.`
        : 'This machine and RomM hold the same save.',
      synced: true,
      title: '',
    }
  }
  if (saves.playing) {
    // The file name is an implementation detail.  What the player needs to
    // know at the top of the page is how fresh the save they are about to use
    // is, so show the last write time instead.
    return {
      text: lastUsed ? `Current save last used ${shortDate(lastUsed)}.` : 'Current save has no date on this machine.',
      synced: false,
      title: saves.root || '',
    }
  }
  const latest = saves.server?.[0]
  if (latest) {
    return {
      text: latest.updated_at
        ? `RomM holds a save last updated ${shortDate(latest.updated_at)}; it is pulled down on the next launch.`
        : 'RomM holds a save; it is pulled down on the next launch.',
      synced: false,
      title: latest.updated_at || '',
    }
  }
  return null
})

const tabs = computed(() => {
  if (!rom.value) return []
  const list = [
    { id: 'overview', label: 'Overview' },
    { id: 'saves', label: 'Saves' },
    ...(statesEnabled.value ? [{ id: 'states', label: 'States' }] : []),
    { id: 'notes', label: rom.value.notes_count ? `Notes · ${rom.value.notes_count}` : 'Notes' },
    ...(rom.value.achievement_count ? [{ id: 'achievements', label: `Achievements · ${rom.value.achievement_count}` }] : []),
    { id: 'soundtrack', label: rom.value.soundtrack_count ? `Soundtrack · ${rom.value.soundtrack_count}` : 'Soundtrack' },
    { id: 'files', label: `Files · ${(rom.value.files || []).length}` },
    { id: 'media', label: 'Media' },
    { id: 'patcher', label: 'Patcher' },
    ...((mapping.value.bios_required || []).length || (mapping.value.bios_missing || []).length ? [{ id: 'bios', label: 'BIOS' }] : []),
    ...(platformSlug.value ? [{ id: 'emulator', label: 'Emulator' }] : []),
  ]
  return list
})

const activeTab = computed(() => {
  const wanted = String(route.params.tab || 'overview')
  return tabs.value.some((tab) => tab.id === wanted) ? wanted : 'overview'
})

const missingEmulator = computed(() => mapping.value.enabled !== false
  && Boolean(mapping.value.launcher) && mapping.value.launcher_ready === false)
// RetroArch is installed, this platform's core is not, and no other emulator
// for the platform is installed: the launch cannot start, so Play says so before
// the click instead of failing after it.
const missingCore = computed(() => mapping.value.enabled !== false
  && Boolean(mapping.value.launcher) && mapping.value.launcher_ready !== false
  && mapping.value.core_ready === false)
const coreNames = computed(() => (mapping.value.core_missing || []).join(', '))
const launcherName = computed(() => mapping.value.launcher_name || mapping.value.launcher || 'Emulator')
const platformName = computed(() => rom.value?.platform_name || platformSlug.value || 'this platform')
const emulatorsTab = ref('emulator')
const playError = computed(() => (actions.playError.value && Number(actions.playError.value.romId) === id.value
  ? actions.playError.value
  : null))

function openEmulators(tab = 'emulator'): void {
  emulatorsTab.value = tab
  emulatorsOpen.value = true
}

function selectTab(tab: string): void {
  void router.replace(`/game/${id.value}/${tab}`)
}

watch(id, () => {
  void router.replace(`/game/${id.value}`)
})
</script>

<template>
  <PageSkeleton v-if="romQuery.isPending.value" :cards="10" />

  <EmptyState
    v-else-if="romQuery.isError.value || !rom"
    glyph="alert"
    title="That game could not load"
    :body="romQuery.error.value instanceof Error ? romQuery.error.value.message : 'RomM did not return this game.'"
  >
    <RouterLink class="btn primary" to="/">Back to the library</RouterLink>
  </EmptyState>

  <template v-else>
    <GameHero :rom="rom" :platform-slug="platformSlug" :save-note="saveNote" />

    <div class="game-messages">
      <Banner
        v-if="playError"
        tone="bad"
        title="The game did not start"
        :text="playError.message"
      />
      <Banner
        v-if="missingEmulator"
        tone="warn"
        :title="`${launcherName} is not installed`"
        text="Install it from the Emulators page, then rescan this game."
      >
        <template #action>
          <RouterLink class="btn small" to="/emulators">Install an emulator</RouterLink>
        </template>
      </Banner>
      <Banner
        v-if="missingCore"
        tone="warn"
        :title="`${launcherName} has no ${platformName} core installed`"
        :text="`${coreNames ? `Missing ${coreNames}.` : 'This platform needs a libretro core.'} The emulator is installed but cannot start this game until the core is there — install it from the Cores tab.`"
      >
        <template #action>
          <button class="btn small" type="button" @click="openEmulators('cores')">Install a core</button>
        </template>
      </Banner>
      <Banner
        v-if="(mapping.bios_missing || []).length"
        tone="warn"
        :title="`${launcherName} needs BIOS files`"
        :text="`Missing ${(mapping.bios_missing || []).join(' and ')} in ${mapping.bios_folder || 'the provider BIOS folder'}. The emulator opens but cannot boot a game until these are present.`"
      >
        <template #action>
          <button class="btn small" type="button" @click="biosOpen = true">BIOS files</button>
        </template>
      </Banner>
    </div>

    <div class="game-tabs">
      <button
        v-for="tab in tabs"
        :key="tab.id"
        class="game-tab"
        :class="{ active: activeTab === tab.id }"
        type="button"
        @click="selectTab(tab.id)"
      >
        {{ tab.label }}
      </button>
    </div>

    <div class="game-panel active">
      <template v-if="activeTab === 'overview'">
        <p v-if="rom.summary" class="game-summary">{{ rom.summary }}</p>
        <GameInfoBlock :rom="rom" />
        <HltbStrip :rom="rom" />
        <SimilarGames :rom="rom" />
        <div class="facts">
          <div class="fact"><div class="k">Platform</div><div class="v">{{ rom.platform_name || rom.platform_fs_slug || '—' }}</div></div>
          <div class="fact"><div class="k">Size</div><div class="v">{{ rom.size ? fmtBytes(rom.size) : 'Unknown' }}</div></div>
          <div class="fact"><div class="k">Game folder</div><div class="v">{{ mapping.dir ? `${mapping.dir}${mapping.exists ? '' : ' · created on install'}` : 'Unmapped' }}</div></div>
          <div class="fact"><div class="k">Launcher</div><div class="v">{{ mapping.launcher_name || mapping.launcher || 'Not set' }}</div></div>
          <div class="fact"><div class="k">Core</div><div class="v">{{ mapping.core || (mapping.core_required ? 'Missing' : mapping.launcher === 'retroarch' ? 'Auto' : '—') }}</div></div>
          <div class="fact"><div class="k">File</div><div class="v mono">{{ rom.target_name || rom.file_name || '—' }}</div></div>
          <div class="fact wide"><div class="k">Install path</div><div class="v mono">{{ rom.target || '—' }}</div></div>
          <div class="fact"><div class="k">Files</div><div class="v">{{ (rom.files || []).length }}</div></div>
        </div>
        <GameCollections :rom="rom" />
      </template>

      <GameSavesTab v-else-if="activeTab === 'saves'" :rom="rom" />
      <GameStatesTab v-else-if="activeTab === 'states'" :rom="rom" />
      <GameNotesTab v-else-if="activeTab === 'notes'" :rom="rom" />
      <GameAchievementsTab v-else-if="activeTab === 'achievements'" :rom="rom" />
      <GameSoundtrackTab v-else-if="activeTab === 'soundtrack'" :rom="rom" />
      <GameFilesTab v-else-if="activeTab === 'files'" :rom="rom" />
      <GameMediaTab v-else-if="activeTab === 'media'" :rom="rom" :initial-pane="String(route.params.sub || '')" />
      <GamePatcherTab v-else-if="activeTab === 'patcher'" :rom="rom" />

      <div v-else-if="activeTab === 'bios'" class="panel">
        <div class="card-head">
          <div class="grow">
            <h3>BIOS files for {{ rom.platform_name || platformSlug }}</h3>
            <p class="sub">{{ (mapping.bios_required || []).length }} required · {{ (mapping.bios_missing || []).length }} missing here.</p>
          </div>
          <button class="btn" type="button" @click="biosOpen = true"><AppIcon name="folder" /> Open BIOS manager</button>
        </div>
        <p class="note">Download firmware from RomM into this machine's BIOS folder, upload a file RomM does not have, or fix a misplaced copy.</p>
      </div>

      <div v-else-if="activeTab === 'emulator'" class="panel">
        <div class="card-head">
          <div class="grow">
            <h3>Emulator · {{ rom.platform_name || platformSlug }}</h3>
            <p class="sub">This system's emulator, updates, controller, cores, BIOS and configs.</p>
          </div>
          <button class="btn" type="button" @click="openEmulators('emulator')"><AppIcon name="cart" /> Manage emulator</button>
        </div>
        <p class="note">{{ launcherName }}{{ mapping.core ? ` · ${mapping.core}` : '' }} is what this machine launches for {{ rom.platform_name || platformSlug }}.</p>
      </div>
    </div>

    <BiosManagerDialog v-if="platform" v-model:visible="biosOpen" :platform="platform" />
    <PlatformEmulatorsDialog v-if="platform" v-model:visible="emulatorsOpen" :platform="platform" :initial-tab="emulatorsTab" />
  </template>
</template>
