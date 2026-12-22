<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import Select from 'primevue/select'
import { useQuery } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { Collection } from '@/api/types'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useInstallsQuery, useGenresQuery, useRomListQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useGenreKeys, useSortKey, useViewMode } from '@/lib/storage'
import { sortChoice } from '@/lib/sort'
import { genreOptionsFrom, matchesGenres, pseudoRomFromInstall, withInstallJob } from '@/lib/rom'
import { plural } from '@/lib/format'
import CollectionCard from '@/components/collection/CollectionCard.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import GameGrid from '@/components/rom/GameGrid.vue'
import GenreFilter from '@/components/ui/GenreFilter.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import ViewToggle from '@/components/ui/ViewToggle.vue'

/**
 * One route answers "see all" for two different shapes: a flat list of games
 * (recent, continue) and a shelf of generated collections (genres, companies…).
 * Keeping both here means a bookmark to either kind lands on something useful.
 */
const VIRTUAL_KINDS: Record<string, { label: string; type: string }> = {
  genres: { label: 'Genres', type: 'genre' },
  franchises: { label: 'Franchises', type: 'franchise' },
  companies: { label: 'Companies', type: 'company' },
  publishers: { label: 'Publishers', type: 'publisher' },
  developers: { label: 'Developers', type: 'developer' },
  modes: { label: 'Modes', type: 'mode' },
  series: { label: 'Series', type: 'collection' },
  collections: { label: 'Collections', type: 'collection' },
}

const route = useRoute()
const status = useStatusStore()
const downloads = useDownloadsStore()
const installsQuery = useInstallsQuery()
const kind = computed(() => String(route.params.kind || 'recent'))
const { mode, setMode } = useViewMode(`all:${kind.value}`)
// Recently added used to be nailed to `newest`; the shelf now remembers what
// was picked, and newest stays the default so the page opens the way it did.
const { sort, setSort } = useSortKey(`all:${kind.value}`, 'newest')

const sortOptions = [
  { label: 'Newest added', value: 'newest' },
  { label: 'Name A–Z', value: 'name' },
  { label: 'Newest released', value: 'released' },
  { label: 'Highest rated', value: 'rating' },
  { label: 'Longest', value: 'length' },
  { label: 'Largest first', value: 'size' },
  { label: 'Platform A–Z', value: 'platform' },
]

const isContinue = computed(() => kind.value === 'continue')
const virtualLabel = computed(() => VIRTUAL_KINDS[kind.value]?.label || '')
const isVirtual = computed(() => Boolean(virtualLabel.value))
const { genres, setGenres } = useGenreKeys(`all:${kind.value}`)
const genreFacet = useGenresQuery()

const recentQuery = useRomListQuery(
  () => ({ limit: 300, sort: sort.value, genre: genres.value }),
  kind.value === 'recent',
  { keepRows: true },
)
const playable = computed(() => status.emulationReady.value)

const roms = computed(() => recentQuery.roms.value.map((rom) => withInstallJob(rom, downloads.jobs.value)))
const total = computed(() => recentQuery.total.value)
// This shelf stops at 300 games. Saying so beats a grid that quietly claims to
// be the whole library, which platform rows made obvious by never ending.
const truncated = computed(() => total.value > roms.value.length)

const continueEntries = computed(() => {
  const byRom = new Map(installsQuery.installs.value.map((entry) => [Number(entry.rom_id), entry]))
  return installsQuery.history.value
    .map((entry) => ({ entry, install: byRom.get(Number(entry.rom_id)) }))
    .filter((item) => Boolean(item.install))
})

const continueRoms = computed(() =>
  continueEntries.value.map(({ install }) => withInstallJob(pseudoRomFromInstall(install!), downloads.jobs.value)),
)
// The games played on this machine already carry their genres, so this list
// filters in place: it is a dozen rows at most, not a paged library.
const continueShown = computed(() => continueRoms.value.filter((rom) => matchesGenres(rom, genres.value)))
const playedAt = computed<Record<number, string>>(() =>
  Object.fromEntries(continueEntries.value.map(({ entry }) => [entry.rom_id, entry.played_at])),
)

const virtualQuery = useQuery({
  queryKey: computed(() => keys.virtualCollections(VIRTUAL_KINDS[kind.value]?.type || kind.value)),
  queryFn: () => api.virtualCollections(VIRTUAL_KINDS[kind.value]?.type || kind.value),
  enabled: isVirtual,
  staleTime: 60_000,
})
const virtualRows = computed<Collection[]>(() =>
  [...(virtualQuery.data.value?.collections || [])].sort((a, b) => String(a.name).localeCompare(String(b.name))),
)

