<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import Select from 'primevue/select'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useRomListQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useSortKey, useViewMode } from '@/lib/storage'
import { sortChoice } from '@/lib/sort'
import { withInstallJob } from '@/lib/rom'
import AppIcon from '@/components/ui/AppIcon.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import GameGrid from '@/components/rom/GameGrid.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import ViewToggle from '@/components/ui/ViewToggle.vue'

/**
 * One genre's games, the target of every genre row and pill.
 *
 * The genre is a path segment rather than a query so the link is stable to
 * bookmark and to send: `/genre/Role-playing%20(RPG)` names the shelf itself,
 * not a filter state that a later visit could land on half-cleared.
 */
const route = useRoute()
const status = useStatusStore()
const downloads = useDownloadsStore()
const name = computed(() => String(route.params.name || '').trim())
const { mode, setMode } = useViewMode('genre')
const { sort, setSort } = useSortKey('genre', 'newest')

const sortOptions = [
  { label: 'Name A–Z', value: 'name' },
  { label: 'Newest added', value: 'newest' },
  { label: 'Newest released', value: 'released' },
  { label: 'Highest rated', value: 'rating' },
  { label: 'Longest', value: 'length' },
  { label: 'Largest first', value: 'size' },
  { label: 'Platform A–Z', value: 'platform' },
]

const list = useRomListQuery(
  () => ({ genre: [name.value], limit: 300, sort: sort.value }),
  computed(() => Boolean(name.value)),
)

const roms = computed(() => list.roms.value.map((rom) => withInstallJob(rom, downloads.jobs.value)))
const playable = computed(() => status.emulationReady.value)
</script>

<template>
  <PageHeader
    eyebrow="Genre"
    :title="name"
    :sub="`${list.total.value} game${list.total.value === 1 ? '' : 's'} labelled ${name} in this library`"
  >
    <template #actions>
      <ViewToggle v-if="roms.length" :model-value="mode" @update:model-value="setMode" />
      <Select
        v-if="roms.length"
        :model-value="sortChoice(sort)"
        :options="sortOptions"
        option-label="label"
        option-value="value"
        aria-label="Sort games"
        style="width:180px"
        @update:model-value="setSort"
      />
      <RouterLink class="btn ghost" to="/all/genres"><AppIcon name="grid" /> All genres</RouterLink>
    </template>
  </PageHeader>

  <PageSkeleton v-if="list.isPending.value" :cards="12" />
  <GameGrid
    v-else-if="roms.length"
    :roms="roms"
    :mode="mode"
    :show-play="playable"
    :sort="sort"
    sortable
    :grouping="sort === 'platform' ? 'platform' : 'none'"
    @update:sort="setSort"
  />
  <EmptyState
    v-else
    glyph="grid"
    title="No game has this genre"
    :body="`RomM has no game tagged &quot;${name}&quot; in this library. Genres come from the games' scraped metadata.`"
  >
    <RouterLink class="btn primary" to="/library">Back to the library</RouterLink>
  </EmptyState>
</template>