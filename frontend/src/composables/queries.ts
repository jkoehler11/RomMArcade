import { useQuery } from '@tanstack/vue-query'
import { computed, unref, type MaybeRefOrGetter } from 'vue'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { Platform, Rom, RomList } from '@/api/types'

/**
 * How often an open list re-asks the service for new games.
 *
 * RomM registers an uploaded game in its own scan, which this app hears about
 * only by asking: the server revalidates its cached library on a 30 s timer, so
 * a minute here is enough to surface a fresh upload without polling RomM hard.
 */
const LIBRARY_POLL_MS = 60_000

/**
 * Query wrappers are thin on purpose: they own the key and the unwrapping, and
 * leave every view free to decide what a loading skeleton looks like.  Views
 * that ask for the same shelf share one request through TanStack's cache.
 */

export function usePlatformsQuery(all = false) {
  const query = useQuery({
    queryKey: all ? keys.platformsAll : keys.platforms,
    queryFn: () => (all ? api.platforms({ all: true }) : api.platforms()),
    staleTime: 60_000,
    // A scan RomM ran on its own registers new games without telling anyone,
    // so an open page asks again on a timer instead of only on navigation.
    refetchInterval: LIBRARY_POLL_MS,
  })
  const platforms = computed<Platform[]>(() => query.data.value?.platforms ?? [])
  return { ...query, platforms }
}

export function useInstallsQuery() {
  const query = useQuery({
    queryKey: keys.installs,
    queryFn: () => api.installs(),
    staleTime: 20_000,
  })
  const installs = computed(() => query.data.value?.installs ?? [])
  const history = computed(() => query.data.value?.history ?? [])
  return { ...query, installs, history }
}

/**
 * `keepRows` is for a page with a genre filter: a pick re-reads the list, and a
 * skeleton in place of the rows would take the open dropdown with it.
 */
export function useRomListQuery(
  params: MaybeRefOrGetter<Record<string, unknown>>,
  enabled: MaybeRefOrGetter<boolean> = true,
  { keepRows = false } = {},
) {
  const resolved = computed(() => (typeof params === 'function' ? params() : unref(params)))
  const query = useQuery({
    queryKey: computed(() => keys.roms(resolved.value)),
    queryFn: () => api.roms(resolved.value),
    enabled,
    staleTime: 30_000,
    // Same reason as the platform list: an upload scanned by RomM has to reach
    // an open shelf without a reload.
    refetchInterval: LIBRARY_POLL_MS,
    placeholderData: keepRows ? (previous) => previous : undefined,
  })
  const roms = computed<Rom[]>(() => query.data.value?.items ?? [])
  const total = computed(() => query.data.value?.total ?? 0)
  // Rows from the last copy RomM sent, because its rom list could not be
  // re-read.  The shelf says so instead of claiming the library is empty.
  const stale = computed(() => Boolean(query.data.value?.stale))
  return { ...query, roms, total, stale, params: resolved }
}

/**
 * The genre labels a filter's dropdown offers: the library's, or those of the
 * platforms the page is narrowed to.  Counts ride along so a label that
 * would leave an empty grid is visibly small before it is picked.
 */
export function useGenresQuery(platform: MaybeRefOrGetter<string | string[]> = '') {
  const resolved = computed(() => [typeof platform === 'function' ? platform() : unref(platform)].flat().filter(Boolean))
  const query = useQuery({
    queryKey: computed(() => keys.genres(resolved.value)),
    queryFn: () => api.genres({ platform: resolved.value }),
    staleTime: 60_000,
  })
  return { ...query, options: computed(() => query.data.value?.genres ?? []) }
}

/** RetroAchievements progress across the library, for the Achievements page. */
export function useAchievementsQuery() {
  const query = useQuery({
    queryKey: keys.achievements,
    queryFn: () => api.achievements(),
    staleTime: 60_000,
    refetchInterval: LIBRARY_POLL_MS,
  })
  const overview = computed(() => query.data.value ?? null)
  return { ...query, overview }
}

/** The home screen's genre rows, ordered by what this machine plays. */
export function useGenreShelvesQuery(params: { limit?: number; per?: number } = {}) {
  const query = useQuery({
    queryKey: keys.genreShelves(params),
    queryFn: () => api.genreShelves(params),
    staleTime: 60_000,
  })
  return {
    ...query,
    rows: computed(() => query.data.value?.rows ?? []),
    basis: computed(() => query.data.value?.basis ?? 'library'),
    played: computed(() => query.data.value?.played ?? 0),
  }
}

export function useRomQuery(id: MaybeRefOrGetter<number>) {
  const resolved = computed(() => Number(typeof id === 'function' ? id() : unref(id)))
  const query = useQuery({
    queryKey: computed(() => keys.rom(resolved.value)),
    queryFn: () => api.rom(resolved.value).then((response) => response.rom),
    enabled: computed(() => Number.isFinite(resolved.value) && resolved.value > 0),
    staleTime: 30_000,
  })
  return { ...query, rom: computed(() => query.data.value ?? null) }
}

export function useRomPlaytimeQuery(id: MaybeRefOrGetter<number>) {
  const resolved = computed(() => Number(typeof id === 'function' ? id() : unref(id)))
  const query = useQuery({
    queryKey: computed(() => keys.romPlaytime(resolved.value)),
    queryFn: () => api.romPlaytime(resolved.value).then((response) => response.playtime),
    enabled: computed(() => Number.isFinite(resolved.value) && resolved.value > 0),
    staleTime: 0,
    // The session is recorded when the emulator closes; an open game page asks
    // again on a timer and when the window comes back from the game.
    refetchInterval: 30_000,
  })
  return { ...query, playtime: computed(() => query.data.value ?? null) }
}

export function useCollectionsQuery(fresh = false) {
  const query = useQuery({
    queryKey: keys.collections,
    queryFn: () => api.collections(fresh),
    staleTime: 30_000,
  })
  const collections = computed(() => query.data.value?.collections ?? [])
  return { ...query, collections, reason: computed(() => query.data.value?.reason ?? '') }
}

export function emptyList(): RomList {
  return { items: [], total: 0, limit: 0, offset: 0 }
}
