<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch, type FunctionalComponent } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { api, ApiError } from '@/api/client'
import type { LinkOpen, LinkStatus, PairStart, ServerProfile } from '@/api/types'
import { isAndroidShell, isPhone, isTv } from '@/lib/tauri'
import { focusFromRemote } from '@/composables/useTvNavigation'
import { useTvBack } from '@/lib/tvBack'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import AppIcon from '@/components/ui/AppIcon.vue'
import { focusStep, usePadInput } from '@/composables/usePadInput'
import type { PadEvent } from '@/lib/padIntent'
import { setupThen } from '@/lib/setupThen'
import { takePendingLink } from '@/lib/pendingLink'
import BadServers from '@/components/setup/BadServers.vue'
import FirstRunFrame from '@/components/setup/FirstRunFrame.vue'
import LibraryStep from '@/components/setup/LibraryStep.vue'
import LookStep from '@/components/setup/LookStep.vue'
import { said } from '@/lib/said'

const props = withDefaults(defineProps<{
  /** The first run: setup is the whole window, in its own frame. */
  firstRun?: boolean
}>(), { firstRun: false })

// Setup from Settings (another server) sits in the app's shell as a page.
const Plain: FunctionalComponent = (_props, { slots }) => slots.default?.()

const router = useRouter()
const route = useRoute()
const status = useStatusStore()
const toasts = useToasts()

// 1 is the server and 2 signing in; before those come the welcome, how this
// machine is played (-1) and the phone (0).
const WELCOME = -2
const LIBRARY = 3
const FOLDERS = 4
const LOOK = 5
const step = ref(1)
const onWelcome = computed(() => step.value === WELCOME)
const onLibrary = computed(() => step.value === LIBRARY)
const onLook = computed(() => step.value === LOOK)
// A code scanned before signing in names the machine's RomM server.
const url = ref(status.server.value.url || String(route.query.server || ''))
const name = ref(status.server.value.name || '')
const mode = ref<'pair' | 'token' | 'password'>('pair')
const token = ref('')
const username = ref('')
const password = ref('')
const testing = ref(false)
const testLine = ref('')
const testTone = ref('')
const busy = ref(false)
/** A TV's last step: whether emulators can read the games folder. */
const filesAllowed = ref(true)
/** What a computer runs to allow files on a TV that has no page for it. */
const filesCommand = ref('')
/** Why the step did not go on: what happened, and what to do about it. */
const problem = ref('')
/** The address that did not answer, once: the next press saves it anyway. */
const unanswered = ref('')
// What the command line asked for; the first run then has the whole screen.
const then = props.firstRun ? setupThen() : ''

const pair = ref<PairStart | null>(null)
const pairState = ref('')
/** The code was declined or ran out: a new one is the way on. */
const pairOver = ref(false)
let pairTimer: ReturnType<typeof setTimeout> | undefined
let pairStarted = 0

// How will you play? (#623): the first screen of a new install.  Arcade opens
// in Big Picture every time; both go on to the phone screen, which can be
// skipped.  A phone is always played as itself, so it skips this, and a TV is
// always an arcade: its setup opens on the phone screen with the code showing.
type Machine = 'arcade' | 'desktop'
const machine = ref<Machine | ''>('')
const tv = isTv()
const opensBigPicture = computed(() => Boolean(then) || machine.value === 'arcade')
const machineOffered = !isPhone() && !tv
// Where the setup is, for the first-run window's dots: the welcome, how this
// machine is played, the server (or the phone, which stands in for it),
// signing in, the library, game folders and the look.  A TV goes on by itself:
// it has the server, signing in and file access.
const dotCount = tv ? 3 : 7
const dotIndex = computed(() => {
  if (tv) return step.value === FOLDERS ? 2 : Math.max(0, step.value - 1)
  return step.value < 0 ? step.value - WELCOME : Math.max(1, step.value) + 1
})
const wizard = ref<HTMLElement | null>(null)
const choosing = ref(false)

async function chooseMachine(choice: Machine): Promise<void> {
  if (choosing.value) return
  choosing.value = true
  try {
    await api.saveConfig({ setup: { machine: choice }, ui: { start_big_picture: choice === 'arcade' } })
    machine.value = choice
    if (phoneOffered) await usePhone()
    else step.value = 1
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    choosing.value = false
  }
}

async function showWelcome(): Promise<void> {
  step.value = WELCOME
  await nextTick()
  wizard.value?.querySelector<HTMLElement>('[data-test="welcome-start"]')?.focus()
}

function focusMachine(choice: Machine): void {
  wizard.value?.querySelector<HTMLElement>(`[data-machine="${choice}"]`)?.focus()
}

async function showMachine(): Promise<void> {
  await closeLink()
  step.value = -1
  await nextTick()
  focusMachine(machine.value || 'arcade')
}

