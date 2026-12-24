<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useEventListener, useLocalStorage } from '@vueuse/core'
import ConfirmDialog from 'primevue/confirmdialog'
import { useQueryClient } from '@tanstack/vue-query'
import { api, ApiError } from '@/api/client'
import { keys } from '@/api/keys'
import { machineChanges, machineId } from '@/api/machine'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useRomActions } from '@/composables/useRomActions'
import { useStatusStore, type ShellGate } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { useTransferSummary } from '@/composables/useTransfers'
import { useUpdatesStore } from '@/composables/useUpdates'
import type { DeeplinkTarget } from '@/api/types'
import { copyText } from '@/lib/clipboard'
import { setupThen } from '@/lib/setupThen'
import { pageKey } from '@/router'
import { useTvNavigation } from '@/composables/useTvNavigation'
import { isPhone, isTauri, isTv, tauriOnTrayNavigate } from '@/lib/tauri'
import { STORAGE_KEYS } from '@/lib/storage'
import EmptyState from '@/components/ui/EmptyState.vue'
import DownloadTray from '@/components/layout/DownloadTray.vue'
import AppShell, { type NavItem } from '@/components/layout/AppShell.vue'
import SearchBox from '@/components/layout/SearchBox.vue'
import StateBView from '@/components/layout/StateBView.vue'
import ToastStack from '@/components/layout/ToastStack.vue'
import WhatsNewCard from '@/components/layout/WhatsNewCard.vue'
import UpdateAnnouncementModal from '@/components/layout/UpdateAnnouncementModal.vue'
import PlayerBar from '@/components/jukebox/PlayerBar.vue'
import RouteError from '@/components/layout/RouteError.vue'
import SearchModal from '@/components/search/SearchModal.vue'
import SidebarPinned from '@/components/layout/SidebarPinned.vue'
import GameActionMenu from '@/components/game/GameActionMenu.vue'
import SaveOwnerPrompt from '@/components/game/SaveOwnerPrompt.vue'

const status = useStatusStore()
// The shell's boot gate (#461): which first screen this window shows.  Specs
// that mock the store without `gate` render the ordinary app tree.
const gate = computed<ShellGate>(() => status.gate?.value ?? 'app')
const shellInfo = computed(() => status.shellStatus?.value ?? null)
const updates = useUpdatesStore()
const downloads = useDownloadsStore()
const transfers = useTransferSummary()
const actions = useRomActions()
const toasts = useToasts()
const route = useRoute()
const router = useRouter()
const queryClient = useQueryClient()
// The header box seeds the modal rather than navigating: search is one panel
// from anywhere, and `/search/:query` stays as the deeplink a hit can open.
const searchOpen = ref(false)
// The first run is its own window: setup without the app around it, until a
// server is set up.  Latched at start, so the shell does not appear under the
// last step when the server becomes configured; leaving setup ends it.
const firstRunStarted = ref(false)
// Another machine is picked: everything shown was the last one's.
watch(machineId, () => {
  void queryClient.resetQueries()
  void updates.loadEmulatorUpdates(false)
})
watch(machineChanges, () => {
  for (const queryKey of [keys.installs, keys.platforms, keys.romsRoot, keys.romRoot]) {
    void queryClient.invalidateQueries({ queryKey })
  }
})
// `rommarcade kiosk` on a machine with no server sets it up first (#268).  The
// lock is on already, but without a PIN it refuses nothing; with one, the
// cabinet page asks for it before anything can be set up.
const cabinetSetup = ref(false)
const cabinet = computed(() => status.kioskCabinet.value && !cabinetSetup.value)
const firstRun = computed(() => firstRunStarted.value && route.name === 'setup')
// Big Picture (#267) is the whole screen too: no sidebar, no tray, no shell.
const bareView = computed(() => firstRun.value || route.name === 'bigpicture')
// On a TV the remote drives every page. Back goes to the page before, and from
// the first page to Big Picture, where a TV starts. Setup has its own Back.
useTvNavigation({
  enabled: isTv(),
  ownPad: () => route.name === 'setup',
  onBack: () => {
    if (route.name === 'setup' && firstRun.value) return false
    if (route.path !== '/' && window.history.state?.back) router.back()
    else if (route.path !== '/') void router.replace('/')
    else location.assign('/bigpicture?free=1')
    return true
  },
})
// Remembered per announced version in localStorage, not in a ref: a reloaded
// window (or a webprocess restart) mounted a fresh App with the dismissal
// forgotten, so the card came back every few minutes.  A newer version has a
// different string and gets its own card once.
const whatsNewSeen = useLocalStorage<string>(STORAGE_KEYS.whatsNew, '')
const whatsNewDismissed = computed<boolean>({
  get: () => {
    const version = status.status.value?.version ?? ''
    return Boolean(version) && whatsNewSeen.value === version
  },
  set: (dismissed) => {
    const version = status.status.value?.version ?? ''
    if (dismissed && version) whatsNewSeen.value = version
  },
})
// Dismissing the card unmounts the section holding the focused button, so
// focus falls to `<body>` and the next Tab starts at the top of the document —
// on the one launch where the layout moved and the card was the explanation
// (#343). The shell owns the page region, so it owns the landing spot.
const shell = ref<InstanceType<typeof AppShell> | null>(null)

