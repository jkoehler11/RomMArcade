import { computed, toValue, type MaybeRefOrGetter } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import type { RouteLocationRaw } from 'vue-router'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { RomDetail } from '@/api/types'

export type MetadataKind = 'genre' | 'developer' | 'publisher' | 'company' | 'franchise' | 'collection'

/**
 * Where a name on the game page leads: a genre has its own page, and the rest
 * open the group RomM generates for that name.  RomM makes a group only from
 * three games up, and an older one has no developer or publisher groups, so
 * the lists are read first and a name without a group has no link.
 */
export function useMetadataLinks(rom: MaybeRefOrGetter<RomDetail>) {
  function groups(kind: MetadataKind, wanted: () => boolean) {
    const query = useQuery({
      queryKey: keys.virtualCollections(kind),
      queryFn: () => api.virtualCollections(kind),
      enabled: computed(wanted),
      staleTime: 300_000,
      retry: false,
    })
    const ids = computed(() => new Map(
      (query.data.value?.collections || []).map((row) => [String(row.name).toLowerCase(), String(row.id)]),
    ))
    return { ids, answered: computed(() => query.isSuccess.value || query.isError.value) }
  }
  const has = (names?: string[]) => Boolean(names?.length)

  const franchise = groups('franchise', () => has(toValue(rom).franchises))
  const collection = groups('collection', () => has(toValue(rom).meta_collections))
  const developer = groups('developer', () => has(toValue(rom).developers))
  const publisher = groups('publisher', () => has(toValue(rom).publishers))
  const missing = (names: string[] | undefined, own: ReturnType<typeof groups>) => own.answered.value
    && (names || []).some((name) => !own.ids.value.has(name.toLowerCase()))
  // The merged company groups stand in for whatever the split ones do not hold.
  const company = groups('company', () => {
    const { companies, developers, publishers } = toValue(rom)
    if (!has(developers) && !has(publishers)) return has(companies)
    return missing(developers, developer) || missing(publishers, publisher)
  })
  const sources: Record<Exclude<MetadataKind, 'genre'>, Array<[MetadataKind, ReturnType<typeof groups>]>> = {
    franchise: [['franchise', franchise]],
    collection: [['collection', collection]],
    company: [['company', company]],
    developer: [['developer', developer], ['company', company]],
    publisher: [['publisher', publisher], ['company', company]],
  }

  function linkFor(kind: MetadataKind, name: string): RouteLocationRaw | null {
    if (kind === 'genre') return `/genre/${encodeURIComponent(name)}`
    for (const [type, source] of sources[kind]) {
      const id = source.ids.value.get(name.toLowerCase())
      if (id) return { path: `/collection/${encodeURIComponent(id)}`, query: { virtual: '1', type } }
    }
    return null
  }
  return { linkFor }
}
