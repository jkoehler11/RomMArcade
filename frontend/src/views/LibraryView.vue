<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useDownloadsStore } from '@/composables/useDownloads'
import { usePlatformsQuery, useInstallsQuery, useGenreShelvesQuery, useRomListQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import type { Platform, Rom } from '@/api/types'
import { plural } from '@/lib/format'
import { randomIndex } from '@/lib/random'
import { pseudoRomFromInstall, withInstallJob, platformForSlug } from '@/lib/rom'
import EmptyState from '@/components/ui/EmptyState.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import PlatformCard from '@/components/ui/PlatformCard.vue'
import SectionRail from '@/components/ui/SectionRail.vue'
import GameCard from '@/components/rom/GameCard.vue'
import HeroBanner from '@/components/rom/HeroBanner.vue'
import AppIcon from '@/components/ui/AppIcon.vue'

const status = useStatusStore()
const downloads = useDownloadsStore()
const platformsQuery = usePlatformsQuery()
const installsQuery = useInstallsQuery()
const recentQuery = useRomListQuery({ limit: 24, sort: 'newest' })
// Netflix's shape, counted from this machine's play history: the rows answer
// "more of what I play" rather than "the newest 24 imports".
const shelvesQuery = useGenreShelvesQuery({ limit: 6, per: 18 })

const playable = computed(() => status.emulationReady.value)

const platforms = computed<Platform[]>(() => platformsQuery.platforms.value)
const installs = computed(() => installsQuery.installs.value)
const history = computed(() => installsQuery.history.value)

const withGames = computed(() =>
  platforms.value.filter((platform) => platform.is_game_platform !== false
    && Number(platform.game_count ?? platform.rom_count) > 0),
)

const recent = computed<Rom[]>(() =>
  recentQuery.roms.value.map((rom) => withInstallJob(rom, downloads.jobs.value)),
)

const installsByRom = computed(() =>
  new Map(installs.value.map((entry) => [Number(entry.rom_id), entry])),
)

const continueEntries = computed(() =>
  history.value
    .map((entry) => ({ entry, install: installsByRom.value.get(Number(entry.rom_id)) }))
    .filter((item) => Boolean(item.install)),
)

const readyRoms = computed<Rom[]>(() =>
  installs.value.map((entry) =>
    withInstallJob(pseudoRomFromInstall(entry, platformForSlug(platforms.value, entry.platform)), downloads.jobs.value),
  ),
)

const playedAt = computed<Record<number, string>>(() =>
  Object.fromEntries(continueEntries.value.map(({ entry }) => [entry.rom_id, entry.played_at])),
)

/**
 * Feature a random game from the whole library, not the newest row: the
 * banner is the first thing on the page, and always showing the last import
 * makes the shelf look frozen.  The pick is rolled once per visit and kept in
 * a ref so a query refresh or a resize does not shuffle the hero mid-view.
 * The first page of `recent` already holds the whole library when it is small,
 * so the extra one-row request only happens for a library bigger than that.
 */
const featuredIndex = ref(-1)
watch(
  () => recentQuery.total.value,
  (total) => {
    if (featuredIndex.value >= 0) return
    featuredIndex.value = randomIndex(total)
  },
  { immediate: true },
)

const featuredNeedsFetch = computed(() => featuredIndex.value >= recent.value.length)

const featuredQuery = useRomListQuery(
  () => ({ limit: 1, offset: featuredIndex.value, sort: 'name' }),
  () => featuredNeedsFetch.value,
)

const featured = computed<Rom | null>(() => {
  const index = featuredIndex.value
  if (index < 0) return readyRoms.value[0] ?? null
  if (!featuredNeedsFetch.value) return recent.value[index] ?? recent.value[0] ?? null
  const rom = featuredQuery.roms.value[0]
  if (rom) return withInstallJob(rom, downloads.jobs.value)
  return featuredQuery.isPending.value ? null : recent.value[0] ?? readyRoms.value[0] ?? null
})

const loading = computed(() =>
  platformsQuery.isPending.value
  || installsQuery.isPending.value
  || recentQuery.isPending.value
  || (featuredNeedsFetch.value && featuredQuery.isPending.value),
)

const isEmpty = computed(() => !loading.value && !recent.value.length && !installs.value.length)
</script>

<template>
  <PageSkeleton v-if="loading" :cards="10" />
  <template v-else>
    <HeroBanner :rom="featured" :local-count="installs.length" />

    <SectionRail
      v-if="continueEntries.length"
      title="Continue playing"
      :count="`${continueEntries.length} recent`"
      all-href="/all/continue"
    >
      <GameCard
        v-for="{ entry, install } in continueEntries"
        :key="`c-${entry.rom_id}`"
        :rom="withInstallJob(pseudoRomFromInstall(install!, platformForSlug(platforms, install!.platform)), downloads.jobs.value)"
        :show-play="playable"
        eager
        :played-at="entry.played_at"
      />
    </SectionRail>

    <SectionRail
      v-if="withGames.length"
      title="Platforms"
      :count="withGames.length"
      all-href="/platforms"
    >
      <template #more>
        <RouterLink class="btn small ghost" to="/emulators"><AppIcon name="settings" /> Emulators</RouterLink>
      </template>
      <PlatformCard v-for="platform in withGames" :key="platform.id" :platform="platform" />
    </SectionRail>

    <SectionRail
      v-for="row in shelvesQuery.rows.value"
      :key="`g-${row.genre}`"
      :title="row.title"
      :count="row.plays ? `${row.plays} played · ${row.total} games` : `${row.total} games`"
      :all-href="`/genre/${encodeURIComponent(row.genre)}`"
    >
      <GameCard
        v-for="rom in row.items"
        :key="`g-${row.genre}-${rom.id}`"
        :rom="withInstallJob(rom, downloads.jobs.value)"
        :show-play="playable"
      />
    </SectionRail>

    <SectionRail
      v-if="recent.length"
      title="Recently added"
      :count="`${recentQuery.total.value} in library`"
      all-href="/all/recent"
    >
      <GameCard
        v-for="rom in recent"
        :key="rom.id"
        :rom="rom"
        :show-play="playable"
      />
    </SectionRail>

    <SectionRail
      v-if="readyRoms.length"
      title="Ready to play"
      :count="plural(installs.length, 'local')"
      all-href="/installed"
    >
      <GameCard
        v-for="rom in readyRoms"
        :key="`r-${rom.id}`"
        :rom="rom"
        :show-play="playable"
        eager
        :played-at="playedAt[rom.id] || ''"
      />
    </SectionRail>

    <EmptyState
      v-if="isEmpty"
      glyph="cart"
      title="This library is empty"
      body="RomM has no games on this server yet, or the account cannot see any. Add games to RomM and refresh."
    >
      <button class="btn" type="button" @click="recentQuery.refetch(); platformsQuery.refetch(); installsQuery.refetch()">
        <AppIcon name="refresh" /> Refresh
      </button>
    </EmptyState>
  </template>
</template>