watch(whatsNewDismissed, async (dismissed, was) => {
  // Only on the transition the card itself makes, and only after it has gone:
  // no focus move on mount, and none on a launch that had no card to dismiss.
  if (!dismissed || was) return
  await nextTick()
  shell.value?.focusView()
})
const searchSeed = ref('')

function openSearch(query = ''): void {
  searchSeed.value = query
  searchOpen.value = true
}

const nav = computed<NavItem[]>(() => [
  { key: 'home', label: 'Home', to: '/' },
  { key: 'library', label: 'Library', to: '/library' },
  { key: 'platforms', label: 'Platforms', to: '/platforms' },
  { key: 'installed', label: 'Installed', to: '/installed' },
  {
    key: 'activities',
    label: 'Activities',
    to: '/activities',
    badge: transfers.count.value || undefined,
    badgeTitle: transfers.title.value || undefined,
  },
  {
    key: 'updates',
    label: 'Updates',
    to: '/updates',
    badge: updates.availableCount.value || undefined,
    badgeTitle: updates.badgeTitle.value || undefined,
  },
  { key: 'collections', label: 'Collections', to: '/collections' },
  { key: 'jukebox', label: 'Jukebox', to: '/jukebox' },
  { key: 'emulators', label: 'Emulators', to: '/emulators' },
  { key: 'achievements', label: 'Achievements', to: '/achievements' },
])

const activeNav = computed(() => String(route.meta.nav || ''))

// Once this window has booted the desktop shell it stays booted.  `kioskCabinet`
// is `enabled && !authorized`, so a lowering timing save or an expired operator
// window flips it mid-session; that swaps shells, and re-showing the boot
// overlay left the shell at `v-show=false` behind a splash that never left
// (#462 row 5, row 6).  Before the first desktop boot the overlay stays up
// while a cold boot into a locked cabinet redirects to `/kiosk`, so the library
// never flashes ahead of the shelf (#462 row 7).
const desktopBooted = ref(false)
watch(
  () => status.ready.value && !cabinet.value,
  (value) => {
    if (value) desktopBooted.value = true
  },
  { immediate: true },
)
const booted = computed(() => status.ready.value && (desktopBooted.value || !cabinet.value))

// The locked resting surface is the cabinet entry, so a mid-session flip leaves
// for it instead of sitting on a settings shell that can only answer 403.  The
// cold-boot path is the redirect in `onMounted`, where `desktopBooted` is still
// false and this watcher stays out of its way.
watch(
  () => cabinet.value,
  (locked) => {
    if (!locked || !desktopBooted.value) return
    location.replace('/kiosk')
  },
)

