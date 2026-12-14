<script setup lang="ts">
/**
 * The desktop window's own titlebar, drawn only when the shell created a
 * frameless window (`/api/status` → `window.frameless`).
 *
 * The strip is the drag region and every control in it opts out; a drag region
 * over a control is a control nobody can click.  The window controls are
 * backend calls, not DOM: the webview window owns the frame, exactly like F11
 * already does.
 *
 * Below 700 px the strip is 48 px and holds the drawer's menu button, and the
 * brand moves into the drawer: the strip has no room for a wordmark, and the
 * app has no page title to put beside it (pm's IA call, ux's 92 px shape).
 */
import { nextTick, onBeforeUnmount, ref } from 'vue'
import { api } from '@/api/client'
import AppIcon from '@/components/ui/AppIcon.vue'
import { useDownloadsStore } from '@/composables/useDownloads'

const props = withDefaults(defineProps<{
  narrow?: boolean
  movable?: boolean
  preview?: boolean
  controls?: boolean
  /** True when the shell draws a system title bar beside this one. */
  framed?: boolean
}>(), { narrow: false, movable: false, preview: false, controls: true, framed: false })
const emit = defineEmits<{ menu: [] }>()

const busy = ref<'' | 'min' | 'max' | 'close'>('')
const downloads = useDownloadsStore()
const confirming = ref(false)
const notClosed = ref(false)
const closeBtn = ref<HTMLButtonElement | null>(null)
const keepRunningBtn = ref<HTMLButtonElement | null>(null)
// The same sentence the 409 returns, so the hover and the refusal agree.
const NO_WINDOW = 'Preview mode: the browser owns this window, so this control cannot act.'
// State-5 copy (#386), verbatim from audit/ux/window-close-states.md.  A
// frameless window is the only one carrying this strip, so the framed sentence
// is only reached by a shell that mounts it beside a system title bar.
const NOT_CLOSED_FRAMELESS = 'The window did not close. Try again.'
const NOT_CLOSED_FRAMED = 'The window did not close. Try again, or close it from the system title bar.'
//: A close that has not taken the window down by then is reported, not retried
//: silently: the request resolved and the page is still alive.
const CLOSE_WATCHDOG_MS = 1500
//: The alert clears itself so a stuck window does not keep a sentence forever.
const NOT_CLOSED_CLEAR_MS = 8000
let watchdog: number | undefined
let alertTimer: number | undefined

/**
 * Native chrome toggles maximise on a double-click of the titlebar; a strip
 * that cannot reads as broken in a way the look cannot compensate for.  A
 * double-click that starts on a control is that control's.
 */
function onDoubleClick(event: MouseEvent): void {
  if ((event.target as HTMLElement).closest('[data-no-drag]')) return
  void run('maximize')
}

/**
 * A frameless Close is the app's quit control, so it is as careful as quitting
 * from a menu: a job in flight is named and confirmed, never killed by a stray
 * click (#258).
 */
function requestClose(): void {
  // A guard belongs above every branch that changes state, not just above the
  // one that sends the request: without this a preview opens a dialog whose
  // confirm button then does nothing.
  if (!props.controls) return
  if (downloads.busy.value) {
    confirming.value = true
    // The dialog replaces the ✕ in the DOM, so focus has to be placed inside
    // it or it falls to the document and the next Tab starts at the page top.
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
  // One guard for all four callers — the three buttons, the close
  // confirmation and the double-click — so a control announced unavailable
  // never acts, and a refactor that moves a handler cannot lose the check.
  if (!props.controls) return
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
  } catch (error) {
    if (action === 'close') settleClose(false)
    else throw error
  } finally {
    if (action !== 'close') busy.value = ''
  }
}

onBeforeUnmount(() => {
  if (watchdog !== undefined) window.clearTimeout(watchdog)
  if (alertTimer !== undefined) window.clearTimeout(alertTimer)
})

/** A press on the strip asks the shell to start moving the window (GTK). */
function onPointerDown(event: PointerEvent): void {
  // No drag path, no drag: a press that starts a request nobody answers is a
  // window that twitches.  The backend says whether the move exists.
  if (!props.movable) return
  if (event.button !== 0) return
  if ((event.target as HTMLElement).closest('[data-no-drag]')) return
  void api.windowAction('drag', { x: event.screenX, y: event.screenY }).catch(() => {})
}
</script>

