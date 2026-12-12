/**
 * The panel's failure sentences, keyed on the backend's codes.
 *
 * The wire sends causes, never prose: `offline | auth | server_error |
 * unavailable | not_configured`, plus `partial` and `unavailable` maps.  This
 * module is the only place those become English, so a sentence cannot start
 * carrying a port, a path or an exception string by accident.
 *
 * `not_configured` is deliberately ambiguous and keys on `source`: an
 * unparseable stored address is fixed in the server field, a hosted index with
 * no keys is fixed in the key fields.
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

export function failureSentence(cause: SearchCause, source: SearchSource): string {
  if (cause === 'not_configured') {
    return source === 'hosted'
      ? 'Hosted search is not configured: add your Algolia keys.'
      : 'Search is not configured: fix the RomM server address.'
  }
  if (cause === 'unavailable') return 'Search is not available on this RomM server.'
  return `Search is offline: ${PLAIN[cause]}.`
}

export function typeList(types: SearchType[]): string {
  const names = types.map((type) => TYPE_LABELS[type] ?? type)
  if (names.length <= 1) return names[0] ?? ''
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

export type BannerKind = 'all' | 'some' | 'partial'

export interface Banner {
  kind: BannerKind
  sentence: string
  /** The action the cause allows: a retry only where retrying can change it. */
  action: 'retry' | 'settings' | 'none'
}

function firstCause(causes: Partial<Record<SearchType, SearchCause>>): SearchCause {
  const values = Object.values(causes).filter(Boolean) as SearchCause[]
  // A mixed cause set is already a lost request; the strongest remedy wins:
  // offline/server_error can be retried, auth needs the token, the rest nothing.
  if (values.includes('offline')) return 'offline'
  if (values.includes('server_error')) return 'server_error'
  if (values.includes('auth')) return 'auth'
  return values[0] ?? 'server_error'
}

export function bannerFor(body: SearchResponse | null): Banner | null {
  if (!body) return null
  const downTypes = Object.keys(body.unavailable) as SearchType[]
  const partialTypes = Object.keys(body.partial) as SearchType[]
  if (downTypes.length) {
    const cause = firstCause(body.unavailable)
    const asked = Object.keys(body.counts).length || downTypes.length
    const action = cause === 'auth' ? 'settings' : cause === 'offline' || cause === 'server_error' ? 'retry' : 'none'
    if (downTypes.length >= asked) {
      return { kind: 'all', sentence: failureSentence(cause, body.source), action }
    }
    return {
      kind: 'some',
      sentence: `${typeList(downTypes)} could not be read: ${PLAIN[cause]}.`,
      action,
    }
  }
  if (partialTypes.length) {
    return {
      kind: 'partial',
      // Type labels are plural ("Saves", "BIOS"), so the verb is always "are".
      sentence: `${typeList(partialTypes)} are incomplete: some platforms did not answer.`,
      action: 'retry',
    }
  }
  return null
}