/** One step back, as B on a pad does. */
function back(): void {
  if (step.value === -1 && props.firstRun) void showWelcome()
  else if (step.value === 0) void withoutPhone()
  else if (step.value === 1 && tv && !status.status.value?.configured) void usePhone()
  else if (step.value === 1 && machineOffered && !status.status.value?.configured) void showMachine()
  else if (step.value === 2) step.value = 1
  else if (step.value === LIBRARY) step.value = 2
  else if (step.value === FOLDERS) step.value = tv ? 2 : LIBRARY
  else if (step.value === LOOK) step.value = FOLDERS
}

function onMachineKey(event: KeyboardEvent): void {
  if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') focusMachine('arcade')
  else if (event.key === 'ArrowRight' || event.key === 'ArrowDown') focusMachine('desktop')
  else return
  event.preventDefault()
}

// A controller alone can finish setup: directions walk the card's controls,
// A presses the focused one, B goes back a step.  On the first screen the
// pad moves between the two cards and focus starts on one of them.
function onPad(event: PadEvent): void {
  const root = wizard.value?.querySelector<HTMLElement>('.setup-card') ?? null
  const active = document.activeElement as HTMLElement | null
  const inside = Boolean(active && root?.contains(active))
  if (event === 'up' || event === 'left' || event === 'down' || event === 'right') {
    const forward = event === 'down' || event === 'right'
    if (step.value === -1) focusMachine(forward ? 'desktop' : 'arcade')
    else focusStep(root, forward ? 1 : -1)
    return
  }
  if (event === 'a') {
    if (inside) active?.click()
    else if (step.value === -1) focusMachine(machine.value || 'arcade')
    else focusStep(root, 1)
    return
  }
  if (event === 'b-release') back()
}

usePadInput(onPad)
// Back on a remote: a step back, and from the code out of the app.
useTvBack(() => {
  if (step.value === 0 || (step.value === 1 && !tv)) return false
  back()
  return true
})
// A remote has no pointer: whatever a step asks for has the focus already.
// A button that is off while the last step still finishes, or one that went
// away, holds none, so it is placed again after that.
watch(() => [`${step.value} ${filesAllowed.value}`, busy.value, filesCommand.value], async ([now], [before]) => {
  if (!tv || busy.value) return
  await nextTick()
  const active = document.activeElement
  if (now === before && active && active !== document.body) return
  const card = wizard.value?.querySelector('.setup-card')
  const first = card?.querySelector<HTMLElement>('input, [role="combobox"]') ?? card?.querySelector<HTMLElement>('.btn.primary, .btn')
  if (first) focusFromRemote(first)
})

// Set up with your phone (#624): step 0 shows a QR code the phone app scans.
// A phone does not link itself, so the app on a phone never offers it.
const phoneOffered = !isPhone()
const onWindows = typeof navigator !== 'undefined' && /\bWindows\b/.test(navigator.userAgent)
const link = ref<LinkOpen | null>(null)
const linkState = ref<LinkStatus | null>(null)
const linkError = ref('')
const linkOpening = ref(false)
let linkTimer: ReturnType<typeof setTimeout> | undefined

const linkLine = computed(() => {
  const state = linkState.value
  switch (state?.phase) {
    case 'pairing':
      return `Your phone sent ${state.server || 'a RomM server'}. Approve this machine on your phone.`
    case 'linked':
      return `Linked to ${state.server || 'RomM'}${state.user ? ` as ${state.user}` : ''}`
    case 'denied':
      return 'Your phone declined. Show a new code to try again.'
    case 'expired':
    case 'closed':
      return 'This code expired. Show a new code to try again.'
    case 'failed':
      return state.error || 'Linking failed. Show a new code to try again.'
    default:
      return ''
  }
})
const linkOver = computed(() => ['denied', 'expired', 'closed', 'failed'].includes(linkState.value?.phase || ''))
const minutesLeft = computed(() => Math.max(1, Math.ceil((linkState.value?.expires_in ?? link.value?.expires_in ?? 600) / 60)))

async function openLink(): Promise<void> {
  linkOpening.value = true
  linkError.value = ''
  try {
    link.value = await api.linkOpen()
    linkState.value = link.value.state
    scheduleLink()
  } catch (error) {
    link.value = null
    linkError.value = error instanceof Error ? error.message : String(error)
  } finally {
    linkOpening.value = false
  }
}

function scheduleLink(): void {
  clearTimeout(linkTimer)
  linkTimer = setTimeout(pollLink, 1000)
}

async function pollLink(): Promise<void> {
  if (step.value !== 0 || !link.value) return
  try {
    linkState.value = await api.linkStatus()
  } catch {
    /* keep showing the last state */
  }
  if (linkState.value?.phase === 'linked') {
    await markStarted()
    await status.load()
    await loadLayout()
    url.value = status.server.value.url || url.value
    setTimeout(() => {
      if (step.value === 0) void signedInNow()
    }, 1500)
    return
  }
  // Nobody is at a TV to ask for another code: the one it shows always works.
  if (tv && ['expired', 'closed'].includes(linkState.value?.phase || '')) {
    await openLink()
    return
  }
  if (!linkOver.value) scheduleLink()
}

