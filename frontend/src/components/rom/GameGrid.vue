<script setup lang="ts">
import { computed } from 'vue'
import type { Rom } from '@/api/types'
import type { ViewMode } from '@/lib/storage'
import { plural } from '@/lib/format'
import { groupByLetter } from '@/lib/letters'
import GameCard from './GameCard.vue'
import GameRow from './GameRow.vue'

const props = withDefaults(defineProps<{
  roms: Rom[]
  mode?: ViewMode
  showPlay?: boolean
  eager?: boolean
  playedAt?: Record<number, string>
  /** Section a name-sorted list under A, B, C … like the Platforms page does
   *  for companies. Only for lists the server returned in name order. */
  grouped?: boolean
}>(), { mode: 'grid', showPlay: true, eager: false, playedAt: () => ({}), grouped: false })

const sections = computed(() => (props.grouped
  ? groupByLetter(props.roms)
  : [{ key: '', roms: props.roms }]))
</script>

<template>
  <section
    v-for="section in sections"
    :key="section.key || 'all'"
    :class="['game-section', { 'letter-block': section.key }]"
  >
    <h2 v-if="section.key" class="letter-head">
      <span class="letter-mark">{{ section.key }}</span>
      <span class="count">{{ plural(section.roms.length, 'game') }}</span>
    </h2>
    <div v-if="mode === 'list'" class="game-list">
      <GameRow
        v-for="rom in section.roms"
        :key="rom.id"
        :rom="rom"
        :show-play="showPlay"
        :played-at="playedAt[rom.id] || ''"
      />
    </div>
    <div v-else class="grid">
      <GameCard
        v-for="rom in section.roms"
        :key="rom.id"
        :rom="rom"
        :show-play="showPlay"
        :eager="eager"
        :played-at="playedAt[rom.id] || ''"
      />
    </div>
  </section>
</template>
