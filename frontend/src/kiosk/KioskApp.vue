<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { api } from '@/api/client'
import type { InstalledRom, Platform, Rom, ControllerStatus, GameSession } from '@/api/types'
import { isAndroidShell, isTauri, isTv, tauriWindowMinimize, tauriWindowRestore } from '@/lib/tauri'
import { useTvBack } from '@/lib/tvBack'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { usePinWait } from '@/composables/usePinWait'
import { fmtBytes } from '@/lib/format'
import CoverImage from '@/components/ui/CoverImage.vue'
import PlatformArt from '@/components/ui/PlatformArt.vue'
import PinDialog from '@/components/settings/PinDialog.vue'
import ToastStack from '@/components/layout/ToastStack.vue'
import type { PadName } from '@/lib/padIntent'
import { HOLD_B_MS, KEYPAD_DIGITS, directionOf, nextIndex, nextKeyIndex, padEdges, padIntent } from '@/lib/padIntent'
import { shelfHints, labelsForProfile } from '@/lib/controllerProfile'
import { takeMessage } from '@/lib/handoff'
import InputHint from '@/components/ui/InputHint.vue'

const status = useStatusStore()
const toasts = useToasts()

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
// The Exit sheet is the only dialog the cabinet can raise: it belongs to a
// live operator session, so `dialogIsOpen()` is the same fact as `exitOpen`.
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
const clock = ref(clockText())
const unlockedAt = Date.now()

const platformsQuery = useQuery({
  queryKey: ['kiosk', 'platforms'],
  queryFn: () => api.platforms(),
  staleTime: 30_000,
})
const romsQuery = useQuery({
  queryKey: computed(() => ['kiosk', 'roms', route.value.slug]),
  queryFn: () => api.roms({ platform: route.value.slug, limit: 150, sort: 'name' }),
  enabled: computed(() => Boolean(route.value.slug)),
  staleTime: 20_000,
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
    && Number(platform.local?.installed_count) > 0
    && (!allow.value.size || allow.value.has(platform.fs_slug || platform.slug)),
  )
})
const platform = computed(() => (platformsQuery.data.value?.platforms || [])
  .find((entry) => (entry.fs_slug || entry.slug) === route.value.slug || entry.slug === route.value.slug))
const ready = computed<Rom[]>(() => (romsQuery.data.value?.items || []).filter((rom) => rom.installed))

// --------------------------------------------------------------- shelves ---
// #279: the platform wall was the whole screen.  A cabinet now opens on what
// this machine played, then what it has, then the wall - three shelves in one
// grid each, cycled by LB/RB and by the tabs above them.  Every row is a fact
// the service already answers: `GET /api/installs` carries both the install
// list and the play history, so the top two shelves are one request, and the
// wall stays `GET /api/platforms`.
//
// `Installed only` is the cabinet's own limit, stated rather than implied: a
// game in the history that is no longer installed cannot be played here, so it
// is not drawn - and the note says so instead of leaving a dead tile.
type ShelfKind = 'games' | 'platforms'
interface Shelf {
  id: 'recent' | 'installed' | 'platforms'
  title: string
  note: string
  kind: ShelfKind
}

const installsQuery = useQuery({
  queryKey: ['kiosk', 'installs'],
  queryFn: () => api.installs(),
  staleTime: 20_000,
  // A linked phone installs and removes games while Big Picture is up.  This
  // asks only this machine; RomM is read again when the list has changed.
  refetchInterval: 10_000,
})
const installs = computed<InstalledRom[]>(() => installsQuery.data.value?.installs || [])
watch(() => installsQuery.data.value && installs.value.map((game) => game.rom_id).sort().join(), (now, before) => {
  if (before === undefined || now === before) return
  void platformsQuery.refetch()
  if (route.value.slug) void romsQuery.refetch()
})

/** An install row as the card component reads it: `id` and `cover` only. */
function cardOf(entry: InstalledRom): Rom {
  return {
    id: entry.rom_id,
    name: entry.name,
    title: entry.name,
    cover: entry.cover,
    size: entry.size,
    platform_slug: entry.platform,
    platform_fs_slug: entry.platform,
    plays: 0,
    total: 0,
    items: [],
    installed: true,
  } as unknown as Rom
}

