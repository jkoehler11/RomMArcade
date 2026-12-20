<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import Dialog from 'primevue/dialog'
import AppIcon from '../ui/AppIcon.vue'

const props = withDefaults(defineProps<{
  visible: boolean
  title?: string
  note?: string
  busy?: boolean
  closable?: boolean
  /** Seconds the field stays dead, read from the refusal's `retry_after`. */
  wait?: number
  /** The service's own refusal line, rendered verbatim: never recomposed here. */
  refusal?: string
  /** The wait this refusal asked for is over, so the field is live again. */
  available?: boolean
  /** The verb for the action this sheet commits; the unlock sheet is the default. */
  submitLabel?: string
  /** The same verb while the request runs, so it keeps its noun on busy. */
  busyLabel?: string
  /** Change this value to clear the field when the sheet advances a step. */
  resetKey?: string | number
}>(), {
  title: 'Enter the PIN',
  note: '',
  busy: false,
  closable: true,
  wait: 0,
  refusal: '',
  available: false,
  submitLabel: 'Unlock',
  busyLabel: 'Unlocking…',
  resetKey: '',
})

const emit = defineEmits<{
  'update:visible': [visible: boolean]
  submit: [pin: string]
  'clear-refusal': []
}>()

const pin = ref('')

const KEYS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', 'clear', '0', 'back']

// A lockout is the one state where the sheet must refuse input it can see:
// the keypad is disabled and the submit says how long, because the next press
// is what re-arms the wait.
const locked = computed(() => props.wait > 0)
const submitText = computed(() => (props.busy ? props.busyLabel : props.submitLabel))
/**
 * The countdown as a person reads it (#354): seconds under a minute, `m:ss`
 * past it, so 327 becomes `5:27` and 1800 becomes `30:00`.  One formatter:
 * the accessible name is built from this same visible string rather than
 * composing a second figure from the raw seconds.
 */
function waitLabel(seconds: number): string {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  if (total < 60) return `${total}s`
  const minutes = Math.floor(total / 60)
  const rest = total % 60
  return `${minutes}:${String(rest).padStart(2, '0')}`
}
// The accessible name has to contain the visible label (2.5.3) and carries
// exactly one figure: the visible countdown plus words, never a second
// composition of the wait (#354).
const submitName = computed(() => {
  if (!locked.value) return undefined
  return `${waitLabel(props.wait)}, try again when the countdown ends`
})

watch(() => props.visible, (open) => {
  if (open) pin.value = ''
})
// A refused attempt clears the field: leaving four wrong digits on screen
// ignores the next key and lets a second press burn another try. The refusal
// is reset by each caller when the next request starts, so a repeated sentence
// still arrives as a new state once busy ends.
watch(
  () => [props.refusal, props.busy] as const,
  ([refusal, busy]) => {
    if (refusal && !busy) pin.value = ''
  },
)
// Advance to another step of the flow (for example Change PIN's second sheet)
// starts with an empty field instead of carrying the previous PIN over.
watch(() => props.resetKey, () => {
  pin.value = ''
})

function dismissRefusal(): void {
  // Only the live field may drop the sentence: during a wait it is the only
  // explanation of the disabled keypad and countdown (#513).
  if (props.refusal && props.wait === 0) emit('clear-refusal')
}

function press(key: string): void {
  if (props.busy || locked.value) return
  dismissRefusal()
  if (key === 'clear') pin.value = ''
  else if (key === 'back') pin.value = pin.value.slice(0, -1)
  else if (pin.value.length < 4) pin.value += key
}

function submit(): void {
  if (pin.value.length === 4 && !props.busy && !locked.value) emit('submit', pin.value)
}

function onDigit(event: KeyboardEvent): void {
  if (props.busy || locked.value) return
  if (/^\d$/.test(event.key) && pin.value.length < 4) {
    dismissRefusal()
    event.preventDefault()
    pin.value += event.key
  } else if (event.key === 'Backspace') {
    dismissRefusal()
    event.preventDefault()
    pin.value = pin.value.slice(0, -1)
  } else if (event.key === 'Enter') {
    // Enter is the sheet's submit only when the sheet itself has focus. On a
    // button it is that button's key: swallowing it here made Enter do nothing
    // on Cancel and on every digit (#351).
    if (event.target !== event.currentTarget) return
    event.preventDefault()
    submit()
  }
}
</script>

