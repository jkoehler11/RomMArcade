<script setup lang="ts">
/**
 * The launch announcement: when a RomMArcade release is waiting, one modal at
 * load names it and shows the release notes, with the same install action and
 * progress the Updates tab keeps.  Dismissing it is the existing "Remind me
 * later" decision — the release stays listed under Updates, its badge keeps
 * counting it, and a later launch with a newer release announces that one.
 */
import { computed, ref, watch } from 'vue'
import Dialog from 'primevue/dialog'
import { useStatusStore } from '@/composables/useStatus'
import { useUpdatesStore } from '@/composables/useUpdates'
import UpdateCard from '@/components/settings/UpdateCard.vue'

/** Another dialog is on screen: open once it has gone. */
const props = defineProps<{ hold?: boolean }>()
const updates = useUpdatesStore()
const status = useStatusStore()
const info = computed(() => updates.info.value)
const latest = computed(() => info.value?.latest || '')
const title = computed(() => `RomMArcade ${latest.value}`.trim())

// Auto-open once per page load, the first time the snapshot says an update is
// available and was not dismissed.  Closing it — with the X, Escape or the
// Dismiss button — hides it for this session and records "Remind me later" so
// the next launch does not reopen the same release.
const opened = ref(false)
const closed = ref(false)
watch(
  () => Boolean(info.value?.available),
  (available) => {
    if (available && !info.value?.dismissed && !closed.value) opened.value = true
  },
  { immediate: true },
)

const visible = computed({
  get: () => opened.value
    && !props.hold
    && !closed.value
    && Boolean(info.value?.available)
    && !info.value?.dismissed
    && !status.kioskCabinet.value
    && !status.fatal.value,
  set: (value: boolean) => {
    if (!value) dismiss()
  },
})

function dismiss(): void {
  if (closed.value) return
  closed.value = true
  void updates.dismiss(true)
}
</script>

<template>
  <Dialog
    v-model:visible="visible"
    modal
    :draggable="false"
    :header="title"
    :style="{ width: 'min(680px, calc(100vw - 28px))' }"
    class="update-modal"
  >
    <div class="update-modal-body">
      <p v-if="info?.current" class="update-route">
        {{ info.current }} → {{ latest }}
        <span v-if="info.rebuild" class="chip warn">Newer build</span>
      </p>
      <p v-if="info?.state_note" class="hint">{{ info.state_note }}</p>
      <UpdateCard heading="RomMArcade" :remind="false" />
      <p v-if="updates.emulatorCount.value" class="hint">
        Also waiting under Updates:
        {{ updates.emulatorCount.value }} emulator update{{ updates.emulatorCount.value === 1 ? '' : 's' }}.
      </p>
    </div>
    <template #footer>
      <div class="update-modal-foot">
        <span class="hint">The update stays listed under Updates, with its progress.</span>
        <button class="btn ghost" type="button" @click="dismiss">Dismiss</button>
      </div>
    </template>
  </Dialog>
</template>

<style scoped>
.update-modal-body { display: grid; gap: 12px; }
.update-route {
  display: flex; align-items: center; gap: 10px; margin: 0;
  color: var(--muted); font-size: 13px; font-weight: 600;
}
.update-modal-body :deep(.update-card) {
  border: 0; padding: 0; background: transparent; box-shadow: none;
}
.update-modal-body :deep(.update-card .card-head) { display: none; }
.update-modal-body :deep(.update-notes) { max-height: 44vh; overflow: auto; }
.update-modal-foot { display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap; }
</style>
