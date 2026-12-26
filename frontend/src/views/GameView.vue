<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch, watchEffect } from 'vue'
import { artUnderBar } from '@/lib/heroBar'
import { useRoute, useRouter } from 'vue-router'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import { machineId, machineLabel } from '@/api/machine'
import type { RomDetail } from '@/api/types'
import { useDownloadsStore } from '@/composables/useDownloads'
import { usePlatformsQuery, useRomQuery } from '@/composables/queries'
import { useRomActions } from '@/composables/useRomActions'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { shortDate } from '@/lib/format'
import { isAndroidShell } from '@/lib/tauri'
import { withInstallJob } from '@/lib/rom'
import { OTHER_BUILD_TEXT, finishSetup, pendingSetup } from '@/lib/emulatorState'
import AppIcon from '@/components/ui/AppIcon.vue'
import type { IconName } from '@/components/ui/icons'
import Banner from '@/components/ui/Banner.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import GameAchievementsTab from '@/components/game/GameAchievementsTab.vue'
import GameCollections from '@/components/game/GameCollections.vue'
import GameFilesTab from '@/components/game/GameFilesTab.vue'
import GameHero from '@/components/game/GameHero.vue'
import GameRail from '@/components/game/GameRail.vue'
import GameHighscoresTab from '@/components/game/GameHighscoresTab.vue'
import GameInfoBlock from '@/components/game/GameInfoBlock.vue'
import GameMediaTab from '@/components/game/GameMediaTab.vue'
import GameNotesTab from '@/components/game/GameNotesTab.vue'
import GamePatcherTab from '@/components/game/GamePatcherTab.vue'
import GamePlayTimeCard from '@/components/game/GamePlayTimeCard.vue'
import EmulatorFilesDialog from '@/components/game/EmulatorFilesDialog.vue'
import GameScreenshots from '@/components/game/GameScreenshots.vue'
import GameSavesTab from '@/components/game/GameSavesTab.vue'
import GameSoundtrackTab from '@/components/game/GameSoundtrackTab.vue'
import GameStatesTab from '@/components/game/GameStatesTab.vue'
import HltbStrip from '@/components/game/HltbStrip.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import GameVideoBlock from '@/components/game/GameVideoBlock.vue'
import SimilarGames from '@/components/game/SimilarGames.vue'
import { scrollPageToElement } from '@/lib/pageScroll'
import { vScrollFade } from '@/lib/scrollFade'

