<script setup lang="ts">
import { computed } from 'vue'
import type { Rom } from '@/api/types'
import { installLabel } from '@/lib/format'

const props = defineProps<{ rom: Rom }>()
const state = computed(() => ({
  installed: Boolean(props.rom.installed),
  job: props.rom.install_job ?? null,
  installing: Boolean(props.rom.install_job),
}))
</script>

<template>
  <div class="badges">
    <span v-if="state.installed" class="badge local">Local</span>
    <span v-if="state.installing" class="badge cloud">{{ installLabel(state.job) }}</span>
    <span v-if="rom.has_multiple_files" class="badge muted">Multi</span>
    <span v-if="Number(rom.version_count) > 1" class="badge muted">{{ rom.version_count }} versions</span>
    <span
      v-if="!state.installed && !state.installing && rom.mapping && !rom.mapping.exists"
      class="badge"
      :class="rom.mapping.path ? 'muted' : 'warn'"
      :title="rom.mapping.path ? 'This folder is created on the first install' : 'No game folder is mapped'"
    >
      {{ rom.mapping.path ? 'Creates folder' : 'No folder' }}
    </span>
  </div>
</template>