async function closeLink(): Promise<void> {
  clearTimeout(linkTimer)
  if (!link.value) return
  link.value = null
  try {
    await api.linkClose()
  } catch {
    /* the listener closes itself after ten minutes */
  }
}

async function usePhone(): Promise<void> {
  step.value = 0
  linkState.value = null
  // Windows Firewall asks the first time the app listens on the network, so
  // the screen says why before it opens the port.
  if (!onWindows) await openLink()
}

async function withoutPhone(): Promise<void> {
  await closeLink()
  step.value = 1
}

// A TV keeps its games in one place, so its last step asks for the one thing
// that needs a person: Android's permission to put them where emulators can
// read them.  Some TVs have no page for it; then a computer allows it once.

async function readFilesAllowed(): Promise<void> {
  if (!tv) return
  try {
    filesAllowed.value = (await api.androidStorage()).granted !== false
  } catch {
    filesAllowed.value = false
  }
}

async function signedInNow(): Promise<void> {
  if (tv) await showFolders()
  else step.value = LIBRARY
}

async function showFolders(): Promise<void> {
  await readFilesAllowed()
  if (tv && filesAllowed.value) await finish()
  // Finishing leaves this page; the step is there for when it could not.
  step.value = FOLDERS
}

async function allowFiles(): Promise<void> {
  busy.value = true
  problem.value = ''
  try {
    const answer = await api.androidAskStorage()
    if (answer.opened === false) filesCommand.value = answer.command || ''
  } catch (error) {
    problem.value = said(error)
  } finally {
    busy.value = false
  }
  await filesAnswered()
}

/** Back from Android's page, or a computer allowed it meanwhile. */
async function filesAnswered(): Promise<void> {
  if (!tv || step.value !== FOLDERS || document.hidden || busy.value || filesAllowed.value) return
  await readFilesAllowed()
  if (filesAllowed.value) await finish()
}

let filesTimer: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  if (!tv) return
  filesTimer = setInterval(() => void filesAnswered(), 2000)
  document.addEventListener('visibilitychange', filesAnswered)
})
onBeforeUnmount(() => {
  clearInterval(filesTimer)
  document.removeEventListener('visibilitychange', filesAnswered)
})

const layout = ref<Awaited<ReturnType<typeof api.emulationLayout>> | null>(null)
const preset = ref('')
const root = ref('')

const modeOptions = [
  { label: 'Pair a new token', value: 'pair' },
  { label: 'Client token', value: 'token' },
  { label: 'Username & password', value: 'password' },
]

const canContinue = computed(() => {
  if (step.value === 1) return Boolean(url.value.trim())
  if (step.value === 2) {
    // A code on screen is waiting for RomM; there is nothing to press.
    if (mode.value === 'pair') return !pair.value || pairOver.value
    if (mode.value === 'token') return Boolean(token.value.trim())
    return Boolean(username.value && password.value)
  }
  return true
})

// What went wrong on one step is not about the next one.
watch([step, mode], () => { problem.value = '' })

const chosenPreset = computed(() => (layout.value?.presets || []).find((entry) => entry.id === preset.value))

async function test(): Promise<void> {
  testing.value = true
  testLine.value = 'Testing…'
  testTone.value = ''
  try {
    const { server } = await api.testServer({ url: url.value.trim() })
    testLine.value = `Reachable · RomM ${server?.version || ''}${server?.user ? ` · ${server.user.username}` : ''}`
    testTone.value = 'good'
  } catch (error) {
    testLine.value = error instanceof Error ? error.message : String(error)
    testTone.value = 'bad'
  } finally {
    testing.value = false
  }
}

/**
 * A first run that has saved a server is not done until its last step, so
 * closing the window half way opens on the setup again and not on a library
 * that cannot sign in (#268).
 */
const started = computed(() => (props.firstRun ? { setup: { finished: false } } : {}))

async function markStarted(): Promise<void> {
  if (!props.firstRun) return
  try {
    await api.saveConfig(started.value)
  } catch {
    // Only resuming depends on it.
  }
}

async function saveServer(): Promise<void> {
  const address = url.value.trim()
  busy.value = true
  problem.value = ''
  testLine.value = ''
  try {
    if (unanswered.value !== address) {
      try {
        // The address alone: how to sign in is the next step's question.
        await api.testServer({ url: address, auth: { mode: 'none' } })
      } catch (error) {
        unanswered.value = address
        problem.value = `${said(error)} Nothing is saved yet. Check the address and that RomM is running, then try again. If RomM is only off for now, save the address and go on.`
        return
      }
    }
    await api.saveConfig({ server: { url: address, name: name.value.trim() }, ...started.value })
    unanswered.value = ''
    await status.load()
    step.value = 2
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = false
  }
}

/** Ask again from the start: the address may answer by now. */
function tryAddressAgain(): void {
  unanswered.value = ''
  void saveServer()
}