// A boot that says nothing for eight seconds looks like a crash. After four,
// say what is happening; the deadline lives in useStatus (10s to the error state).
const bootSlow = ref(false)
let slowTimer: number | undefined
let stopTrayNav: (() => void) | undefined
let disposed = false
// The page is what scrolls, so the keys that scroll need it focused.
watch(booted, (done) => {
  if (done && document.activeElement === document.body) shell.value?.focusView()
}, { immediate: true, flush: 'post' })

watch(booted, (done) => {
  if (!done) return
  if (slowTimer !== undefined) window.clearTimeout(slowTimer)
  bootSlow.value = false
})

async function handleDeeplink(target: DeeplinkTarget): Promise<void> {
  if (target.link) {
    await router.push({ path: '/link', query: { url: target.link } })
    return
  }
  if (target.rom) {
    try {
      const { rom } = await api.rom(target.rom)
      if (target.play) {
        if (rom.installed) await actions.playRom(rom.id)
        else await actions.installRom(rom, { play: true })
      } else {
        await router.push(`/game/${rom.id}`)
      }
    } catch (error) {
      toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
    }
    return
  }
  if (target.platform) await router.push(`/platform/${encodeURIComponent(target.platform)}`)
}

async function toggleFullscreen(): Promise<void> {
  try {
    const result = await api.windowFullscreen()
    if (result && result.supported === false) {
      if (document.fullscreenElement) await document.exitFullscreen()
      else await document.documentElement.requestFullscreen()
      if (typeof status.setFullscreen === 'function') {
        status.setFullscreen(Boolean(document.fullscreenElement))
      }
      return
    }
    if (result && typeof result.fullscreen === 'boolean' && typeof status.setFullscreen === 'function') {
      status.setFullscreen(result.fullscreen)
    }
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) return
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}

// Browser fullscreen (a page with no desktop shell) can leave through Escape
// or the OS; the controls should return with it.
function onFullscreenChange(): void {
  if (typeof status.setFullscreen === 'function') {
    status.setFullscreen(Boolean(document.fullscreenElement))
  }
}

function reload(): void {
  location.reload()
}

async function copyFatalDetails(): Promise<void> {
  const lines: string[] = []
  const info = shellInfo.value
  if (info) lines.push(`RomMArcade ${info.version} (${info.build}) · ${info.runtime}`)
  if (status.fatal.value) lines.push(status.fatal.value)
  if (await copyText(lines.join('\n'))) toasts.toast('Details copied', 'good')
}

useEventListener(document, 'keydown', (event: KeyboardEvent) => {
  if (event.key === 'F11') {
    event.preventDefault()
    void toggleFullscreen()
  }
})

onMounted(async () => {
  slowTimer = window.setTimeout(() => {
    if (!booted.value) bootSlow.value = true
  }, 4000)
  if (isTauri()) {
    void tauriOnTrayNavigate((path) => {
      if (status.kioskCabinet.value) return
      void router.push(path)
    }).then((stop) => {
      if (disposed) stop()
      else stopTrayNav = stop
    }).catch(() => {})
  }
  await status.load()
  status.applyDisplayMode()
  if (status.fatal.value) return
  // State B owns the whole window: no router, no setup wizard, no downloads.
  if (gate.value !== 'app') return
  // Big Picture being on decides which shell renders, not whether a server
  // answers: a locked cabinet with no server is a cabinet that says so, and
  // the desktop setup screen is a keyboard surface on a pad-only device (#328).
  // `kioskCabinet` is `enabled && !authorized`, so an unlocked operator still
  // lands on setup — which is where setup actually happens.
  // A setup closed before its last step has a server but is not done (#268).
  const needsSetup = !status.status.value?.configured || status.config.value?.setup?.finished === false
  const lock = status.status.value?.lock ?? status.status.value?.kiosk
  cabinetSetup.value = needsSetup && setupThen() === 'kiosk' && !lock?.has_pin
  if (cabinet.value) {
    location.replace('/kiosk')
    return
  }
  if (needsSetup) {
    // The phone app sets up inside the app (its first screen is the phone's).
    firstRunStarted.value = !isPhone()
    if (route.name !== 'setup') await router.replace('/setup')
    return
  }
  downloads.start((target) => void handleDeeplink(target))
  window.setTimeout(() => void updates.check({ force: false, quiet: true }), 1200)
  window.setTimeout(() => void updates.loadEmulatorUpdates(false), 3200)
  document.addEventListener('fullscreenchange', onFullscreenChange)
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) void downloads.pollPulse((target) => void handleDeeplink(target))
  })
})

