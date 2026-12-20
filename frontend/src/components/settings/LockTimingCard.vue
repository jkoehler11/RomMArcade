<script setup lang="ts">
/**
 * #291: the lock timing fields were enforced and unreachable.  Two stored
 * numbers, one save for the pair, and the server's value always the one the
 * field settles on: `PUT /api/config` clamps silently (`unlock_minutes` to
 * 1-240, `idle_seconds` to 0-3600), so a typed 500 that came back as 240 must
 * read 240 and not what was typed.  Whole numbers only, refused inline with no
 * PUT at all: a JSON 7.5 lands as 7 and a string "7.5" is dropped under a 200,
 * so the client is the only guard.
 *
 * The state comes from `GET /api/kiosk` rather than the status cache, so the
 * loading state is a real pending query: until it answers the fields are
 * disabled and empty of defaults (a prefilled 10/120 saved over a real 240 is
 * a config write nobody asked for).
 *
 * Busy is `aria-disabled` + `aria-busy` and a re-entry guard, never native
 * `disabled`: disabling the node that holds focus drops focus to `<body>` in
 * WebKit and it does not come back when the write settles.
 */
import { computed, ref, watch } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { ApiError, api } from '@/api/client'
import { keys } from '@/api/keys'
import type { ConfigSaveResponse, KioskAnswer } from '@/api/types'
import { useFormDraft } from '@/composables/useFormDraft'
import { usePinWait } from '@/composables/usePinWait'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { leaveMessage } from '@/lib/handoff'
import AppIcon from '../ui/AppIcon.vue'
import PinDialog from './PinDialog.vue'

/** The one shape the card reads, made from either route at the wire boundary. */
interface LockTimingState {
  enabled: boolean
  idle_seconds: number
  unlock_minutes: number
  authorized: boolean
}

/** `GET /api/kiosk` puts the session fact at the top level. */
function stateFromKiosk(answer: KioskAnswer): LockTimingState {
  return {
    enabled: Boolean(answer.lock.enabled),
    idle_seconds: Number(answer.lock.idle_seconds),
    unlock_minutes: Number(answer.lock.unlock_minutes),
    authorized: Boolean(answer.authorized),
  }
}

/** `PUT /api/config` mirrors `/api/status` and nests `authorized` in `lock`. */
function stateFromSave(response: ConfigSaveResponse): LockTimingState {
  return {
    enabled: Boolean(response.lock.enabled),
    idle_seconds: Number(response.lock.idle_seconds),
    unlock_minutes: Number(response.lock.unlock_minutes),
    authorized: Boolean(response.lock.authorized),
  }
}

const LAPSE_POLL_MS = 10_000
const LOCKED_SENTENCE = 'Big Picture is locked. Enter the PIN to change these settings.'

const status = useStatusStore()
const toasts = useToasts()
const queryClient = useQueryClient()

const kioskQuery = useQuery({
  queryKey: keys.kiosk,
  queryFn: async () => stateFromKiosk(await api.kiosk()),
  staleTime: 10_000,
  // The unlock runs out on the server, and nothing else here would notice
  // (#500).  Asking does not extend it.
  refetchInterval: (query) => {
    const held = query.state.data
    return held?.enabled && held.authorized ? LAPSE_POLL_MS : false
  },
})

const lock = computed<LockTimingState | undefined>(() => kioskQuery.data.value)
const loaded = computed(() => Boolean(lock.value))
const locked = computed(() => Boolean(lock.value?.enabled) && lock.value?.authorized === false)
const unreadable = computed(() => !loaded.value && (kioskQuery.isError.value || kioskQuery.isSuccess.value))

const draft = useFormDraft<{ idle: string; unlock: string }>(() => ({
  idle: lock.value ? String(lock.value.idle_seconds) : '',
  unlock: lock.value ? String(lock.value.unlock_minutes) : '',
}))
// A clean form follows the server answer (first load, a save, a refetch); a
// dirty one keeps what was typed so a background answer cannot overwrite it.
watch(lock, () => draft.onActivate())

const idle = computed({
  get: () => draft.values.value.idle,
  set: (value: string) => { draft.values.value.idle = value },
})
const unlock = computed({
  get: () => draft.values.value.unlock,
  set: (value: string) => { draft.values.value.unlock = value },
})
const idleShown = computed(() => (loaded.value ? idle.value : '—'))
const unlockShown = computed(() => (loaded.value ? unlock.value : '—'))

const refusal = ref<{ field: 'idle' | 'unlock' | 'save'; message: string } | null>(null)
const saving = ref(false)
const canSave = computed(() => loaded.value && !locked.value && draft.dirty.value)

