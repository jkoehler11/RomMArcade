<script setup lang="ts">
import { computed } from 'vue'
import { useInfiniteQuery } from '@tanstack/vue-query'
import Select from 'primevue/select'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { Platform } from '@/api/types'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useGenresQuery, usePlatformsQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useCatalogFilters, useViewMode } from '@/lib/storage'
import { vScrollFade } from '@/lib/scrollFade'
import { sortChoice } from '@/lib/sort'
import { nextRomOffset } from '@/lib/paging'
import { plural } from '@/lib/format'
import { withInstallJob } from '@/lib/rom'
import AppIcon from '@/components/ui/AppIcon.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import GameGrid from '@/components/rom/GameGrid.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import ViewToggle from '@/components/ui/ViewToggle.vue'

/**
 * The catalog: one cover grid over the whole RomM library, with a filter
 * strip above it.  Every control maps to a parameter `/api/roms` already
 * answers — platform, genre and sort.  "Installed here" and "Favorites" would
 * need a filter parameter the server does not take (the local install list and
 * `/api/favorites` are separate reads), so they stay out of the strip: the
 * Installed page is the shelf for local installs.
 */
const PAGE_SIZE = 150

const status = useStatusStore()
const downloads = useDownloadsStore()
const platformsQuery = usePlatformsQuery()
const { mode, setMode } = useViewMode('library')
const { platform, genre, sort, setPlatform, setGenre, setSort, clearFilters } = useCatalogFilters()
const genreFacet = useGenresQuery(() => platform.value)

const playable = computed(() => status.emulationReady.value)

const platforms = computed<Platform[]>(() => platformsQuery.platforms.value
  .filter((entry) => entry.is_game_platform !== false && Number(entry.game_count ?? entry.rom_count) > 0))

function slugOf(entry: Platform): string {
  return String(entry.fs_slug || entry.slug || '')
}

function labelOf(entry: Platform): string {
  return String(entry.name || entry.display_name || entry.slug || '')
}

function choosePlatform(slug: string): void {
  setPlatform(platform.value === slug ? '' : slug)
}

/** Past this many a row of pills hides most of them; a list to search does not. */
const PILLS_MAX = 8
const platformOptions = computed(() => [
  { label: 'All platforms', value: '' },
  ...platforms.value.map((entry) => ({
    label: `${labelOf(entry)} · ${Number(entry.game_count ?? entry.rom_count) || 0}`,
    value: slugOf(entry),
  })),
])

const genreOptions = computed(() => [
  { label: 'All genres', value: '' },
  ...genreFacet.options.value.map((entry) => ({
    label: `${entry.name} · ${entry.count}`,
    value: entry.name,
  })),
])

const sortOptions = [
  { label: 'A–Z', name: 'Name A–Z', value: 'name' },
  { label: 'Newest', name: 'Newest added', value: 'newest' },
  { label: 'Released', name: 'Newest released', value: 'released' },
  { label: 'Rating', name: 'Highest rated', value: 'rating' },
  { label: 'Length', name: 'Longest first', value: 'length' },
  { label: 'Largest', name: 'Largest first', value: 'size' },
  { label: 'Platform', name: 'Platform A–Z', value: 'platform' },
]

const romsQuery = useInfiniteQuery({
  queryKey: computed(() => keys.roms({
    platform: platform.value || 'all',
    genre: genre.value ? [genre.value] : [],
    sort: sort.value,
    catalog: true,
  })),
  queryFn: ({ pageParam }) => api.roms({
    platform: platform.value || undefined,
    genre: genre.value ? [genre.value] : undefined,
    limit: PAGE_SIZE,
    offset: pageParam,
    sort: sort.value,
  }),
  initialPageParam: 0,
  getNextPageParam: (_last, pages) => nextRomOffset(pages),
  staleTime: 30_000,
  refetchInterval: 60_000,
})

const roms = computed(() => (romsQuery.data.value?.pages || [])
  .flatMap((page) => page.items || [])
  .map((rom) => withInstallJob(rom, downloads.jobs.value)))

const total = computed(() => Number(romsQuery.data.value?.pages?.[0]?.total ?? 0))
const hasFilters = computed(() => Boolean(platform.value || genre.value))
const activePlatform = computed(() => platforms.value.find((entry) => slugOf(entry) === platform.value) || null)

const filterParts = computed(() => {
  const parts: string[] = []
  if (platform.value) parts.push(`platform ${activePlatform.value ? labelOf(activePlatform.value) : platform.value}`)
  if (genre.value) parts.push(`genre ${genre.value}`)
  return parts
})

const sub = computed(() => {
  if (romsQuery.isPending.value) return 'Reading the library from RomM…'
  if (romsQuery.isError.value) return ''
  if (hasFilters.value) return `${plural(total.value, 'game')} match the current filters`
  return `${plural(total.value, 'game')} in this RomM library`
})

