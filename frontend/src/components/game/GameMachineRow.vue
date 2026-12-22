<script setup lang="ts">
import { computed, toRef } from 'vue'
import type { LinkedArcade, RomDetail } from '@/api/types'
import { isMoving, useMachine } from '@/composables/useMachine'
import AppIcon from '@/components/ui/AppIcon.vue'

const props = defineProps<{ arcade: LinkedArcade; rom: RomDetail }>()
const machine = useMachine(toRef(props, 'arcade'))

const installed = computed(() => (machine.state.value?.installs || []).some((entry) => entry.rom_id === props.rom.id))
const job = computed(() => (machine.state.value?.downloads || []).find((entry) => entry.rom_id === props.rom.id && isMoving(entry)))
const line = computed(() => {
  if (machine.status.value === 'checking') return 'Checking…'
  if (!machine.online.value) return machine.linkAgain.value ? 'Scan its code again to manage it' : 'Offline'
  if (job.value) return `Downloading · ${Math.round(Number(job.value.progress || 0) * 100)}%`
  return installed.value ? 'Installed' : 'Not installed'
})
</script>

<template>
  <div class="machine-row" :data-machine="arcade.id">
    <RouterLink class="who" :to="`/arcade/${encodeURIComponent(arcade.id)}`">
      <b>{{ arcade.name }}</b>
      <span :title="machine.problem.value || undefined">{{ line }}</span>
    </RouterLink>
    <button v-if="job" class="btn small ghost" type="button" :disabled="Boolean(machine.busy.value)" @click="machine.cancel(job)">Cancel</button>
    <button
      v-else-if="!installed"
      class="btn small"
      type="button"
      data-test="install-there"
      :disabled="!machine.online.value || Boolean(machine.busy.value)"
      :aria-label="`Install on ${arcade.name}`"
      @click="machine.install(rom)"
    >
      <span v-if="machine.busy.value" class="spinner" /><AppIcon v-else name="download" /> Install
    </button>
  </div>
</template>

<style scoped>
.machine-row { display: flex; align-items: center; gap: 12px; }
.who { flex: 1; min-width: 0; display: grid; color: inherit; text-decoration: none; }
.who b { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.who span { color: var(--muted); font-size: 13px; }
</style>
