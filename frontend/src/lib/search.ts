/**
 * The search request runner: what goes on the wire and which answer may land.
 *
 * The modal's oldest bug class is a correct number about the wrong thing — a
 * count that reads as a total, a "no matches" that means "no request".  The
 * request layer has the same shape: `zel` is sent, `zelda` is sent, the `zel`
 * body lands second, and the panel renders older rows under a newer query with
 * nothing on screen that looks wrong.
 *
 * Two rules, both here rather than in the component:
 *  1. trim before sending, and keep the exact string that was sent;
 *  2. a body applies only when `body.query` equals that sent string — never
 *     the live input, which can have grown a trailing space the server trimmed.
 * Every request aborts its predecessor; the sequence number stops a re-sent
 * identical query from applying twice.
 */

export const SEARCH_TYPES = ['game', 'soundtrack', 'save', 'state', 'bios', 'install'] as const
export type SearchType = (typeof SEARCH_TYPES)[number]

/** The browser's failure vocabulary; the backend sends codes, never prose. */
export type SearchCause = 'offline' | 'auth' | 'server_error' | 'unavailable' | 'not_configured'
/** `query too short` is a third state, not a failure: nothing was asked. */
export type SearchReason = '' | 'query too short' | 'budget_spent'
export type SearchSource = 'local' | 'hosted'

export interface SearchField {
  label: string
  value: string
  /** `none` means the read happened and the thing is absent. There is no "unread". */
  state: 'value' | 'none'
  /** A URL the shell fetches and opens, distinct from the hit's `route`. */
  href?: string
}

export interface SearchHit {
  type: SearchType
  id: string | number
  title: string
  subtitle: string
  platform: string
  platform_slug: string
  thumb: string | null
  route: string
  score: number
  matched_field: 'title' | 'subtitle' | 'platform'
  unavailable: null
  fields: SearchField[]
}

export interface SearchGroup {
  type: SearchType
  /** The match count, or null when the type is incomplete: never a total then. */
  count: number | null
  items: SearchHit[]
}

export interface SearchResponse {
  query: string
  total: number | null
  groups: SearchGroup[]
  /** Only the types that were asked for: a `types=` request omits the rest. */
  counts: Partial<Record<SearchType, number | null>>
  unavailable: Partial<Record<SearchType, SearchCause>>
  partial: Partial<Record<SearchType, SearchCause>>
  reason: SearchReason
  source: SearchSource
}

export interface SearchPolicy {
  /** Characters before the UI sends anything at all; 2 under both sources. */
  uiMinQuery: number
  /** Characters before a *hosted* call is worth its budget; below it, ask local. */
  remoteMinQuery: number
  /** How long the view waits after the last keystroke. */
  debounceMs: number
}

/**
 * Per-source timing. The UI gate is 2 under both sources — below it nothing is
 * asked and nothing may fail, so recents render. The remote floor is the
 * routing rule: a hosted index is metered and the server cannot debounce, so
 * two characters stay local rather than spending a request (#185).
 */
export const SEARCH_POLICY: Record<SearchSource, SearchPolicy> = {
  local: { uiMinQuery: 2, remoteMinQuery: 2, debounceMs: 180 },
  hosted: { uiMinQuery: 2, remoteMinQuery: 3, debounceMs: 250 },
}

/** Under two characters no request is sent at all (`search.py: MIN_QUERY`). */
export const MIN_QUERY = SEARCH_POLICY.local.uiMinQuery
/** Long enough that a fast typist sends one request, short enough to feel live. */
export const DEBOUNCE_MS = SEARCH_POLICY.local.debounceMs
/** A panel skeleton over a 40-60 ms build is two frames, not feedback. */
export const SKELETON_DELAY_MS = 150

export type SearchFetcher = (query: string, signal: AbortSignal) => Promise<SearchResponse>

export interface SearchRunnerOptions {
  /** Defaults to the UI floor; pass `SEARCH_POLICY[source].remoteMinQuery`. */
  minQuery?: number
}

export interface SearchRunner {
  /** Resolves the body to render, or null when this answer must not land. */
  run(raw: string): Promise<SearchResponse | null>
  cancel(): void
}

export function createSearchRunner(
  fetch: SearchFetcher,
  options: SearchRunnerOptions = {},
): SearchRunner {
  const minQuery = options.minQuery ?? MIN_QUERY
  let lastSent = ''
  let sequence = 0
  let inFlight: AbortController | null = null

  return {
    cancel() {
      // Bumping the sequence is what makes the guarantee ours: a fetcher that
      // ignores its signal would otherwise resolve into a cancelled call and
      // apply, because its `mine` still equals `sequence`.
      sequence += 1
      inFlight?.abort()
      inFlight = null
    },

    async run(raw: string): Promise<SearchResponse | null> {
      const query = raw.trim()
      if (query.length < minQuery) {
        // Nothing is asked, so nothing may fail: the caller shows recent
        // searches, and a failure banner here would describe a request that
        // never happened.
        inFlight?.abort()
        inFlight = null
        lastSent = ''
        return null
      }
      inFlight?.abort()
      const controller = new AbortController()
      inFlight = controller
      const mine = ++sequence
      lastSent = query
      try {
        const body = await fetch(query, controller.signal)
        if (mine !== sequence || body.query !== lastSent) return null
        return body
      } catch (error) {
        // An abort is the expected way to lose; only a real failure surfaces.
        if (controller.signal.aborted) return null
        throw error
      } finally {
        if (inFlight === controller) inFlight = null
      }
    },
  }
}