/** Recently played, joined to what is still installed and de-duplicated. */
const recentCards = computed<Rom[]>(() => {
  const byId = new Map(installs.value.map((entry) => [entry.rom_id, entry]))
  const seen = new Set<number>()
  const rows: Rom[] = []
  for (const played of installsQuery.data.value?.history || []) {
    const entry = byId.get(played.rom_id)
    if (!entry || seen.has(played.rom_id)) continue
    seen.add(played.rom_id)
    rows.push(cardOf(entry))
  }
  return rows.slice(0, 12)
})

const installedCards = computed<Rom[]>(() => [...installs.value]
  .sort((left, right) => left.name.localeCompare(right.name))
  .map(cardOf))

const shelves = computed<Shelf[]>(() => [
  { id: 'recent', title: 'Recently played', note: 'Installed only', kind: 'games' },
  {
    id: 'installed',
    title: 'Installed',
    note: `${installedCards.value.length} game${installedCards.value.length === 1 ? '' : 's'} on this machine`,
    kind: 'games',
  },
  {
    id: 'platforms',
    title: 'Platforms',
    note: `${playable.value.length} platform${playable.value.length === 1 ? '' : 's'} with games ready`,
    kind: 'platforms',
  },
])

// A cabinet that has never played anything must not open on an empty shelf:
// the landing shelf is the first one with content, and a press overrides it.
// Platforms is the fallback, which is the screen every earlier version opened.
const chosenShelf = ref<number | null>(null)
const landingShelf = computed(() => {
  if (recentCards.value.length) return 0
  if (installedCards.value.length) return 1
  return 2
})
const shelfIndex = computed(() => chosenShelf.value ?? landingShelf.value)
const shelf = computed<Shelf>(() => shelves.value[shelfIndex.value] ?? shelves.value[0] as Shelf)
const shelfCards = computed<Rom[]>(() => (shelf.value?.id === 'installed' ? installedCards.value : recentCards.value))

function showShelf(index: number): void {
  const count = shelves.value.length
  if (!count) return
  chosenShelf.value = ((index % count) + count) % count
  later(focusFirst, 0)
}

