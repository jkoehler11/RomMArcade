<script setup lang="ts">
/**
 * State B — the app's own server did not start (`backend_error`, #461).  There
 * is no Open log button: the shell has no reveal command, so the reason lives
 * in Details and the copy payload.
 */
import { computed, nextTick, onMounted, ref } from 'vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import NoBackendFrame from './NoBackendFrame.vue'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { copyText } from '@/lib/clipboard'
import {
  STATE_B_BODY,
  STATE_B_COPY,
  STATE_B_PRIMARY,
  STATE_B_TITLE,
  STATE_B_TRYING,
  detailsLines,
  detailsPayload,
} from '@/lib/noBackendCopy'

const store = useStatusStore()
const toasts = useToasts()
const headingId = 'state-b-heading'
const info = computed(() => store.shellStatus.value)
const pending = ref(false)
const rejection = ref('')
const detail = computed(() => detailsLines(info.value, rejection.value).join('\n'))

onMounted(() => {
  void nextTick(() => document.getElementById(headingId)?.focus({ preventScroll: true }))
})

async function tryAgain(): Promise<void> {
  // Synchronous flip before any await: the button keeps focus through the
  // wait (aria-disabled, never the native disabled attribute), so a double
  // click or a key-up landing before the first repaint must not start a
  // second backend_retry().
  if (pending.value) return
  pending.value = true
  rejection.value = ''
  try {
    await store.retryBackend()
    // The store applies the answer: another backend_error replaces Details in
    // place, and a clean one boots the app.
  } catch (error) {
    rejection.value = error instanceof Error ? error.message : String(error)
  } finally {
    pending.value = false
  }
}

async function copyDetails(): Promise<void> {
  if (!info.value) return
  if (await copyText(detailsPayload(info.value))) toasts.toast('Details copied', 'good')
}
</script>

<template>
  <NoBackendFrame :labelled-by="headingId">
    <EmptyState
      :heading-id="headingId"
      glyph="alert"
      tone="bad"
      body-role="alert"
      :title="STATE_B_TITLE"
      :body="STATE_B_BODY"
      :detail="detail"
    >
      <div class="row">
        <button
          class="btn primary retry-primary"
          type="button"
          :class="{ installing: pending }"
          :aria-disabled="pending ? 'true' : undefined"
          @click="tryAgain"
        >{{ pending ? STATE_B_TRYING : STATE_B_PRIMARY }}</button>
        <button class="btn ghost" type="button" @click="copyDetails">{{ STATE_B_COPY }}</button>
      </div>
    </EmptyState>
  </NoBackendFrame>
</template>

<style scoped>
/* Fixed width so the resting and pending labels share one box: 16ch holds
   "Trying again…" (15.3ch measured in DejaVu Sans, the wider fallback) and
   the row does not jump at click or at resolve.  State B's primary only. */
.retry-primary { min-width: 16ch; }
</style>
