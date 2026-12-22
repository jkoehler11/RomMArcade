<script setup lang="ts">
/** The linked machines on a phone's game page: install this game on one. */
import { computed } from 'vue'
import type { RomDetail } from '@/api/types'
import { useArcades } from '@/composables/useArcades'
import GameMachineRow from '@/components/game/GameMachineRow.vue'

defineProps<{ rom: RomDetail }>()
const { arcades, selected } = useArcades()
// The machine picked in the header comes first.
const machines = computed(() => arcades.value
  .filter((entry) => entry.can_manage)
  .sort((a, b) => Number(b.id === selected.value) - Number(a.id === selected.value)))
</script>

<template>
  <section v-if="machines.length" class="card game-machines" aria-label="Your other machines">
    <h3>On your other machines</h3>
    <GameMachineRow v-for="machine in machines" :key="machine.id" :arcade="machine" :rom="rom" />
  </section>
</template>

<style scoped>
.game-machines { display: grid; gap: 10px; padding: 14px 16px; }
.game-machines h3 { margin: 0; font-size: 14px; }
</style>