<template>
  <Dialog
    :visible="visible"
    modal
    class="pin-dialog"
    aria-labelledby="pin-sheet-title"
    :style="{ width: 'min(380px, calc(100vw - 28px))' }"
    :draggable="false"
    :closable="closable"
    @update:visible="closable && emit('update:visible', $event)"
  >
    <!-- The header slot is owned here so the refusal line can sit above the
         scrolling content box (#359) and so aria-labelledby points at an
         element this component renders: PrimeVue's default title id vanishes
         the moment a header slot replaces its title span. -->
    <template #header>
      <div class="pin-head">
        <span id="pin-sheet-title" class="pin-sheet-title">{{ title }}</span>
        <!-- One line, always true of the field. While the wait runs it is the
             service's sentence, verbatim, because it is composed where the
             numbers are and a second copy would be the first to drift. Once
             the wait is over it states the field instead: the alarm is gone,
             and a silent return to a live keypad is the same defect wearing
             calm. Above the content box, so the digits are not pushed past
             the fold by a sentence about the countdown (#359). -->
        <p v-if="refusal && available" class="available" role="status">You can try again.</p>
        <p v-else-if="refusal" class="refusal" role="alert">{{ refusal }}</p>
      </div>
    </template>
    <!-- The dialog opens with focus here, so a PIN can be typed at once. On the
         close button, digits went nowhere and Enter cancelled. -->
    <div class="pin-sheet" tabindex="0" autofocus @keydown="onDigit">
      <p v-if="note" class="note">{{ note }}</p>
      <div class="pin-display" aria-hidden="true">
        <span v-for="n in 4" :key="n" class="pin-dot" aria-hidden="true" :class="{ on: pin.length >= n }" />
      </div>
      <!-- The dots are a picture of the count; this live region is the count
           itself for a screen reader. While the header speaks a refusal or
           "you can try again", its text is empty so one event has one voice. -->
      <p class="sr-only" role="status" aria-live="polite">{{ refusal ? '' : `${pin.length} of 4 digits entered` }}</p>
      <div class="pin-pad">
        <button
          v-for="key in KEYS"
          :key="key"
          class="pin-key"
          type="button"
          :disabled="busy || locked"
          :aria-label="key === 'back' ? 'Delete' : key === 'clear' ? 'Clear' : key"
          @click="press(key)"
        >
          <AppIcon v-if="key === 'back'" name="backspace" :size="16" />
          <span v-else-if="key === 'clear'">C</span>
          <span v-else>{{ key }}</span>
        </button>
      </div>
    </div>
    <!-- The action row is the dialog's footer, outside the scrolling content:
         at 720p the sheet overflowed by 40 px and the countdown button was the
         element below the fold, on a screen with no way to scroll to it (#353).
         A primary action inside a scroll box clips again the first time a line
         of copy is added. -->
    <template #footer>
      <div class="row end">
        <button v-if="closable" class="btn ghost" type="button" @click="emit('update:visible', false)">Cancel</button>
        <button
          class="btn primary"
          type="button"
          :disabled="pin.length !== 4 || busy || locked"
          :aria-label="submitName"
          @click="submit"
        >
          <span v-if="busy" class="spinner" />
          <!-- While the wait runs the button is refusing input, so its glyph is
               a timer (`clock`), not the success `check` (#409).  Swapping keeps
               the icon slot occupied, so the button width does not jump when
               the lock engages or ends. -->
          <AppIcon v-else-if="locked" name="clock" />
          <AppIcon v-else name="check" />
          <!-- The readout is its own span so it can hold its width while the
               button text stays Cancel's size: `30s` is three glyphs and `9s`
               is two, and a label that re-narrows every second is a blink at
               three metres. -->
          <span v-if="locked" class="wait-readout">{{ waitLabel(wait) }}</span>
          <span v-else>{{ submitText }}</span>
        </button>
      </div>
    </template>
  </Dialog>
</template>

<style scoped>
.pin-head { display: flex; flex-direction: column; gap: 6px; min-width: 0; text-align: left; }
.pin-sheet-title { font-weight: 800; letter-spacing: -.02em; font-size: 16px; }
.pin-sheet { display: grid; gap: 14px; outline: none; }
.pin-pad { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
/* The D-pad needs a target it can hit and the eye needs to read the digit at
   three metres (#279): 72 px under the cabinet's density, 52 px on a desk. */
[data-density="ten-foot"] .pin-key { height: 72px; font-size: 26px; }
/* #353, second half: the footer move rescued the action row and left the keypad
   scrolling.  At 720p the refusal line pushes row four (Clear / 0 / Backspace)
   past the content box.  Measured 46 px short, so this recovers 52: 12 px off
   each of four key rows and 4 px off the gaps.  60 px stays above the 56 px
   legibility floor the small sizes are held to. */
@media (max-height: 820px) {
  [data-density="ten-foot"] .pin-key { height: 60px; }
  [data-density="ten-foot"] .pin-sheet { gap: 10px; }
}
/* #359: at 1024x600 the keypad still overflowed its content box by 94 px.
   With the refusal line above the content box the sheet needs the last 40 px
   from the short-height ladder: the 56 px legibility floor stays the floor
   (keys 60 -> 56, gaps 10 -> 8, keypad gap 8 -> 6 under 700 px). */
@media (max-height: 700px) {
  [data-density="ten-foot"] .pin-key { height: 56px; }
  [data-density="ten-foot"] .pin-sheet { gap: 8px; }
  [data-density="ten-foot"] .pin-pad { gap: 6px; }
}
/* The countdown is the only visible representation of the remaining time and
   the thing a person presses against, so it is not the smallest type on the
   cabinet: 15 px is a desk size. 20 px for the actions, 22 px for the readout. */
[data-density="ten-foot"] .pin-sheet .btn { font-size: 20px; }
/* The width is the load-bearing part and `5ch` is the value: measured live,
   `3ch` holds `9s` against `30s` but the ladder climbs to 30 minutes
   (`BACKOFF_SECONDS` ends at 1800). `5ch` is 76.5 px at this weight and still
   holds the top of the ladder in `m:ss` (`30:00`, five glyphs since #354), so
   the button is one size from the first wait to the clamp.
   `tabular-nums` is declared and inert in Inter (measured: `111s` and `888s`
   are identical with it forced to `normal`); it is kept because the fallback
   face on another machine may differ, and credited with nothing. */
.wait-readout { display: inline-block; min-width: 5ch; text-align: center; font-variant-numeric: tabular-nums; }
[data-density="ten-foot"] .wait-readout { font-size: 22px; font-weight: 700; }
.pin-key { display: inline-flex; align-items: center; justify-content: center; height: 52px; border: 1px solid var(--line); border-radius: 12px; background: var(--panel-2); color: var(--text); font-size: 20px; font-weight: 700; cursor: pointer; }
.pin-key:hover { border-color: var(--cyan); color: var(--cyan); }
.pin-key:disabled { opacity: .45; cursor: not-allowed; border-color: var(--line); color: var(--text); }
.refusal { margin: 0; color: var(--red); font-size: 14px; }
.sr-only {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0;
}
/* The one line a person has to read to stop pressing keys: at three metres it
   was 14 px beside 26 px digits, smaller than the note it contradicts. */
.available { margin: 0; color: var(--muted); font-size: 14px; }
[data-density="ten-foot"] .refusal,
[data-density="ten-foot"] .available { font-size: 21px; line-height: 1.4; }
/* #359 fix-forward: at 1024x600 the two-line 30-minute refusal in the header
   left the keypad 27.8 px over the content box.  At <=700 px the ten-foot
   refusal line drops to 18 px / 1.3 (-12 px over two lines; still body size at
   ten feet), and main.css trims the dialog header/content vertical padding for
   another 24 px.  The 56 px keys stay the floor. */
@media (max-height: 700px) {
  [data-density="ten-foot"] .refusal,
  [data-density="ten-foot"] .available { font-size: 18px; line-height: 1.3; }
}
</style>