const loading = computed(() => {
  if (isVirtual.value) return virtualQuery.isPending.value
  return isContinue.value ? installsQuery.isPending.value : recentQuery.isPending.value
})

const title = computed(() => {
  if (isContinue.value) return 'Continue playing'
  if (isVirtual.value) return virtualLabel.value
  return 'Recently added'
})
const sub = computed(() => {
  // .value: continueEntries is a ComputedRef, so the bare property was
  // undefined and this line rendered "undefined games played from this machine".
  if (isContinue.value) {
    const played = continueEntries.value.length
    return `${played} game${played === 1 ? '' : 's'} played from this machine`
  }
  if (isVirtual.value) return `${virtualRows.value.length} generated collection${virtualRows.value.length === 1 ? '' : 's'}`
  return `${total.value} game${total.value === 1 ? '' : 's'} in this RomM library`
})
</script>

<template>
  <PageHeader eyebrow="Library" :title="title" :sub="sub">
    <template #actions>
      <ViewToggle v-if="!isVirtual" :model-value="mode" @update:model-value="setMode" />
      <Select
        v-if="!isVirtual && !isContinue && roms.length"
        :model-value="sortChoice(sort)"
        :options="sortOptions"
        option-label="label"
        option-value="value"
        aria-label="Sort games"
        style="width:180px"
        @update:model-value="setSort"
      />
      <RouterLink class="btn ghost" to="/library">Back to library</RouterLink>
    </template>
  </PageHeader>

  <PageSkeleton v-if="loading" :cards="12" />

  <template v-else-if="isVirtual">
    <div v-if="virtualRows.length" class="collection-grid">
      <CollectionCard v-for="item in virtualRows" :key="item.id" :item="item" />
    </div>
    <EmptyState v-else glyph="grid" title="Nothing generated yet" body="RomM builds these from each game's metadata. They fill in as metadata arrives.">
      <RouterLink class="btn primary" to="/collections">All collections</RouterLink>
    </EmptyState>
  </template>

  <template v-else-if="isContinue">
    <GenreFilter
      v-if="continueRoms.length"
      :model-value="genres"
      :options="genreOptionsFrom(continueRoms)"
      @update:model-value="setGenres"
    />
    <GameGrid
      v-if="continueShown.length"
      :roms="continueShown"
      :mode="mode"
      :show-play="playable"
      eager
      :played-at="playedAt"
    />
    <EmptyState
      v-else-if="continueRoms.length"
      glyph="clock"
      title="No game you've played has those genres"
      :body="`None of the games played from this machine is labelled ${genres.join(', ')}. Remove a pill to see the rest.`"
    >
      <button class="btn" type="button" @click="setGenres([])">Clear the genre filter</button>
    </EmptyState>
    <EmptyState v-else glyph="clock" title="Nothing played yet" body="Games you launch from RomMArcade show up here.">
      <RouterLink class="btn primary" to="/library">Browse the library</RouterLink>
    </EmptyState>
  </template>

  <template v-else>
    <GenreFilter
      v-if="total || genres.length"
      :model-value="genres"
      :options="genreFacet.options.value"
      @update:model-value="setGenres"
    />
    <p v-if="truncated" class="hint list-hint">
      Showing the first {{ roms.length }} of {{ plural(total, 'game') }}.
      <RouterLink class="text-link" to="/library">The Library has all of them.</RouterLink>
    </p>
    <GameGrid
      v-if="roms.length"
      :roms="roms"
      :mode="mode"
      :show-play="playable"
      :sort="sort"
      sortable
      :grouping="sort === 'platform' ? 'platform' : 'none'"
      @update:sort="setSort"
    />
    <EmptyState
      v-else-if="genres.length"
      glyph="cart"
      title="No game has those genres"
      :body="`This library has no game labelled ${genres.join(', ')}. Remove a pill to see the rest.`"
    >
      <button class="btn" type="button" @click="setGenres([])">Clear the genre filter</button>
    </EmptyState>
    <EmptyState v-else glyph="cart" title="This library is empty" body="RomM has no games on this server yet. Add them in RomM, then reload this page.">
      <RouterLink class="btn primary" to="/library">Browse the library</RouterLink>
    </EmptyState>
  </template>
</template>