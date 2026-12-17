<script setup lang="ts">
import { computed } from 'vue'
import type { Rom } from '@/api/types'
import type { ViewMode } from '@/lib/storage'
import { plural } from '@/lib/format'
import { groupByLetter } from '@/lib/letters'
import { listColumns, listGridTemplate, listMinWidth } from '@/lib/listColumns'
import { groupByPlatform } from '@/lib/platformGroups'
import { columnSort, nextColumnSort, type SortDirection } from '@/lib/sort'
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
  showPlatform?: boolean
  eager?: boolean
  playedAt?: Record<number, string>
  /** Only section a list the server returned in the matching order: the
   *  headings follow the page, they never re-sort it. */
  grouping?: Grouping
  /** The active sort key, so a list header can show its arrow. */
  sort?: string
  /** Whether the table headers can change the sort; false where the shelf
   *  has its own fixed order (Play Next, Continue playing, Installed). */
  sortable?: boolean
}>(), {
  mode: 'grid',
  showPlay: true,
  showPlatform: true,
  eager: false,
  playedAt: () => ({}),
  grouping: 'none',
  sort: '',
  sortable: false,
})

const emit = defineEmits<{ 'update:sort': [sort: string] }>()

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

const columns = computed(() => listColumns(props.showPlatform))
const listStyle = computed(() => ({
  '--list-cols': listGridTemplate(props.showPlatform),
  minWidth: `${listMinWidth(props.showPlatform)}px`,
}))

function sortDirection(key: string): SortDirection | null {
  return columnSort(props.sort, key)
}

function ariaSort(key: string): 'ascending' | 'descending' | undefined {
  const dir = sortDirection(key)
  return dir === 'asc' ? 'ascending' : dir === 'desc' ? 'descending' : undefined
}

function sortBy(key: string): void {
  if (!props.sortable) return
  emit('update:sort', nextColumnSort(props.sort, key))
}
</script>

<template>
  <div v-if="mode === 'list'" class="game-list-scroll">
    <div class="game-list-inner" :style="listStyle" role="table">
      <div class="game-list-head" role="row">
        <div
          v-for="col in columns"
          :key="col.key"
          class="game-list-head-cell"
          :class="{ 'is-end': col.align === 'end', 'is-num': col.numeric }"
          role="columnheader"
          :aria-sort="col.sortable && sortable ? ariaSort(col.key) : undefined"
        >
          <button
            v-if="col.sortable && sortable"
            class="head-sort"
            :class="{ active: sortDirection(col.key) }"
            type="button"
            :title="`Sort by ${col.label}`"
            @click="sortBy(col.key)"
          >
            {{ col.label }}
            <span class="sort-arrow" aria-hidden="true">{{
              sortDirection(col.key) === 'asc' ? '↑' : sortDirection(col.key) === 'desc' ? '↓' : ''
            }}</span>
          </button>
          <span v-else-if="col.label">{{ col.label }}</span>
        </div>
      </div>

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
        <div class="game-list" role="rowgroup">
          <GameRow
            v-for="rom in section.roms"
            :key="rom.id"
            :rom="rom"
            :show-play="showPlay"
            :show-platform="showPlatform"
            :played-at="playedAt[rom.id] || ''"
          />
        </div>
      </section>
    </div>
  </div>

  <section
    v-for="section in sections"
    v-else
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
    <div class="grid">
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
