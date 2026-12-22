<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import Select from 'primevue/select'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useGenresQuery, useRomListQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useGenreKeys, useSortKey, useViewMode } from '@/lib/storage'
import { sortChoice } from '@/lib/sort'
import { withInstallJob } from '@/lib/rom'
import EmptyState from '@/components/ui/EmptyState.vue'
import GameGrid from '@/components/rom/GameGrid.vue'
import GenreFilter from '@/components/ui/GenreFilter.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import ViewToggle from '@/components/ui/ViewToggle.vue'

const route = useRoute()
const status = useStatusStore()
const downloads = useDownloadsStore()
const query = computed(() => String(route.params.query || '').trim())
const { mode, setMode } = useViewMode('search')
const { genres, setGenres } = useGenreKeys('search')
const { sort, setSort } = useSortKey('search', 'name')

const sortOptions = [
  { label: 'Name A–Z', value: 'name' },
  { label: 'Newest added', value: 'newest' },
  { label: 'Newest released', value: 'released' },
  { label: 'Highest rated', value: 'rating' },
  { label: 'Longest', value: 'length' },
  { label: 'Largest first', value: 'size' },
  { label: 'Platform A–Z', value: 'platform' },
]

const genreFacet = useGenresQuery()
const list = useRomListQuery(
  () => ({ search: query.value, limit: 150, sort: sort.value, genre: genres.value }),
  Boolean(query.value),
  { keepRows: true },
)

const roms = computed(() => list.roms.value.map((rom) => withInstallJob(rom, downloads.jobs.value)))
const playable = computed(() => status.emulationReady.value)
</script>

<template>
  <PageHeader eyebrow="Search" :title="`&quot;${query}&quot;`" :sub="`${list.total.value} match${list.total.value === 1 ? '' : 'es'} in this RomM library`">
    <template #actions>
      <ViewToggle :model-value="mode" @update:model-value="setMode" />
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
    </template>
  </PageHeader>

  <PageSkeleton v-if="list.isPending.value" :cards="8" />
  <template v-else>
    <GenreFilter
      v-if="roms.length || genres.length"
      :model-value="genres"
      :options="genreFacet.options.value"
      @update:model-value="setGenres"
    />
    <GameGrid
      v-if="roms.length"
      :roms="roms"
      :mode="mode"
      :show-play="playable"
      :sort="sort"
      sortable
      :grouping="sort === 'name' ? 'letter' : sort === 'platform' ? 'platform' : 'none'"
      @update:sort="setSort"
    />
    <EmptyState
      v-else-if="genres.length"
      glyph="search"
      title="No game matches those genres"
      :body="`Nothing matching &quot;${query}&quot; is tagged ${genres.join(', ')}. Remove a pill to see the rest.`"
    >
      <button class="btn" type="button" @click="setGenres([])">Clear the genre filter</button>
    </EmptyState>
    <EmptyState
      v-else
      glyph="search"
      title="Nothing matched"
      body="Try a shorter title, or the platform name."
    />
  </template>
</template>