<script setup lang="ts">
import type { Rom } from '@/api/types'
import type { ViewMode } from '@/lib/storage'
import GameCard from './GameCard.vue'
import GameRow from './GameRow.vue'

withDefaults(defineProps<{
  roms: Rom[]
  mode?: ViewMode
  showPlay?: boolean
  eager?: boolean
  playedAt?: Record<number, string>
}>(), { mode: 'grid', showPlay: true, eager: false, playedAt: () => ({}) })
</script>

<template>
  <div v-if="mode === 'list'" class="game-list">
    <GameRow
      v-for="rom in roms"
      :key="rom.id"
      :rom="rom"
      :show-play="showPlay"
      :played-at="playedAt[rom.id] || ''"
    />
  </div>
  <div v-else class="grid">
    <GameCard
      v-for="rom in roms"
      :key="rom.id"
      :rom="rom"
      :show-play="showPlay"
      :eager="eager"
      :played-at="playedAt[rom.id] || ''"
    />
  </div>
</template>
