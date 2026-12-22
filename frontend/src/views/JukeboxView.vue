<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useDebounceFn } from '@vueuse/core'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import type { FacetRow, MusicGame, Track } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { fmtMinutes } from '@/lib/format'
import AppIcon from '@/components/ui/AppIcon.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import JukeboxAudioNotice from '@/components/jukebox/JukeboxAudioNotice.vue'
import TrackList from '@/components/jukebox/TrackList.vue'

const queryClient = useQueryClient()
const status = useStatusStore()
const toasts = useToasts()

const FACETS = [
  { id: 'games', label: 'Games' },
  { id: 'albums', label: 'Albums' },
  { id: 'artists', label: 'Artists' },
  { id: 'platforms', label: 'Platforms' },
  { id: 'playlists', label: 'Playlists' },
  { id: 'favorites', label: 'Starred' },
] as const

type Facet = (typeof FACETS)[number]['id']
interface Selection {
  kind: Facet
  id?: number
  value?: string
  name: string
}

const facet = ref<Facet>('games')
const selection = ref<Selection | null>(null)
const search = ref('')
const term = ref('')

/**
 * A click on Refresh / Try again is one attempt per query.  TanStack's retry
 * would answer a user who has already decided to retry with a second (or
 * fourth) timeout on a slow server — @ux measured four requests for one click.
 * The first load keeps its single retry: a NAS that drops one request should
 * recover without anybody clicking anything.
 */
const manualRefresh = ref(false)
const retryPolicy = (failureCount: number): boolean => (manualRefresh.value ? false : failureCount < 1)

const homeQuery = useQuery({
  queryKey: ['music', 'home'],
  queryFn: () => api.musicHome(false),
  staleTime: 45_000,
  retry: retryPolicy,
})
const home = computed(() => homeQuery.data.value)

const facetQuery = useQuery({
  queryKey: computed(() => ['music', 'facet', facet.value]),
  queryFn: () => api.musicFacet(facet.value, { limit: 200, order_by: 'value' }),
  enabled: computed(() => ['albums', 'artists', 'platforms'].includes(facet.value)),
  staleTime: 60_000,
  retry: retryPolicy,
})

const tracksQuery = useQuery({
  queryKey: computed(() => ['music', 'tracks', facet.value, selection.value?.id ?? selection.value?.value ?? '', term.value]),
  queryFn: async () => {
    if (term.value) return api.musicTracks({ search: term.value, limit: 200 })
    if (facet.value === 'favorites') return api.musicFavorites({ limit: 300 })
    const chosen = selection.value
    if (!chosen) return { items: [], total: 0 }
    if (chosen.kind === 'playlists' && chosen.id != null) {
      return api.musicPlaylistTracks(chosen.id, { limit: 500, order_by: 'position' })
    }
    if (chosen.kind === 'games' && chosen.id != null) {
      return api.musicTracks({ rom_id: chosen.id, limit: 500, order_by: 'track' })
    }
    if (chosen.kind === 'albums') return api.musicTracks({ album: chosen.value || '', limit: 500, order_by: 'track' })
    if (chosen.kind === 'artists') return api.musicTracks({ artist: chosen.value || '', limit: 500, order_by: 'track' })
    if (chosen.kind === 'platforms' && chosen.id != null) {
      return api.musicTracks({ platform_ids: chosen.id, limit: 500, order_by: 'track' })
    }
    return { items: [], total: 0 }
  },
  enabled: computed(() => Boolean(term.value) || facet.value === 'favorites' || Boolean(selection.value)),
  staleTime: 30_000,
  retry: retryPolicy,
})

const tracks = computed<Track[]>(() => tracksQuery.data.value?.items || [])
const trackLabel = computed(() => term.value
  ? `Search "${term.value}"`
  : facet.value === 'favorites'
    ? 'Starred'
    : selection.value?.name || '')
const total = computed(() => Number(tracksQuery.data.value?.total || tracks.value.length))

const games = computed<MusicGame[]>(() => home.value?.games || [])
const playlists = computed(() => home.value?.playlists || [])

