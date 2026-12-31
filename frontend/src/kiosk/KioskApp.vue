<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { api } from '@/api/client'
import type { Platform, ThemeEntry, Rom, ControllerStatus, GameSession, HighScoresResponse, InstallJob } from '@/api/types'
import { isAndroidShell, isTv } from '@/lib/tauri'
import { useTvBack } from '@/lib/tvBack'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { usePinWait } from '@/composables/usePinWait'
import { useAccounts } from '@/composables/useAccounts'
import PinDialog from '@/components/settings/PinDialog.vue'
import ToastStack from '@/components/layout/ToastStack.vue'
import type { PadName } from '@/lib/padIntent'
import { HOLD_A_MS, HOLD_B_MS, KEYPAD_DIGITS, directionOf, nextIndex, nextKeyIndex, padEdges, padIntent } from '@/lib/padIntent'
import { shelfHints, labelsForProfile } from '@/lib/controllerProfile'
import { takeMessage } from '@/lib/handoff'
import InputHint from '@/components/ui/InputHint.vue'
import { padLayout } from '@/lib/padLayouts'
import ControllerView from './ControllerView.vue'
import ThemesView from './ThemesView.vue'
import GameList, { type ListTab } from './GameList.vue'
import HighScoresView from './HighScoresView.vue'
import KioskMenu from './KioskMenu.vue'
import PlatformStage from './PlatformStage.vue'
import ScreenSaver from './ScreenSaver.vue'
import { buildShelf, type ShelfEntry } from './shelf'
import { applyTheme, imageUrl, resolveTheme } from './theme'
import { useKioskMenu } from './useKioskMenu'
import { useScreensaver } from './useScreensaver'
import { screensaverChoice } from '@/lib/screensaver'

const status = useStatusStore()
const toasts = useToasts()
const players = useAccounts()

const route = ref(parseHash())
// Android gives the screen to the emulator by itself, and tells the app nothing
// about the game until the player comes back.
const android = isAndroidShell()
const tv = isTv()

// Big Picture from the sidebar is a view, not a locked kiosk.  The `free=1`
// query marks that visit and only takes effect while kiosk mode is off: a real
// kiosk lock keeps its PIN rules even if the link is typed by hand.
const freeEntry = (() => {
  try {
    return new URLSearchParams(String(window.location.search || '')).get('free') === '1'
  } catch {
    return false
  }
})()
const kioskEnabled = computed(() => Boolean((status.status.value?.lock ?? status.status.value?.kiosk)?.enabled))
const freeMode = computed(() => freeEntry && !kioskEnabled.value)
// On a TV the button is the way to the library; Back is the way out.
const exitLabel = computed(() => (tv && freeMode.value ? 'Library' : 'Exit'))
const busy = ref(false)
const exitOpen = ref(false)
const exitBusy = ref(false)
// The exit sheet spends the refusal the same way the settings sheet does: the
// service's sentence stays on the sheet and `retry_after` is the clock (#298).
const exitRefusal = ref('')
const {
  seconds: exitWaitSeconds,
  expired: exitWaitExpired,
  engageFrom: engageExitWait,
  clear: clearExitWait,
} = usePinWait()
/** The PIN sheet in front of the system menu of a locked cabinet. */
const systemOpen = ref(false)
const systemBusy = ref(false)
const systemRefusal = ref('')
const {
  seconds: systemWaitSeconds,
  expired: systemWaitExpired,
  engageFrom: engageSystemWait,
  clear: clearSystemWait,
} = usePinWait()
/** The PIN was entered for the system menu alone: the shelf stays a locked one. */
const systemUnlocked = ref(false)
const clock = ref(clockText())
const unlockedAt = Date.now()

const platformsQuery = useQuery({
  queryKey: ['kiosk', 'platforms'],
  queryFn: () => api.platforms(),
  staleTime: 30_000,
})
// `lock` is the section; `kiosk` is the #283 alias, which this line is the
// only client consumer of.  Flipping here is how the alias gets retired.
const allow = computed(() => new Set(status.status.value?.lock?.platforms
  ?? status.status.value?.kiosk?.platforms ?? []))
// One table for the cabinet's connection states: only the answered-and-off
// case leaves the cabinet, and Retry appears only where retrying can help.
const CONNECTION_COPY: Record<string, { title: string; body: string; retry: boolean }> = {
  offline: {
    title: 'The RomM server did not answer.',
    body: 'Your games are still on the server.',
    retry: true,
  },
  server_error: {
    title: 'The RomM server did not answer.',
    body: 'Your games are still on the server.',
    retry: true,
  },
  auth: {
    title: 'The RomM server rejected the saved token.',
    body: 'Fix it in Settings on the desktop.',
    retry: false,
  },
  not_configured: {
    title: 'This cabinet has no RomM server set up.',
    body: 'Set it up on the desktop.',
    retry: false,
  },
}
// The store bounds boot at 10 s and puts the reason in `fatal`; the cabinet
// used to render the same loading line whether the query was pending or had
// given up, so the service being down looked like a slow start (#286).
const serviceDown = computed(() => Boolean(status.fatal.value) && status.status.value === null)
// Waiting has a phase, not a second deadline (#330): one line for the first
// four seconds, then a second line, then the fatal sentence at the app's own
// `BOOT_DEADLINE_MS`.  4 s is invisible on a healthy boot (about a second) and
// visible before impatience.
const bootElapsed = ref(0)
const bootSlow = computed(() => bootElapsed.value >= 4)
let bootClock: number | undefined
function startBootClock(): void {
  if (bootClock !== undefined) return
  bootClock = window.setInterval(() => {
    // A tick can land after the environment is gone (#363): `window` is the
    // first thing to disappear, and the interval is the last thing to stop.
    if (typeof window === 'undefined' || unmounted) return
    if ((status.status.value === null && !status.fatal.value) || platformsQuery.isPending.value) bootElapsed.value += 1
    else stopBootClock()
  }, 1000)
}
function stopBootClock(): void {
  if (bootClock === undefined) return
  if (typeof window !== 'undefined') window.clearInterval(bootClock)
  bootClock = undefined
}
const connection = computed(() => {
  const payload = status.status.value
  // `server.cause` is only produced when a server is configured and does not
  // answer; a home with no server at all reports `configured: false` and no
  // cause, which is the state this cabinet is now allowed to render (#328).
  const cause = payload?.server?.cause || (payload?.configured === false ? 'not_configured' : '')
  return CONNECTION_COPY[cause] ?? null
})
const scoped = computed(() => allow.value.size > 0)
// Scoped to platforms this library no longer has: fail-closed, and it has to
// say so rather than render an empty cabinet that looks like an empty server.
const scopedEmpty = computed(() => Boolean(platformsQuery.data.value)
  && status.status.value !== null
  && scoped.value
  && playable.value.length === 0)
const playable = computed<Platform[]>(() => {
  // Before the status payload lands, the allowlist is unknown and reads as
  // empty; an empty allowlist admits every platform, so nothing paints yet.
  if (status.status.value === null) return []
  return (platformsQuery.data.value?.platforms || []).filter((platform) =>
    platform.is_game_platform !== false
    && Number(platform.game_count ?? platform.rom_count) > 0
    // One with nothing installed is there to install from.
    && (canChange.value || Number(platform.local?.installed_count) > 0)
    && (!allow.value.size || allow.value.has(platform.fs_slug || platform.slug)),
  )
})
// --------------------------------------------------------------- shelves ---
// One platform at a time, oldest first, then what was played lately and every
// game.  `GET /api/installs` carries the games and the history, `/api/platforms`
// the platforms; `shelf.ts` puts them together and in order.
const theme = shallowRef(resolveTheme())

/** Put on the theme picked in Big Picture, and keep it. */
async function wearTheme(entry: ThemeEntry | null): Promise<boolean> {
  try {
    await status.saveConfig({ ui: { big_picture_theme: entry?.id ?? '' } })
  } catch (error) {
    toasts.toast(firstLine(error instanceof Error ? error.message : String(error)), 'bad', 8000)
    return false
  }
  if (unmounted) return true
  theme.value = resolveTheme(entry)
  applyTheme(theme.value)
  return true
}

/** The theme picked in Settings.  A broken one costs its look, not the screen. */
async function loadTheme(): Promise<void> {
  const id = String(status.config.value?.ui?.big_picture_theme || '')
  let problem = ''
  if (id) {
    try {
      const entry = (await api.themes()).themes.find((one) => one.id === id)
      problem = entry ? entry.error : 'Its folder is gone.'
      if (!problem) theme.value = resolveTheme(entry)
    } catch (error) {
      problem = error instanceof Error ? error.message : String(error)
    }
  }
  if (unmounted) return
  applyTheme(theme.value)
  if (problem) toasts.toast(`The theme ${id} didn't load, so Big Picture has its own look. ${problem}`, 'bad', 8000)
}

const installsQuery = useQuery({
  queryKey: ['kiosk', 'installs'],
  queryFn: () => api.installs(),
  staleTime: 20_000,
  // A linked phone installs and removes games while Big Picture is up.  This
  // asks only this machine; RomM is read again when the list has changed.
  refetchInterval: 10_000,
})
const installs = computed(() => installsQuery.data.value?.installs || [])
watch(() => installsQuery.data.value && installs.value.map((game) => game.rom_id).sort().join(), (now, before) => {
  if (before === undefined || now === before) return
  void platformsQuery.refetch()
})

const shelf = computed(() => buildShelf(
  playable.value,
  installs.value,
  installsQuery.data.value?.history || [],
  theme.value,
))
/** The platform on screen, by name: the list can change while it is up. */
const currentKey = ref('')
const shelfIndex = computed(() => Math.max(0, shelf.value.findIndex((entry) => entry.key === currentKey.value)))
/** The one whose games are open; none while the platforms are on screen. */
const opened = computed(() => {
  const slug = route.value.slug
  if (!slug) return undefined
  return shelf.value.find((entry) => entry.key === slug || entry.platform?.slug === slug)
})
// ------------------------------------------------------- installed or not ---
/** Whether this screen may install, remove and mark games: a lock with a PIN refuses all of it. */
const canChange = computed(() => {
  const lock = status.status.value?.lock ?? status.status.value?.kiosk
  return Boolean(lock) && !systemUnlocked.value && (!lock?.enabled || !lock.has_pin || lock.authorized === true)
})
/** The tab a person is going through the platforms on. */
const pickedTab = ref<ListTab>('installed')
/** The tab this platform is on: one with nothing installed opens on the other. */
const openTab = ref<ListTab>('installed')
watch(() => opened.value?.key, () => {
  const entry = opened.value
  openTab.value = entry?.platform && !entry.count ? 'missing' : pickedTab.value
}, { immediate: true })
const hasTabs = computed(() => Boolean(opened.value?.platform) && canChange.value)
const tab = computed<ListTab>(() => (hasTabs.value ? openTab.value : 'installed'))

