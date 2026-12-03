<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useDebounceFn } from '@vueuse/core'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import type { FacetRow, MusicGame, Track } from '@/api/types'
import { useToasts } from '@/composables/useToasts'
import { fmtMinutes } from '@/lib/format'
import AppIcon from '@/components/ui/AppIcon.vue'
import TrackList from '@/components/jukebox/TrackList.vue'

const queryClient = useQueryClient()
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

const homeQuery = useQuery({
  queryKey: ['music', 'home'],
  queryFn: () => api.musicHome(false),
  staleTime: 45_000,
})
const home = computed(() => homeQuery.data.value)

const facetQuery = useQuery({
  queryKey: computed(() => ['music', 'facet', facet.value]),
  queryFn: () => api.musicFacet(facet.value, { limit: 200, order_by: 'value' }),
  enabled: computed(() => ['albums', 'artists', 'platforms'].includes(facet.value)),
  staleTime: 60_000,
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
})

const tracks = computed<Track[]>(() => tracksQuery.data.value?.items || [])
const trackLabel = computed(() => term.value
  ? `Search “${term.value}”`
  : facet.value === 'favorites'
    ? 'Starred'
    : selection.value?.name || '')
const total = computed(() => Number(tracksQuery.data.value?.total || tracks.value.length))

const games = computed<MusicGame[]>(() => home.value?.games || [])
const playlists = computed(() => home.value?.playlists || [])
const facetRows = computed<FacetRow[]>(() => facetQuery.data.value?.items || [])

const stats = computed(() => {
  const h = home.value
  if (!h) return 'Reading the jukebox…'
  if (!h.tracks) return h.error || 'No soundtrack files found yet'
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

function refresh(): void {
  void homeQuery.refetch()
  void facetQuery.refetch()
  void tracksQuery.refetch()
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

    <p v-if="homeQuery.isPending.value" class="note">Reading the jukebox…</p>

    <template v-else>
      <div v-if="facet === 'games'" class="jukebox-grid">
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
        <p v-if="!games.length" class="note">No game has a soundtrack yet. Add a soundtrack/ folder next to a game in RomM.</p>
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