/**
 * "No claim while a request is open" has two shapes, and the second is the one
 * @ux caught on a 6 s `/api/music`: the first load (`isPending`) and a refetch
 * that has nothing on screen yet (`isFetching` with zero games).  With content
 * already on screen a refetch keeps it — stale-while-revalidate — but an empty
 * panel must not keep saying "no soundtrack" while its replacement is in
 * flight.
 */
const showLoading = computed(() =>
  homeQuery.isPending.value || (homeQuery.isFetching.value && !games.value.length),
)
const facetRows = computed<FacetRow[]>(() => facetQuery.data.value?.items || [])

/**
 * One place for "the jukebox could not be read".  The service answers 200 with
 * an `error` string when the music index is unavailable, and the query itself
 * rejects when the request dies, so both have to reach the same frame: the
 * empty states below may only speak after `homeQuery.isSuccess`.
 */
const homeFailure = computed(() => {
  if (homeQuery.isError.value) {
    const error = homeQuery.error.value
    return error instanceof Error ? error.message : 'The music library did not answer.'
  }
  return home.value?.error || ''
})

const stats = computed(() => {
  const h = home.value
  // The page below says what failed; the header does not say it twice.
  if (homeFailure.value) return ''
  if (!h) return 'Reading the jukebox…'
  if (!h.tracks) return 'No soundtrack files found yet'
  const duration = h.duration ? ` · ${Math.round(h.duration / 60)} minutes of music` : ''
  return `${h.tracks} track${h.tracks === 1 ? '' : 's'} across ${h.games_total} game${h.games_total === 1 ? '' : 's'}${duration}`
})

const setSearch = useDebounceFn(() => {
  term.value = search.value.trim()
  if (term.value) selection.value = null
}, 320)

watch(facet, () => {
  selection.value = null
  term.value = ''
  search.value = ''
  if (facet.value === 'favorites') term.value = ''
})

function chooseGame(game: MusicGame): void {
  selection.value = { kind: 'games', id: game.rom_id, name: game.name }
  term.value = ''
  search.value = ''
}

function chooseFacet(row: FacetRow): void {
  const name = row.name || row.value || ''
  selection.value = {
    kind: facet.value,
    id: row.id ?? undefined,
    value: row.value ?? undefined,
    name,
  }
  term.value = ''
  search.value = ''
}

function choosePlaylist(entry: { id: number; name: string }): void {
  selection.value = { kind: 'playlists', id: entry.id, name: entry.name }
  term.value = ''
  search.value = ''

}

async function star(track: Track): Promise<void> {
  void track
  void queryClient.invalidateQueries({ queryKey: ['music'] })
}

