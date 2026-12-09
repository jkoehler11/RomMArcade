<script setup lang="ts">
import { useUpdatesStore } from '@/composables/useUpdates'
import AppIcon from '../ui/AppIcon.vue'

const updates = useUpdatesStore()

function open(): void {
  updates.open.value = true
  void updates.loadEmulatorUpdates(false)
}
</script>

<template>
  <button
    class="update-pill"
    :class="updates.classes.value"
    type="button"
    :title="updates.title.value"
    :aria-label="updates.title.value"
    :disabled="updates.checking.value"
    @click="open"
  >
    <span v-if="!updates.glyph.value" class="spinner" aria-hidden="true" />
    <AppIcon v-else :name="updates.glyph.value" :size="15" />
    <span class="label">{{ updates.label.value }}</span>
  </button>
</template>
