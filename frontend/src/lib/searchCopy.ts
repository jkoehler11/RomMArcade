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
import { SEARCH_TYPES } from './search'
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
  auth: 'the RomM server rejected the saved token',
  server_error: 'the RomM server answered with an error',
  unavailable: 'this RomM server does not offer them',
  not_configured: 'search is not configured',
  emulation_off: 'the emulator manager is turned off in RomMArcade',
  emulation_not_configured: 'RomMArcade has no EmuDeck folder set',
}

export type BannerAction = 'retry' | 'settings' | 'none'

/** What the cause allows.  Only a cause a retry can change earns a Retry. */
/**
 * Where a `settings` action goes, and what it is called.
 *
 * One function because a label and a route that decide separately can disagree
 * — "Server settings" opening Emulators is exactly that bug (#223, #230).
 */
export function settingsTarget(cause?: SearchCause | ''): { route: string; label: string } {
  const emulators = String(cause ?? '').startsWith('emulation_')
  return emulators
    ? { route: '/emulators', label: 'Open Emulators' }
    : { route: '/settings', label: 'Server settings' }
}

export function actionFor(cause: SearchCause): BannerAction {
  if (cause === 'offline' || cause === 'server_error') return 'retry'
  if (cause === 'auth' || cause === 'emulation_off' || cause === 'emulation_not_configured') return 'settings'
  return 'none'
}

export function failureSentence(cause: SearchCause, source: SearchSource): string {
  if (cause === 'not_configured') {
    return source === 'hosted'
      ? 'Hosted search is not configured: add your Algolia keys.'
      : 'Search is not configured: fix the RomM server address.'
  }
  // The prefix names what the app tried to do (search); the clause names what
  // the server did.  A server that answered — with an error, or with a refusal —
  // is never called "offline".
  if (cause === 'server_error') return `Search failed: ${PLAIN[cause]}.`
  if (cause === 'auth') return `Search cannot sign in: ${PLAIN[cause]}.`
  // The one sentence allowed to name RomMArcade as the thing that did not do
  // something: this is our switch, and the remedy is a screen in this app.
  if (cause === 'emulation_off' || cause === 'emulation_not_configured') {
    return `Saves, states and BIOS could not be read: ${PLAIN[cause]}.`
  }
  if (cause === 'unavailable') return 'Search is not available on this RomM server.'
  return `Search is offline: ${PLAIN[cause]}.`
}

export function typeList(types: SearchType[], midSentence = false): string {
  // Mid-sentence the labels read as prose ("Saves, states and BIOS"); acronyms
  // stay upper ("BIOS") and the first word keeps its capital.
  const names = types.map((type, index) => {
    const label = TYPE_LABELS[type] ?? type
    if (!midSentence || index === 0 || label === label.toUpperCase()) return label
    return label.toLowerCase()
  })
  if (names.length <= 1) return names[0] ?? ''
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

export type BannerKind = 'all' | 'some' | 'partial' | 'capability'

export interface Banner {
  kind: BannerKind
  sentence: string
  /** A second line only where the next step is a guess (a rejected token). */
  detail?: string
  action: BannerAction
  /** The cause that produced the action, so the label can name the screen. */
  cause?: SearchCause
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
  const inTypeOrder = (types: SearchType[]): SearchType[] =>
    [...types].sort((a, b) => SEARCH_TYPES.indexOf(a) - SEARCH_TYPES.indexOf(b))
  const down = inTypeOrder(Object.keys(body.unavailable) as SearchType[])
  const failures = inTypeOrder(down.filter((type) => body.unavailable[type] !== 'unavailable'))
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
      return {
        kind: 'all',
        sentence: failureSentence(cause, body.source),
        detail: cause === 'auth'
          ? 'The token may have been revoked in RomM, or that RomM user\'s password changed.'
          : undefined,
        action: actionFor(cause),
        cause,
        types: failures,
      }
    }
    return {
      kind: 'some',
      sentence: `${typeList(failures, true)} could not be read: ${PLAIN[cause]}.`,
      action: actionFor(cause),
      cause,
      types: failures,
    }
  }

  const partial = inTypeOrder(Object.keys(body.partial) as SearchType[])
  if (partial.length) {
    // The action follows the cause, not the frame.
    const cause = firstCause(
      Object.fromEntries(partial.map((type) => [type, body.partial[type]!])),
    )
    return {
      kind: 'partial',
      sentence: `${typeList(partial)} are incomplete: some platforms did not answer.`,
      action: actionFor(cause),
      cause,
      types: partial,
    }
  }

  // A capability with no rows to stand beside speaks; above working rows it
  // stays silent, because "this server has no music API" is not news every
  // keystroke.  Filtering to that type is asking about it.
  const capabilities = inTypeOrder(down.filter((type) => body.unavailable[type] === 'unavailable'))
  if (capabilities.length) {
    const asked = context.selectedTypes?.length
      ? context.selectedTypes
      : (Object.keys(body.counts) as SearchType[])
    const allCapability = asked.every((type) => capabilities.includes(type))
    if (!context.hasRows || allCapability) {
      // Type-scoped unless every type asked for is a capability: the broad
      // "search is not available" claim is false when five types answered and
      // only the sixth is missing, and a header underneath would contradict it.
      return {
        kind: 'capability',
        sentence: `${typeList(capabilities)} are not available on this RomM server.`,
        detail: allCapability && !context.hasRows ? 'Nothing is wrong with your library.' : undefined,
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
 *
 * Short and type-scoped: the header is a type, and a panel that still shows
 * four game rows needs no reassurance.  The long "nothing is wrong with your
 * library" line belongs to the whole-panel block, where there are no rows.
 */
export function capabilityNotice(type: SearchType): string {
  const label = (TYPE_LABELS[type] ?? type).toLowerCase()
  return `This RomM server does not offer ${label}, so there is nothing here to search.`
}