// 0 is "off", not "instant": `touch()` returns early at `<= 0`, so an
// untouched cabinet never relocks.  Named only while the draft is 0.
const idleHelp = computed(() => {
  const base = 'The PIN is asked for again when you do.'
  const off = '0 turns the timer off; an untouched cabinet stays unlocked.'
  return idle.value.trim() === '0' ? `${base} ${off}` : base
})
// The save revokes the live token when the window shrinks, so say so on the
// draft that would do it rather than surprising the operator with a lockout.
const unlockHelp = computed(() => {
  const base = 'After this, changing anything needs the PIN again. Nothing you changed is lost.'
  const savedMinutes = Number(lock.value?.unlock_minutes)
  const draftMinutes = Number(unlock.value.trim())
  if (!locked.value && Number.isInteger(draftMinutes) && draftMinutes < savedMinutes) {
    return `${base} Saving this ends your current unlock now.`
  }
  return base
})

watch([idle, unlock], () => {
  if (refusal.value && refusal.value.field !== 'save') refusal.value = null
})

function wholeNumber(text: string): boolean {
  return /^\d+$/.test(text.trim())
}

async function save(): Promise<void> {
  // Re-entry is refused here, not by disabling the focused node: the inputs
  // and Save stay enabled while the PUT is in flight (D1).
  if (!canSave.value || saving.value || !lock.value) return
  refusal.value = null
  const idleText = idle.value.trim()
  const unlockText = unlock.value.trim()
  if (!wholeNumber(idleText)) {
    refusal.value = {
      field: 'idle',
      message: `Whole numbers only. The cabinet is still set to ${lock.value.idle_seconds} seconds.`,
    }
    return
  }
  if (!wholeNumber(unlockText)) {
    refusal.value = {
      field: 'unlock',
      message: `Whole numbers only. An unlock still lasts ${lock.value.unlock_minutes} minutes.`,
    }
    return
  }
  saving.value = true
  try {
    const response = await api.saveConfig({
      lock: { idle_seconds: Number(idleText), unlock_minutes: Number(unlockText) },
    })
    // The write's own answer is the card's state: a lowering save has already
    // revoked this token, and the response is the only thing that knows.
    queryClient.setQueryData(keys.kiosk, stateFromSave(response))
    draft.reseed()
    refusal.value = null
    await status.refreshStatus()
    // A lowered window ends this unlock, and the cabinet replaces this page.
    if (status.kioskCabinet?.value) leaveMessage('Cabinet timing saved')
    else toasts.toast('Cabinet timing saved', 'good')
  } catch (error) {
    if (error instanceof ApiError && error.status === 403 && error.kiosk) {
      // The write gate refused: the operator window lapsed while the form was
      // dirty.  A refusal carries no lock object, so the 403 itself is the
      // fact; paint the locked card from it and keep the typed draft (no
      // reseed, no server prose under the card's own sentence).  After the
      // PIN the form returns as typed with Save live again.
      if (lock.value) queryClient.setQueryData(keys.kiosk, { ...lock.value, authorized: false })
      refusal.value = null
    } else {
      refusal.value = {
        field: 'save',
        message: error instanceof Error ? error.message : String(error),
      }
      // Echo the server's stored values: a refused draft is not what is on disk.
      try {
        await queryClient.invalidateQueries({ queryKey: keys.kiosk })
      } catch {
        /* keep the last known state */
      }
      draft.reseed()
    }
  } finally {
    saving.value = false
  }
}

const pinOpen = ref(false)
const pinBusy = ref(false)
const pinRefusal = ref('')
const {
  seconds: pinWaitSeconds,
  expired: pinWaitExpired,
  engageFrom: engagePinWait,
  clear: clearPinWait,
} = usePinWait()

function openPin(): void {
  pinOpen.value = true
}

function clearPinRefusal(): void {
  if (pinWaitSeconds.value > 0) return
  pinRefusal.value = ''
  clearPinWait()
}

async function submitPin(pin: string): Promise<void> {
  pinBusy.value = true
  pinRefusal.value = ''
  try {
    await api.kioskUnlock(pin)
    clearPinWait()
    pinRefusal.value = ''
    pinOpen.value = false
    refusal.value = null
    await status.refreshStatus()
    await queryClient.invalidateQueries({ queryKey: keys.kiosk })
  } catch (error) {
    pinRefusal.value = error instanceof Error ? error.message : String(error)
    engagePinWait(error)
  } finally {
    pinBusy.value = false
  }
}
</script>