onBeforeUnmount(() => {
  disposed = true
  document.removeEventListener('fullscreenchange', onFullscreenChange)
  stopTrayNav?.()
})
</script>

<template>
  <!-- State B owns the whole window: no sidebar, no router, no /api/* call.
       While the gate is still checking nothing is painted but the window. -->
  <StateBView v-if="gate === 'failed'" />
  <template v-else-if="gate === 'app'">
    <div class="boot" :class="{ done: booted }" aria-hidden="true">
      <div class="boot-mark"><span>RomM</span><span>Arcade</span></div>
      <div class="boot-bar"><i /></div>
      <p v-if="bootSlow" class="boot-note">Still connecting to your RomM server…</p>
    </div>

    <RouterView v-if="bareView" v-slot="{ Component }">
      <RouteError>
        <component :is="Component" v-show="booted" :first-run="firstRun" />
      </RouteError>
    </RouterView>
    <AppShell v-else ref="shell" v-show="booted" :items="nav" :active="activeNav" :kiosk="status.kioskCabinet.value" @search="searchOpen = true">
      <template #header>
        <SearchBox />
      </template>
      <template #pinned>
        <SidebarPinned />
      </template>
      <!-- These three are siblings, never a chain. `v-if`/`v-else` here is what
           shipped 0.20.6 and 0.20.7: the card took the `v-else` that belonged to
           the route, so on every launch with nothing to announce the card drew a
           comment and the page with it (#335). An apology and a changelog may
           only *add* themselves above the view. -->
      <EmptyState
        v-if="status.fatal.value"
        glyph="alert"
        title="RomMArcade can't start"
        body="The service behind this window isn't answering. Restart RomMArcade. If it still happens, copy the details below into a bug report."
        :detail="status.fatal.value"
      >
        <div class="row">
          <button class="btn primary" type="button" @click="reload">Try again</button>
          <button class="btn ghost" type="button" @click="copyFatalDetails">Copy details</button>
        </div>
      </EmptyState>
      <!-- Precedence: an apology beats a changelog, and the update banner defers
           the card a launch. The card is never drawn over `fatal`. -->
      <WhatsNewCard
        v-if="!status.fatal.value && !status.status.value?.update?.available"
        v-model:dismissed="whatsNewDismissed"
      />
      <RouterView v-slot="{ Component }">
        <RouteError>
          <!-- Settings is cached so a refused write survives the trip to unlock
               and back; the screen itself re-seeds when its draft is clean, so a
               stale value is never presented as current. -->
          <KeepAlive :include="['SettingsView']">
            <component :is="Component" :key="pageKey(route)" />
          </KeepAlive>
        </RouteError>
      </RouterView>
    </AppShell>

    <DownloadTray />
    <UpdateAnnouncementModal />
    <SearchModal v-model:visible="searchOpen" :seed="searchSeed" />
    <ConfirmDialog />
    <SaveOwnerPrompt />
    <GameActionMenu />
    <PlayerBar />
  </template>
  <ToastStack />
</template>

<style>
.toast-move,
.toast-enter-active,
.toast-leave-active { transition: all .22s ease; }
.toast-enter-from,
.toast-leave-to { opacity: 0; transform: translateY(8px); }
.toast-leave-active { position: absolute; }
</style>
