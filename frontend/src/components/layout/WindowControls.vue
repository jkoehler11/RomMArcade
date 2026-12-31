<script setup lang="ts">
/**
 * The desktop window's three controls, hosted in the app's own `.topbar`
 * (the RecompLaunches arrangement: rail brand on the left, controls top
 * right, no separate titlebar strip).  The bar itself is the drag band; this
 * component owns the controls, the close confirmation and the not-closed
 * state, and exposes the bar's drag/double-click handlers so both sides share
 * one capability guard.
 *
 * The window controls are backend calls, not DOM: the webview window owns the
 * frame, exactly like F11 already does.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api } from '@/api/client'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { isTauri, tauriAppStatus, tauriIsMaximized, tauriOnMaximized, tauriOnTrayHidden } from '@/lib/tauri'

const props = withDefaults(defineProps<{
  movable?: boolean
  preview?: boolean
  controls?: boolean
  /** True when the shell draws a system title bar beside the app's own. */
  framed?: boolean
  /** False while the window has the whole screen: there is no size to change. */
  sizable?: boolean
  /** Asked before every close, not only while a download runs. */
  closeQuestion?: string
}>(), { movable: false, preview: false, controls: true, framed: false, sizable: true, closeQuestion: '' })

const status = useStatusStore()
const toasts = useToasts()

const busy = ref<'' | 'min' | 'max' | 'close'>('')
const downloads = useDownloadsStore()
const confirming = ref(false)
/** What the open question says; a download that ends meanwhile doesn't change it. */
const asked = ref({ text: '', stay: '', go: '' })
const notClosed = ref(false)
const closeBtn = ref<HTMLButtonElement | null>(null)
const keepRunningBtn = ref<HTMLButtonElement | null>(null)
// The same sentence the 409 returns, so the hover and the refusal agree.
const NO_WINDOW = 'Preview mode: the browser owns this window, so this control cannot act.'
//: First close-to-tray in a profile explains where the window went (#480).
//: Kept sticky while the window is hidden: a timed toast would expire unseen,
//: and the dwell is armed once the window is visible again.
const TRAY_HIDDEN_NOTICE =
  'RomMArcade is still running in the tray so downloads and uploads finish. Click the tray icon to reopen, or right-click to quit.'
const TRAY_NOTICE_DWELL_MS = 9000
// State-5 copy (#386), verbatim from audit/ux/window-close-states.md.  A
// frameless window is the only one carrying these controls, so the framed
// sentence is only reached by a shell that mounts them beside a system title bar.
const NOT_CLOSED_FRAMELESS = 'The window did not close. Try again.'
const NOT_CLOSED_FRAMED = 'The window did not close. Try again, or close it from the system title bar.'
//: A close that has not taken the window down by then is reported, not retried
//: silently: the request resolved and the page is still alive.
const CLOSE_WATCHDOG_MS = 1500
//: A neutral control is a gap state, not a resting state: if neither the
//: shell's seed nor its state event has produced a value by then, fall back to
//: the post-map read so a platform that never emits the signal degrades to the
//: old behaviour instead of holding an ellipsis forever.
const NEUTRAL_RESOLVE_MS = 500
//: The alert clears itself so a stuck window does not keep a sentence forever.
const NOT_CLOSED_CLEAR_MS = 8000
let watchdog: number | undefined
let alertTimer: number | undefined

// A frameless window has no system chrome to show the state, so the button
// says Restore itself on both shells: pywebview reports the result of each
// action and seeds /api/status.window.maximized; Tauri asks its own window
// (toggleMaximize is a toggle and its response carries no field).
const tauriShell = isTauri()
// Tauri starts unknown (null): a maximized launch is usually imposed by the
// window manager at map time, so any read before the state event races the
// WM.  null renders the neutral state until a trustworthy value arrives.
const maximized = ref<boolean | null>(tauriShell ? null : Boolean(status.status.value?.window?.maximized))
const isMaximized = computed(() => maximized.value === true)
const isNeutral = computed(() => maximized.value === null)
// Once a press has answered with its own state, a status poll already in
// flight must not flip the label back.
let acted = false
watch(() => status.status.value?.window?.maximized, (value) => {
  if (typeof value === 'boolean' && !acted && !tauriShell) maximized.value = value
})