/** Sign in with a client token or an account.  Saved only once RomM took it. */
async function signIn(): Promise<void> {
  const auth = mode.value === 'token'
    ? { mode: 'token', token: token.value.trim() }
    : { mode: 'password', username: username.value.trim(), password: password.value }
  busy.value = true
  problem.value = ''
  try {
    await api.testServer({ url: url.value.trim(), auth })
    await api.saveConfig({ server: { url: url.value.trim(), name: name.value.trim(), auth }, ...started.value })
    await status.load()
    await loadLayout()
    await signedInNow()
  } catch (error) {
    const refused = error instanceof ApiError && [401, 403].includes(error.status)
    const what = mode.value === 'token'
      ? 'Check the token and its scopes in RomM under Client tokens, or pair a new one.'
      : 'Check the username and password, or pair a new token.'
    problem.value = refused
      ? `${said(error)} Nothing is saved yet. ${what}`
      : `${said(error)} You aren't signed in yet. Check that RomM is running, then try again.`
  } finally {
    busy.value = false
  }
}

async function startPairing(): Promise<void> {
  busy.value = true
  problem.value = ''
  try {
    await api.saveConfig({ server: { url: url.value.trim(), name: name.value.trim() }, ...started.value })
    pair.value = await api.pairStart({ url: url.value.trim() })
    pairState.value = 'Waiting for approval…'
    pairOver.value = false
    pairStarted = Date.now()
    schedule()
  } catch (error) {
    problem.value = `${said(error)} Pairing hasn't started. Check that RomM is running, then try again, or use a client token.`
  } finally {
    busy.value = false
  }
}

function schedule(): void {
  clearTimeout(pairTimer)
  pairTimer = setTimeout(poll, Math.max(3, Number(pair.value?.interval) || 5) * 1000)
}

async function poll(): Promise<void> {
  if (!pair.value?.device_code) return
  try {
    const result = await api.pairPoll({ device_code: pair.value.device_code })
    if (result.status === 'approved') {
      pairState.value = `Paired as ${result.user?.username || 'a RomM user'}`
      await status.load()
      await loadLayout()
      await signedInNow()
      return
    }
    if (result.status === 'denied' || result.status === 'expired') {
      pairEnded(result.status === 'denied' ? 'RomM declined this code. Get a new code to try again.' : undefined)
      return
    }
  } catch {
    /* keep waiting */
  }
  if (Date.now() - pairStarted < (Number(pair.value.expires_in) || 600) * 1000) schedule()
  else pairEnded()
}

function pairEnded(why = 'This code expired. Get a new code to try again.'): void {
  pairState.value = why
  pairOver.value = true
}

async function loadLayout(): Promise<void> {
  try {
    layout.value = await api.emulationLayout()
    preset.value = layout.value.requested_preset || layout.value.preset || ''
    root.value = layout.value.root || ''
  } catch {
    layout.value = null
  }
}

async function saveFolders(): Promise<void> {
  // Without file access a TV has nowhere to make the folders yet; the first
  // install asks again.
  if (layout.value && preset.value && filesAllowed.value) {
    await api.setEmulationLayout({ preset: preset.value, root: root.value.trim(), create: true })
  }
}

async function showLook(): Promise<void> {
  busy.value = true
  try {
    await saveFolders()
    step.value = LOOK
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = false
  }
}

async function next(): Promise<void> {
  if (step.value === 1) {
    await saveServer()
    return
  }
  if (step.value === 2) {
    if (mode.value === 'pair') {
      await startPairing()
      return
    }
    await signIn()
    return
  }
  await finish()
}

async function finish(): Promise<void> {
  busy.value = true
  try {
    if (tv) await saveFolders()
    if (props.firstRun) await api.saveConfig({ setup: { finished: true } })
    await status.load()
    status.applyDisplayMode?.()
    toasts.toast('RomMArcade is ready', 'good')
    // What the command line asked for comes before what was picked here.
    if (then === 'kiosk') {
      window.location.replace('/kiosk')
      return
    }
    // An arcade goes where it will open from now on.
    if (then === 'bigpicture' || machine.value === 'arcade') {
      window.location.replace('/bigpicture?free=1')
      return
    }
    const scanned = isAndroidShell() ? takePendingLink() : ''
    await router.replace(scanned ? { path: '/link', query: { url: scanned } } : '/')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  const saved = status.config?.value?.setup?.machine
  if (saved === 'arcade' || saved === 'desktop') machine.value = saved
  if (tv && !status.status.value?.configured) {
    await chooseMachine('arcade')
    // Even when the choice could not be saved, the code is what a TV shows.
    if (!link.value && step.value !== 0) await usePhone()
    return
  }
  if (machineOffered && !status.status.value?.configured && route.query.phone !== '1') {
    // Closed after the first question: the welcome has been read.
    if (props.firstRun && !machine.value) await showWelcome()
    else await showMachine()
    return
  }
  if (phoneOffered && route.query.phone === '1' && !status.status.value?.configured) {
    await usePhone()
    return
  }
  if (status.status.value?.configured) {
    url.value = status.server.value.url || url.value
    name.value = status.server.value.name || name.value
    // An address that can't be used comes first.  Closed half way: on to
    // signing in, unless that was done, and then the library.  Run again from
    // Settings, it opens on the folders.
    if (activeServer()?.problem) step.value = 1
    else if (props.firstRun && !signedIn()) step.value = 2
    else step.value = props.firstRun && !tv ? LIBRARY : FOLDERS
    if (step.value >= LIBRARY) {
      await loadLayout()
      if (tv && props.firstRun) await showFolders()
      else await readFilesAllowed()
    }
  }
})

