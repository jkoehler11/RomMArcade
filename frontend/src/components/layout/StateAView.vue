<script setup lang="ts">
/**
 * State A — shell preview (`backend === 'absent'`, #461): a build that carries
 * no service.  Not a failure: plain glyph, no spinner, no retry; the only
 * actions are closing the window and copying the build stamp.
 */
import { computed, nextTick, onMounted } from 'vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import NoBackendFrame from './NoBackendFrame.vue'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { copyText } from '@/lib/clipboard'
import { tauriWindowAction } from '@/lib/tauri'
import {
  STATE_A_BODY,
  STATE_A_COPY,
  STATE_A_PRIMARY,
  STATE_A_TITLE,
  buildInfoPayload,
  previewMeta,
} from '@/lib/noBackendCopy'

const store = useStatusStore()
const toasts = useToasts()
const headingId = 'state-a-heading'
const info = computed(() => store.shellStatus.value)
const meta = computed(() => (info.value ? previewMeta(info.value) : ''))

onMounted(() => {
  void nextTick(() => document.getElementById(headingId)?.focus({ preventScroll: true }))
})

async function closeWindow(): Promise<void> {
  try {
    await tauriWindowAction('close')
  } catch {
    // Nothing to report on a screen whose only job is to draw the window.
  }
}

async function copyBuildInfo(): Promise<void> {
  if (!info.value) return
  if (await copyText(buildInfoPayload(info.value))) toasts.toast('Build info copied', 'good')
}
</script>

<template>
  <NoBackendFrame :labelled-by="headingId">
    <EmptyState
      :heading-id="headingId"
      glyph="grid"
      :title="STATE_A_TITLE"
      :body="STATE_A_BODY"
    >
      <p class="state-meta">{{ meta }}</p>
      <div class="row">
        <button class="btn primary" type="button" @click="closeWindow">{{ STATE_A_PRIMARY }}</button>
        <button class="btn ghost" type="button" @click="copyBuildInfo">{{ STATE_A_COPY }}</button>
      </div>
    </EmptyState>
  </NoBackendFrame>
</template>

<style scoped>
.state-meta {
  margin-top: -4px;
  font-family: var(--mono, ui-monospace, monospace);
  font-size: 11.5px;
  color: var(--muted-2, #6c8094);
}
</style>