let stopMaximizedWatch: (() => void) | undefined
let stopTrayHidden: (() => void) | undefined
let neutralTimer: number | undefined
let disposed = false
let trayNoticeId: number | null = null
let trayNoticeTimer: number | undefined

/** Whether this profile has already seen the first close-to-tray notice. */
function trayNoticeSeen(): boolean {
  return Boolean(status.config.value?.ui?.tray_notice_seen)
}

function markTrayNoticeSeen(): void {
  const config = status.config.value
  if (config) {
    if (!config.ui) config.ui = {}
    config.ui.tray_notice_seen = true
  }
  void api.saveConfig({ ui: { tray_notice_seen: true } }).catch((error) => {
    console.warn(
      `rommarcade: could not persist the tray notice flag: ${error instanceof Error ? error.message : String(error)}`,
    )
  })
}

/**
 * Queue the one-time explanation when the shell hides the window instead of
 * closing it.  The shell hides before emitting `tray-hidden`, so the notice
 * waits sticky until the window is visible again and then gets its dwell.
 */
function announceTrayHidden(): void {
  if (trayNoticeId !== null || trayNoticeSeen()) return
  trayNoticeId = toasts.toast(TRAY_HIDDEN_NOTICE, 'info', 0)
  markTrayNoticeSeen()
}

function armTrayNoticeDwell(): void {
  if (document.visibilityState !== 'visible' || trayNoticeId === null || trayNoticeTimer !== undefined) return
  const id = trayNoticeId
  trayNoticeTimer = window.setTimeout(() => {
    trayNoticeTimer = undefined
    if (trayNoticeId === id) {
      toasts.dismiss(id)
      trayNoticeId = null
    }
  }, TRAY_NOTICE_DWELL_MS)
}

async function refreshMaximized(): Promise<void> {
  if (!tauriShell) return
  try {
    maximized.value = await tauriIsMaximized()
  } catch {
    // The window went away; nothing to label.
  }
}

function applyMaximized(value: boolean): void {
  if (disposed) return
  maximized.value = value
  if (neutralTimer !== undefined) {
    window.clearTimeout(neutralTimer)
    neutralTimer = undefined
  }
}

function armNeutralDeadline(): void {
  if (!tauriShell || neutralTimer !== undefined) return
  neutralTimer = window.setTimeout(() => {
    neutralTimer = undefined
    if (disposed || maximized.value !== null) return
    void refreshMaximized().then(() => {
      // A failed read must not leave the control an eternal ellipsis.
      if (!disposed && maximized.value === null) maximized.value = false
    })
  }, NEUTRAL_RESOLVE_MS)
}

function onWindowResize(): void {
  // While neutral, the map-time resize is the very race the neutral state
  // exists for: an isMaximized() read here can say false just before the WM's
  // maximize rule lands, painting Maximize for a frame.  Wait for the shell's
  // signal or the deadline instead.
  if (maximized.value === null) return
  void refreshMaximized()
}

onMounted(() => {
  if (tauriShell) {
    armNeutralDeadline()
    // Subscribe before asking for the seed: an event that lands while the
    // seed is in flight wins, and the seed only fills a still-unknown value.
    void tauriOnMaximized((value) => applyMaximized(value))
      .then((stop) => {
        if (disposed) stop()
        else stopMaximizedWatch = stop
      })
      .catch(() => {})
    // Closing hides to the tray, so the window stays alive: the close request
    // succeeded even though no page unload happened.  Stop the watchdog and
    // clear the busy state instead of claiming the window would not close.
    void tauriOnTrayHidden(() => {
      if (watchdog !== undefined) {
        window.clearTimeout(watchdog)
        watchdog = undefined
      }
      busy.value = ''
      confirming.value = false
      clearAlert()
      announceTrayHidden()
    })
      .then((stop) => {
        if (disposed) stop()
        else stopTrayHidden = stop
      })
      .catch(() => {})
    document.addEventListener('visibilitychange', armTrayNoticeDwell)
    void tauriAppStatus()
      .then((info) => {
        if (typeof info?.maximized === 'boolean' && maximized.value === null) applyMaximized(info.maximized)
      })
      .catch(() => {})
  } else {
    void refreshMaximized()
  }
  window.addEventListener('resize', onWindowResize)
})