function activeServer(): ServerProfile | undefined {
  const config = status.config?.value
  return config?.servers?.find((entry) => entry.id === config.active_server) ?? config?.servers?.[0]
}

function signedIn(): boolean {
  return Boolean(activeServer()?.auth?.has_secret)
}

const badServers = computed(() => (status.config?.value?.servers ?? []).filter((entry) => entry.problem))

async function forgetServer(server: ServerProfile): Promise<void> {
  await status.load()
  if (url.value.trim() !== server.url) return
  // Saving writes to the active server, so the step shows the one that is now.
  url.value = status.server.value.url || ''
  name.value = status.server.value.name || ''
}

/** RomM answered and has nothing in it: not an error, but it looks like one. */
const emptyLibrary = computed(() => status.server.value.reachable === true && status.server.value.platforms === 0)

onBeforeUnmount(() => {
  clearTimeout(pairTimer)
  void closeLink()
})
</script>

<template>
  <component :is="props.firstRun ? FirstRunFrame : Plain" v-bind="props.firstRun ? { steps: dotCount, current: dotIndex, fullscreen: Boolean(then) } : {}">
  <div ref="wizard" class="setup-wizard" :class="{ 'first-run-wizard': props.firstRun, 'tv-wizard': tv }">
    <header v-if="!tv" class="setup-head">
      <div v-if="!props.firstRun" class="boot-mark"><span>RomM</span><span>Arcade</span></div>
      <h1 class="page-title">{{ onWelcome ? 'Welcome to RomMArcade' : step === -1 ? 'How will you play?' : 'Let\'s connect your library' }}</h1>
      <p v-if="onWelcome" class="page-sub">It shows the games on your RomM server, puts the ones you pick on this machine, and starts them in the right emulator.</p>
      <p v-else-if="step === -1" class="page-sub">Pick one with the mouse, the keyboard or a controller. You can change it later in Settings.</p>
      <p v-else class="page-sub">Five steps: the RomM address, how RomMArcade signs in, your library, where games live on this machine, and how it looks.</p>
      <ol v-if="step >= 0" class="setup-steps">
        <li :class="{ active: step <= 1, done: step > 1 }">Server</li>
        <li :class="{ active: step === 2, done: step > 2 }">Sign in</li>
        <li :class="{ active: onLibrary, done: step > LIBRARY }">Library</li>
        <li :class="{ active: step === FOLDERS, done: step > FOLDERS }">Game folders</li>
        <li :class="{ active: onLook }">Look</li>
      </ol>
    </header>

    <div v-if="onWelcome" class="card setup-card" data-test="welcome">
      <h2>What you need</h2>
      <ul class="needs">
        <li><strong>A RomM server that is running.</strong> Have its address ready, the one you open in a browser.</li>
        <li><strong>A way to sign in to it.</strong> Your RomM account, a client token, or the RomMArcade app on your phone.</li>
        <li><strong>Room for the games you install.</strong> The setup shows which folder they go to.</li>
      </ul>
      <p class="hint">You can close the setup and finish it later.</p>
      <div class="row end" style="margin-top:18px">
        <button class="btn primary" type="button" data-test="welcome-start" @click="showMachine">Get started <AppIcon name="arrow" /></button>
      </div>
    </div>

    <div v-else-if="step === -1" class="setup-card machine-cards" role="group" aria-label="How will you play?" @keydown="onMachineKey">
      <button
        type="button"
        class="machine-card"
        data-machine="arcade"
        :class="{ chosen: machine === 'arcade' }"
        :disabled="choosing"
        @click="chooseMachine('arcade')"
      >
        <span class="machine-glyph"><AppIcon name="bigpicture" :size="64" /></span>
        <span class="machine-name">Arcade</span>
        <span class="machine-line">A cabinet or a TV, played with a controller or an arcade stick. RomMArcade opens in Big Picture every time.</span>
      </button>
      <button
        type="button"
        class="machine-card"
        data-machine="desktop"
        :class="{ chosen: machine === 'desktop' }"
        :disabled="choosing"
        @click="chooseMachine('desktop')"
      >
        <span class="machine-glyph"><AppIcon name="grid" :size="64" /></span>
        <span class="machine-name">Desktop</span>
        <span class="machine-line">A window, with a mouse and keyboard. Big Picture is one click away.</span>
      </button>
      <p class="machine-hint">D-pad or stick to move · A to pick</p>
    </div>

    <div v-else-if="step === 0" class="card setup-card phone-card">
      <h2>{{ tv ? 'Set up this TV with your phone' : 'Set up with your phone' }}</h2>
      <template v-if="onWindows && !link && !linkOpening && !linkError">
        <p class="sub">Your phone finds this machine on the local network. Windows will ask whether RomMArcade may use the network: allow it on private networks. The code works for ten minutes and the machine stops listening when this screen closes.</p>
        <div class="row center" style="margin-top:16px">
          <button class="btn primary" type="button" @click="openLink"><AppIcon name="arrow" /> Show the code</button>
        </div>
      </template>
      <div v-else-if="linkOpening" class="phone-wait"><span class="spinner" /> Getting a code…</div>
      <p v-else-if="linkError" class="hint bad">{{ linkError }}</p>
      <template v-else-if="link">
        <div v-if="!linkOver && linkState?.phase !== 'linked'" class="phone-qr" role="img" :aria-label="`QR code for ${link.name}`" v-html="link.qr_svg" />
        <div class="phone-name">{{ link.name }}</div>
        <p v-if="tv && linkState?.phase === 'waiting'" class="sub">Open the RomMArcade app on your phone, choose Scan a machine, and point it at this code. The phone and the TV have to be on the same network. The phone signs this TV in to RomM, and can install its games afterwards.</p>
        <p v-else-if="linkState?.phase === 'waiting'" class="sub">Scan this with the RomMArcade app on your phone. It signs this machine in to RomM, and you can manage its games from the phone afterwards.</p>
        <p v-if="linkLine" class="hint" :class="{ good: linkState?.phase === 'linked', bad: linkOver }" data-test="link-line">
          <span v-if="linkState?.phase === 'pairing'" class="spinner" /> {{ linkLine }}
        </p>
        <div v-if="linkState?.phase === 'pairing' && linkState.user_code" class="pair-code">{{ linkState.user_code }}</div>
        <p v-if="linkState?.phase === 'waiting'" class="hint mono">This machine is at {{ link.address }} · the code works for {{ minutesLeft }} more min</p>
      </template>
      <div class="row center" style="margin-top:18px">
        <button v-if="linkOver || linkError" class="btn" type="button" @click="openLink"><AppIcon name="refresh" /> New code</button>
        <button class="btn ghost" type="button" data-test="without-phone" @click="withoutPhone">Set up without a phone</button>
      </div>
    </div>

    <div v-else-if="step === 1" class="card setup-card">
      <h2>1 · The RomM server</h2>
      <p class="sub">The address you open RomM at in a browser. A hostname defaults to HTTPS; a LAN address can be http.</p>
      <BadServers v-if="badServers.length" :servers="badServers" @removed="forgetServer" />
      <div class="form-grid">
        <div class="field span">
          <label for="setupUrl">Server URL</label>
          <InputText id="setupUrl" v-model="url" placeholder="http://192.168.86.30:7676" spellcheck="false" inputmode="url" autocapitalize="none" />
        </div>
        <div class="field span">
          <label for="setupName">Display name (optional)</label>
          <InputText id="setupName" v-model="name" placeholder="Living-room RomM" />
        </div>
      </div>
      <p v-if="testLine" class="hint" :class="testTone">{{ testLine }}</p>
      <p v-if="problem" class="hint bad" role="alert" data-test="setup-problem">{{ problem }}</p>
      <div class="row end" style="margin-top:16px">
        <button v-if="phoneOffered" class="btn ghost" type="button" data-test="use-phone" @click="usePhone">
          <AppIcon name="arrow" /> Set up with your phone
        </button>
        <button v-if="!unanswered || unanswered !== url.trim()" class="btn" type="button" :disabled="testing || !url.trim()" @click="test">
          <span v-if="testing" class="spinner" /><AppIcon v-else name="refresh" /> Test
        </button>
        <template v-if="unanswered && unanswered === url.trim()">
          <button class="btn" type="button" data-test="save-anyway" :disabled="busy" @click="next">Save the address and go on</button>
          <button class="btn primary" type="button" :disabled="busy" @click="tryAddressAgain">
            <span v-if="busy" class="spinner" /><AppIcon v-else name="refresh" /> Try again
          </button>
        </template>
        <button v-else class="btn primary" type="button" :disabled="!canContinue || busy" @click="next">
          <span v-if="busy" class="spinner" /> Continue <AppIcon name="arrow" />
        </button>
      </div>
    </div>

    <div v-else-if="step === 2" class="card setup-card">
      <h2>2 · How RomMArcade signs in</h2>
      <p class="sub">A paired token is dedicated to this machine and can be revoked in RomM without touching your account password.</p>
      <div class="field">
        <label for="setupMode">Authentication</label>
        <Select id="setupMode" v-model="mode" :options="modeOptions" option-label="label" option-value="value" />
      </div>

      <div v-if="mode === 'pair'" class="pair-box" style="margin-top:14px">
        <template v-if="pair">
          <div class="pair-code">{{ pair.user_code }}</div>
          <a class="pair-url" :href="pair.verification_url" target="_blank" rel="noreferrer">{{ pair.verification_url }}</a>
          <div class="pair-wait" role="status"><span v-if="!pairOver" class="spinner" /> {{ pairState }}</div>
        </template>
        <template v-else>
          <p class="hint">Save the address, then start a pairing to approve in RomM. This creates a token dedicated to RomMArcade.</p>
        </template>
      </div>

      <div v-else-if="mode === 'token'" class="field" style="margin-top:14px">
        <label for="setupToken">Client token</label>
        <InputText id="setupToken" v-model="token" type="password" placeholder="rmm_…" autocomplete="off" />
        <p class="hint">Find it in RomM under Client tokens. It needs the scopes for the things you want to do.</p>
      </div>

      <div v-else class="form-grid" style="margin-top:14px">
        <div class="field">
          <label for="setupUser">Username</label>
          <InputText id="setupUser" v-model="username" autocomplete="username" autocapitalize="none" />
        </div>
        <div class="field">
          <label for="setupPass">Password</label>
          <InputText id="setupPass" v-model="password" type="password" autocomplete="current-password" />
        </div>
      </div>

      <p v-if="problem" class="hint bad" role="alert" data-test="setup-problem">{{ problem }}</p>
      <div class="row end" style="margin-top:18px">
        <button class="btn ghost" type="button" @click="step = 1">Back</button>
        <button class="btn primary" type="button" :disabled="!canContinue || busy" @click="next">
          <span v-if="busy" class="spinner" /><AppIcon v-else name="check" />
          {{ mode !== 'pair' ? 'Continue' : pairOver ? 'New code' : 'Start pairing' }}
        </button>
      </div>
    </div>

    <LibraryStep v-else-if="onLibrary" @back="back" @next="showFolders" />

    <LookStep v-else-if="onLook" :arcade="opensBigPicture" :busy="busy" @back="back" @done="finish" />

    <div v-else-if="isTv()" class="card setup-card files-card" data-test="tv-files">
      <h2>Let emulators open your games</h2>
      <template v-if="!filesAllowed">
        <p class="sub">RomMArcade keeps games in this TV's shared storage, because that is where emulators can read them. Android asks you to allow that once.</p>
        <p v-if="!filesCommand" class="sub">Press the button, turn on RomMArcade on the page that opens, then press Back.</p>
        <template v-else>
          <p class="sub">This TV has no page for that setting. Turn on USB debugging in the TV's developer options, then run this on a computer with adb. This screen goes on by itself.</p>
          <p class="files-command mono" data-test="tv-files-command">{{ filesCommand }}</p>
        </template>
      </template>
      <p v-else class="sub">File access is on. Games go to the RomMArcade folder in this TV's storage.</p>
      <p v-if="emptyLibrary" class="hint" data-test="empty-library">RomM is connected, but it has no games yet. Add games in RomM; they show up in RomMArcade by themselves.</p>
      <p v-if="problem" class="hint bad" role="alert">{{ problem }}</p>
      <div class="row center" style="margin-top:18px">
        <button v-if="!filesAllowed && !filesCommand" class="btn primary" type="button" data-test="allow-files" :disabled="busy" @click="allowFiles">
          <span v-if="busy" class="spinner" /><AppIcon v-else name="check" /> Allow file access
        </button>
        <button class="btn" :class="{ primary: filesAllowed || filesCommand, ghost: !filesAllowed && !filesCommand }" type="button" data-test="tv-finish" :disabled="busy" @click="finish">
          {{ filesAllowed ? 'Open Big Picture' : 'Do this later' }}
        </button>
      </div>
    </div>

    <div v-else class="card setup-card">
      <h2>4 · Where games live</h2>
      <p class="sub">EmuLibrary keeps ROMs, BIOS, saves, states and tools in one root. Its defaults follow your OS; change them here if you keep a library elsewhere.</p>

      <template v-if="layout">
        <div class="form-grid">
          <div class="field">
            <label for="setupPreset">Directory structure</label>
            <Select id="setupPreset" v-model="preset" :options="layout.presets || []" option-label="label" option-value="id" />
          </div>
          <div class="field">
            <label for="setupRoot">Root</label>
            <InputText id="setupRoot" v-model="root" spellcheck="false" />
          </div>
        </div>
        <p class="hint">{{ chosenPreset?.description || '' }}</p>
        <div class="facts" style="margin-top:12px">
          <div class="fact wide"><div class="k">ROMs</div><div class="v mono" :title="layout.roms_root">{{ layout.roms_root }}</div></div>
          <div class="fact wide"><div class="k">BIOS</div><div class="v mono" :title="layout.bios_root">{{ layout.bios_root }}</div></div>
          <div class="fact wide"><div class="k">Saves</div><div class="v mono" :title="layout.saves_root">{{ layout.saves_root }}</div></div>
          <div class="fact wide"><div class="k">States</div><div class="v mono" :title="layout.states_root">{{ layout.states_root }}</div></div>
        </div>
      </template>
      <p v-if="!layout" class="note">EmuLibrary is not available, so game folders cannot be chosen here. The library still browses; installs stay off until a provider is installed.</p>

      <div class="row end" style="margin-top:18px">
        <button class="btn ghost" type="button" @click="back">Back</button>
        <button class="btn primary" type="button" :disabled="busy" @click="showLook">
          <span v-if="busy" class="spinner" /> Continue <AppIcon name="arrow" />
        </button>
      </div>
    </div>
  </div>
  </component>
