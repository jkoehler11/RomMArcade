<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch, watchEffect } from 'vue'
import { useMediaQuery } from '@vueuse/core'
import { useDownloadsStore } from '@/composables/useDownloads'
import { usePlatformsQuery, useInstallsQuery, useGenreShelvesQuery, useRomListQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import type { Platform, Rom } from '@/api/types'
import { plural } from '@/lib/format'
import { randomIndex } from '@/lib/random'
import { artUnderBar } from '@/lib/heroBar'
import { pseudoRomFromInstall, withInstallJob, platformForSlug } from '@/lib/rom'
import EmptyState from '@/components/ui/EmptyState.vue'
import Banner from '@/components/ui/Banner.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import PlatformCard from '@/components/ui/PlatformCard.vue'
import SectionRail from '@/components/ui/SectionRail.vue'
import GameCard from '@/components/rom/GameCard.vue'
import HeroBanner from '@/components/rom/HeroBanner.vue'
import { plainFor } from '@/lib/searchCopy'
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

/** Installed games Continue playing does not already show, right under it. */
const readyMore = computed<Rom[]>(() => {
  const played = new Set(continueEntries.value.map(({ entry }) => Number(entry.rom_id)))
  return readyRoms.value.filter((rom) => !played.has(Number(rom.id)))
})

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

function reason(error: unknown): string {
  if (error instanceof Error) return error.message
  return error ? String(error) : 'no answer'
}

function joinWords(words: string[]): string {
  if (words.length <= 1) return words[0] ?? ''
  return `${words.slice(0, -1).join(', ')} and ${words[words.length - 1] ?? ''}`
}

function sentenceCase(text: string): string {
  const first = text.charAt(0)
  return first ? first.toUpperCase() + text.slice(1) : text
}

/**
 * A failed read is not an empty library.  The three queries answer separately,
 * so the page names the part that is missing and keeps the rest; only when none
 * of them returned anything is the page replaced by the error block.
 */
const failState = computed(() => {
  const parts = [
    {
      failed: platformsQuery.isError.value, here: 'Platforms', missing: 'the platform list',
      route: 'GET /api/platforms', message: reason(platformsQuery.error.value),
    },
    {
      failed: installsQuery.isError.value, here: 'installed games', missing: 'your installed games',
      route: 'GET /api/installs', message: reason(installsQuery.error.value),
    },
    {
      failed: recentQuery.isError.value, here: 'the newest games', missing: 'the newest games',
      route: 'GET /api/roms?limit=24&sort=newest', message: reason(recentQuery.error.value),
    },
  ]
  const failed = parts.filter((part) => part.failed)
  const here = parts.filter((part) => !part.failed).map((part) => part.here)
  const missing = failed.map((part) => part.missing)
  const hereText = here.length
    ? `${sentenceCase(joinWords(here))} ${here.length === 1 ? 'is' : 'are'} here. `
    : ''
  return {
    failed,
    detail: failed.map((part) => `${part.route} · ${part.message}`).join('\n'),
    text: failed.length
      ? `${hereText}${sentenceCase(joinWords(missing))} didn't come back, so `
        + `${missing.length === 1 ? 'that row is' : 'those rows are'} missing.`
      : '',
  }
})

const hasRows = computed(() => Boolean(
  withGames.value.length || recent.value.length || installs.value.length || shelvesQuery.rows.value.length,
))

/**
 * What the page is showing about a failure.  A refetch of a query with no data
 * goes back to `isPending`, so deriving this from the live flags alone blanked
 * the page behind the skeleton for the length of the retries — every 60 s on a
 * dead server.  Keep the last failure until something actually succeeds.
 */
const shownFailure = ref(failState.value)
watch([loading, failState], ([busy, state]) => {
  if (state.failed.length) shownFailure.value = state
  else if (!busy) shownFailure.value = state
}, { immediate: true })

/** The skeleton is for the first draw; a retry updates in place. */
const showSkeleton = computed(() => loading.value && !shownFailure.value.failed.length)

/**
 * The hero exists to show what is new, so it renders only when there is a game
 * to show.  With a failed read the banner above already says the games exist
 * but could not be read against it (#87); with a successful empty read the
 * page's own zero-state is the one card that speaks (#249).  One condition,
 * because two explanations of the same emptiness is the two-banner problem.
 */
const showHero = computed(() => Boolean(featured.value))

/**
 * A phone swipes between up to five featured games, like RecompLauncher's
 * home banner; the desktop keeps its one.  The others are rolled once from
 * the first page of the library, so a refresh does not reshuffle them.
 */
const phone = useMediaQuery('(max-width: 699px)')
const extraPicks = ref<number[] | null>(null)
watch(
  () => recent.value.length,
  (count) => {
    if (extraPicks.value || count < 2) return
    const picks: number[] = []
    while (picks.length < Math.min(5, count)) {
      const index = randomIndex(count)
      if (!picks.includes(index)) picks.push(index)
    }
    extraPicks.value = picks
  },
  { immediate: true },
)
const heroRoms = computed<Rom[]>(() => {
  const first = featured.value
  if (!first) return []
  if (!phone.value) return [first]
  const others = (extraPicks.value || [])
    .map((index) => recent.value[index])
    .filter((rom): rom is Rom => rom !== undefined && rom.id !== first.id)
  return [first, ...others].slice(0, 5)
})
const heroTrack = ref<HTMLElement | null>(null)
const heroAt = ref(0)
function onHeroScroll(): void {
  const track = heroTrack.value
  if (track && track.clientWidth) heroAt.value = Math.round(track.scrollLeft / track.clientWidth)
}
function showHeroAt(index: number): void {
  const track = heroTrack.value
  if (track) track.scrollTo({ left: index * track.clientWidth, behavior: 'smooth' })
}
watchEffect(() => { artUnderBar.value = phone.value && showHero.value })
onBeforeUnmount(() => { artUnderBar.value = false })

/**
 * The failed read in the same words every other place uses for that cause.
 * A refused connection read as "answered with an error" here while the sidebar
 * and the chip said otherwise (#251): one row, one sentence.
 */
const failedReadSentence = computed(() => {
  const plain = plainFor(status.server?.value?.cause)
  return plain ? `${plain} Your games are still on the server.` : 'The library could not be read. Your games are still on the server.'
})

const isEmpty = computed(() => !loading.value && !shownFailure.value.failed.length
  && !recentQuery.stale.value && !recent.value.length && !installs.value.length)

// The rail's own line when RomM could not re-read its rom list: minutes-old
// ordering does not stop anyone picking a game, so this is a hint, not a banner.
const staleHint = "Showing the last copy RomM sent. The newest games couldn't be re-read just now."

/** Retry only what failed; a row that answered is not asked again. */
function retryFailed(): void {
  if (platformsQuery.isError.value) void platformsQuery.refetch()
  if (installsQuery.isError.value) void installsQuery.refetch()
  if (recentQuery.isError.value) void recentQuery.refetch()
  if (shelvesQuery.isError.value) void shelvesQuery.refetch()
}
</script>

<template>
  <PageSkeleton v-if="showSkeleton" :cards="10" />
  <EmptyState
    v-else-if="shownFailure.failed.length && !hasRows"
    glyph="alert"
    tone="bad"
    title="Your library didn't load"
    :body="failedReadSentence"
    :detail="shownFailure.detail"
  >
    <div class="row">
      <button class="btn" type="button" @click="retryFailed"><AppIcon name="refresh" /> Retry</button>
      <RouterLink class="btn ghost" to="/settings/server"><AppIcon name="server" /> Server settings</RouterLink>
    </div>
  </EmptyState>
  <template v-else>
    <div v-if="shownFailure.failed.length" aria-live="polite">
      <Banner
        tone="bad"
        title="Some of this page didn't load."
        :text="shownFailure.text"
        :detail="shownFailure.detail"
      >
        <template #action>
          <button class="btn" type="button" @click="retryFailed"><AppIcon name="refresh" /> Retry</button>
        </template>
      </Banner>
    </div>
    <div v-if="showHero" class="hero-carousel">
      <div ref="heroTrack" class="hero-track" @scroll.passive="onHeroScroll">
        <HeroBanner v-for="rom in heroRoms" :key="rom.id" :rom="rom" :local-count="installs.length" />
      </div>
      <div v-if="heroRoms.length > 1" class="hero-dots" role="tablist" aria-label="Featured games">
        <button
          v-for="(rom, index) in heroRoms"
          :key="rom.id"
          type="button"
          role="tab"
          :class="{ on: index === heroAt }"
          :aria-selected="index === heroAt"
          :aria-label="rom.name"
          @click="showHeroAt(index)"
        />
      </div>
    </div>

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
      v-if="readyMore.length"
      title="Ready to play"
      :count="`${installs.length} installed`"
      all-href="/installed"
    >
      <GameCard
        v-for="rom in readyMore"
        :key="`r-${rom.id}`"
        :rom="rom"
        :show-play="playable"
        eager
        :played-at="playedAt[rom.id] || ''"
      />
    </SectionRail>

    <SectionRail
      v-if="recent.length"
      title="Recently added"
      :count="`${recentQuery.total.value} in library`"
      :hint="recentQuery.stale.value ? staleHint : ''"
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
      v-if="withGames.length"
      title="Platforms"
      :count="withGames.length"
      all-href="/platforms"
    >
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

    <!-- The one zero-state: the server answered, and it has no games for this
         account.  The wording keeps it distinguishable from the failed read,
         which says the server did not answer (#249). -->
    <EmptyState
      v-if="isEmpty"
      glyph="cart"
      title="No games yet"
      body="This RomM server answered, and it has no games for this account. Add games in RomM, or check that this is the server and account you meant."
    >
      <div class="row">
        <button class="btn primary" type="button" @click="recentQuery.refetch(); platformsQuery.refetch(); installsQuery.refetch()">
          <AppIcon name="refresh" /> Refresh
        </button>
        <RouterLink class="btn" to="/settings/server"><AppIcon name="server" /> Server settings</RouterLink>
      </div>
    </EmptyState>
  </template>
</template>
