/**
 * The panel's failure sentences, keyed on the backend's codes.
 *
 * The wire sends causes, never prose: `offline | auth | server_error |
 * unavailable | not_configured`, plus `partial` and `unavailable` maps.  This
 * module is the only place those become English, so a sentence cannot start
 * carrying a port, a path or an exception string by accident.
 *
 * Two rules a cause alone cannot express, both learned from a real server:
 *
 *  - `unavailable` is a capability fact, not a failure.  A RomM build without
 *    the music API answers every query with `soundtrack: unavailable`; a banner
 *    above working results would be permanent noise, so it only speaks when the
 *    query returned nothing or the person filtered to that type.
 *  - the action follows the cause, not the frame: a partial caused by `auth`
 *    must offer settings, not Retry, or it is "Retry on a 404" again.
 */
import type { SearchCause, SearchResponse, SearchSource, SearchType } from './search'

export const TYPE_LABELS: Record<SearchType, string> = {
  game: 'Games',
  soundtrack: 'Soundtracks',
  save: 'Saves',
  state: 'States',
  bios: 'BIOS',
  install: 'Installed games',
}

const PLAIN: Record<SearchCause, string> = {
  offline: 'the RomM server did not answer',
  auth: 'the RomM server rejected the RomMArcade token',
  server_error: 'the RomM server answered with an error',
  unavailable: 'this RomM server does not offer them',
  not_configured: 'search is not configured',
}

export type BannerAction = 'retry' | 'settings' | 'none'

/** What the cause allows.  Only a cause a retry can change earns a Retry. */
export function actionFor(cause: SearchCause): BannerAction {
  if (cause === 'offline' || cause === 'server_error') return 'retry'
  if (cause === 'auth') return 'settings'
  return 'none'
}

export function failureSentence(cause: SearchCause, source: SearchSource): string {
  if (cause === 'not_configured') {
    return source === 'hosted'
      ? 'Hosted search is not configured: add your Algolia keys.'
      : 'Search is not configured: fix the RomM server address.'
  }
  // Each cause owns its prefix: `server_error` under "offline" reads as a
  // contradiction ("offline: the server answered with an error").
  if (cause === 'server_error') return `Search failed: ${PLAIN[cause]}.`
  if (cause === 'unavailable') return 'Search is not available on this RomM server.'
  return `Search is offline: ${PLAIN[cause]}.`
}

export function typeList(types: SearchType[]): string {
  const names = types.map((type) => TYPE_LABELS[type] ?? type)
  if (names.length <= 1) return names[0] ?? ''
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

export type BannerKind = 'all' | 'some' | 'partial' | 'capability'

export interface Banner {
  kind: BannerKind
  sentence: string
  action: BannerAction
  /** The types this banner speaks about, so the caller can key its row. */
  types: SearchType[]
}

export interface BannerContext {
  /** Whether the query returned any rows at all. */
  hasRows: boolean
  /** The types the person asked for; defaults to everything the body knows. */
  selectedTypes?: SearchType[]
}

function firstCause(causes: Partial<Record<SearchType, SearchCause>>): SearchCause {
  const values = Object.values(causes).filter(Boolean) as SearchCause[]
  if (values.includes('offline')) return 'offline'
  if (values.includes('server_error')) return 'server_error'
  if (values.includes('auth')) return 'auth'
  return values[0] ?? 'server_error'
}

export function bannerFor(body: SearchResponse | null, context: BannerContext = { hasRows: true }): Banner | null {
  if (!body) return null
  const down = Object.keys(body.unavailable) as SearchType[]
  const failures = down.filter((type) => body.unavailable[type] !== 'unavailable')
  // Capabilities never compete with failures for the banner.
  if (failures.length) {
    const cause = firstCause(
      Object.fromEntries(failures.map((type) => [type, body.unavailable[type]!])),
    )
    const asked = context.selectedTypes?.length
      ? context.selectedTypes
      : (Object.keys(body.counts) as SearchType[])
    const allDown = asked.every((type) => failures.includes(type))
    if (allDown && failures.length >= asked.length) {
      return { kind: 'all', sentence: failureSentence(cause, body.source), action: actionFor(cause), types: failures }
    }
    return {
      kind: 'some',
      sentence: `${typeList(failures)} could not be read: ${PLAIN[cause]}.`,
      action: actionFor(cause),
      types: failures,
    }
  }

  const partial = Object.keys(body.partial) as SearchType[]
  if (partial.length) {
    // The action follows the cause, not the frame.
    const cause = firstCause(
      Object.fromEntries(partial.map((type) => [type, body.partial[type]!])),
    )
    return {
      kind: 'partial',
      sentence: `${typeList(partial)} are incomplete: some platforms did not answer.`,
      action: actionFor(cause),
      types: partial,
    }
  }

  // A capability with no rows to stand beside speaks; above working rows it
  // stays silent, because "this server has no music API" is not news every
  // keystroke.  Filtering to that type is asking about it.
  const capabilities = down.filter((type) => body.unavailable[type] === 'unavailable')
  if (capabilities.length) {
    const asked = context.selectedTypes
    const onlyAsked = Boolean(asked?.length) && asked!.every((type) => capabilities.includes(type))
    if (!context.hasRows || onlyAsked) {
      return {
        kind: 'capability',
        sentence: failureSentence('unavailable', body.source),
        action: 'none',
        types: capabilities,
      }
    }
  }
  return null
}

/**
 * A capability type keeps its group header where it would have been, with the
 * fact in it and no rows — otherwise "no matches" is the only answer someone
 * searching for a soundtrack on a server without a music API ever gets.
 */
export function capabilityNotice(type: SearchType): string {
  const label = (TYPE_LABELS[type] ?? type).toLowerCase()
  return `This RomM server does not serve ${label}, so there is nothing here to search. Nothing is wrong with your library.`
}
