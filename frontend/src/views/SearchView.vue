<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Select from 'primevue/select'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useRomListQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useSortKey, useViewMode } from '@/lib/storage'
import { chosenIn, culprit, describe, FACET_NAMES, withChosen, type Chosen, type Facets } from '@/lib/facets'
import { sortChoice } from '@/lib/sort'
import { withInstallJob } from '@/lib/rom'
import FacetBar from '@/components/search/FacetBar.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import GameGrid from '@/components/rom/GameGrid.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import ViewToggle from '@/components/ui/ViewToggle.vue'

const route = useRoute()
const router = useRouter()
const status = useStatusStore()
const downloads = useDownloadsStore()
const query = computed(() => String(route.params.query || '').trim())
const { mode, setMode } = useViewMode('search')
// In the address, so a filtered search can be reloaded, shared and gone back to.
const chosen = computed(() => chosenIn(route.query))
function choose(next: Chosen): void {
  void router.replace({ query: withChosen(route.query, next) })
}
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

const list = useRomListQuery(
  () => ({ search: query.value, limit: 150, sort: sort.value, ...chosen.value, facets: FACET_NAMES.join(',') }),
  Boolean(query.value),
)

const roms = computed(() => list.roms.value.map((rom) => withInstallJob(rom, downloads.jobs.value)))
// The bar stays while the next answer is on its way.
const facets = ref<Facets>({})
watch(() => list.data.value?.facets, (next) => { if (next) facets.value = next }, { immediate: true })
const filtered = computed(() => Object.keys(chosen.value).length > 0)
const blocking = computed(() => {
  const found = culprit(facets.value, chosen.value)
  return found && { ...found, text: describe(found.name, facets.value, chosen.value) }
})
function drop(name: keyof Chosen): void {
  const next = { ...chosen.value }
  delete next[name]
  choose(next)
}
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

  <FacetBar :facets="facets" :model-value="chosen" @update:model-value="choose" />
  <PageSkeleton v-if="list.isPending.value" :cards="8" />
  <template v-else>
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
      v-else-if="filtered"
      glyph="search"
      title="No game matches these filters"
      :body="blocking
        ? `Removing ${blocking.text} brings back ${blocking.total} for &quot;${query}&quot;.`
        : `No single filter is in the way of &quot;${query}&quot;.`"
    >
      <button v-if="blocking" class="btn" type="button" @click="drop(blocking.name)">Remove {{ blocking.text }}</button>
      <button class="btn ghost" type="button" @click="choose({})">Clear all filters</button>
    </EmptyState>
    <EmptyState
      v-else
      glyph="search"
      title="Nothing matched"
      body="Try a shorter title, or the platform name."
    />
  </template>
</template>