<script setup lang="ts">
/**
 * The permission a game needs before Play can hand it to its emulator.
 * File access and an emulator's own folder are fixed by one button (plus a
 * system page or folder picker), so the button lives in a modal the player
 * sees the moment Play asks for it, not in a banner they can scroll past.
 */
import { computed } from 'vue'
import Dialog from 'primevue/dialog'

const props = defineProps<{
  visible: boolean
  title: string
  message: string
  primaryLabel: string
  busyLabel?: string
  secondaryLabel?: string
  busy?: boolean
}>()
const emit = defineEmits<{
  'update:visible': [visible: boolean]
  primary: []
  secondary: []
}>()

const shown = computed({
  get: () => props.visible,
  set: (value: boolean) => emit('update:visible', value),
})
</script>

<template>
  <Dialog
    v-model:visible="shown"
    modal
    :draggable="false"
    :header="title"
    :style="{ width: 'min(460px, calc(100vw - 28px))' }"
    class="play-permission-dialog"
  >
    <div class="pp-body" data-testid="play-permission-body">
      <p class="pp-message">{{ message }}</p>
    </div>
    <template #footer>
      <div class="pp-foot">
        <button
          v-if="secondaryLabel"
          class="btn ghost"
          type="button"
          :disabled="busy"
          @click="emit('secondary')"
        >
          {{ secondaryLabel }}
        </button>
        <button
          class="btn primary"
          type="button"
          :disabled="busy"
          @click="emit('primary')"
        >
          <span v-if="busy" class="spinner" />
          {{ busy ? (busyLabel || primaryLabel) : primaryLabel }}
        </button>
      </div>
    </template>
  </Dialog>
</template>

<style scoped>
.pp-body { padding: 2px 0 4px; }
.pp-message { margin: 0; color: var(--muted); font-size: 14px; line-height: 1.55; }
.pp-foot { display: flex; justify-content: flex-end; gap: 10px; flex-wrap: wrap; }
</style>
