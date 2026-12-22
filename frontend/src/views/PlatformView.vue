<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useInfiniteQuery } from '@tanstack/vue-query'
import Select from 'primevue/select'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useGenresQuery, usePlatformsQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useGenreKeys, useSortKey, useViewMode } from '@/lib/storage'
import { nameGrouping } from '@/lib/letters'
import { sortChoice } from '@/lib/sort'
import { nextRomOffset } from '@/lib/paging'
import { withInstallJob } from '@/lib/rom'
import AppIcon from '@/components/ui/AppIcon.vue'
import Banner from '@/components/ui/Banner.vue'
import BiosManagerDialog from '@/components/platform/BiosManagerDialog.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import GameGrid from '@/components/rom/GameGrid.vue'
import GenreFilter from '@/components/ui/GenreFilter.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import PlatformNameIcon from '@/components/ui/PlatformNameIcon.vue'
import PlatformEmulatorsDialog from '@/components/platform/PlatformEmulatorsDialog.vue'
import UploadGamesDialog from '@/components/platform/UploadGamesDialog.vue'
import ViewToggle from '@/components/ui/ViewToggle.vue'

const route = useRoute()
const router = useRouter()
const status = useStatusStore()
const downloads = useDownloadsStore()
const platformsQuery = usePlatformsQuery()
const slug = computed(() => String(route.params.slug || ''))
const platform = computed(() => platformsQuery.platforms.value.find((entry) =>
  (entry.fs_slug || entry.slug) === slug.value || entry.slug === slug.value))
const { sort, setSort } = useSortKey(slug.value)
const { mode, setMode } = useViewMode(`platform:${slug.value}`)
const { genres, setGenres } = useGenreKeys(`platform:${slug.value}`)
const genreFacet = useGenresQuery(() => platform.value?.fs_slug || slug.value)

/**
 * The shelf pages instead of capping at one screenful.  "Load more" used to
 * refetch the same 150 games, so a platform with more than that (SNES, Genesis,
 * arcade sets) could never show them: the button looked dead because the answer
 * was a page it already had.
 */
const PAGE_SIZE = 150
const romsQuery = useInfiniteQuery({
  queryKey: computed(() => keys.roms({
    platform: platform.value?.fs_slug || platform.value?.slug || slug.value,
    sort: sort.value,
    genre: genres.value,
  })),
  queryFn: ({ pageParam }) => api.roms({
    platform: platform.value?.fs_slug || platform.value?.slug || slug.value,
    limit: PAGE_SIZE,
    offset: pageParam,
    sort: sort.value,
    genre: genres.value,
  }),
  initialPageParam: 0,
  getNextPageParam: (_last, pages) => nextRomOffset(pages),
  enabled: computed(() => Boolean(platform.value)),
  staleTime: 30_000,
  // A game RomM scanned after the page opened must reach the shelf without a
  // reload; the server only probes its own cache every 30 s, so a minute is
  // enough and still cheap.
  refetchInterval: 60_000,
  // A pick re-reads the list; the rows stay until it answers, because a
  // skeleton in their place would take the open dropdown with it.
  placeholderData: (previous) => previous,
})

const uploadOpen = ref(false)
const biosOpen = ref(false)
const emulatorsOpen = ref(false)
// The Activities tray hands an interrupted upload back here: "add the file
// again" lands on the platform it belonged to, with the sheet already open.
// The query is cleared when the sheet closes, not when it opens: this view is
// keyed by the route, so replacing the address here would remount it and throw
// the open sheet away.
watch(() => route.query.upload, (wanted) => {
  if (wanted) uploadOpen.value = true
}, { immediate: true })

function onUploadVisible(open: boolean): void {
  uploadOpen.value = open
  if (open || !route.query.upload) return
  const query = { ...route.query }
  delete query.upload
  void router.replace({ query })
}