function cycleShelf(step: 1 | -1): void {
  showShelf(shelfIndex.value + step)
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

function go(slug: string): void {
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
    if (isTauri()) void tauriWindowMinimize().catch(() => {})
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
// A grid cannot be driven by tab order and a cabinet has four directions and
// two buttons. Nearest-neighbour on measured rects is enough.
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
watch(() => showShelves.value && shelfCards.value.length > 0, (here) => {
  // While there was nothing to play, the way out had the ring.
  if (here) later(() => (document.activeElement === exitButton.value ? focusFirst() : focusAgain(null)), 30)
}, { flush: 'post' })

/** The ring back where it was, if nothing else has it by now. */
function focusAgain(from: HTMLElement | null): void {
  if (document.activeElement && document.activeElement !== document.body) return
  if (from?.isConnected) from.focus({ preventScroll: true })
  else focusFirst()
}

function focusFirst(): boolean {
  if (unmounted) return false
  const list = items()
  const first = list[0]
  if (!first) return false
  first.focus({ preventScroll: true })
  return true
}

/**
 * The shelf tabs, as their own row (#368).
 *
 * Deliberately **not** `[data-kiosk-item]`: `focusFirst()` is `items()[0]`, so
 * marking the tabs as items would make the first thing a cabinet focuses
 * "Recently played" instead of a game, and change the focus-return contract the
 * release rows were measured against.  The strip is a row above the grid, not
 * part of it.
 */
function tabStrip(): HTMLElement[] {
  if (unmounted || typeof document === 'undefined') return []
  // No `offsetParent` visibility filter (#369): it is null inside a fixed or
  // transformed ancestor, which would silently turn the strip into a dead band.
  // `v-if="showShelves"` already decides whether the strip exists.
  return Array.from(document.querySelectorAll<HTMLElement>('[data-kiosk-tab]'))
}

/** Put the ring on the Exit band, the top band above the shelf strip. */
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
function move(direction: 'left' | 'right' | 'up' | 'down'): boolean {
  const active = document.activeElement as HTMLElement | null
  const tabs = tabStrip()
  // Exit is a band of its own, never a scoring candidate from the card grid
  // and never `items()[0]` (#369).  Up moves nothing (it is the top band);
  // down returns to the first card, like the strip's down.
  if (active?.hasAttribute('data-kiosk-exit')) {
    if (direction === 'down') return focusFirst()
    return false
  }
  if (active?.hasAttribute('data-kiosk-tab')) {
    // Bands are consulted in order: strip first, then Exit above it.  Up from
    // the strip lands on Exit; up from Exit moves nothing (#369).
    if (direction === 'up') return focusExit()
    if (direction === 'down') return focusFirst() // back into the grid, at its first card
    const index = tabs.indexOf(active)
    const next = tabs[nextIndex(index, tabs.length, direction === 'left' ? -1 : 1)]
    if (!next) return false
    next.focus()
    return true
  }
  const list = items()
  if (!list.length) return false
  const index = list.indexOf(active as HTMLElement)
  if (index < 0) return focusFirst()
  const anchor = list[index]
  if (!anchor) return focusFirst()
  const from = anchor.getBoundingClientRect()
  const origin = { x: from.left + from.width / 2, y: from.top + from.height / 2 }
  let best = -1
  let bestScore = Infinity
  list.forEach((element, i) => {
    if (i === index) return
    const box = element.getBoundingClientRect()
    const dx = box.left + box.width / 2 - origin.x
    const dy = box.top + box.height / 2 - origin.y
    const primary = direction === 'left' ? -dx : direction === 'right' ? dx : direction === 'up' ? -dy : dy
    if (primary <= 4) return
    const cross = direction === 'left' || direction === 'right' ? Math.abs(dy) : Math.abs(dx)
    const score = primary + cross * 1.6
    if (score < bestScore) {
      bestScore = score
      best = i
    }
  })
  const next = best >= 0 ? list[best] : undefined
  if (next) {
    next.focus({ preventScroll: false })
    return true
  }
  // Nothing above the grid: up lands on the shelf's own tab, so a controller
  // without shoulders can still reach the other shelves; with no strip on this
  // screen, the band above the grid is Exit (#369).
  if (direction === 'up') {
    if (tabs.length) {
      const selected = tabs.find((tab) => tab.getAttribute('aria-selected') === 'true') ?? tabs[0]
      if (selected) {
        selected.focus()
        return true
      }
    }
    if (focusExit()) return true
  }
  return false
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

const DIRECTIONS: Record<string, 'left' | 'right' | 'up' | 'down'> = {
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
const hints = computed(() => shelfHints(activeProfile.value))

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
    if (isTauri()) void tauriWindowRestore().catch(() => {})
    toasts.toast(`Back from ${name}`, 'good')
    void installsQuery.refetch()
    void romsQuery.refetch()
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
  await Promise.all([installsQuery.refetch(), romsQuery.refetch(), platformsQuery.refetch()])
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
  return exitOpen.value
}

/**
 * Close the sheet a press or the idle timer dismissed.  The Exit sheet is the
 * only sheet; the idle timer closes it too, so a dialog left open cannot keep
 * asserting a session the cabinet no longer has.
 */
function dismissDialog(): void {
  exitOpen.value = false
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

async function relock(): Promise<void> {
  if (freeMode.value) return
  // Another path may have locked the cabinet since this timer was armed: the
  // transition did not happen here, so skip the POST and its toast rather
  // than announcing a lock over a screen that is already locked (#551).
  const current = status.status.value?.lock ?? status.status.value?.kiosk
  if (current?.authorized === false) return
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
  if (launching.value) return true
  if (dialogIsOpen()) dismissDialog()
  else if (route.value.slug) go('')
  else return false
  return true
})

let chordUsed = false

function onKey(event: KeyboardEvent): void {
  touch()
  // While a launch is in flight every key is consumed: arrows, A/Z, B/X,
  // Escape, Backspace, 1, F11 and the operator chord cannot reach the shelf,
  // a dialog or the exit path underneath (#525).
  if (launching.value) {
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
    const active = document.activeElement as HTMLElement | null
    if (active && active !== document.body) active.click()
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
    if (move(direction)) event.preventDefault()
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
  // A launch in flight owns the cabinet and consumes the release too, so an
  // encoder's Ctrl/Alt release cannot click or go back under the overlay.
  if (launching.value) {
    event.preventDefault()
    return
  }
  if (dialogIsOpen()) return
  if (chordUsed) {
    if (!event.ctrlKey && !event.altKey && !event.shiftKey) chordUsed = false
    return
  }
  if (event.code === 'ControlLeft' || event.code === 'ControlRight') {
    event.preventDefault()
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
  return Array.from(document.querySelectorAll<HTMLElement>(`.p-dialog ${DIALOG_FOCUSABLE}`))
    .filter((element) => !(element as HTMLButtonElement).disabled
      && !element.hidden
      && element.getAttribute('aria-hidden') !== 'true')
}

/** D-pad inside a dialog: row-major through its own controls, wrapping. */
function moveInDialog(direction: 'up' | 'down' | 'left' | 'right'): void {
  const controls = dialogControls()
  if (!controls.length) return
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
    if (dialogIsOpen()) dismissDialog()
    else if (held >= HOLD_B_MS) void requestExit()
    else if (route.value.slug) go('')
    return
  }
  const padName = name as PadName
  // The keyboard was guarded in #292 and the pad was not: while a dialog is
  // up, the dialog owns every press and nothing reaches the shelf.
  const intent = padIntent(padName, dialogIsOpen())
  // The pad's own names *are* the directions; the keyboard map is separate.
  const direction = directionOf(padName)
  if (intent === 'dialog-focus' && direction) moveInDialog(direction)
  else if (intent === 'dialog-press') (document.activeElement as HTMLElement | null)?.click()
  else if (intent === 'dialog-cancel') dismissDialog()
  else if (intent === 'shelf-open') (document.activeElement as HTMLElement | null)?.click()
  else if (intent === 'shelf-back' && route.value.slug) go('')
  else if (intent === 'shelf-move' && direction) move(direction)
  else if (intent === 'shelf-prev') cycleShelf(-1)
  else if (intent === 'shelf-next') cycleShelf(1)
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
  if (typeof document !== 'undefined' && document.visibilityState === 'hidden') bPressedAt = 0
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
  for (const type of POINTER_TYPES) document.addEventListener(type, touch, { passive: true })
  watch(() => status.status.value, () => {
    touch()
    stopBootClock()
    later(focusState, 30)
  }, { flush: 'post' })
  // A dialog that was open froze the clock; closing it re-arms instead of
  // leaving the cabinet with no timer at all.
  watch(exitOpen, () => touch())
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
  for (const id of timers) window.clearTimeout(id)
  timers.clear()
  document.removeEventListener('keydown', onKey, true)
  document.removeEventListener('keyup', onKeyUp, true)
  document.removeEventListener('fullscreenchange', onFullscreenChange)
  if (fullscreenTimer !== undefined) window.clearInterval(fullscreenTimer)
  fullscreenTimer = undefined
  for (const type of POINTER_TYPES) document.removeEventListener(type, touch)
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
    <header class="kiosk-head" :inert="launching ? true : undefined">
      <div class="brand"><span>RomM</span><span>Arcade</span></div>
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
      <span class="btn small ghost kiosk-exit-slot" aria-hidden="true">{{ exitLabel }}</span>
    </header>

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

    <section v-if="!route.slug" class="kiosk-shell" :inert="launching ? true : undefined">
      <!-- LB/RB walk these (#320); the tabs are the same list for a pointer.
           `aria-selected` rather than a class alone, because the shelf is a
           panel and a screen reader has to be told which one is showing. -->
      <nav v-if="showShelves" class="kiosk-shelves" role="tablist" aria-label="Shelves">
        <button
          v-for="(entry, index) in shelves"
          :key="entry.id"
          class="kiosk-shelf-tab"
          data-kiosk-tab
          :class="{ on: index === shelfIndex }"
          type="button"
          role="tab"
          :aria-selected="index === shelfIndex"
          @click="showShelf(index)"
        >{{ entry.title }}</button>
      </nav>
      <h1 class="kiosk-title">{{ showShelves ? shelf.title : 'Choose a platform' }}</h1>
      <p class="kiosk-sub">{{ showShelves ? shelf.note : '' }}</p>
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
      <div v-else-if="showShelves && shelf.kind === 'games' && shelfCards.length" class="kiosk-grid">
        <button
          v-for="rom in shelfCards"
          :key="rom.id"
          class="kiosk-card"
          type="button"
          data-kiosk-item
          :title="`Play ${rom.name}`"
          @click="launch(rom)"
        >
          <CoverImage :rom="rom" size="large" loading="lazy" />
          <span class="n">{{ rom.name }}</span>
          <span class="s">{{ rom.size ? fmtBytes(rom.size) : 'Ready to play' }}</span>
          <span class="kiosk-card-hint"><InputHint :input="promptLabels.accept" label="play" /></span>
        </button>
      </div>
      <div v-else-if="showShelves && shelf.kind === 'games'" class="kiosk-empty">
        <h2>{{ shelf.id === 'recent' ? 'Nothing played on this cabinet yet.' : 'Nothing installed on this machine yet.' }}</h2>
        <p>Move to another shelf with LB or RB, or an operator can install games from the library.</p>
      </div>
      <div v-else-if="playable.length" class="kiosk-wall">
        <button
          v-for="entry in playable"
          :key="entry.id"
          class="kiosk-tile"
          type="button"
          data-kiosk-item
          @click="go(entry.fs_slug || entry.slug)"
        >
          <PlatformArt :platform="entry" />
          <span class="n">{{ entry.display_name || entry.name || entry.fs_slug }}</span>
          <span class="c">{{ entry.local?.installed_count || 0 }} ready to play</span>
          <span class="kiosk-tile-hint"><InputHint :input="promptLabels.accept" label="open" /></span>
        </button>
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
      <div v-else class="kiosk-empty">
        <h2>{{ tv ? 'No games on this TV yet.' : 'This cabinet has no games installed yet.' }}</h2>
        <p v-if="tv">Install them from the RomMArcade app on the phone that set up this TV, or press OK to open the library here.</p>
        <p v-else>An operator can install them from the library, or leave Big Picture and do it here.</p>
      </div>
    </section>

    <section v-else class="kiosk-shell" :inert="launching ? true : undefined">
      <button class="btn small ghost" type="button" style="margin-bottom:10px" @click="go('')">← All platforms</button>
      <h1 class="kiosk-title">{{ platform?.display_name || route.slug }}</h1>
      <p class="kiosk-sub">{{ ready.length }} ready to play</p>
      <div v-if="ready.length" class="kiosk-grid">
        <button
          v-for="rom in ready"
          :key="rom.id"
          class="kiosk-card"
          type="button"
          data-kiosk-item
          :title="`Play ${rom.name}`"
          @click="launch(rom)"
        >
          <CoverImage :rom="rom" size="large" loading="lazy" />
          <span class="n">{{ rom.name }}</span>
          <span class="s">{{ rom.size ? fmtBytes(rom.size) : 'Ready to play' }}</span>
          <span class="kiosk-card-hint"><InputHint :input="promptLabels.accept" label="play" /></span>
        </button>
      </div>
      <div v-else-if="romsQuery.isPending.value" class="kiosk-empty">Reading the shelf…</div>
      <div v-else class="kiosk-empty">
        <h2>Nothing from this platform is installed.</h2>
        <p>Pick another platform, or let an operator install a game from the library.</p>
      </div>
    </section>

    <div v-if="activeGame" class="kiosk-playing" role="status" :inert="launching ? true : undefined">
      <span class="kiosk-playing-name">Playing {{ activeGame.name || 'game' }}</span>
      <InputHint :input="promptLabels.start" label="exit game" />
    </div>

    <div v-if="lockFailed" class="kiosk-banner" role="alert" :inert="launching ? true : undefined">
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
      :inert="launching ? true : undefined"
    />
    <ToastStack variant="cabinet" />
    <!-- Last in DOM order, so the keyboard reaches the games before the way
         out (#357); the absolute position keeps it where it always was. -->
    <button
      ref="exitButton"
      class="btn small ghost kiosk-exit"
      type="button"
      data-kiosk-exit
      :title="freeMode ? 'Leave Big Picture and return to the app' : undefined"
      :inert="launching ? true : undefined"
      @click="requestExit"
    >{{ exitLabel }}</button>
    <div v-if="launching" class="kiosk-launch" role="status" aria-live="polite">
      <span class="kiosk-launch-ring" aria-hidden="true" />
      <p class="kiosk-launch-title">Starting {{ launchingName }}</p>
      <p v-if="launchSlow" class="kiosk-launch-note">Still starting. The first launch of an emulator can take a little while.</p>
    </div>
  </main>
</template>