const LIBRARY_PAGE = 500
const missingSlug = computed(() => (tab.value === 'missing' ? opened.value?.key ?? '' : ''))
/** Every game RomM has of the platform; the installed ones are taken out below. */
const libraryQuery = useQuery({
  queryKey: computed(() => ['kiosk', 'library', missingSlug.value]),
  queryFn: async () => {
    const platform = missingSlug.value
    const games: Rom[] = []
    for (;;) {
      const answer = await api.roms({ platform, sort: 'name', limit: LIBRARY_PAGE, offset: games.length })
      games.push(...answer.items)
      if (!answer.items.length || games.length >= answer.total) return { games }
    }
  },
  enabled: computed(() => Boolean(missingSlug.value)),
  staleTime: 60_000,
})
const here = computed(() => new Set(installs.value.map((game) => Number(game.rom_id))))
const games = computed<Rom[]>(() => {
  if (tab.value === 'installed') return opened.value?.games ?? []
  return (libraryQuery.data.value?.games ?? [])
    .filter((rom) => !here.value.has(Number(rom.id)))
    .map((rom) => ({ ...rom, installed: false }))
})

const FINISHED = new Set(['done', 'error', 'canceled'])
const downloadsQuery = useQuery({
  queryKey: ['kiosk', 'downloads'],
  queryFn: () => api.downloads(),
  enabled: canChange,
  refetchInterval: (query) => ((query.state.data?.downloads ?? []).some((job) => !FINISHED.has(job.status)) ? 1200 : 10_000),
})
const jobs = computed(() => new Map((downloadsQuery.data.value?.downloads ?? [])
  .filter((job) => job.kind !== 'bios' && !FINISHED.has(job.status))
  .map((job) => [Number(job.rom_id), job])))
/** The installs this screen has seen going, to say how each one ended. */
const going = new Set<string>()
watch(() => downloadsQuery.data.value?.downloads, (list) => {
  let ended = false
  for (const job of list ?? []) {
    if (!FINISHED.has(job.status)) {
      going.add(job.id)
      continue
    }
    if (!going.delete(job.id)) continue
    ended = true
    const name = job.name || 'The game'
    if (job.status === 'done') toasts.toast(`${name} is installed.`, 'good')
    else if (job.status === 'error') toasts.toast(firstLine(job.error || `${name} did not install. Try again.`), 'bad', 8000)
  }
  if (ended) void refreshGames()
})
const refreshGames = (): Promise<unknown> => Promise.all([installsQuery.refetch(), platformsQuery.refetch()])

async function installGame(rom: Rom): Promise<void> {
  try {
    const { download } = await api.install(rom.id)
    toasts.toast(download?.already ? `${rom.name} is installed already.` : `Installing ${rom.name}.`, 'good')
    if (download?.id && !download.already) going.add(download.id)
    else void refreshGames()
    void downloadsQuery.refetch()
  } catch (error) {
    toasts.toast(firstLine(error instanceof Error ? error.message : String(error)), 'bad', 8000)
  }
}

async function cancelInstall(job: InstallJob): Promise<void> {
  try {
    await api.cancelDownload(job.id)
    toasts.toast(`Stopped installing ${job.name || 'the game'}.`, 'good')
  } catch (error) {
    toasts.toast(firstLine(error instanceof Error ? error.message : String(error)), 'bad', 8000)
  }
  void downloadsQuery.refetch()
}

/** A on a game: play it, or install it, or see to the install that is going. */
function act(rom: Rom): void {
  if (rom.installed) void launch(rom)
  else if (jobs.value.has(Number(rom.id))) menus.openGame(rom, opened.value)
  else void installGame(rom)
}

const controllerFor = shallowRef<{ name: string; keys: string[] } | null>(null)
const themesOpen = ref(false)
const themesView = ref<{ turn: () => void; move: (direction: Direction) => void } | null>(null)
const controllerView = ref<{ turn: () => void } | null>(null)
const scoresFor = shallowRef<{ name: string; scores: HighScoresResponse } | null>(null)
const scoresView = ref<{ turn: (step: 1 | -1) => void; move: (direction: Direction) => void } | null>(null)
/** Recently played and All games hold every platform: the game says which. */
function showController(entry?: ShelfEntry, rom?: Rom): void {
  const own = entry?.platform ? entry : shelf.value.find((one) => one.platform && one.games.some((game) => game.id === rom?.id))
  controllerFor.value = { name: own?.name ?? '', keys: own?.keys ?? [] }
}

const menus = useKioskMenu({
  canChange,
  play: (rom) => { void launch(rom) },
  install: (rom) => { void installGame(rom) },
  cancel: (job) => { void cancelInstall(job) },
  jobFor: (id) => jobs.value.get(Number(id)),
  open: (entry, which) => {
    pickedTab.value = which
    go(entry.key, true)
  },
  controller: showController,
  scores: (rom, scores) => { scoresFor.value = { name: rom.name, scores } },
  themes: () => { themesOpen.value = true },
  screensaver: () => saverChoice.value,
  setScreensaver: ({ shows, minutes }) => status.saveConfig({ ui: {
    ...(shows && { big_picture_screensaver: shows }), ...(minutes && { big_picture_screensaver_minutes: minutes }),
  } }),
  videos: () => ({ on: videosWanted.value, able: canPlayVideo.value }),
  setVideos: (on) => status.saveConfig({ ui: { big_picture_videos: on } }),
  accounts: () => ({ all: players.accounts.value, current: players.current.value, switching: players.switching.value }),
  useAccount: players.use,
  changed: refreshGames,
  say: (text, tone) => { toasts.toast(firstLine(text), tone, tone === 'bad' ? 8000 : 3500) },
})
const menuOpen = computed(() => Boolean(menus.menu.value || controllerFor.value || scoresFor.value || themesOpen.value))

function openMenu(): void {
  if (launching.value || dialogIsOpen()) return
  if (!route.value.slug) {
    const entry = shelf.value[shelfIndex.value]
    if (entry) menus.openPlatform(entry)
    return
  }
  const rom = games.value.find((game) => game.id === selectedGame.value)
  if (rom) menus.openGame(rom, opened.value)
}

function showTab(which: ListTab, onTab = false): boolean {
  if (!hasTabs.value || which === tab.value) return false
  pickedTab.value = which
  openTab.value = which
  void nextTick(() => (onTab ? focusTab() : focusFirst()))
  return true
}

/** Where the ring was in each list, for the way back to it. */
const lastGame = ref<Record<string, { id: number; at: number }>>({})
const listKey = computed(() => (opened.value ? `${tab.value} ${opened.value.key}` : ''))
const selectedGame = computed(() => {
  const last = lastGame.value[listKey.value]
  if (last && games.value.some((game) => game.id === last.id)) return last.id
  // A game that left the list leaves the ring to the one that took its place.
  return games.value[Math.min(last?.at ?? 0, games.value.length - 1)]?.id ?? 0
})

function selectGame(id: number): void {
  if (listKey.value) lastGame.value[listKey.value] = { id, at: games.value.findIndex((game) => game.id === id) }
}

/** Show the platform `by` steps along, wrapping; its games if a list is open. */
function stepPlatform(by: number): boolean {
  const count = shelf.value.length
  if (count < 2) return false
  const from = opened.value ? shelf.value.indexOf(opened.value) : shelfIndex.value
  const next = shelf.value[(((from + by) % count) + count) % count]
  if (!next) return false
  currentKey.value = next.key
  if (route.value.slug) {
    // Not a page of its own to go back through.
    history.replaceState(history.state, '', `#/${encodeURIComponent(next.key)}`)
    route.value = { slug: next.key, romId: 0 }
  }
  void nextTick(focusFirst)
  return true
}

function openPlatform(): void {
  const entry = shelf.value[shelfIndex.value]
  if (entry) go(entry.key)
}

/** The shoulders: the other tab, or the next platform; a page of games where there are no tabs. */
function shoulder(step: 1 | -1): boolean {
  if (route.value.slug && hasTabs.value) return showTab(tab.value === 'installed' ? 'missing' : 'installed')
  return page(step)
}

/** A page of games, or the next platform. */
const PAGE = 10
function page(step: 1 | -1): boolean {
  if (!route.value.slug) return stepPlatform(step)
  const list = items()
  if (!list.length) return false
  const at = list.indexOf(document.activeElement as HTMLElement)
  return focusRow(list[Math.min(list.length - 1, Math.max(0, at + step * PAGE))])
}

// The shelves are the screen when nothing is wrong with the connection: the
// state card and the shelf tabs would otherwise describe two different pages.
const showShelves = computed(() => !connection.value
  && !serviceDown.value
  && status.status.value !== null
  && !scopedEmpty.value
  && playable.value.length > 0)

// An entry exists only while it does something no other affordance does
// (#328, #369): the shoulders are a shortcut the strip no longer needs, so the
// pad line names the four actions a standard-mapping pad performs.  The
// hardware profile decides what those keys are called: Xbox A/B, PlayStation
// Cross/Circle, a Switch pad's labelled A/B, or an arcade stick's buttons.
const controllerInfo = ref<ControllerStatus | null>(null)
const activeGame = ref<GameSession | null>(null)
let gameWasActive = false
let gamePollTimer: number | undefined