const route = useRoute()
const router = useRouter()
const queryClient = useQueryClient()
const status = useStatusStore()
const downloads = useDownloadsStore()
const actions = useRomActions()
const toasts = useToasts()
const platformsQuery = usePlatformsQuery()
const id = computed(() => Number(route.params.id || 0))
const romQuery = useRomQuery(id)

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
  const here = machineId.value ? machineLabel.value : 'This machine'
  const lastUsed = saves.playing_at
    || saves.local?.find((save) => save.main)?.mtime
    || saves.local?.[0]?.mtime
    || ''
  if (saves.synced) {
    return {
      text: lastUsed
        ? `${here} and RomM hold the same save; last used ${shortDate(lastUsed)}.`
        : `${here} and RomM hold the same save.`,
      synced: true,
      title: '',
    }
  }
  if (saves.playing) {
    // The file name is an implementation detail.  What the player needs to
    // know at the top of the page is how fresh the save they are about to use
    // is, so show the last write time instead.
    return {
      text: lastUsed ? `Current save last used ${shortDate(lastUsed)}.` : `Current save has no date on ${machineLabel.value}.`,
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

interface Tab { id: string; icon: IconName; label: string }
const tab = (id: string, icon: IconName, label: string): Tab => ({ id, icon, label })
const tabs = computed(() => {
  if (!rom.value) return []
  const list = [
    tab('overview', 'info', 'Overview'),
    tab('saves', 'save', 'Saves'),
    ...(statesEnabled.value ? [tab('states', 'history', 'States')] : []),
    tab('notes', 'pencil', rom.value.notes_count ? `Notes · ${rom.value.notes_count}` : 'Notes'),
    ...(rom.value.achievement_count ? [tab('achievements', 'trophy', `Achievements · ${rom.value.achievement_count}`)] : []),
    // Only a machine hi2txt has a description for can show a table at all, so
    // a game it does not know gets no Highscores tab rather than an empty one.
    ...(rom.value.highscore_supported ? [tab('highscores', 'leaderboard', 'Highscores')] : []),
    tab('soundtrack', 'music', rom.value.soundtrack_count ? `Soundtrack · ${rom.value.soundtrack_count}` : 'Soundtrack'),
    tab('files', 'folder', `Files · ${(rom.value.files || []).length}`),
    tab('media', 'image', 'Media'),
    tab('patcher', 'wrench', 'Patcher'),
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
// The device that plays: a linked machine is not this phone.
const android = computed(() => isAndroidShell() && !machineId.value)
// Android lets no app set another one up, so the steps are the player's: shown
// before the first game, until ticked off.
const setupTicks = ref(0)
const setupSteps = computed(() => {
  void setupTicks.value
  const ready = mapping.value.enabled !== false && mapping.value.launcher_ready !== false && !missingCore.value
  return ready ? pendingSetup(mapping.value.setup) : []
})
function setupFinished(): void {
  finishSetup(setupSteps.value)
  setupTicks.value += 1
}
const missingBiosNames = computed(() => {
  const regions = new Map((mapping.value.bios_status || []).map((row) => [row.name, row.region]))
  return (mapping.value.bios_missing || [])
    .map((name) => {
      const region = regions.get(name)
      return region ? `${name} (${region === 'region-free' ? 'Region free' : region})` : name
    })
    .join(' and ')
})
const launcherName = computed(() => mapping.value.launcher_name || mapping.value.launcher || 'Emulator')
const platformName = computed(() => rom.value?.platform_name || platformSlug.value || 'this platform')
// The game's art runs under the top bar, like RecompLauncher's game page.
watchEffect(() => { artUnderBar.value = Boolean(rom.value) })
onBeforeUnmount(() => { artUnderBar.value = false })

async function openApp(name: string): Promise<void> {
  const { invoke } = await import('@tauri-apps/api/core')
  await invoke('core_android_open_app', { package: name }).catch(() => undefined)
}
const playError = computed(() => (actions.playError.value && Number(actions.playError.value.romId) === id.value
  ? actions.playError.value
  : null))

interface PermissionDialog {
  kind: 'files' | 'storage'
  emulator: string
  title: string
  message: string
  primaryLabel: string
  busyLabel?: string
  secondaryLabel: string
}
const permissionBusy = ref(false)
const permissionDialog = computed<PermissionDialog | null>(() => {
  const error = playError.value
  if (!error) return null
  if (error.emulatorFiles) {
    const name = error.emulatorFiles.name || 'the emulator'
    return {
      kind: 'files',
      emulator: error.emulatorFiles.emulator,
      title: `Connect ${name}'s files`,
      message: error.message,
      primaryLabel: error.emulatorFiles.emulator === 'dolphin' ? 'Connect Dolphin saves' : 'Connect files',
      busyLabel: 'Waiting for picker…',
      secondaryLabel: 'Not now',
    }
  }
  if (error.needsStorageAccess) {
    return {
      kind: 'storage',
      emulator: '',
      title: 'Allow file access',
      message: error.message,
      primaryLabel: 'Open All files access',
      busyLabel: 'Opening…',
      secondaryLabel: 'Try again',
    }
  }
  return null
})
const permissionOpen = computed({
  get: () => Boolean(permissionDialog.value),
  set: (value: boolean) => {
    if (!value && !permissionBusy.value) actions.clearPlayError()
  },
})

async function permissionPrimary(): Promise<void> {
  const info = permissionDialog.value
  if (!info || permissionBusy.value) return
  if (info.kind === 'files') {
    if (info.emulator !== 'dolphin') return
    permissionBusy.value = true
    try {
      const { invoke } = await import('@tauri-apps/api/core')
      const result = await invoke<{ connected?: boolean }>('core_dolphin_connect')
      if (result?.connected) {
        actions.clearPlayError()
        await actions.playRom(id.value)
      }
    } catch (error) {
      toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
    } finally {
      permissionBusy.value = false
    }
    return
  }
  permissionBusy.value = true
  try {
    await api.androidAskStorage()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    permissionBusy.value = false
  }
}

function permissionSecondary(): void {
  const info = permissionDialog.value
  if (!info) return
  actions.clearPlayError()
  if (info.kind === 'storage') void actions.playRom(id.value)
}

function selectTab(tab: string): void {
  void router.replace(`/game/${id.value}/${tab}`)
}

/**
 * A new tab starts at the tab bar, not at the top of the page: that is where
 * its content is, below a screenful of art.  Measured from the column the bar
 * heads, because the bar itself is sticky and moves with the page.
 */
const tabsTop = ref<HTMLElement | null>(null)
watch(activeTab, () => {
  const bar = tabsTop.value?.querySelector<HTMLElement>('.game-tabs')
  if (tabsTop.value && bar) scrollPageToElement(tabsTop.value, Number.parseFloat(getComputedStyle(bar).top) || 0)
}, { flush: 'post' })

/**
 * Returning from the emulator (or from another window) can change what the
 * page is allowed to show: a finished session records play time, the save
 * watcher uploads, and the action menu gains Reset Play Time.  The server
 * answers those from its cached detail, so one local refetch is enough.
 */
let lastReturnRefresh = 0
function refreshAfterReturn(): void {
  if (document.hidden) return
  const now = Date.now()
  if (now - lastReturnRefresh < 1500) return
  lastReturnRefresh = now
  void (async () => {
    if (isAndroidShell()) {
      // Android starts emulators by intent; this is the first sign the
      // emulator has closed, so let the core read and upload its save.
      try {
        const { invoke } = await import('@tauri-apps/api/core')
        await invoke('core_play_returned')
      } catch {
        // The page still refreshes below; a failed upload shows in the log.
      }
    }
    void romQuery.refetch()
    void savesQuery.refetch()
    void queryClient.invalidateQueries({ queryKey: keys.romPlaytime(id.value) })
  })()
}
onMounted(() => {
  window.addEventListener('focus', refreshAfterReturn)
  document.addEventListener('visibilitychange', refreshAfterReturn)
})
onBeforeUnmount(() => {
  window.removeEventListener('focus', refreshAfterReturn)
  document.removeEventListener('visibilitychange', refreshAfterReturn)
})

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
    <RouterLink class="btn primary" to="/library">Back to the library</RouterLink>
  </EmptyState>

  <template v-else>
    <EmulatorFilesDialog
      v-if="permissionDialog"
      v-model:visible="permissionOpen"
      :title="permissionDialog.title"
      :message="permissionDialog.message"
      :primary-label="permissionDialog.primaryLabel"
      :busy-label="permissionDialog.busyLabel"
      :secondary-label="permissionDialog.secondaryLabel"
      :busy="permissionBusy"
      @primary="permissionPrimary"
      @secondary="permissionSecondary"
    />
    <GameHero :rom="rom" :platform-slug="platformSlug" />

    <div class="game-messages">
      <Banner
        v-if="playError && !permissionDialog"
        tone="bad"
        title="The game did not start"
        :text="playError.message"
      >
        <template v-if="playError.openApp" #action>
          <button class="btn small" type="button" @click="openApp(playError.openApp)">
            Open {{ playError.openAppName }}
          </button>
        </template>
      </Banner>
      <Banner
        v-if="missingEmulator"
        tone="warn"
        :title="mapping.other_build ? `This ${launcherName} cannot play ${platformName}` : `${launcherName} is not installed`"
        :text="mapping.other_build ? OTHER_BUILD_TEXT : 'Install it from the Emulators page, then rescan this game.'"
      >
        <template #action>
          <RouterLink class="btn small" :to="{ path: '/emulators', query: { platform: platformSlug } }">Install an emulator</RouterLink>
        </template>
      </Banner>
      <Banner
        v-if="missingCore"
        tone="warn"
        :title="`${launcherName} has no ${platformName} core installed`"
        :text="`${coreNames ? `Missing ${coreNames}.` : 'This platform needs a libretro core.'} The emulator is installed but cannot start this game until the core is there. ${android ? 'In RetroArch, open Online Updater, then Core Downloader.' : 'Install it from the platform\'s emulator panel.'}`"
      >
        <template #action>
          <button v-if="android" class="btn small" type="button" @click="openApp('com.retroarch')">Open {{ launcherName }}</button>
          <RouterLink v-else class="btn small" :to="`/platform/${platformSlug}`">Open the platform</RouterLink>
        </template>
      </Banner>
      <Banner v-if="setupSteps.length" tone="info" :title="`Set up ${launcherName} once`" data-test="emulator-setup">
        <div v-for="step in setupSteps" :key="step">{{ step }}</div>
        <template #action>
          <button class="btn small" type="button" @click="setupFinished">Done</button>
        </template>
      </Banner>
      <Banner
        v-if="(mapping.bios_missing || []).length"
        tone="warn"
        :title="`${launcherName} needs BIOS files`"
        :text="`Missing ${missingBiosNames} in ${mapping.bios_folder || 'the provider BIOS folder'}. The emulator opens but cannot boot a game until these are present.`"
      >
        <template #action>
          <RouterLink class="btn small" :to="`/platform/${platformSlug}`">Open the platform</RouterLink>
        </template>
      </Banner>
    </div>

    <div class="game-layout">
      <div ref="tabsTop" class="game-main">
        <div v-scroll-fade class="game-tabs" role="tablist" aria-label="Game details">
          <button
            v-for="tab in tabs"
            :id="`tab-${tab.id}`"
            :key="tab.id"
            class="game-tab"
            :class="{ active: activeTab === tab.id }"
            type="button"
            role="tab"
            :aria-selected="activeTab === tab.id"
            :aria-controls="`panel-${tab.id}`"
            @click="selectTab(tab.id)"
          >
            <AppIcon :name="tab.icon" :size="16" />
            <span>{{ tab.label }}</span>
          </button>
        </div>

        <div
          class="game-panel active"
          :id="`panel-${activeTab}`"
          role="tabpanel"
          :aria-labelledby="`tab-${activeTab}`"
        >
          <template v-if="activeTab === 'overview'">
            <GamePlayTimeCard :rom-id="rom.id" />
            <p v-if="rom.summary" class="game-summary">{{ rom.summary }}</p>
            <GameInfoBlock :rom="rom" />
            <HltbStrip :rom="rom" />
            <GameVideoBlock :rom="rom" />
            <GameScreenshots :rom="rom" />
            <SimilarGames :rom="rom" />
            <GameCollections :rom="rom" />
          </template>

          <GameSavesTab v-else-if="activeTab === 'saves'" :rom="rom" />
          <GameStatesTab v-else-if="activeTab === 'states'" :rom="rom" />
          <GameNotesTab v-else-if="activeTab === 'notes'" :rom="rom" />
          <GameAchievementsTab v-else-if="activeTab === 'achievements'" :rom="rom" />
          <GameHighscoresTab v-else-if="activeTab === 'highscores'" :rom="rom" />
          <GameSoundtrackTab v-else-if="activeTab === 'soundtrack'" :rom="rom" />
          <GameFilesTab v-else-if="activeTab === 'files'" :rom="rom" />
          <GameMediaTab v-else-if="activeTab === 'media'" :rom="rom" :initial-pane="String(route.params.sub || '')" />
          <GamePatcherTab v-else-if="activeTab === 'patcher'" :rom="rom" />
        </div>
      </div>

      <aside class="game-rail">
        <GameRail :rom="rom" :platform-slug="platformSlug" :save-note="saveNote" />
      </aside>
    </div>
  </template>
</template>