const playable = computed(() => status.emulationReady.value)
const roms = computed(() => (romsQuery.data.value?.pages || [])
  .flatMap((page) => page.items || [])
  .map((rom) => withInstallJob(rom, downloads.jobs.value)))
const local = computed(() => platform.value?.local || {})
const enabled = computed(() => local.value.enabled !== false)
const gameCount = computed(() => Number(
  romsQuery.data.value?.pages?.[0]?.total ?? platform.value?.game_count ?? platform.value?.rom_count,
) || 0)
const mapped = computed(() => Boolean(enabled.value && local.value.path && local.value.launcher))
// A platform that maps to a folder can hold BIOS files whether or not the
// catalogue lists a required one: Dreamcast and Saturn ship optional sets, and a
// stray dump still needs somewhere to go. Only the virtual library rows (cloud,
// emulators, remote play) have no folder and nothing to manage.
const hasBios = computed(() => Boolean(
  (local.value.bios_required || []).length
  || (local.value.bios_missing || []).length
  || (local.value.bios_status || []).length
  || local.value.path,
))
const company = computed(() => String(platform.value?.family_name || platform.value?.manufacturer || ''))
const rommUrl = computed(() => status.server.value.url && platform.value?.id != null
  ? `${status.server.value.url}/platform/${encodeURIComponent(String(platform.value.id))}`
  : '')

const sortOptions = [
  { label: 'Name A–Z', value: 'name' },
  { label: 'Newest added', value: 'newest' },
  { label: 'Newest released', value: 'released' },
  { label: 'Highest rated', value: 'rating' },
  { label: 'Longest', value: 'length' },
  { label: 'Largest first', value: 'size' },
]
</script>