async function remove(track: Track): Promise<void> {
  try {
    await api.deleteSoundtrack(Number(track.rom_id || 0), Number(track.rom_file_id || track.id))
    toasts.toast('Track deleted', 'good')
    await queryClient.invalidateQueries({ queryKey: ['music'] })
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}

async function refresh(): Promise<void> {
  manualRefresh.value = true
  try {
    await Promise.all([
      homeQuery.refetch(),
      facetQuery.refetch(),
      tracksQuery.refetch(),
      status.refreshStatus(true),
    ])
  } finally {
    manualRefresh.value = false
  }
}
</script>

<template>
  <PageHeader eyebrow="Listen" title="Jukebox" :sub="stats">
    <template #actions>
      <button class="btn small" type="button" :disabled="homeQuery.isFetching.value" @click="refresh">
        <AppIcon name="refresh" /> Refresh
      </button>
    </template>
  </PageHeader>

  <JukeboxAudioNotice auto-open />

  <div class="jukebox">
    <div class="jukebox-toolbar flex flex-wrap items-center gap-3">
      <div class="chip-row">
        <button
          v-for="entry in FACETS"
          :key="entry.id"
          class="chip-btn"
          :class="{ active: facet === entry.id }"
          type="button"
          @click="facet = entry.id"
        >
          {{ entry.label }}
        </button>
      </div>
      <input v-model="search" class="input jukebox-search" type="search" placeholder="Search titles, artists, albums" @input="setSearch">
    </div>

    <div v-if="showLoading" class="jukebox-grid" aria-busy="true" data-testid="jukebox-loading">
      <div v-for="n in 8" :key="n" class="jukebox-card is-skeleton" aria-hidden="true">
        <div class="jukebox-card-art skel" />
        <div class="jukebox-card-text">
          <div class="skel line" style="width:72%;height:14px" />
          <div class="skel line" style="width:46%;height:11px;margin-top:6px" />
        </div>
      </div>
      <span class="visually-hidden">Loading soundtracks from RomM</span>
    </div>

    <EmptyState
      v-else-if="homeFailure"
      glyph="alert"
      tone="bad"
      title="The jukebox could not be read"
      :body="homeFailure"
      data-testid="jukebox-error"
    >
      <button class="btn" type="button" @click="refresh">Try again</button>
    </EmptyState>

    <template v-else>
      <div v-if="facet === 'games'">
        <div v-if="games.length" class="jukebox-grid">
          <button v-for="game in games" :key="game.rom_id" class="jukebox-card" type="button" @click="chooseGame(game)">
            <div class="jukebox-card-art" :class="{ empty: !game.cover }">
              <img v-if="game.cover" :src="game.cover" alt="" loading="lazy">
              <AppIcon v-else name="cart" :size="18" />
            </div>
            <div class="jukebox-card-text">
              <div class="jukebox-card-title">{{ game.name }}</div>
              <div class="jukebox-card-sub">{{ game.platform || 'Soundtrack' }} · {{ game.count || 0 }} tracks</div>
            </div>
          </button>
        </div>
        <EmptyState
          v-else
          glyph="music"
          title="No soundtrack yet"
          body="Add a soundtrack/ folder next to a game in RomM, then check again. The folder's tracks show up here."
          data-testid="jukebox-empty"
        >
          <button class="btn" type="button" @click="refresh">Check again</button>
        </EmptyState>
      </div>

      <div v-else-if="facet === 'playlists'" class="jukebox-grid">
        <button v-for="entry in playlists" :key="entry.id" class="jukebox-card" type="button" @click="choosePlaylist(entry)">
          <div class="jukebox-card-art empty"><AppIcon name="music" :size="18" /></div>
          <div class="jukebox-card-text">
            <div class="jukebox-card-title">{{ entry.name }}</div>
            <div class="jukebox-card-sub">{{ entry.tracks || 0 }} tracks</div>
          </div>
        </button>
        <p v-if="!playlists.length" class="note">No playlists yet. Build them in RomM and they appear here.</p>
      </div>

      <div v-else-if="facet === 'favorites'" class="note">
        Your starred tracks are below. Star a track from any list to add it.
      </div>

      <div v-else-if="facetQuery.isError.value" class="note">
        {{ facetQuery.error.value instanceof Error ? facetQuery.error.value.message : 'That list could not be read.' }}
      </div>

      <div v-else-if="facetQuery.isPending.value" class="note">Reading…</div>

      <div v-else class="ctx-list">
        <button v-for="row in facetRows" :key="row.value || row.slug || row.name" class="ctx-item" type="button" @click="chooseFacet(row)">
          <span class="name">{{ row.name || row.value }}</span>
          <span class="chip">{{ row.count || 0 }} tracks</span>
        </button>
        <p v-if="!facetRows.length" class="note">Nothing in this list.</p>
      </div>

      <div v-if="facet === 'favorites' && tracksQuery.isPending.value" class="note">Reading your starred tracks…</div>
      <div v-else-if="tracksQuery.isError.value" class="note">{{ tracksQuery.error.value instanceof Error ? tracksQuery.error.value.message : 'Tracks could not be read.' }}</div>
      <TrackList
        v-else-if="tracks.length"
        :tracks="tracks"
        :label="trackLabel"
        :deletable="facet === 'games' || facet === 'albums' || facet === 'artists'"
        @star="star"
        @delete="remove"
      />
      <p v-else-if="selection || term || facet === 'favorites'" class="note">
        {{ term ? 'No track matches that search.' : 'No tracks in this selection.' }}
      </p>
      <p v-if="tracks.length" class="note">{{ total }} track{{ total === 1 ? '' : 's' }} in this selection · {{ fmtMinutes(tracks.reduce((sum, track) => sum + (Number(track.duration) || 0), 0)) }}</p>
    </template>
  </div>
</template>