/**
 * Native chrome toggles maximise on a double-click of the titlebar; a strip
 * that cannot reads as broken in a way the look cannot compensate for.  A
 * double-click that starts on a control is that control's.
 */
function toggleMaximize(): void {
  void run('maximize')
}

/**
 * A frameless Close is the app's quit control, so it is as careful as quitting
 * from a menu: a job in flight is named and confirmed, never killed by a stray
 * click (#258).  The first-run setup asks every time (#268).
 */
function requestClose(): void {
  // A guard belongs above every branch that changes state, not just above the
  // one that sends the request: without this a preview opens a dialog whose
  // confirm button then does nothing.
  if (!props.controls) return
  if (downloads.busy.value || props.closeQuestion) {
    asked.value = downloads.busy.value
      ? { text: 'A download is still running. Close anyway?', stay: 'Keep running', go: 'Close anyway' }
      : { text: props.closeQuestion, stay: 'Stay here', go: 'Close' }
    confirming.value = true
    // Focus has to be placed inside the dialog or it falls to the document and
    // the next Tab starts at the page top.
    void nextTick(() => keepRunningBtn.value?.focus())
    return
  }
  void run('close')
}

function cancelClose(): void {
  confirming.value = false
  void nextTick(() => closeBtn.value?.focus())
}

function confirmClose(): void {
  confirming.value = false
  void run('close')
}

function clearAlert(): void {
  notClosed.value = false
  if (alertTimer !== undefined) window.clearTimeout(alertTimer)
  alertTimer = undefined
}

function showAlert(): void {
  notClosed.value = true
  if (alertTimer !== undefined) window.clearTimeout(alertTimer)
  alertTimer = window.setTimeout(() => { notClosed.value = false; alertTimer = undefined }, NOT_CLOSED_CLEAR_MS)
}

function settleClose(supported: boolean): void {
  if (supported) return
  if (watchdog !== undefined) window.clearTimeout(watchdog)
  watchdog = undefined
  busy.value = ''
  showAlert()
  // The alert is announced while focus stays on the control that failed.
  void nextTick(() => closeBtn.value?.focus())
}

async function run(action: 'minimize' | 'maximize' | 'close'): Promise<void> {
  // One guard for all callers — the three buttons, the close confirmation and
  // the double-click — so a control announced unavailable never acts, and a
  // refactor that moves a handler cannot lose the check.
  if (!props.controls) return
  // Busy is swallowed here rather than via the native disabled attribute: a
  // focused button that becomes disabled is blurred to <body> by WebKit, and
  // the keyboard path loses its ring and its next press (#455).
  if (busy.value !== '') return
  // Neutral is not an action: swallow the click before any pressed treatment.
  if (action === 'maximize' && maximized.value === null) return
  if (action === 'close') {
    // A retry clears the previous failure while the new request is pending.
    clearAlert()
    if (watchdog !== undefined) window.clearTimeout(watchdog)
    watchdog = window.setTimeout(() => {
      watchdog = undefined
      // Still alive after the watchdog: the request did not close the window.
      settleClose(false)
    }, CLOSE_WATCHDOG_MS)
  }
  busy.value = action === 'minimize' ? 'min' : action === 'maximize' ? 'max' : 'close'
  try {
    const result = await api.windowAction(action)
    if (action === 'close' && result && result.supported === false) {
      // The shell answered that it cannot close: no point waiting out the
      // watchdog to say so.
      settleClose(false)
    }
    if (action === 'maximize') {
      if (result && typeof result.maximized === 'boolean') {
        acted = true
        maximized.value = result.maximized
      } else {
        void refreshMaximized()
      }
    }
  } catch (error) {
    if (action === 'close') settleClose(false)
    else throw error
  } finally {
    if (action !== 'close') busy.value = ''
  }
}