<template>
  <div
    class="titlebar"
    :class="{ narrow: props.narrow, movable: props.movable }"
    data-drag-region
    @dblclick="onDoubleClick"
    @pointerdown="onPointerDown"
  >
    <button
      v-if="props.narrow"
      type="button"
      class="menu-btn"
      data-no-drag
      aria-label="Open navigation"
      @click="emit('menu')"
    >☰</button>
    <RouterLink v-if="!props.narrow" class="titlebar-brand" to="/" aria-label="RomMArcade library" data-no-drag>
      <span class="brand-glyph"><AppIcon name="cart" :size="14" /></span>
      <span class="brand-text"><b>RomM</b><em>Arcade</em></span>
    </RouterLink>
    <div
      v-if="confirming"
      class="close-confirm"
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="close-confirm-text"
      @keydown.esc.stop.prevent="cancelClose"
    >
      <span id="close-confirm-text">A download is still running. Close anyway?</span>
      <button ref="keepRunningBtn" type="button" data-no-drag class="btn" @click="cancelClose">Keep running</button>
      <button type="button" data-no-drag class="btn primary" @click="confirmClose">Close anyway</button>
    </div>
    <span v-if="notClosed" class="close-alert" role="alert">{{ props.framed ? NOT_CLOSED_FRAMED : NOT_CLOSED_FRAMELESS }}</span>
    <span v-if="props.preview" class="preview-chip" title="Preview mode">Preview</span>
    <!-- Announced, not hovered: a title is a mouse affordance and is read
         unreliably; the control points here while it cannot act. -->
    <span v-if="!props.controls" id="no-window-note" class="sr-only">{{ NO_WINDOW }}</span>
    <div v-if="!confirming" class="window-controls" role="toolbar" aria-label="Window">
      <button
        type="button"
        data-no-drag
        :disabled="busy !== ''"
        :aria-disabled="props.controls ? undefined : 'true'"
        :aria-describedby="props.controls ? undefined : 'no-window-note'"
        :title="props.controls ? undefined : NO_WINDOW"
        aria-label="Minimize"
        @click="run('minimize')"
      >
        <span class="glyph-min" aria-hidden="true" />
      </button>
      <button
        type="button"
        data-no-drag
        :disabled="busy !== ''"
        :aria-disabled="props.controls ? undefined : 'true'"
        :aria-describedby="props.controls ? undefined : 'no-window-note'"
        :title="props.controls ? undefined : NO_WINDOW"
        aria-label="Maximize"
        @click="run('maximize')"
      >
        <span class="glyph-max" aria-hidden="true" />
      </button>
      <button
        ref="closeBtn"
        type="button"
        data-no-drag
        class="close"
        :disabled="busy !== ''"
        :aria-busy="busy === 'close' ? 'true' : undefined"
        :aria-disabled="props.controls ? undefined : 'true'"
        :aria-describedby="props.controls ? undefined : 'no-window-note'"
        :title="props.controls ? undefined : NO_WINDOW"
        aria-label="Close"
        @click="requestClose"
      >
        <span class="glyph-close" aria-hidden="true" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.titlebar {
  display: flex; align-items: center; gap: .75rem;
  height: 42px; padding: 0 .5rem 0 .75rem;
  border-bottom: 1px solid var(--line, #22303d);
  background: var(--panel, #0b1219);
  /* Chromium (the Windows host) drags from here; WebKitGTK ignores the
     property, which is why a press on the strip also asks the shell. */
  -webkit-app-region: drag;
  cursor: default;
  user-select: none;
}
.titlebar.narrow { height: 48px; }
.titlebar.movable { cursor: move; }
.titlebar :is(a, button) { -webkit-app-region: no-drag; }
.titlebar-brand { display: inline-flex; align-items: center; gap: .5rem; text-decoration: none; color: inherit; font-size: .8125rem; }
.menu-btn { width: 34px; height: 34px; border-radius: 6px; border: 1px solid var(--line, #22303d); background: transparent; color: inherit; cursor: pointer; }
.window-controls { margin-left: auto; display: flex; gap: 2px; }
.preview-chip {
  margin-left: auto; font-family: var(--mono, ui-monospace, monospace); font-size: .6875rem;
  letter-spacing: .08em; text-transform: uppercase; color: var(--muted, #93a7b8);
  border: 1px solid var(--line, #22303d); border-radius: 999px; padding: 2px 8px;
}
.preview-chip + .window-controls { margin-left: 0; }
.close-confirm {
  margin-left: auto; display: flex; align-items: center; gap: .5rem;
  font-size: .75rem; color: var(--muted, #93a7b8);
}
.close-confirm .btn { height: 28px; padding: 0 .75rem; font-size: .75rem; }
.close-alert {
  margin-left: auto; font-size: .75rem; color: var(--warn, #e8b93f);
}
.close-alert + .window-controls { margin-left: .25rem; }
.window-controls button {
  width: 42px; height: 34px; border: 0; border-radius: 10px; cursor: pointer;
  background: transparent; color: var(--muted, #93a7b8); display: grid; place-items: center;
}
.window-controls button:hover { color: inherit; background: rgb(244 248 252 / .07); }
.window-controls .close:hover { background: #c42b1c; color: #fff; }
.glyph-min, .glyph-max, .glyph-close { display: block; width: 10px; height: 10px; }
.glyph-min { border-top: 1.3px solid currentColor; height: 0; }
.glyph-max { border: 1.3px solid currentColor; border-radius: 2px; }
.glyph-close {
  background:
    linear-gradient(45deg, transparent 45%, currentColor 45%, currentColor 55%, transparent 55%),
    linear-gradient(-45deg, transparent 45%, currentColor 45%, currentColor 55%, transparent 55%);
}
</style>
