<script setup lang="ts">
import { computed } from 'vue'
import type { Rom } from '@/api/types'
import { useRomActions } from '@/composables/useRomActions'
import { installLabel } from '@/lib/format'
import { gameState } from '@/lib/rom'
import AppIcon from '../ui/AppIcon.vue'

const props = withDefaults(defineProps<{ rom: Rom; showPlay?: boolean }>(), { showPlay: true })
const actions = useRomActions()

const state = computed(() => gameState(props.rom))
const busy = computed(() => actions.isBusy(props.rom.id))
const visible = computed(() => {
  if (!props.showPlay) return false
  if (state.value.installing) return true
  if (state.value.installed && !state.value.canPlay) return false
  return true
})

const title = computed(() => {
  if (state.value.installed) return 'Play'
  return state.value.canPlay ? 'Install and play' : 'Install game'
})

const aria = computed(() =>
  state.value.installed ? `Play ${props.rom.name}` : `Install ${props.rom.name}`,
)

function press(event: Event): void {
  event.stopPropagation()
  event.preventDefault()
  if (state.value.installing || busy.value) return
  if (state.value.installed) void actions.playRom(props.rom.id)
  else void actions.installRom(props.rom, { play: state.value.canPlay })
}
</script>

<template>
  <button
    v-if="visible"
    class="card-play"
    :class="{ installing: state.installing, syncing: busy }"
    :disabled="state.installing || busy"
    :title="state.installing ? installLabel(state.job) : busy ? 'Syncing saves…' : title"
    :aria-label="state.installing ? `${installLabel(state.job)}: ${rom.name}` : aria"
    @click="press"
  >
    <span v-if="state.installing || busy" class="spinner" aria-hidden="true" />
    <AppIcon v-else name="play" :size="17" />
  </button>
</template>
