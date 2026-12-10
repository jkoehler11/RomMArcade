<script setup lang="ts">
import { computed } from 'vue'
import type { Rom } from '@/api/types'
import type { ViewMode } from '@/lib/storage'
import { plural } from '@/lib/format'
import { groupByLetter } from '@/lib/letters'
import { groupByPlatform } from '@/lib/platformGroups'
import GameCard from './GameCard.vue'
import GameRow from './GameRow.vue'

/**
 * How the grid cuts its rows: `none` is one flat list, `letter` is the A–Z
 * sections a name-sorted list wants, `platform` is one heading per platform.
 */
export type Grouping = 'none' | 'letter' | 'platform'

const props = withDefaults(defineProps<{
  roms: Rom[]
  mode?: ViewMode
  showPlay?: boolean
  eager?: boolean
  playedAt?: Record<number, string>
  /** Only section a list the server returned in the matching order: the
   *  headings follow the page, they never re-sort it. */
  grouping?: Grouping
}>(), { mode: 'grid', showPlay: true, eager: false, playedAt: () => ({}), grouping: 'none' })

interface Section {
  key: string
  /** The heading; empty means "no heading". */
  label: string
  /** Where the heading links, when it links anywhere. */
  to: string
  roms: Rom[]
}

const sections = computed<Section[]>(() => {
  if (props.grouping === 'letter') {
    return groupByLetter(props.roms).map((group) => ({
      key: `letter:${group.key}`,
      label: group.key,
      to: '',
      roms: group.roms,
    }))
  }
  if (props.grouping === 'platform') {
    return groupByPlatform(props.roms).map((group) => ({
      key: `platform:${group.key || 'other'}`,
      label: group.name,
      to: group.slug ? `/platform/${group.slug}` : '',
      roms: group.roms,
    }))
  }
  return [{ key: 'all', label: '', to: '', roms: props.roms }]
})
</script>

<template>
  <section
    v-for="section in sections"
    :key="section.key"
    :class="['game-section', { 'letter-block': section.label }]"
  >
    <h2 v-if="section.label && grouping === 'letter'" class="letter-head">
      <span class="letter-mark">{{ section.label }}</span>
      <span class="count">{{ plural(section.roms.length, 'game') }}</span>
    </h2>
    <h2 v-else-if="section.label" class="letter-head platform-head">
      <RouterLink v-if="section.to" class="platform-mark" :to="section.to">{{ section.label }}</RouterLink>
      <span v-else class="platform-mark">{{ section.label }}</span>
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
