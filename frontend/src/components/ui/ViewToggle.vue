<script setup lang="ts">
import type { ViewMode } from '@/lib/storage'
import AppIcon from './AppIcon.vue'

defineProps<{ modelValue: ViewMode }>()
const emit = defineEmits<{ 'update:modelValue': [mode: ViewMode] }>()
</script>

<template>
  <div class="view-toggle" role="group" aria-label="Layout">
    <button
      class="view-toggle-btn"
      :class="{ on: modelValue === 'grid' }"
      type="button"
      title="Cover art"
      aria-label="Cover art"
      @click="emit('update:modelValue', 'grid')"
    >
      <AppIcon name="grid" :size="16" />
    </button>
    <button
      class="view-toggle-btn"
      :class="{ on: modelValue === 'list' }"
      type="button"
      title="Compact list"
      aria-label="Compact list"
      @click="emit('update:modelValue', 'list')"
    >
      <AppIcon name="list" :size="16" />
    </button>
  </div>
</template>