<template>
  <div class="card timing-card" style="margin-top:16px">
    <div class="card-head">
      <div class="grow">
        <h3>Cabinet timing</h3>
        <p class="sub">How long an operator unlock lasts, and how long an untouched cabinet sits before it goes back to the shelf.</p>
      </div>
    </div>

    <p v-if="unreadable" class="note">The cabinet timing could not be read.</p>
    <p v-if="locked" class="note">{{ LOCKED_SENTENCE }}</p>

    <div class="timing-rows">
      <div class="field">
        <label for="lockIdleSeconds">Return to the shelf after</label>
        <div class="timing-entry">
          <input
            id="lockIdleSeconds"
            class="input"
            type="text"
            inputmode="numeric"
            autocomplete="off"
            spellcheck="false"
            :value="idleShown"
            :disabled="!loaded"
            :readonly="locked"
            :aria-busy="saving ? 'true' : undefined"
            aria-describedby="lockIdleHint"
            :aria-invalid="refusal?.field === 'idle' || undefined"
            @input="idle = ($event.target as HTMLInputElement).value"
            @keydown.enter.prevent="save"
          >
          <span class="timing-unit">seconds</span>
        </div>
        <div id="lockIdleHint" class="hint">{{ idleHelp }}</div>
        <p v-if="refusal?.field === 'idle'" class="hint bad" role="alert">{{ refusal.message }}</p>
      </div>

      <div class="field">
        <label for="lockUnlockMinutes">Operator unlock lasts</label>
        <div class="timing-entry">
          <input
            id="lockUnlockMinutes"
            class="input"
            type="text"
            inputmode="numeric"
            autocomplete="off"
            spellcheck="false"
            :value="unlockShown"
            :disabled="!loaded"
            :readonly="locked"
            :aria-busy="saving ? 'true' : undefined"
            aria-describedby="lockUnlockHint"
            :aria-invalid="refusal?.field === 'unlock' || undefined"
            @input="unlock = ($event.target as HTMLInputElement).value"
            @keydown.enter.prevent="save"
          >
          <span class="timing-unit">minutes</span>
        </div>
        <div id="lockUnlockHint" class="hint">{{ unlockHelp }}</div>
        <p v-if="refusal?.field === 'unlock'" class="hint bad" role="alert">{{ refusal.message }}</p>
      </div>
    </div>

    <p v-if="refusal?.field === 'save'" class="hint bad timing-refusal" role="alert">{{ refusal.message }}</p>

    <div class="row" style="margin-top:14px;gap:10px;flex-wrap:wrap">
      <button v-if="unreadable" class="btn" type="button" @click="kioskQuery.refetch()">
        <AppIcon name="refresh" /> Retry
      </button>
      <button v-else-if="locked" class="btn primary" type="button" @click="openPin">
        <AppIcon name="pin" /> Enter PIN to change
      </button>
      <button
        v-else
        class="btn primary timing-save"
        :class="{ installing: saving }"
        type="button"
        :aria-disabled="!canSave || saving ? 'true' : undefined"
        :aria-busy="saving ? 'true' : undefined"
        @click="save"
      >
        <span v-if="saving" class="spinner" aria-hidden="true" />
        {{ saving ? 'Saving…' : 'Save' }}
      </button>
    </div>

    <PinDialog
      v-model:visible="pinOpen"
      title="Enter the PIN"
      note="The PIN unlocks this cabinet for the operator window."
      :busy="pinBusy"
      :wait="pinWaitSeconds"
      :refusal="pinRefusal"
      :available="pinWaitExpired"
      @clear-refusal="clearPinRefusal"
      @submit="submitPin"
    />
  </div>
</template>

<style scoped>
.timing-rows { display: grid; gap: 16px; }
.timing-entry { position: relative; display: flex; align-items: center; }
.timing-entry .input { padding-right: 84px; }
.timing-entry .timing-unit {
  position: absolute;
  right: 12px;
  color: var(--muted-2);
  font-size: 12.5px;
  pointer-events: none;
}
.timing-entry .input:read-only { color: var(--muted); }
.timing-refusal { margin: 14px 0 0; }
/* Save and Saving… share one box: 167 px is the board's measured width for
   both labels at this font weight, so the button does not jump when the PUT
   starts or settles.  Busy looks busy (`.installing` keeps it opaque); a clean
   form's Save still looks disabled without being a native `disabled` node. */
.timing-save { min-width: 167px; }
.timing-save:not(.installing)[aria-disabled="true"] { opacity: .45; cursor: not-allowed; }
</style>