/** A press on the bar background asks the shell to start moving the window. */
function dragFrom(event: PointerEvent): void {
  // No drag path, no drag: a press that starts a request nobody answers is a
  // window that twitches.  The backend says whether the move exists.
  if (!props.movable) return
  if (!props.controls) return
  if (event.button !== 0) return
  if (startsOnControl(event.target)) return
  void api.windowAction('drag', { x: event.screenX, y: event.screenY }).catch(() => {})
}

/** Double-click on the bar background toggles maximise (native chrome habit). */
function maximizeFrom(event: MouseEvent): void {
  if (startsOnControl(event.target)) return
  void run('maximize')
}

function startsOnControl(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  return Boolean(el?.closest?.('[data-no-drag], a, button, input, textarea, .searchbox, .search-trigger, .close-confirm, .close-alert, .window-controls, .preview-chip'))
}

onBeforeUnmount(() => {
  disposed = true
  window.removeEventListener('resize', onWindowResize)
  document.removeEventListener('visibilitychange', armTrayNoticeDwell)
  if (trayNoticeTimer !== undefined) window.clearTimeout(trayNoticeTimer)
  trayNoticeTimer = undefined
  if (watchdog !== undefined) window.clearTimeout(watchdog)
  if (alertTimer !== undefined) window.clearTimeout(alertTimer)
  if (neutralTimer !== undefined) window.clearTimeout(neutralTimer)
  neutralTimer = undefined
  stopMaximizedWatch?.()
  stopMaximizedWatch = undefined
  stopTrayHidden?.()
  stopTrayHidden = undefined
})

defineExpose({ dragFrom, maximizeFrom, toggleMaximize })
</script>

<template>
  <div
    v-if="confirming"
    class="close-confirm"
    role="alertdialog"
    aria-modal="true"
    aria-labelledby="close-confirm-text"
    @keydown.esc.stop.prevent="cancelClose"
  >
    <span id="close-confirm-text">{{ asked.text }}</span>
    <button ref="keepRunningBtn" type="button" data-no-drag class="btn" @click="cancelClose">{{ asked.stay }}</button>
    <button type="button" data-no-drag class="btn primary" @click="confirmClose">{{ asked.go }}</button>
  </div>
  <span v-if="notClosed" class="close-alert" role="alert">{{ props.framed ? NOT_CLOSED_FRAMED : NOT_CLOSED_FRAMELESS }}</span>
  <span v-if="props.preview" class="preview-chip" title="Preview mode">Preview</span>
  <!-- Announced, not hovered: a title is a mouse affordance and is read
       unreliably; the control points here while it cannot act. -->
  <span v-if="!props.controls" id="no-window-note" class="sr-only">{{ NO_WINDOW }}</span>
  <div class="window-controls" role="toolbar" aria-label="Window">
    <button
      type="button"
      data-no-drag
      :aria-disabled="busy !== '' || !props.controls ? 'true' : undefined"
      :aria-describedby="props.controls ? undefined : 'no-window-note'"
      :title="props.controls ? undefined : NO_WINDOW"
      aria-label="Minimize"
      @click="run('minimize')"
    >
      <span class="glyph-min" aria-hidden="true" />
    </button>
    <button
      v-if="props.sizable"
      type="button"
      data-no-drag
      :class="{ 'is-neutral': isNeutral }"
      :aria-disabled="busy !== '' || !props.controls || isNeutral ? 'true' : undefined"
      :aria-describedby="props.controls ? undefined : 'no-window-note'"
      :title="props.controls ? undefined : NO_WINDOW"
      :aria-label="isMaximized ? 'Restore' : isNeutral ? 'Window size' : 'Maximize'"
      @click="run('maximize')"
    >
      <svg v-if="isMaximized" class="glyph-restore" viewBox="0 0 10 10" aria-hidden="true">
        <path d="M3.5 3.5 V1.5 H8.5 V6.5 H6.5" fill="none" stroke="currentColor" stroke-width="1.3" />
        <rect x="1.5" y="3.5" width="5" height="5" rx="0.5" fill="none" stroke="currentColor" stroke-width="1.3" />
      </svg>
      <svg v-else-if="isNeutral" class="glyph-neutral" viewBox="0 0 12 12" aria-hidden="true">
        <circle cx="2.4" cy="6" r="1.2" fill="currentColor" />
        <circle cx="6" cy="6" r="1.2" fill="currentColor" />
        <circle cx="9.6" cy="6" r="1.2" fill="currentColor" />
      </svg>
      <span v-else class="glyph-max" aria-hidden="true" />
    </button>
    <button
      ref="closeBtn"
      type="button"
      data-no-drag
      class="close"
      :aria-busy="busy === 'close' ? 'true' : undefined"
      :aria-disabled="busy !== '' || !props.controls ? 'true' : undefined"
      :aria-describedby="props.controls ? undefined : 'no-window-note'"
      :title="props.controls ? undefined : NO_WINDOW"
      aria-label="Close"
      @click="requestClose"
    >
      <span class="glyph-close" aria-hidden="true" />
    </button>
  </div>