function parseHash(): { slug: string; romId: number } {
  const raw = location.hash.replace(/^#\/?/, '')
  const romMatch = raw.match(/^rom\/(\d+)/)
  if (romMatch) return { slug: '', romId: Number(romMatch[1]) }
  return { slug: decodeURIComponent(raw), romId: 0 }
}

function go(slug: string, keepTab = false): void {
  if (!keepTab) pickedTab.value = 'installed'
  if (slug) currentKey.value = slug
  location.hash = slug ? `#/${encodeURIComponent(slug)}` : '#/'
  route.value = { slug, romId: 0 }
  later(focusFirst, 30)
}

function clockText(): string {
  return new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

async function launch(rom: Rom): Promise<void> {
  if (busy.value) return
  busy.value = true
  const name = rom.name || 'game'
  const from = document.activeElement as HTMLElement | null
  const attempt: LaunchAttempt = {
    controller: new AbortController(),
    slow: 0,
    deadline: 0,
    overlayCleared: false,
    settled: false,
    name,
  }
  launchAttempt = attempt
  launchingName.value = name
  launching.value = true
  launchSlow.value = false
  // An idle timer armed before the click must not revoke the token mid-launch.
  clearTimeout(idleTimer)
  attempt.slow = window.setTimeout(() => {
    if (unmounted || attempt !== launchAttempt || attempt.overlayCleared) return
    launchSlow.value = true
  }, LAUNCH_SLOW_MS)
  attempt.deadline = window.setTimeout(() => {
    if (unmounted || attempt !== launchAttempt || attempt.settled) return
    attempt.settled = true
    attempt.overlayCleared = true
    clearLaunchTimers(attempt)
    attempt.controller.abort()
    launching.value = false
    launchSlow.value = false
    busy.value = false
    if (launchAttempt === attempt) launchAttempt = undefined
    toasts.toast(`${attempt.name} did not start within a minute. Try again.`, 'bad', 8000)
  }, LAUNCH_TIMEOUT_MS)
  try {
    // A cabinet has no one to answer an update prompt: play what is installed.
    // `game_mode` tells the service this is a Big Picture launch: it yields the
    // screen to the emulator and restores the cabinet when the emulator exits.
    const result = await api.play(rom.id, false, true, true, attempt.controller.signal)
    if (attempt.settled) return
    attempt.settled = true
    clearLaunchTimers(attempt)
    launching.value = false
    launchSlow.value = false
    if (launchAttempt === attempt) launchAttempt = undefined
    if (android) {
      startedOnAndroid = name
      // The page under the overlay lost the ring; OK should work on the way back.
      later(() => focusAgain(from), 0)
      return
    }
    const label = result.core ? `${result.launcher} (${result.core})` : result.launcher || 'the emulator'
    activeGame.value = { active: true, rom_id: rom.id, name: rom.name, game_mode: true }
    gameWasActive = true
    if (!attempt.overlayCleared) toasts.toast(`Launching ${label}`, 'good')
    void refreshGameSession()
  } catch (error) {
    if (attempt.settled) return
    attempt.settled = true
    const wasCleared = attempt.overlayCleared
    clearLaunchTimers(attempt)
    launching.value = false
    launchSlow.value = false
    if (launchAttempt === attempt) launchAttempt = undefined
    // The poll already showed the game live: a late failure of the POST is
    // not a launch error the player needs to see.
    if (wasCleared) return
    toasts.toast(firstLine(error instanceof Error ? error.message : String(error)), 'bad', 8000)
  } finally {
    clearLaunchTimers(attempt)
    // A timed-out attempt that was superseded by a fresh launch must not
    // clear the new launch's busy guard when its late rejection lands.
    if (!launchAttempt || launchAttempt === attempt) busy.value = false
  }
}

/**
 * #525: a centred starting overlay while a Big Picture launch is in flight,
 * with the shelf inert until the game starts, fails, or the 60 s deadline.
 * `busy` stays the re-entry guard until the play request itself settles.
 */
interface LaunchAttempt {
  controller: AbortController
  slow: number
  deadline: number
  overlayCleared: boolean
  settled: boolean
  name: string
}

const LAUNCH_SLOW_MS = 8000
const LAUNCH_TIMEOUT_MS = 60000
const launching = ref(false)
const launchingName = ref('')
const launchSlow = ref(false)
/** What is under the launch overlay or a menu takes no input. */
const covered = computed(() => (launching.value || menuOpen.value ? true : undefined))
/** A video plays only while the list is what the player is looking at. */
const pageHidden = ref(document.visibilityState === 'hidden')
/** Linux locks the window up when it plays without the pieces: only on a yes. */
const canPlayVideo = computed(() => status.status.value?.jukebox?.video === true)
const videosWanted = computed(() => status.config.value?.ui?.big_picture_videos !== false)
const videosOn = computed(() => videosWanted.value
  && canPlayVideo.value && !saver.on.value
  && !covered.value && !activeGame.value && !exitOpen.value && !systemOpen.value && !pageHidden.value)
const videoSound = computed(() => Boolean(status.config.value?.ui?.big_picture_video_sound))

// ---------------------------------------------------------- screensaver ---
const saverChoice = computed(() => screensaverChoice(status.config.value?.ui))
const saverShows = computed(() => saverChoice.value.shows)
const saverGames = computed(() => shelf.value.filter((entry) => entry.platform).flatMap((entry) => entry.games))
const saver = useScreensaver(
  () => (saverShows.value === 'off' ? 0 : saverChoice.value.minutes * 60_000),
  () => showShelves.value && saverGames.value.length > 0 && !launching.value && !activeGame.value && !pageHidden.value,
)
// A PIN sheet somebody walked away from is not there when they come back.
watch(saver.on, (on) => {
  letGo()
  if (!on) return
  exitOpen.value = false
  systemOpen.value = false
  // Nor is a menu the PIN opened.
  if (systemUnlocked.value) menus.close()
})

/** The key that ended the screensaver does nothing else until it is let go. */
let woke = ''
function wokenBy(event: KeyboardEvent, repeat: boolean): boolean {
  const key = event.code || event.key
  if (!saver.stir() && !(repeat && woke === key)) {
    woke = ''
    return false
  }
  woke = key
  event.preventDefault()
  event.stopPropagation()
  return true
}

/** Where the pointer was: WebKit reports a move when the page changes under a still one. */
let pointer: { x: number; y: number } | undefined
const POINTER_MOVED = 10
function onPointerMove(event: PointerEvent): void {
  if (pointer && Math.hypot(event.clientX - pointer.x, event.clientY - pointer.y) < POINTER_MOVED) return
  const first = !pointer
  pointer = { x: event.clientX, y: event.clientY }
  if (!first) saver.stir()
}
/** A press on the screensaver ends it with its click, so that the click lands on nothing else. */
function onPointer(event: Event): void {
  touch()
  if (!saver.on.value || event.type === 'wheel') saver.stir()
}
let padButtonsDown = 0
let launchAttempt: LaunchAttempt | undefined

function clearLaunchTimers(attempt: LaunchAttempt): void {
  if (attempt.slow) window.clearTimeout(attempt.slow)
  if (attempt.deadline) window.clearTimeout(attempt.deadline)
  attempt.slow = 0
  attempt.deadline = 0
}

/** The game poll saw the session live before the slow POST answered. */
function clearOverlayFromPoll(): void {
  const attempt = launchAttempt
  if (!attempt || attempt.overlayCleared) return
  clearLaunchTimers(attempt)
  attempt.overlayCleared = true
  launching.value = false
  launchSlow.value = false
}

// A failure can carry the whole launcher output, argv included. A player wants
// the verdict, not the command: keep the first sentence, and only that.
function firstLine(text: string, limit = 180): string {
  const line = (String(text || '').split('\n')[0] ?? '').replace(/\s+/g, ' ').trim()
  const stop = line.indexOf('. ')
  const verdict = stop > 20 ? line.slice(0, stop + 1) : line
  return verdict.length > limit ? `${verdict.slice(0, limit - 1)}…` : verdict
}

// ---------------------------------------------------------------- input ---
// A cabinet has four directions and two buttons: left and right are platforms,
// up and down are games, and Exit is the one thing above them.
// Every deferred call goes through one owned scheduler (#360).  Seven bare
// `setTimeout` calls were seven ways to act on an unmounted component, and a
// teardown race - not a slow box - is what turned one of them red on CI: the
// environment's `document` is gone by the time a 120 ms focus call fires.
const timers = new Set<number>()
let unmounted = false

function later(callback: () => void, ms: number): void {
  const id = window.setTimeout(() => {
    timers.delete(id)
    if (unmounted) return
    callback()
  }, ms)
  timers.add(id)
}

function items(): HTMLElement[] {
  // The room after unmount has no document at all; asking it for elements is
  // the ReferenceError this guard exists for, not an empty list.
  if (unmounted || typeof document === 'undefined') return []
  return Array.from(document.querySelectorAll<HTMLElement>('[data-kiosk-item]'))
    .filter((element) => element.offsetParent !== null)
}

// Where the pad lands on a state with no tiles (#333): `offline` focuses the
// remedy, everything else focuses the exit.  Without this, `A` pressed on a
// connection state clicks BODY and the only control is pointer-only.
// A refusal that returns in 5 ms is pixel-identical to a press that never
// landed, so the control shows that it was received: disabled for at least
// 400 ms, which is a floor on the *press*, not a phase on the screen (#333).
const retryBusy = ref(false)
const exitButton = ref<HTMLButtonElement | null>(null)
const systemButton = ref<HTMLButtonElement | null>(null)
const retryButton = ref<HTMLButtonElement | null>(null)

async function retryConnection(): Promise<void> {
  retryBusy.value = true
  try {
    await Promise.all([
      status.refreshStatus(),
      new Promise((resolve) => setTimeout(resolve, 400)),
    ])
  } finally {
    retryBusy.value = false
    later(focusState, 30)
  }
}

function focusState(): boolean {
  if (unmounted) return false
  if (items().length) return focusFirst()
  const target = connection.value?.retry ? retryButton.value : exitButton.value
  target?.focus({ preventScroll: true })
  return Boolean(target)
}

// The shelves can come seconds after the page, from a slow machine or server:
// the first press of OK then has a game to play.
watch(() => showShelves.value && (!opened.value || games.value.length > 0) && listKey.value, (now, before) => {
  const here = now !== false && before === false
  // While there was nothing to play, the way out had the ring.
  if (here) later(() => (document.activeElement === exitButton.value ? focusFirst() : focusAgain(null)), 30)
}, { flush: 'post' })

// A game that was installed or removed takes its row, and the ring, with it.
watch([games, () => libraryQuery.isError.value], () => { if (!dialogIsOpen()) focusAgain(null) }, { flush: 'post' })

/** The ring back where it was, if nothing else has it by now. */
function focusAgain(from: HTMLElement | null): void {
  if (document.activeElement && document.activeElement !== document.body) return
  if (from?.isConnected) from.focus({ preventScroll: true })
  else focusFirst()
}

function focusFirst(): boolean {
  if (unmounted) return false
  const list = items()
  return focusRow(list.find((element) => element.hasAttribute('data-current')) ?? list[0])
}

/** The ring on one control, with a list scrolled to keep it in the middle. */
function focusRow(element: HTMLElement | undefined): boolean {
  if (!element) return false
  element.focus({ preventScroll: true })
  element.scrollIntoView?.({ block: 'center' })
  return true
}

function focusTab(): boolean {
  const target = document.querySelector<HTMLElement>('.bp-games [role=tab][aria-selected=true]')
  target?.focus({ preventScroll: true })
  return Boolean(target)
}

/** Put the ring on Exit, above the platforms and the games. */
function focusExit(): boolean {
  const target = exitButton.value
  if (!target) return false
  target.focus({ preventScroll: true })
  return true
}

/**
 * One direction press, and whether it moved the ring.
 *
 * The return value is load-bearing: `onKey` used to consume every arrow before
 * asking whether anything moved, so a keyboard user pressing up on the top row
 * got no movement *and* no default - the shape that reads as a dead control and
 * invites a second press.  The default is now gated on the answer.
 */
function move(direction: Direction, repeated = false, stride = 1): boolean {
  const active = document.activeElement as HTMLElement | null
  // Exit is above everything (#369): down is the way back from it.
  if (active?.closest('.kiosk-corner')) {
    if (direction === 'down') return focusTab() || focusFirst()
    const target = direction === 'left' ? systemButton.value : direction === 'right' ? exitButton.value : null
    if (!target || target === active) return false
    target.focus({ preventScroll: true })
    return true
  }
  if (active?.closest('.bp-games [role=tablist]')) {
    if (direction === 'down') return focusFirst()
    if (direction === 'up') return !repeated && focusExit()
    return showTab(direction === 'left' ? 'installed' : 'missing', true)
  }
  const list = items()
  if (!list.length) {
    // A list with nothing in it still has its neighbours, its tabs and Exit.
    if (!opened.value) return false
    if (direction === 'left' || direction === 'right') return stepPlatform(direction === 'left' ? -1 : 1)
    return direction === 'up' && !repeated && (focusTab() || focusExit())
  }
  const index = list.indexOf(active as HTMLElement)
  const sideways = direction === 'left' || direction === 'right'
  if (index < 0 && !(sideways && opened.value && !games.value.length)) return focusFirst()
  if (sideways) return stepPlatform(direction === 'left' ? -1 : 1)
  const next = Math.min(list.length - 1, Math.max(0, index + (direction === 'up' ? -stride : stride)))
  if (next !== index) return focusRow(list[next])
  // A held direction stops at the top of the list instead of running on to Exit.
  return direction === 'up' && !repeated ? focusTab() || focusExit() : false
}

type Direction = 'left' | 'right' | 'up' | 'down'

// A keyboard repeats a held key by itself; a pad only says pressed and let go.
const REPEAT_AFTER_MS = 420
const REPEAT_GAMES_MS = 75
const REPEAT_PLATFORMS_MS = 240
/** A pad that went away without letting go stops here. */
const REPEAT_LIMIT_MS = 30_000
let heldDirection: Direction | '' = ''
let repeatTimer: number | undefined

function letGo(): void {
  heldDirection = ''
  if (repeatTimer !== undefined) window.clearTimeout(repeatTimer)
  repeatTimer = undefined
}

function hold(direction: Direction): void {
  letGo()
  heldDirection = direction
  const until = performance.now() + REPEAT_LIMIT_MS
  const gap = direction === 'up' || direction === 'down' ? REPEAT_GAMES_MS : REPEAT_PLATFORMS_MS
  let steps = 0
  const again = (): void => {
    // A long list goes by faster the longer the direction is held.
    steps += 1
    const stride = steps > 60 ? 10 : steps > 25 ? 3 : 1
    if (unmounted || launching.value || dialogIsOpen() || document.hidden || performance.now() > until || !move(direction, true, stride)) {
      letGo()
      return
    }
    repeatTimer = window.setTimeout(again, gap)
  }
  repeatTimer = window.setTimeout(again, REPEAT_AFTER_MS)
}

/** The listeners whose removal `onBeforeUnmount` owes: every one of them can
 * reach a dead component, and the hashchange path needs no timer to do it. */
const POINTER_TYPES = ['pointerdown', 'wheel', 'touchstart'] as const

/** A pad the engine reports is a pad in hand, even before its first edge. */
function latchPadSeen(): void {
  if (unmounted) return
  padSeen.value = true
}

function onHashChange(): void {
  if (unmounted) return
  route.value = parseHash()
  later(focusFirst, 30)
}

const DIRECTIONS: Record<string, Direction> = {
  ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down',
}
// One held-button table per pad, not one for all of them.  `padEdges` writes the
// flags it reads, so a shared table let an idle pad clear the flag a pressed pad
// had just set: with two controllers attached the pair re-fired `b-press` on
// every frame and never fired `b-release`, so `Hold B exit` did nothing and a
// held B read as a tap (#375).  Keyed by `index:id` rather than by the array
// slot or the index alone, so a replacement pad on the same slot starts clean.
const padStates = new Map<string, Record<string, boolean>>()
let bPressedAt = 0
// Set on the first pad edge and never cleared: the bar names the device that is
// in hand, and a keyboard nudge at the cabinet must not flip it back. `touch()`
// cannot answer this — it fires for keyboard input too.
const padSeen = ref(false)
// Presence, which is a different fact from the latch above: a pad the *engine*
// reports right now.  Without it the bar kept naming `A play · B back` on a
// cabinet whose pad had been unplugged, which is the status block's lie one
// layer up (#375).
const enginePadInHand = ref(false)

const controllerSummary = computed<Partial<ControllerStatus> | null>(() => {
  if (controllerInfo.value) return controllerInfo.value
  return status.status.value?.controller ?? null
})
const activeProfile = computed(() => {
  const summary = controllerSummary.value
  const attached = (summary?.controllers?.length ?? 0) > 0
  if (summary && attached && summary.profile) return summary.profile
  if (padInHand.value || activeGame.value) {
    if (summary?.profile && summary.profile !== 'keyboard') return summary.profile
    return 'xbox'
  }
  return summary?.profile || 'keyboard'
})
const remote = computed(() => tv && activeProfile.value === 'keyboard')
const promptLabels = computed(() => !remote.value && controllerSummary.value?.profile === activeProfile.value && controllerSummary.value?.labels
  ? controllerSummary.value.labels
  : labelsForProfile(activeProfile.value))
const hints = computed(() => shelfHints(activeProfile.value, showShelves.value && !route.value.slug ? 'platforms' : tab.value === 'missing' ? 'missing' : 'games'))
const tabKeys = computed<[string, string]>(() => (remote.value ? ['', ''] : [promptLabels.value.prev, promptLabels.value.next].map((key) => String(key || '').replace(' button', '')) as [string, string]))

async function loadController(): Promise<void> {
  const fn = (api as unknown as { controllers?: (fresh?: boolean) => Promise<ControllerStatus> }).controllers
  if (typeof fn !== 'function') return
  try {
    controllerInfo.value = await fn()
  } catch {
    // The keyboard legend is true without a controller service.
  }
}

async function refreshGameSession(): Promise<void> {
  const fn = (api as unknown as { gameSession?: () => Promise<GameSession> }).gameSession
  if (typeof fn !== 'function') return
  try {
    const session = await fn()
    if (session?.active) {
      activeGame.value = session
      gameWasActive = true
      if (launching.value) clearOverlayFromPoll()
      return
    }
    if (!gameWasActive) return
    const name = activeGame.value?.name || 'the game'
    activeGame.value = null
    gameWasActive = false
    toasts.toast(`Back from ${name}`, 'good')
    void installsQuery.refetch()
    void platformsQuery.refetch()
    void status.refreshStatus()
  } catch {
    // A service restarting mid-session is retried by the next tick.
  }
}

/** The game Android started, until the player is back from it. */
let startedOnAndroid = ''

/** Back from the emulator: its save goes to RomM, and the shelves move. */
async function backFromAndroidGame(): Promise<void> {
  if (!startedOnAndroid || document.hidden) return
  const name = startedOnAndroid
  startedOnAndroid = ''
  toasts.toast(`Back from ${name}`, 'good')
  try {
    const { invoke } = await import('@tauri-apps/api/core')
    await invoke('core_play_returned')
  } catch {
    // The shelves still refresh; a failed upload shows in the log.
  }
  // Played now, the game may have moved to the front of its shelf.
  await Promise.all([installsQuery.refetch(), platformsQuery.refetch()])
  later(() => focusAgain(null), 0)
}

function startGamePoll(): void {
  if (android) return
  const fn = (api as unknown as { gameSession?: () => Promise<GameSession> }).gameSession
  if (typeof fn !== 'function') return
  const tick = async () => {
    if (unmounted) return
    await refreshGameSession()
    if (!unmounted) gamePollTimer = window.setTimeout(() => { void tick() }, 1200)
  }
  gamePollTimer = window.setTimeout(() => { void tick() }, 800)
}
let idleTimer: ReturnType<typeof setTimeout> | undefined
let frame = 0
// Held so leaving the screen stops the clock: `serve` renders this app inside
// another document on the desktop, and a 20 s timer is the kind of thing that
// survives a teardown and then writes to a component that is gone.
let clockTimer: number | undefined

// Informs, never acts: the old name promised a close it did not perform, and
// the early returns written against it cancelled the idle lock entirely (#287).
function dialogIsOpen(): boolean {
  return exitOpen.value || systemOpen.value || menuOpen.value
}

/** Back, from a person: one menu up where there is one, out of the sheet otherwise. */
function backOut(): void {
  if (menus.menu.value) menus.back()
  else dismissDialog()
}

/**
 * Close whatever is up.  The idle timer does it too, so a dialog left open
 * cannot keep asserting a session the cabinet no longer has.
 */
function dismissDialog(): void {
  exitOpen.value = false
  systemOpen.value = false
  menus.close()
  controllerFor.value = null
  scoresFor.value = null
  themesOpen.value = false
}

// Out of a menu, the ring goes back to what the menu was about.
watch(menuOpen, (open) => {
  touch()
  if (open) letGo()
  else later(() => { if (!dialogIsOpen() && !launching.value) focusAgain(null) }, 0)
}, { flush: 'post' })

// ------------------------------------------------------------------ hold A ---
/** A press of A that is still down, on something with a menu. */
let press: { target: HTMLElement; since: number; timer: number } | undefined

function pressCancel(): void {
  if (press) window.clearTimeout(press.timer)
  press = undefined
}

/** A goes down.  What has no menu is pressed at once; the rest waits for the release. */
function pressStart(ageMs = 0, byKey = false): void {
  pressCancel()
  const target = document.activeElement as HTMLElement | null
  if (!target || target === document.body) return
  if (!target.matches('.bp-platform, .bp-game')) {
    target.click()
    return
  }
  const timer = window.setTimeout(() => {
    press = undefined
    if (unmounted) return
    heldOpen = byKey
    openMenu()
  }, Math.max(0, HOLD_A_MS - ageMs))
  press = { target, since: performance.now() - Math.max(0, ageMs), timer }
}

/** A comes up: a short press was a press, a long one has its menu already. */
function pressEnd(ageMs = 0): boolean {
  const ended = press
  pressCancel()
  if (!ended) return false
  // Both ends can arrive together, late, from the app's reader.
  if (performance.now() - Math.max(0, ageMs) - ended.since >= HOLD_A_MS) openMenu()
  else if (ended.target.isConnected) ended.target.click()
  return true
}

function touch(): void {
  clearTimeout(idleTimer)
  // A launch in flight owns the cabinet: the idle timer must not fire and
  // revoke the token mid-launch (#525).
  if (launching.value) return
  // A free Big Picture visit is not a locked kiosk: there is no session to
  // re-lock, so the idle timer stays off.
  if (freeMode.value) return
  const lock = status.status.value?.lock ?? status.status.value?.kiosk
  const seconds = Number(lock?.idle_seconds) || 0
  if (seconds <= 0) return
  // A locked cabinet has nothing to re-lock.  Without this the refreshStatus
  // after a relock re-armed the clock, which then POSTed /api/kiosk/lock and
  // toasted "locked after inactivity" every idle window on an already-locked
  // shelf (#551).  An open sheet keeps its clock so idle still closes it.
  if (lock?.authorized === false && !dialogIsOpen()) return
  idleTimer = setTimeout(() => {
    // A dialog left open is the ordinary end of a maintenance session, not a
    // reason to skip the lock: close it and carry on.
    if (dialogIsOpen()) dismissDialog()
    void relock()
  }, seconds * 1000)
}

const lockFailed = ref(false)
let relocking = false

/** `quiet` when the system menu closes: nobody left, so the shelf stays where it is. */
async function relock(quiet = false): Promise<void> {
  if (relocking) return
  relocking = true
  try {
    await lockAgain(quiet)
  } finally {
    systemUnlocked.value = false
    relocking = false
  }
}

async function lockAgain(quiet: boolean): Promise<void> {
  if (freeMode.value) return
  // Another path may have locked the cabinet since this timer was armed: the
  // transition did not happen here, so skip the POST and its toast rather
  // than announcing a lock over a screen that is already locked (#551).
  const current = status.status.value?.lock ?? status.status.value?.kiosk
  if (current?.authorized === false && !systemUnlocked.value) return
  lockFailed.value = false
  let answered: boolean | undefined
  try {
    const result = await api.kioskLock()
    // The route is the thing that revokes the token, so prefer its answer, at
    // the level it sends it: the session fact is nested in `lock` (#295), and a
    // top-level read here was always undefined — a producer with no consumer.
    const fact = result?.lock?.authorized ?? result?.kiosk?.authorized
    if (typeof fact === 'boolean') answered = fact
  } catch {
    // The refresh below decides; a cache read here is how a rejected lock
    // toasted success over a live unlock (#292).
  } finally {
    try {
      await status.refreshStatus()
    } catch {
      /* keep the last fact: the guard below still fails safe */
    }
  }
  const authorized = answered
    ?? status.status.value?.lock?.authorized
    ?? status.status.value?.kiosk?.authorized
  if (authorized) {
    // The unlock is still live. The shelf is the only thing on screen that
    // says "locked", so it must not be shown over a session that can write.
    lockFailed.value = true
    return
  }
  lockFailed.value = false
  if (quiet) return
  toasts.toast('Big Picture locked after inactivity.', 'good', 4000)
  if (route.value.slug) go('')
}

const hasPin = computed(() => Boolean(status.status.value?.lock?.has_pin
  ?? status.status.value?.kiosk?.has_pin))

/**
 * The one exit (#333).  A PIN only where one exists: a keyless home has no
 * sheet to fill, and asking for a PIN that was never chosen is a locked door
 * with no key.  Leaving is disabling Big Picture, not navigating to `/` —
 * `/` redirects straight back to a cabinet whose mode is still on.
 */
async function requestExit(): Promise<void> {
  if (freeMode.value) {
    // Nothing was locked, so there is nothing to disable or ask for: leave the
    // view the sidebar opened and go back to the app.
    await releaseFullscreen()
    window.location.replace('/')
    return
  }
  if (!hasPin.value) {
    // No PIN, so there is nothing to check — and nothing to destroy: mint the
    // session and let the desktop render with the mode still on (#333).
    try {
      await api.kioskUnlock('')
      await releaseFullscreen()
      window.location.replace('/')
    } catch (error) {
      toasts.toast(error instanceof Error ? error.message : String(error), 'bad', 6000)
    }
    return
  }
  exitOpen.value = true
}

async function confirmExit(pin: string): Promise<void> {
  exitBusy.value = true
  exitRefusal.value = ''
  try {
    await api.kioskDisable(pin)
    clearExitWait()
    await releaseFullscreen()
    window.location.replace('/')
  } catch (error) {
    exitRefusal.value = error instanceof Error ? error.message : String(error)
    engageExitWait(error)
  } finally {
    exitBusy.value = false
  }
}

function clearExitRefusal(): void {
  if (exitWaitSeconds.value > 0) return
  exitRefusal.value = ''
  clearExitWait()
}

// ---------------------------------------------------------- system menu ---
/** What Big Picture itself does.  A locked cabinet asks for the PIN first. */
function openSystem(): void {
  if (launching.value || dialogIsOpen()) return
  if (canChange.value) {
    menus.openSystem()
    return
  }
  // The last visit is still being locked behind.
  if (systemUnlocked.value) return
  systemRefusal.value = systemWaitSeconds.value > 0 ? systemRefusal.value : ''
  systemOpen.value = true
}

async function confirmSystem(pin: string): Promise<void> {
  systemBusy.value = true
  systemRefusal.value = ''
  try {
    await api.kioskUnlock(pin)
    systemUnlocked.value = true
    clearSystemWait()
    await status.refreshStatus().catch(() => { /* the unlock went through */ })
    // Dismissed while the PIN was checked: what it opened is shut again.
    if (!systemOpen.value || unmounted) {
      void relock(true)
      return
    }
    menus.openSystem()
    systemOpen.value = false
  } catch (error) {
    systemRefusal.value = error instanceof Error ? error.message : String(error)
    engageSystemWait(error)
  } finally {
    systemBusy.value = false
  }
}

function clearSystemRefusal(): void {
  if (systemWaitSeconds.value > 0) return
  systemRefusal.value = ''
  clearSystemWait()
}

// The PIN was for this menu: out of it, the cabinet is locked, once what was
// changed in it is saved.
watch(() => Boolean(menus.menu.value), (open) => {
  if (!open && systemUnlocked.value) void menus.settled().then(() => relock(true))
})

// Big Picture owns the screen (#528): entering asserts fullscreen, the timer
// re-asserts it if a WM shortcut drops it, and only an exit path releases it
// before navigating back to the windowed shell.
const FULLSCREEN_CHECK_MS = 1000
let fullscreenTimer: number | undefined
let leavingKiosk = false
let shellFullscreen = true

async function setKioskFullscreen(on: boolean): Promise<void> {
  // An Android app always has the whole screen.
  if (android) return
  try {
    const result = await api.windowFullscreen(on)
    if (result && result.supported === false) {
      shellFullscreen = false
      if (on) {
        if (!document.fullscreenElement) await document.documentElement.requestFullscreen()
      } else if (document.fullscreenElement) {
        await document.exitFullscreen()
      }
      return
    }
    shellFullscreen = true
  } catch {
    // A shell without the hook (or a refused request) must not throw out of a
    // key handler; the desktop path retries on the next tick.
  }
}

function armFullscreenLock(): void {
  if (android || fullscreenTimer !== undefined) return
  fullscreenTimer = window.setInterval(() => {
    if (unmounted || leavingKiosk || !shellFullscreen) return
    void setKioskFullscreen(true)
  }, FULLSCREEN_CHECK_MS)
}

async function releaseFullscreen(): Promise<void> {
  leavingKiosk = true
  if (fullscreenTimer !== undefined) {
    window.clearInterval(fullscreenTimer)
    fullscreenTimer = undefined
  }
  await setKioskFullscreen(false)
}

function onFullscreenChange(): void {
  // The desktop shell drives the window, so only the browser document path can
  // drift; a dropped document fullscreen is put back while in Big Picture.
  if (unmounted || leavingKiosk || shellFullscreen || document.fullscreenElement) return
  void setKioskFullscreen(true)
}

// Back on a remote: out of a sheet, out of a platform, then out of the app.
useTvBack(() => {
  if (launching.value || saver.stir()) return true
  if (dialogIsOpen()) backOut()
  else if (route.value.slug) go('')
  else return false
  return true
})

let chordUsed = false
/** A key hold opened the menu that is up, and the key is still down. */
let heldOpen = false

/**
 * Keys that are down, and when each was last heard.  Android's web view sends a
 * held key as new presses, so `event.repeat` alone misses a remote's.
 */
const keysDown = new Map<string, number>()
/** Longer than any wait between repeats; past it, the release was missed. */
const KEY_LOST_MS = 1200

function isRepeat(event: KeyboardEvent): boolean {
  const key = event.code || event.key
  const now = performance.now()
  const heard = keysDown.get(key)
  keysDown.set(key, now)
  return event.repeat || (heard !== undefined && now - heard < KEY_LOST_MS)
}

function onKey(event: KeyboardEvent): void {
  touch()
  const repeat = isRepeat(event)
  if (wokenBy(event, repeat)) return
  // While a launch is in flight every key is consumed: arrows, A/Z, B/X,
  // Escape, Backspace, 1, F11 and the operator chord cannot reach the shelf,
  // a dialog or the exit path underneath (#525).
  if (launching.value) {
    event.preventDefault()
    return
  }
  const accept = event.key === 'Enter' || event.key === ' ' || event.key.toLowerCase() === 'z'
  // The key that opened a menu is still down: it must not press what is in it.
  if (accept && repeat && (press || menuOpen.value)) {
    event.preventDefault()
    return
  }
  if (menuOpen.value) {
    const direction = DIRECTIONS[event.key]
    const back = ['Escape', 'Backspace', 'x', 'X'].includes(event.key)
    if (direction) moveInDialog(direction)
    else if (event.key === '[' || event.key === ']') turnView(event.key === '[' ? -1 : 1)
    else if (event.key.toLowerCase() === 'z') (document.activeElement as HTMLElement | null)?.click()
    else if (back) backOut()
    else return
    event.preventDefault()
    return
  }
  if (dialogIsOpen()) {
    // Escape and Backspace close the dialog; every other key belongs to it and
    // goes no further. Swallowing all of them read as a hung machine.
    if (event.key === 'Escape' || event.key === 'Backspace') {
      event.preventDefault()
      dismissDialog()
    }
    return
  }
  if (event.key === 'F11') {
    // Fullscreen belongs to the cabinet, not to a toggle: consume the key so a
    // browser or OS shortcut cannot act on it, and change nothing.
    event.preventDefault()
    return
  }
  if (event.key === '1') {
    // A keyboard-clone arcade encoder's Start is the `1` key.
    event.preventDefault()
    void requestExit()
    return
  }
  if (event.key.toLowerCase() === 'z') {
    // An I-PAC-style encoder's 1P Button 1 also maps to Z.
    event.preventDefault()
    pressStart(0, true)
    return
  }
  if (accept && document.activeElement?.matches('.bp-platform, .bp-game')) {
    event.preventDefault()
    pressStart(0, true)
    return
  }
  if (event.key === 'Control' && !repeat && !event.altKey && !event.shiftKey
    && document.activeElement?.matches('.bp-platform, .bp-game')) {
    // Button 1 of the same encoder, or the start of the operator's chord.
    pressStart(0, true)
    return
  }
  if (event.key !== 'Control') pressCancel()
  if (event.key === '[' || event.key === ']') {
    if (shoulder(event.key === '[' ? -1 : 1)) event.preventDefault()
    return
  }
  if (event.key.toLowerCase() === 'x') {
    // 1P Button 2 also maps to X: go back like B.
    event.preventDefault()
    if (route.value.slug) go('')
    return
  }
  if (event.altKey && event.ctrlKey && event.shiftKey && event.key.toLowerCase() === 'q') {
    // The keyboard operator's exit chord. Mark it so the modifier releases do
    // not also look like an arcade encoder's Ctrl/Alt button.
    chordUsed = true
    event.preventDefault()
    void requestExit()
    return
  }
  const direction = DIRECTIONS[event.key]
  if (direction) {
    // Only consume the key when the ring actually moved: swallowing an arrow
    // that had nowhere to go is the dead-control shape (#368).
    if (move(direction, repeat)) event.preventDefault()
    return
  }
  if (event.key === 'PageUp' || event.key === 'PageDown') {
    if (page(event.key === 'PageUp' ? -1 : 1)) event.preventDefault()
    return
  }
  if (event.key === 'Escape' || event.key === 'Backspace') {
    if (route.value.slug) {
      event.preventDefault()
      go('')
    }
  }
}

/** I-PAC-style encoder buttons on Ctrl/Alt act on release, so the operator
 *  exit chord (Ctrl+Alt+Shift+Q) never turns into a confirm/back press. */
function onKeyUp(event: KeyboardEvent): void {
  keysDown.delete(event.code || event.key)
  if (woke && woke === (event.code || event.key)) {
    woke = ''
    event.preventDefault()
    event.stopPropagation()
    return
  }
  // A launch in flight owns the cabinet and consumes the release too, so an
  // encoder's Ctrl/Alt release cannot click or go back under the overlay.
  if (launching.value) {
    pressCancel()
    event.preventDefault()
    return
  }
  const control = event.code === 'ControlLeft' || event.code === 'ControlRight'
  if (heldOpen) {
    // The release of the hold that opened the menu.
    heldOpen = false
    if (control) return
  }
  if (menuOpen.value) {
    if (control) (document.activeElement as HTMLElement | null)?.click()
    else if (event.code === 'AltLeft' || event.code === 'AltRight') backOut()
    else return
    event.preventDefault()
    return
  }
  if (dialogIsOpen()) return
  if ((event.key === 'Enter' || event.key === ' ' || event.key.toLowerCase() === 'z') && press) {
    event.preventDefault()
    pressEnd()
    return
  }
  if (chordUsed) {
    if (!event.ctrlKey && !event.altKey && !event.shiftKey) chordUsed = false
    return
  }
  if (control) {
    event.preventDefault()
    if (pressEnd()) return
    const active = document.activeElement as HTMLElement | null
    if (active && active !== document.body) active.click()
    return
  }
  if (event.code === 'AltLeft' || event.code === 'AltRight') {
    event.preventDefault()
    if (route.value.slug) go('')
  }
}

/**
 * What the focus trap counts as a tab stop, rather than what this screen calls
 * its controls.  A class whitelist disagreed with the trap: the header Close is
 * a `button.p-button`, so focus entered the dialog at a control the pad could
 * not name, and renaming `.pin-key` or rendering an action as `.p-button` moved
 * the traversal without moving the trap (#352).  Disabled controls stay out: a
 * pad user must never land on a key the lockout has switched off.
 */
const DIALOG_FOCUSABLE = 'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'

function dialogControls(): HTMLElement[] {
  const inside = controllerFor.value ? '.bp-pad button' : menus.menu.value ? '.bp-menu button' : `.p-dialog ${DIALOG_FOCUSABLE}`
  return Array.from(document.querySelectorAll<HTMLElement>(inside))
    .filter((element) => !(element as HTMLButtonElement).disabled
      && !element.hidden
      && element.getAttribute('aria-hidden') !== 'true')
}

/** The shoulders on a screen with tabs of its own. */
function turnView(step: 1 | -1): void {
  if (scoresView.value) scoresView.value.turn(step)
  else (themesView.value ?? controllerView.value)?.turn()
}

/** D-pad inside a dialog: row-major through its own controls, wrapping. */
function moveInDialog(direction: 'up' | 'down' | 'left' | 'right'): void {
  const view = themesView.value ?? scoresView.value
  if (view) {
    view.move(direction)
    return
  }
  const controls = dialogControls()
  if (!controls.length) return
  // A menu is one column: only up and down mean anything in it.
  if (menus.menu.value && (direction === 'left' || direction === 'right')) return
  const current = controls.indexOf(document.activeElement as HTMLElement)
  // The keypad's own grid rules where it applies; a dialog without one falls
  // back to plain row-major order.
  const keys = controls.filter((element) => element.classList.contains('pin-key'))
  if (keys.length > KEYPAD_DIGITS) {
    const actionIndex = keys.length - 1
    const target = nextKeyIndex(keys.indexOf(document.activeElement as HTMLElement), direction, actionIndex)
    keys[target]?.focus()
    return
  }
  const step = direction === 'left' || direction === 'up' ? -1 : 1
  controls[nextIndex(current, controls.length, step)]?.focus()
}

/**
 * One pad edge, whatever produced it: the page's own `getGamepads()` poll, or
 * the app's reader on Linux, where the engine does not know every pad (#370).
 * Both speak this function, so there is one router and one set of rules.
 */
function applyPadEvent(name: string, ageMs = 0): void {
  padSeen.value = true
  touch()
  letGo()
  // The press that ends the screensaver does nothing else, and neither does its release.
  if (saver.stir()) {
    pressCancel()
    bPressedAt = 0
    return
  }
  if (name === 'a-release') {
    if (!launching.value) pressEnd(ageMs)
    return
  }
  if (name === 'release') return
  pressCancel()
  // Nothing a pad sends reaches the shelf, a dialog or the exit sheet while a
  // launch overlay owns the screen; the presence flag above still updates so
  // the legend knows a controller is attached (#525).
  if (launching.value) return
  // `B` is a tap or a hold, and only the clock can tell them apart (#319).
  // A dialog still owns both: it dismisses on a tap, and holding on a PIN
  // prompt must not open the exit sheet behind it.
  //
  // The clock is the page's own and the press is stamped where it happened:
  // `ageMs` is how long the edge waited before it reached the page, so an edge
  // that arrived late is not a gesture that lasted longer.  `performance.now()`
  // rather than `Date.now()` because a wall-clock step across a hold produces
  // the same inflated `held` a minimised window used to (#375).
  if (name === 'b-press') { bPressedAt = performance.now() - Math.max(0, ageMs); return }
  if (name === 'b-release') {
    // A release with no press the page saw is not a tap.  An unplug, a hidden
    // window and a reader restart all clear the stamp, and reading the remnant
    // as `held = 0` navigated back from a press nobody made (#375).
    if (!bPressedAt) return
    // The release is stamped at its own kernel read time, not at arrival: a
    // press and release delivered in the same poll batch would otherwise read
    // as a 0 ms tap and turn a real hold into back-navigation (#375).
    const held = performance.now() - Math.max(0, ageMs) - bPressedAt
    bPressedAt = 0
    if (dialogIsOpen()) backOut()
    else if (held >= HOLD_B_MS) void requestExit()
    else if (route.value.slug) go('')
    return
  }
  const padName = name as PadName
  if ((controllerFor.value || scoresFor.value || themesOpen.value) && (padName === 'lb' || padName === 'rb')) {
    turnView(padName === 'lb' ? -1 : 1)
    return
  }
  // The keyboard was guarded in #292 and the pad was not: while a dialog is
  // up, the dialog owns every press and nothing reaches the shelf.
  const intent = padIntent(padName, dialogIsOpen())
  // The pad's own names *are* the directions; the keyboard map is separate.
  const direction = directionOf(padName)
  if (intent === 'dialog-focus' && direction) moveInDialog(direction)
  else if (intent === 'dialog-press') (document.activeElement as HTMLElement | null)?.click()
  else if (intent === 'dialog-cancel') backOut()
  else if (intent === 'shelf-open') pressStart(ageMs)
  else if (intent === 'shelf-back' && route.value.slug) go('')
  else if (intent === 'shelf-move' && direction) {
    if (move(direction)) hold(direction)
  } else if (intent === 'shelf-prev') shoulder(-1)
  else if (intent === 'shelf-next') shoulder(1)
  else if (intent === 'exit-sheet') void requestExit()
}

// ------------------------------------------------------- bridge pull ---
// #375: the shell no longer pushes edges into the page through
// `evaluate_js` — a wedged engine call lost every later press.  The page pulls
// them from `GET /api/pad/edges` instead; the request long-polls up to 250 ms
// server-side, and naming `since` is what acknowledges the cursor the page has
// applied.  `visible` keeps a hidden window from being reported as a page that
// stopped answering.
let bridgeStopped = false
let bridgeCursor = 0
const bridgePads = ref<number | null>(null)
let bridgeTimer: ReturnType<typeof setTimeout> | undefined
const bridgeClient = `kiosk-${Math.random().toString(36).slice(2)}-${Date.now()}`

function bridgePadActive(): boolean {
  return Boolean(status.status.value?.pad?.bridge)
}

async function pollBridgePad(): Promise<void> {
  if (unmounted || bridgeStopped) return
  if (!bridgePadActive()) {
    // The status payload has not said there is a bridge yet (or this is a
    // browser): look again shortly rather than polling a route that has none.
    bridgeTimer = setTimeout(() => { void pollBridgePad() }, 250)
    return
  }
  let failed = false
  try {
    const visible = document.visibilityState === 'hidden' ? '0' : '1'
    const response = await fetch(
      `/api/pad/edges?since=${bridgeCursor}&wait=250&client=${encodeURIComponent(bridgeClient)}&visible=${visible}`,
      { headers: { Accept: 'application/json' } },
    )
    if (response.ok) {
      const data = await response.json() as {
        edges?: Array<{ seq?: number; name?: string; age_ms?: number }>
        pads?: number
      }
      if (typeof data?.pads === 'number') bridgePads.value = data.pads
      for (const edge of data?.edges || []) {
        if (typeof edge.name === 'string') applyPadEvent(edge.name, Number(edge.age_ms) || 0)
        if (typeof edge.seq === 'number' && edge.seq > bridgeCursor) bridgeCursor = edge.seq
      }
    } else {
      failed = true
    }
  } catch {
    // A closed window or a server that is still booting: retry, never throw.
    failed = true
  }
  if (unmounted || bridgeStopped) return
  // Letting go would have been in the answer that didn't come.
  if (failed) letGo()
  bridgeTimer = setTimeout(() => { void pollBridgePad() }, failed ? 500 : 0)
}

/**
 * Which source owns the pad this session.
 *
 * The bridge is exclusive once it can see a pad (#366).  On Linux a hot-plug
 * makes the engine speak too - it is the workaround 0.21.0 documents - and two
 * sources for one press is not noise: one B tap goes back two levels, one RB
 * skips a shelf, and a hold never registers because the second press pair
 * lands inside the hold window.  Reconciling the two would be reconciling a
 * source that is known-empty on this engine with one that is not; the switch is
 * the fix, not a timestamp.
 */
const padBridgeLive = computed(() => {
  const pad = status.status.value?.pad
  // The poll knows of a pad plugged in since the status was read.
  return Boolean(pad?.bridge) && Number(bridgePads.value ?? pad?.pads ?? 0) > 0
})

/**
 * Whether the bar should name a pad at all.
 *
 * One source owns the bar, exactly as one source owns the edges: with a bridge
 * present the engine is not consulted, because WebKitGTK reports zero pads with
 * one attached — the fact #366 exists for.  Commit 1 keeps the bridge branch on
 * the latch, since `readers` only becomes renderable once the reader clears its
 * own `opened` flag (#375).
 */
const padInHand = computed(() => padSeen.value
  && (Boolean(status.status.value?.pad?.bridge) || enginePadInHand.value))

/** The key one pad's held-button table lives under. */
function padStateKey(pad: Gamepad): string {
  const index = typeof pad.index === 'number' ? pad.index : 0
  return `${index}:${pad.id ?? ''}`
}

function padStateFor(pad: Gamepad): Record<string, boolean> {
  const key = padStateKey(pad)
  let held = padStates.get(key)
  if (!held) {
    held = {}
    padStates.set(key, held)
  }
  return held
}

/** A pad the engine reported is not necessarily still there (#375). */
function unlatchEnginePad(): void {
  if (unmounted) return
  enginePadInHand.value = false
}

/**
 * A hidden window owns none of the clock: `bPressedAt` is cleared so the
 * release that lands after restore is not read as a hold held across the
 * minimise.  The bar keeps its pad form — the device did not leave, the
 * window did.
 */
function onVisibilityChange(): void {
  pageHidden.value = document.visibilityState === 'hidden'
  if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
    bPressedAt = 0
    pressCancel()
  }
  if (android) void backFromAndroidGame()
}

// A defaulted parameter rather than an inline read: a spec can hand in a
// standard-mapping pad, so "the pad moves the selection" is a row instead of a
// thing someone has to plug in (#316).
function pollPad(pads: Array<Gamepad | null> = Array.from(navigator.getGamepads?.() || [])): void {
  const present = new Set<string>()
  if (!padBridgeLive.value) {
    for (const pad of pads as Array<Gamepad | null>) {
      if (!pad) continue
      present.add(padStateKey(pad))
      if (Array.from(pad.axes).some((axis) => Math.abs(axis) > 0.2)
        || Array.from(pad.buttons).some((button) => button.pressed)) touch()
      for (const name of padEdges(pad, padStateFor(pad), activeProfile.value)) applyPadEvent(name)
    }
    enginePadInHand.value = present.size > 0
    // The buttons Big Picture has no use for count as input too.
    const down = pads.reduce((sum, pad) => sum + Array.from(pad?.buttons ?? []).filter((button) => button.pressed).length, 0)
    if (down > padButtonsDown) saver.stir()
    padButtonsDown = down
    const direction = heldDirection
    if (direction && !Array.from(padStates.values()).some((held) => held[direction])) letGo()
  }
  // A table for a pad that is gone is state a re-plug would inherit: forget it
  // with the pad, so a button still held at unplug does not arrive as a press
  // on the next one (#375).
  for (const key of Array.from(padStates.keys())) {
    if (!present.has(key)) padStates.delete(key)
  }
  frame = requestAnimationFrame(() => pollPad())
}

// ---------------------------------------------------------------- boot ---
// The shell's bridge calls this with one edge name (#366).  Installed during
// setup rather than after the first `await` in `onMounted`: a press that lands
// while the status request is in flight is a press on a cabinet that is already
// drawing, and dropping it looked exactly like a bridge that never delivered.
// The shell's bridge calls this with one edge name (#366), and with how long
// that edge waited before it got here (#375) — the second argument is optional
// so a build that only pushes names still speaks this hook.
;(window as unknown as { __rommarcadePad?: (name: string, ageMs?: number) => void }).__rommarcadePad = applyPadEvent

onMounted(async () => {
  // Before the load: a status call that never answers is exactly the state this
  // clock exists for, and starting it after the await meant it never ran (#330).
  startBootClock()
  try {
    await status.load()
  } catch {
    /* the shell shows the service state */
  }
  void loadTheme()
  // Redirect only when the payload answered and says the mode is off: a null
  // payload (service restarting, request failed) satisfies "not configured" and
  // used to bounce the cabinet to the desktop UI, which is the escape hatch
  // this screen exists to remove (#286).
  const lock = status.status.value?.lock ?? status.status.value?.kiosk
  // Only `!enabled` means "this is not a cabinet".  Treating `!configured` the
  // same way is what made the cabinet's own `not_configured` sentence dead
  // code: a `/kiosk` autostart entry hit this guard before the branch could
  // render, so the screen with words for the state was unreachable (#328).
  if (status.status.value && !lock?.enabled && !freeMode.value) {
    window.location.replace('/')
    return
  }
  const message = takeMessage()
  if (message) toasts.toast(message, 'good')
  // The cabinet owns the screen from its first paint; the interval puts it
  // back if the compositor or a shortcut drops it.
  void setKioskFullscreen(true)
  armFullscreenLock()
  // The cabinet is the ten-foot screen; `ui.density` has readers and no writer,
  // so hanging this on it left the 72 px keypad rule dead on every cabinet.
  document.documentElement.dataset.density = 'ten-foot'
  // The state may already be settled when this mounts (a fast payload, or a
  // watcher that never fires because nothing changed), so place the pad once
  // here as well as on every change (#333).
  later(focusState, 30)
  document.addEventListener('keydown', onKey, true)
  document.addEventListener('keyup', onKeyUp, true)
  document.addEventListener('fullscreenchange', onFullscreenChange)
  for (const type of POINTER_TYPES) document.addEventListener(type, onPointer, { passive: true })
  document.addEventListener('pointermove', onPointerMove, { passive: true })
  watch(() => status.status.value, () => {
    touch()
    stopBootClock()
    later(focusState, 30)
  }, { flush: 'post' })
  // A dialog that was open froze the clock; closing it re-arms instead of
  // leaving the cabinet with no timer at all.
  watch([exitOpen, systemOpen], () => touch())
  window.addEventListener('hashchange', onHashChange)
  touch()
  // A pad the engine does report (Windows, macOS, a browser) means the person
  // in front of the cabinet is holding one, so the legend stops naming keys.
  window.addEventListener('gamepadconnected', latchPadSeen)
  // Presence is a different fact from the latch: a pad that leaves takes the
  // bar's pad form with it, and a hidden window returns the clock it does not
  // own (#375).
  window.addEventListener('gamepaddisconnected', unlatchEnginePad)
  document.addEventListener('visibilitychange', onVisibilityChange)
  clockTimer = window.setInterval(() => { clock.value = clockText() }, 20_000)
  frame = requestAnimationFrame(() => pollPad())
  bridgeStopped = false
  void pollBridgePad()
  void loadController()
  startGamePoll()
  later(focusFirst, 120)
  if (route.value.romId) {
    const id = route.value.romId
    go('')
    try {
      const detail = await api.rom(id)
      const rom = detail.rom
      if (!rom) throw new Error(`ROM ${id} is not on this cabinet`)
      if (!rom.installed) throw new Error(`${rom.name} is not installed. An operator can install it from the library.`)
      await launch(rom)
    } catch (error) {
      toasts.toast(firstLine(error instanceof Error ? error.message : String(error)), 'bad', 7000)
    }
  }
})

onBeforeUnmount(() => {
  // Order matters: the flag first, so anything already queued stands down, and
  // every listener this screen added comes back off.  The hashchange handler
  // and the three pointer listeners were added and never removed, which meant a
  // navigation after unmount re-entered a component whose document was gone.
  unmounted = true
  pressCancel()
  letGo()
  for (const id of timers) window.clearTimeout(id)
  timers.clear()
  document.removeEventListener('keydown', onKey, true)
  document.removeEventListener('keyup', onKeyUp, true)
  document.removeEventListener('fullscreenchange', onFullscreenChange)
  if (fullscreenTimer !== undefined) window.clearInterval(fullscreenTimer)
  fullscreenTimer = undefined
  for (const type of POINTER_TYPES) document.removeEventListener(type, onPointer)
  document.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('hashchange', onHashChange)
  window.removeEventListener('gamepadconnected', latchPadSeen)
  window.removeEventListener('gamepaddisconnected', unlatchEnginePad)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  delete (window as unknown as { __rommarcadePad?: (name: string, ageMs?: number) => void }).__rommarcadePad
  cancelAnimationFrame(frame)
  clearTimeout(idleTimer)
  // The boot clock is a fifth timer and was cleared only by its own watcher,
  // which never runs if the screen goes away while it is still counting (#363).
  stopBootClock()
  if (clockTimer !== undefined) window.clearInterval(clockTimer)
  clockTimer = undefined
  bridgeStopped = true
  if (bridgeTimer !== undefined) window.clearTimeout(bridgeTimer)
  bridgeTimer = undefined
  if (gamePollTimer !== undefined) window.clearTimeout(gamePollTimer)
  gamePollTimer = undefined
  if (launchAttempt) {
    clearLaunchTimers(launchAttempt)
    launchAttempt.settled = true
    launchAttempt.controller.abort()
    launchAttempt = undefined
  }
})
</script>

<template>
  <main class="kiosk-view">
    <img v-if="imageUrl(theme, 'background')" class="bp-wallpaper" :src="imageUrl(theme, 'background')" alt="">
    <header class="kiosk-head" :inert="covered">
      <img v-if="imageUrl(theme, 'logo')" class="bp-brand" :src="imageUrl(theme, 'logo')" :alt="theme.name">
      <div v-else class="brand"><span>RomM</span><span>Arcade</span></div>
      <div class="clock">{{ clock }}</div>
      <!-- One exit per screen, from the shell (#333): the cause table decides
           the sentence and whether `Retry` exists, never whether a person can
           leave.  The in-block exits this replaces were a second control for
           the same act, and `offline` had none at all. -->
      <!-- A hidden mirror reserves the Exit button's box in the header row:
           Exit itself is last in DOM order (#357) so Tab starts on the shelf,
           while the strip keeps its top-right Exit and the clock keeps the
           same spacing.  A span, not a button, so the cabinet still has exactly
           one Exit control. -->
      <span class="kiosk-exit-slot" aria-hidden="true">
        <span v-if="showShelves" class="btn small ghost">System</span>
        <span class="btn small ghost">{{ exitLabel }}</span>
      </span>
    </header>

    <PlatformStage
      v-if="showShelves && !route.slug"
      :shelf="shelf"
      :index="shelfIndex"
      :theme="theme"
      :inert="covered"
      @open="openPlatform"
      @menu="openMenu"
      @step="stepPlatform"
      @pick="(at) => stepPlatform(at - shelfIndex)"
    />

    <GameList
      v-else-if="showShelves && opened"
      :entry="opened"
      :games="games"
      :tab="tab"
      :tabs="hasTabs"
      :tab-keys="tabKeys"
      :jobs="jobs"
      :videos="videosOn"
      :sound="videoSound"
      :selected="selectedGame"
      :loading="tab === 'missing' ? libraryQuery.isPending.value : installsQuery.isPending.value"
      :failed="tab === 'missing' && libraryQuery.isError.value"
      :theme="theme"
      :inert="covered"
      @select="selectGame"
      @act="act"
      @menu="(rom) => { selectGame(rom.id); openMenu() }"
      @tab="showTab"
      @retry="libraryQuery.refetch()"
      @back="go('')"
    />

    <section v-else-if="showShelves" class="kiosk-shell" :inert="covered">
      <div class="kiosk-empty">
        <h1>Nothing from this platform is installed.</h1>
        <p>Pick another platform, or let an operator install a game from the library.</p>
        <button class="btn" type="button" data-kiosk-item @click="go('')">All platforms</button>
      </div>
    </section>

    <section v-else class="kiosk-shell" :inert="covered">
      <div v-if="serviceDown" class="kiosk-empty kiosk-offline">
        <h2>The RomMArcade service is not answering.</h2>
        <p>It may be restarting. Your games are still on the RomM server.</p>
        <button ref="retryButton" class="btn" type="button" :disabled="retryBusy" @click="retryConnection()">
          {{ retryBusy ? 'Retrying…' : 'Retry' }}
        </button>
      </div>
      <div v-else-if="connection" class="kiosk-empty kiosk-offline">
        <h2>{{ connection.title }}</h2>
        <p>{{ connection.body }}</p>
        <button v-if="connection.retry" ref="retryButton" class="btn" type="button" @click="status.refreshStatus()">Retry</button>
      </div>
      <!-- `data-boot-elapsed` and `data-fatal` are for the next report: a
           screenshot of this line at t+18 could not say whether the deadline
           had fired or the payload was a different null (#330). -->
      <div
        v-else-if="status.status.value === null || platformsQuery.isPending.value"
        class="kiosk-empty"
        :data-boot-elapsed="bootElapsed"
        :data-fatal="status.fatal.value ? 'set' : 'empty'"
      >
        <p>Reading the shelves…</p>
        <p v-if="bootSlow" class="kiosk-slow">Taking longer than usual.</p>
      </div>
      <div v-else-if="scopedEmpty" class="kiosk-empty">
        <h2>This Big Picture is limited to platforms your RomM library no longer has.</h2>
        <p>Change it in Settings on the desktop.</p>
      </div>
      <div v-else-if="canChange && platformsQuery.data.value" class="kiosk-empty">
        <h2>There are no games in your RomM library yet.</h2>
        <p>Add some in RomM and scan them, and their platforms show up here.</p>
      </div>
      <div v-else class="kiosk-empty">
        <h2>{{ tv ? 'No games on this TV yet.' : 'This cabinet has no games installed yet.' }}</h2>
        <p v-if="tv">Install them from the RomMArcade app on the phone that set up this TV, or leave Big Picture and do it here.</p>
        <p v-else>An operator can install them from the library, or leave Big Picture and do it here.</p>
      </div>
    </section>

    <!-- Only keys that work on this device, and only entries nothing else on
         screen teaches (#328, #369): both strings are ux's verbatim copy.  No
         cog glyph: it names a control that is not on a cabinet.  Each input is
         a keycap beside its action, labelled by the hardware profile. -->
    <div v-if="!connection" class="kiosk-hint">
      <template v-for="(hint, index) in hints" :key="hint.action">
        <InputHint
          :input="hint.input"
          :label="hint.label.slice(hint.input.length).trim()"
        />
        <span v-if="index < hints.length - 1" class="kiosk-hint-sep"> · </span>
      </template>
    </div>

    <div v-if="activeGame" class="kiosk-playing" role="status" :inert="covered">
      <span class="kiosk-playing-name">Playing {{ activeGame.name || 'game' }}</span>
      <InputHint :input="promptLabels.start" label="exit game" />
    </div>

    <div v-if="lockFailed" class="kiosk-banner" role="alert" :inert="covered">
      <span>Locking did not go through. The PIN is still active.</span>
      <button class="btn small" type="button" @click="relock()">Try again</button>
    </div>
    <PinDialog
      v-model:visible="exitOpen"
      title="Leave Big Picture"
      note="The PIN is asked for again when you come back. Enter it to leave Big Picture on this machine."
      submit-label="Turn off"
      busy-label="Turning off…"
      :busy="exitBusy"
      :wait="exitWaitSeconds"
      :refusal="exitRefusal"
      :available="exitWaitExpired"
      @clear-refusal="clearExitRefusal"
      @submit="confirmExit"
      :inert="covered"
    />
    <PinDialog
      v-model:visible="systemOpen"
      title="System menu"
      note="Enter the PIN to change how Big Picture works. It locks again when you close the menu."
      submit-label="Open"
      busy-label="Opening…"
      :busy="systemBusy"
      :wait="systemWaitSeconds"
      :refusal="systemRefusal"
      :available="systemWaitExpired"
      @clear-refusal="clearSystemRefusal"
      @submit="confirmSystem"
    />
    <KioskMenu v-if="menus.menu.value" :menu="menus.menu.value" :items="menus.items.value" @pick="menus.pick" @close="menus.close" />
    <ControllerView
      v-if="controllerFor"
      ref="controllerView"
      :profile="activeProfile"
      :platform="controllerFor.name"
      :layout="padLayout(controllerFor.keys)"
      :start-ends="!android && controllerInfo?.start_exits_game !== false"
      @close="controllerFor = null"
    />
    <HighScoresView
      v-if="scoresFor"
      ref="scoresView"
      :name="scoresFor.name"
      :scores="scoresFor.scores"
      :tab-keys="tabKeys"
      @close="scoresFor = null"
    />
    <ThemesView
      v-if="themesOpen"
      ref="themesView"
      :worn="theme.id"
      :tab-keys="tabKeys"
      :wear="wearTheme"
      :say="(problem) => toasts.toast(problem, 'bad', 8000)"
      @close="themesOpen = false"
    />
    <ToastStack variant="cabinet" />
    <!-- Last in DOM order, so the keyboard reaches the games before the way
         out (#357); the absolute position keeps it where it always was. -->
    <div class="kiosk-corner">
      <button
        v-if="showShelves"
        ref="systemButton"
        class="btn small ghost kiosk-system"
        type="button"
        aria-haspopup="menu"
        :inert="covered"
        @click="openSystem"
      >System</button>
      <button
        ref="exitButton"
        class="btn small ghost kiosk-exit"
        type="button"
        data-kiosk-exit
        :title="freeMode ? 'Leave Big Picture and return to the app' : undefined"
        :inert="covered"
        @click="requestExit"
      >{{ exitLabel }}</button>
    </div>
    <div v-if="launching" class="kiosk-launch" role="status" aria-live="polite">
      <span class="kiosk-launch-ring" aria-hidden="true" />
      <p class="kiosk-launch-title">Starting {{ launchingName }}</p>
      <p v-if="launchSlow" class="kiosk-launch-note">Still starting. The first launch of an emulator can take a little while.</p>
    </div>
    <!-- Over everything, the PIN sheet at the end of the body included. -->
    <Teleport to="body">
      <Transition name="bp-saver">
        <ScreenSaver v-if="saver.on.value" :games="saverGames" :videos="saverShows === 'videos' && canPlayVideo" :sound="videoSound" @click="saver.stir()" @auxclick="saver.stir()" @contextmenu.prevent />
      </Transition>
    </Teleport>
  </main>
</template>