const emptyFiltersBody = computed(() => {
  const parts = filterParts.value
  const joined = parts.length > 1 ? `${parts[0]} and ${parts[1]}` : (parts[0] || '')
  return `No game in this library matches ${joined}.`
})

function retry(): void {
  void romsQuery.refetch()
}

function refreshLibrary(): void {
  void platformsQuery.refetch()
  void genreFacet.refetch()
  void romsQuery.refetch()
}
</script>

<template>
  <PageHeader eyebrow="Library" title="All games" :sub="sub">
    <template #actions>
      <ViewToggle :model-value="mode" @update:model-value="setMode" />
    </template>
  </PageHeader>

  <div class="filter-strip" role="group" aria-label="Filter games">
    <Select
      v-if="platforms.length > PILLS_MAX"
      :model-value="platform"
      :options="platformOptions"
      option-label="label"
      option-value="value"
      aria-label="Platform"
      placeholder="All platforms"
      filter
      filter-placeholder="Find a platform"
      class="platform-choice"
      @update:model-value="setPlatform"
    />
    <div v-else v-scroll-fade class="filter-pills" role="group" aria-label="Platform">
      <button
        class="chip-btn"
        :class="{ active: !platform }"
        type="button"
        :aria-pressed="!platform"
        @click="setPlatform('')"
      >
        All platforms
      </button>
      <button
        v-for="entry in platforms"
        :key="entry.id"
        class="chip-btn"
        :class="{ active: platform === slugOf(entry) }"
        type="button"
        :aria-pressed="platform === slugOf(entry)"
        @click="choosePlatform(slugOf(entry))"
      >
        {{ labelOf(entry) }}
      </button>
    </div>
    <Select
      :model-value="genre"
      :options="genreOptions"
      option-label="label"
      option-value="value"
      aria-label="Genre"
      placeholder="All genres"
      style="width:180px"
      @update:model-value="setGenre"
    />
    <div class="sort-group">
      <span class="strip-label" aria-hidden="true">Sort</span>
      <div v-scroll-fade class="sort-pills" role="group" aria-label="Sort games">
        <button
          v-for="option in sortOptions"
          :key="option.value"
          class="sort-pill"
          :class="{ active: sortChoice(sort) === option.value }"
          type="button"
          :title="option.name"
          :aria-pressed="sortChoice(sort) === option.value"
          @click="setSort(option.value)"
        >
          {{ option.label }}
        </button>
      </div>
    </div>
    <button v-if="hasFilters" class="btn small ghost" type="button" @click="clearFilters">
      <AppIcon name="close" :size="13" /> Clear filters
    </button>
  </div>

  <PageSkeleton v-if="romsQuery.isPending.value" :cards="12" />

  <EmptyState
    v-else-if="romsQuery.isError.value && !roms.length"
    glyph="alert"
    tone="bad"
    title="Your library didn't load"
    :body="romsQuery.error.value instanceof Error ? romsQuery.error.value.message : 'RomM did not return the library.'"
    :detail="`GET /api/roms?limit=${PAGE_SIZE}&offset=0&sort=${sort}`"
  >
    <div class="row">
      <button class="btn" type="button" @click="retry"><AppIcon name="refresh" /> Retry</button>
      <RouterLink class="btn ghost" to="/settings/server"><AppIcon name="server" /> Server settings</RouterLink>
    </div>
  </EmptyState>

  <template v-else-if="roms.length">
    <GameGrid
      :roms="roms"
      :mode="mode"
      :show-play="playable"
      :sort="sort"
      sortable
      :grouping="sort === 'platform' ? 'platform' : 'none'"
      @update:sort="setSort"
    />
    <div v-if="romsQuery.hasNextPage.value" class="row" style="justify-content:center;margin-top:26px">
      <button
        class="btn"
        type="button"
        :disabled="romsQuery.isFetchingNextPage.value"
        @click="romsQuery.fetchNextPage()"
      >
        <template v-if="romsQuery.isFetchingNextPage.value">Loading…</template>
        <template v-else>Load {{ Math.min(PAGE_SIZE, total - roms.length) }} more <AppIcon name="arrow" /></template>
      </button>
    </div>
  </template>

  <EmptyState
    v-else-if="hasFilters"
    glyph="cart"
    title="No games match these filters"
    :body="emptyFiltersBody"
  >
    <button class="btn" type="button" @click="clearFilters">Clear filters</button>
  </EmptyState>

  <EmptyState
    v-else
    glyph="cart"
    title="No games yet"
    body="This RomM server answered, and it has no games for this account. Add games in RomM, or check that this is the server and account you meant."
  >
    <div class="row">
      <button class="btn primary" type="button" @click="refreshLibrary">
        <AppIcon name="refresh" /> Refresh
      </button>
      <RouterLink class="btn" to="/settings/server"><AppIcon name="server" /> Server settings</RouterLink>
    </div>
  </EmptyState>
</template>