</template>

<style scoped>
.window-controls { margin-left: auto; display: flex; gap: 2px; flex: none; }
.preview-chip {
  margin-left: auto; font-family: var(--mono, ui-monospace, monospace); font-size: .6875rem;
  letter-spacing: .08em; text-transform: uppercase; color: var(--muted);
  border: 1px solid var(--line); border-radius: 8px; padding: 2px 8px;
}
.preview-chip + .window-controls { margin-left: 0; }
.close-confirm {
  margin-left: auto; display: flex; align-items: center; gap: .5rem;
  font-size: .75rem; color: var(--muted);
  -webkit-app-region: no-drag;
}
.close-confirm .btn { height: 28px; padding: 0 .75rem; font-size: .75rem; }
.close-alert {
  margin-left: auto; font-size: .75rem; color: var(--amber);
  -webkit-app-region: no-drag;
}
.close-alert + .window-controls { margin-left: .25rem; }
.window-controls button {
  width: 42px; height: 34px; border: 0; border-radius: 10px; cursor: pointer;
  background: transparent; color: var(--muted); display: grid; place-items: center;
  -webkit-app-region: no-drag;
}
.window-controls button:hover { color: inherit; background: color-mix(in srgb, var(--text) 7%, transparent); }
.window-controls .close:hover { background: #c42b1c; color: #fff; }
/* Neutral: no action behind it yet, so no pointer cursor and no hover promise. */
.window-controls button.is-neutral { cursor: default; }
.window-controls button.is-neutral:hover { background: transparent; color: var(--muted); }
.glyph-min, .glyph-max, .glyph-close, .glyph-restore, .glyph-neutral { display: block; width: 10px; height: 10px; position: relative; }
.glyph-neutral { width: 12px; height: 12px; }
.glyph-min { border-top: 1.3px solid currentColor; height: 0; }
.glyph-max { border: 1.3px solid currentColor; border-radius: 2px; }
/* Restore: two overlapping squares drawn as strokes (no opaque fill, so the
   front square does not read as a dark patch over the hover background). */
.glyph-close {
  background:
    linear-gradient(45deg, transparent 45%, currentColor 45%, currentColor 55%, transparent 55%),
    linear-gradient(-45deg, transparent 45%, currentColor 45%, currentColor 55%, transparent 55%);
}
/* Below 700 px the bar is ☰ + search + controls and there is no room left for
   the confirm sentence: it drops under the bar as an overlay instead. */
@media (max-width: 699px) {
  .close-confirm {
    position: absolute; top: 44px; left: 8px; right: 8px; z-index: 31;
    max-width: calc(100% - 16px);
    flex-wrap: wrap; white-space: normal;
    background: var(--panel); border: 1px solid var(--line);
    border-radius: 10px; padding: 8px 10px;
  }
}
</style>
