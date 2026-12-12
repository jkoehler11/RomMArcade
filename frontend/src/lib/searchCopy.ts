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

export type BannerAction = 'retry' | 'settings' | 'none'

/** Where a `settings` action goes and what it is called, as one fact. */
export interface CauseTarget {
  route: string
  label: string
}

/** Everything one cause says.  Sentence, button and destination together. */
export interface CauseCopy {
  /** What the button does.  Only a cause a retry can change earns a Retry. */
  action: BannerAction
  /** The sentence, built from the source where the remedy depends on it. */
  sentence: (source: SearchSource) => string
  /** The clause a type-scoped sentence appends after "could not be read: ". */
  clause: string
  /** The failure in one neutral sentence, for the library card and Settings. */
  plain: string
  /** The header chip's word. */
  chip: string
  /** The sidebar's word for the same state. */
  status: string
  /** Present exactly when `action` is `settings`; asserted by the completeness test. */
  target?: CauseTarget
}

const SERVER_SETTINGS: CauseTarget = { route: '/settings', label: 'Server settings' }
const EMULATORS: CauseTarget = { route: '/emulators', label: 'Open Emulators' }

/**
 * One row per cause: the sentence, the button's label and the route it opens.
 *
 * The table is the home of the copy rather than a helper beside it, because a
 * cause whose sentence and action are decided in two places drifts — a label
 * that named one screen while the route opened another shipped twice (#223,
 * #230).  Adding a cause now means making the three decisions in one row, and
 * `tests/searchCopy.spec.ts` asserts the table covers the vocabulary exactly.
 */
export const CAUSE_COPY: Record<SearchCause, CauseCopy> = {
  offline: {
    action: 'retry',
    clause: 'the RomM server did not answer',
    plain: 'The RomM server did not answer.',
    chip: 'Offline',
    status: 'Not connected',
    sentence: () => 'Search is offline: the RomM server did not answer.',
  },
  auth: {
    action: 'settings',
    target: SERVER_SETTINGS,
    clause: 'the RomM server rejected the saved token',
    plain: 'The RomM server rejected the saved token.',
    chip: 'Sign-in',
    status: 'Signed out',
    sentence: () => 'Search cannot sign in: the RomM server rejected the saved token.',
  },
  server_error: {
    action: 'retry',
    clause: 'the RomM server answered with an error',
    plain: 'The RomM server answered with an error.',
    chip: 'Error',
    status: 'Connected, with errors',
    sentence: () => 'Search failed: the RomM server answered with an error.',
  },
  unavailable: {
    action: 'none',
    clause: 'this RomM server does not offer them',
    plain: 'This RomM server does not offer that.',
    chip: 'Limited',
    status: 'Connected',
    sentence: () => 'Search is not available on this RomM server.',
  },
  not_configured: {
    action: 'none',
    clause: 'search is not configured',
    plain: 'This RomM server address is not set up.',
    chip: 'Setup',
    status: 'Not set up',
    sentence: (source) => (source === 'hosted'
      ? 'Hosted search is not configured: add your Algolia keys.'
      : 'Search is not configured: fix the RomM server address.'),
  },
  // The only sentences allowed to name RomMArcade as the thing that did not do
  // something: these are our switch and our folder, and each opens Emulators.
  emulation_off: {
    action: 'settings',
    target: EMULATORS,
    clause: 'the emulator manager is turned off in RomMArcade',
    plain: 'The emulator manager is turned off in RomMArcade.',
    chip: 'Setup',
    status: 'Connected',
    sentence: () => 'Saves, states and BIOS could not be read: the emulator manager is turned off in RomMArcade.',
  },
  emulation_not_configured: {
    action: 'settings',
    target: EMULATORS,
    clause: 'RomMArcade has no EmuDeck folder set',
    plain: 'RomMArcade has no EmuDeck folder set.',
    chip: 'Setup',
    status: 'Connected',
    sentence: () => 'Saves, states and BIOS could not be read: RomMArcade has no EmuDeck folder set.',
  },
}

export function actionFor(cause: SearchCause): BannerAction {
  return CAUSE_COPY[cause].action
}

export function failureSentence(cause: SearchCause, source: SearchSource): string {
  return CAUSE_COPY[cause].sentence(source)
}

/** The label and the route from one row, so they cannot disagree. */
export function settingsTarget(cause?: SearchCause | ''): CauseTarget {
  const row = cause ? CAUSE_COPY[cause as SearchCause] : undefined
  return row?.target ?? SERVER_SETTINGS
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
      sentence: `${typeList(failures, true)} could not be read: ${CAUSE_COPY[cause].clause}.`,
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

/** The neutral sentence for a cause, or '' when the code is not one of ours. */
export function plainFor(cause?: string | null): string {
  const row = cause ? (CAUSE_COPY as Record<string, CauseCopy>)[cause] : undefined
  return row?.plain ?? ''
}

/** The header chip's word for a cause. */
export function chipFor(cause?: string | null): string {
  const row = cause ? (CAUSE_COPY as Record<string, CauseCopy>)[cause] : undefined
  return row?.chip ?? ''
}

/** The sidebar's word for a cause. */
export function statusFor(cause?: string | null): string {
  const row = cause ? (CAUSE_COPY as Record<string, CauseCopy>)[cause] : undefined
  return row?.status ?? ''
}