<template>
  <PageSkeleton v-if="platformsQuery.isPending.value || (platform && romsQuery.isPending.value)" :cards="12" />

  <EmptyState
    v-else-if="!platform"
    glyph="alert"
    title="That platform is not in this library"
    :body="`No platform called ${slug} in this library.`"
  >
    <RouterLink class="btn primary" to="/platforms">All platforms</RouterLink>
  </EmptyState>

  <template v-else>
    <nav class="breadcrumbs" aria-label="Breadcrumb">
      <RouterLink to="/platforms">Platforms</RouterLink>
      <span class="sep" aria-hidden="true">/</span>
      <template v-if="company">
        <RouterLink :to="`/company/${encodeURIComponent(company)}`">{{ company }}</RouterLink>
        <span class="sep" aria-hidden="true">/</span>
      </template>
      <span aria-current="page" class="crumb-name">
        <PlatformNameIcon :platform="platform" :size="16" />
        <span>{{ platform.display_name || platform.name || slug }}</span>
      </span>
    </nav>

    <PageHeader
      eyebrow="Platform"
      :title="platform.display_name || platform.name || slug"
      :sub="[
        `${gameCount} game${gameCount === 1 ? '' : 's'} in the library`,
        local.installed_count ? `${local.installed_count} installed here` : '',
        mapped ? `${local.launcher_name}${local.core ? ` / ${local.core}` : ''}` : '',
      ].filter(Boolean).join(' · ')"
    >
      <template #icon>
        <PlatformNameIcon :platform="platform" :size="36" />
      </template>
      <template #actions>
        <button class="btn" type="button" @click="uploadOpen = true"><AppIcon name="upload" /> Upload game</button>
        <a v-if="rommUrl" class="btn" :href="rommUrl" target="_blank" rel="noopener noreferrer">
          Open in RomM <AppIcon name="external" />
        </a>
        <button class="btn" type="button" title="Manage this platform's emulator: install, update, controller, cores, BIOS and configs" @click="emulatorsOpen = true">
          <AppIcon name="chip" /> Emulator
        </button>
        <button
          v-if="enabled && hasBios"
          class="btn"
          type="button"
          title="BIOS files for this platform, in RomM and on this machine"
          @click="biosOpen = true"
        >
          <AppIcon name="download" /> BIOS files
        </button>
        <ViewToggle :model-value="mode" @update:model-value="setMode" />
        <Select
          :model-value="sortChoice(sort)"
          :options="sortOptions"
          option-label="label"
          option-value="value"
          aria-label="Sort games"
          style="width:160px"
          @update:model-value="setSort"
        />
      </template>
    </PageHeader>

    <Banner
      v-if="!enabled"
      tone="warn"
      title="Emulation is off"
      text="Games are still browsable. Turn EmuLibrary back on to install and launch them."
    >
      <template #action><RouterLink class="btn small" :to="{ path: '/emulators', query: { platform: platform.fs_slug || platform.slug } }">Open emulator settings</RouterLink></template>
    </Banner>
    <Banner
      v-else-if="!local.path"
      tone="warn"
      title="No folder for this platform"
      :text="`EmuLibrary's catalogue does not map ${platform.fs_slug} to a folder, so this system cannot be installed here.`"
    >
      <template #action><RouterLink class="btn small" :to="{ path: '/emulators', query: { platform: platform.fs_slug || platform.slug } }">Emulator settings</RouterLink></template>
    </Banner>
    <Banner
      v-else-if="!local.exists"
      tone="warn"
      title="The game folder is created on first install"
      :text="`${local.path} is not there yet. RomMArcade creates it when you install a game for ${platform.display_name || platform.fs_slug}.`"
    >
      <template #action><RouterLink class="btn small" :to="{ path: '/emulators', query: { platform: platform.fs_slug || platform.slug } }">Change folder</RouterLink></template>
    </Banner>
    <Banner
      v-else-if="!local.launcher"
      tone="warn"
      title="No emulator for this platform"
      text="The game folder exists, but no emulator is set up for this platform. Install one on the Emulators page."
    >
      <template #action><RouterLink class="btn small" :to="{ path: '/emulators', query: { platform: platform.fs_slug || platform.slug } }">Install an emulator</RouterLink></template>
    </Banner>

    <GenreFilter
      v-if="gameCount || genres.length"
      :model-value="genres"
      :options="genreFacet.options.value"
      @update:model-value="setGenres"
    />

    <GameGrid
      v-if="roms.length"
      :roms="roms"
      :mode="mode"
      :show-play="enabled && playable"
      :show-platform="false"
      :sort="sort"
      sortable
      :grouping="sort === 'name' ? nameGrouping(gameCount) : 'none'"
      @update:sort="setSort"
    />
    <EmptyState
      v-else
      glyph="cart"
      :title="genres.length ? 'No game has those genres' : 'No games here yet'"
      :body="genres.length
        ? `This platform has no game tagged ${genres.join(', ')}. Remove a pill to see the rest.`
        : 'This platform exists in RomM but has no visible games on this server.'"
    >
      <button v-if="!genres.length" class="btn primary" type="button" @click="uploadOpen = true"><AppIcon name="upload" /> Upload game</button>
      <button v-else class="btn" type="button" @click="setGenres([])">Clear the genre filter</button>
    </EmptyState>

    <div v-if="romsQuery.hasNextPage.value" class="row" style="justify-content:center;margin-top:26px">
      <button
        class="btn"
        type="button"
        :disabled="romsQuery.isFetchingNextPage.value"
        @click="romsQuery.fetchNextPage()"
      >
        <template v-if="romsQuery.isFetchingNextPage.value">Loading…</template>
        <template v-else>Load {{ Math.min(PAGE_SIZE, gameCount - roms.length) }} more <AppIcon name="arrow" /></template>
      </button>
    </div>

    <UploadGamesDialog :visible="uploadOpen" :platform="platform" @update:visible="onUploadVisible" />
    <BiosManagerDialog v-model:visible="biosOpen" :platform="platform" />
    <PlatformEmulatorsDialog v-model:visible="emulatorsOpen" :platform="platform" />
  </template>
</template>