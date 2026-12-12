import { describe, expect, it } from 'vitest'
import {
  createSearchRunner,
  SEARCH_POLICY,
  SEARCH_TYPES,
  type SearchResponse,
} from '@/lib/search'

function body(query: string): SearchResponse {
  return {
    query,
    total: 1,
    groups: [],
    counts: Object.fromEntries(SEARCH_TYPES.map((type) => [type, 0])) as SearchResponse['counts'],
    unavailable: {},
    partial: {},
    reason: '',
    source: 'local',
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

/** A fetcher whose calls are resolved by hand, in the test's order. */
function manualFetcher() {
  const calls: { query: string; signal: AbortSignal; settle: ReturnType<typeof deferred<SearchResponse>> }[] = []
  const fetch = (query: string, signal: AbortSignal) => {
    const settle = deferred<SearchResponse>()
    calls.push({ query, signal, settle })
    return settle.promise
  }
  return { calls, fetch }
}

describe('the search runner', () => {
  it('sends the trimmed query and applies its answer', async () => {
    const seen: string[] = []
    const runner = createSearchRunner(async (query) => {
      seen.push(query)
      return body(query)
    })
    const result = await runner.run('  zel  ')
    expect(seen).toEqual(['zel'])
    expect(result?.query).toBe('zel')
  })

  it('does not drop a correct body when the input kept a trailing space', async () => {
    // The guard compares body.query to what was sent, never to the live input;
    // "zel " in, "zel" out is the case where an input comparison fails silently.
    const runner = createSearchRunner(async (query) => body(query))
    const result = await runner.run('zel ')
    expect(result).not.toBeNull()
    expect(result?.query).toBe('zel')
  })

  it('drops an older answer that lands after a newer one', async () => {
    const { calls, fetch } = manualFetcher()
    const runner = createSearchRunner(fetch)
    const first = runner.run('zel')
    const second = runner.run('zelda')
    calls[1].settle.resolve(body('zelda'))
    expect((await second)?.query).toBe('zelda')
    calls[0].settle.resolve(body('zel'))
    expect(await first).toBeNull()
  })

  it('aborts the previous request instead of letting it finish', async () => {
    const { calls, fetch } = manualFetcher()
    const runner = createSearchRunner(fetch)
    const first = runner.run('zel')
    expect(calls[0].signal.aborted).toBe(false)
    const second = runner.run('zelda')
    expect(calls[0].signal.aborted).toBe(true)
    calls[1].settle.resolve(body('zelda'))
    await second
    calls[0].settle.resolve(body('zel'))
    expect(await first).toBeNull()
  })

  it('sends nothing under two characters and cancels what was running', async () => {
    const { calls, fetch } = manualFetcher()
    const runner = createSearchRunner(fetch)
    const pending = runner.run('zel')
    expect(await runner.run('z')).toBeNull()
    expect(calls).toHaveLength(1)
    expect(calls[0].signal.aborted).toBe(true)
    calls[0].settle.resolve(body('zel'))
    expect(await pending).toBeNull()
  })

  it('applies a re-sent identical query once', async () => {
    const { calls, fetch } = manualFetcher()
    const runner = createSearchRunner(fetch)
    const first = runner.run('zelda')
    const second = runner.run('zelda')
    calls[1].settle.resolve(body('zelda'))
    expect((await second)?.query).toBe('zelda')
    calls[0].settle.resolve(body('zelda'))
    expect(await first).toBeNull()
  })

  it('surfaces a real failure rather than swallowing it as an abort', async () => {
    const runner = createSearchRunner(async () => {
      throw new Error('service said no')
    })
    await expect(runner.run('zelda')).rejects.toThrow('service said no')
  })

  it('a cancelled request cannot apply, even if its fetcher ignores the signal', async () => {
    // The ordering guarantee must not rest on the fetcher's honour.
    const { calls, fetch } = manualFetcher()
    const runner = createSearchRunner(fetch)
    const pending = runner.run('zelda')
    runner.cancel()
    calls[0].settle.resolve(body('zelda'))
    expect(await pending).toBeNull()
  })

  it('takes its floor from the caller, so a hosted index can ask for three', async () => {
    const seen: string[] = []
    const hosted = createSearchRunner(async (query) => {
      seen.push(query)
      return body(query)
    }, { minQuery: 3 })
    expect(await hosted.run('ze')).toBeNull()
    expect(seen).toEqual([])
    expect((await hosted.run('zel'))?.query).toBe('zel')
    expect(seen).toEqual(['zel'])
  })

  it('carries the per-source timing #185 needs without a shared constant', () => {
    expect(SEARCH_POLICY.local).toEqual({ uiMinQuery: 2, remoteMinQuery: 2, debounceMs: 180 })
    expect(SEARCH_POLICY.hosted).toEqual({ uiMinQuery: 2, remoteMinQuery: 3, debounceMs: 250 })
    // The UI gate is two under both: below it nothing is sent and recents render.
    // Only the *remote* floor differs, because that one spends a hosted request.
    expect(SEARCH_POLICY.hosted.uiMinQuery).toBe(SEARCH_POLICY.local.uiMinQuery)
  })
})