</template>

<style scoped>
.setup-wizard { max-width: 760px; margin: 0 auto; display: grid; gap: 22px; }
.first-run-wizard { width: min(760px, 100%); margin: auto; padding-bottom: 8px; align-content: start; max-height: 100%; min-height: 0; overflow-y: auto; }
.first-run-wizard .setup-head { padding-top: 0; }
.setup-head { text-align: center; display: grid; gap: 10px; justify-items: center; padding-top: 24px; }
.setup-head .boot-mark { font-size: 30px; }
.setup-steps { display: flex; gap: 8px; list-style: none; padding: 0; margin: 6px 0 0; }
.setup-steps li { font-family: var(--mono); font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--muted-2); border: 1px solid var(--line); border-radius: 8px; padding: 5px 12px; }
.setup-steps li.active { color: var(--cyan); border-color: color-mix(in srgb, var(--cyan) 40%, transparent); }
.setup-steps li.done { color: var(--green); border-color: color-mix(in srgb, var(--green) 30%, transparent); }
.setup-card { padding: 24px; }
.setup-card h2 { margin: 0 0 4px; font-size: 20px; }
.needs { margin: 14px 0; padding: 0; list-style: none; display: grid; gap: 12px; color: var(--muted); font-size: 14px; line-height: 1.45; }
.needs strong { display: block; color: var(--text); }
.pair-box { display: grid; gap: 8px; justify-items: center; padding: 18px; border: 1px solid var(--line); border-radius: 12px; background: color-mix(in srgb, var(--bg) 40%, transparent); }
.pair-code { font-family: var(--mono); font-size: 30px; letter-spacing: .18em; color: var(--cyan); }
.pair-url { font-size: 12.5px; color: var(--muted); word-break: break-all; }
.machine-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 18px; padding: 0; background: none; border: 0; box-shadow: none; }
.machine-card {
  display: grid; gap: 12px; justify-items: center; align-content: start; text-align: center; padding: 34px 24px 30px;
  border: 2px solid var(--line); border-radius: 16px; background: color-mix(in srgb, var(--bg) 55%, transparent); color: inherit; font: inherit; cursor: pointer;
  transition: border-color .12s, transform .12s, box-shadow .12s;
}
.machine-card:hover, .machine-card:focus-visible, .machine-card:focus {
  outline: none; border-color: var(--cyan); transform: translateY(-2px); box-shadow: 0 0 0 4px color-mix(in srgb, var(--cyan) 18%, transparent);
}
.machine-card.chosen { border-color: color-mix(in srgb, var(--cyan) 50%, transparent); }
.machine-glyph { color: var(--cyan); display: grid; place-items: center; width: 112px; height: 112px; border-radius: 26px; background: color-mix(in srgb, var(--cyan) 8%, transparent); }
.machine-glyph :deep(.icon) { width: 64px; height: 64px; }
.machine-name { font-size: 26px; font-weight: 700; }
.machine-line { color: var(--muted); font-size: 14px; line-height: 1.45; max-width: 300px; }
.machine-hint { grid-column: 1 / -1; text-align: center; font-family: var(--mono); font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--muted-2); margin: 0; }
.phone-card { display: grid; justify-items: center; text-align: center; gap: 6px; }
.phone-qr { width: min(300px, 70vw); aspect-ratio: 1; padding: 10px; background: #fff; border-radius: 12px; margin: 10px 0 4px; }
.phone-qr :deep(svg) { width: 100%; height: 100%; display: block; }
.phone-name { font-size: 18px; font-weight: 600; }
.phone-wait { display: flex; align-items: center; gap: 8px; color: var(--muted); padding: 24px; }
.row.center { justify-content: center; }
/* A TV shows a page 540 px high: the code beside its words, read from a couch. */
.tv-wizard.first-run-wizard { width: min(860px, 100%); }
.tv-wizard .setup-card h2 { font-size: 26px; }
.tv-wizard .sub { font-size: 17px; line-height: 1.45; }
.tv-wizard .hint { font-size: 14px; }
.tv-wizard .phone-card { grid-template-columns: auto 1fr; column-gap: 30px; justify-items: start; align-content: center; text-align: left; }
.tv-wizard .phone-card > * { grid-column: 2; }
.tv-wizard .phone-card > .phone-qr { grid-column: 1; grid-row: 1 / span 7; width: 290px; margin: 0; align-self: center; }
.files-card { text-align: center; }
.files-command { padding: 12px 14px; border: 1px solid var(--line); border-radius: 10px; background: color-mix(in srgb, var(--bg) 60%, transparent); font-size: 15px; overflow-wrap: anywhere; }
.pair-wait { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--muted); }
</style>
