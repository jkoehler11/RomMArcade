import { describe, expect, it } from 'vitest'
import type { SearchResponse } from '@/lib/search'
import { bannerFor, failureSentence, typeList } from '@/lib/searchCopy'

function body(overrides: Partial<SearchResponse> = {}): SearchResponse {
  return {
    query: 'zel',
    total: 0,
    groups: [],
    counts: { game: 0, soundtrack: 0, save: 0, state: 0, bios: 0, install: 0 },
    unavailable: {},
    partial: {},
    reason: '',
    source: 'local',
    ...overrides,
  }
}

describe('search copy', () => {
  it('has one sentence per cause, and none of them carries a path or a port', () => {
    const sentences = (['offline', 'auth', 'server_error', 'unavailable', 'not_configured'] as const)
      .map((cause) => failureSentence(cause, 'local'))
    for (const sentence of sentences) {
      // A sentence may name a cause after a colon; what it may never carry is a
      // path separator or a port, the two things a support screenshot leaks.
      expect(sentence).not.toContain('/')
      expect(sentence).not.toContain('\\')
      expect(sentence).not.toMatch(/:\d{2,5}\b/)
    }
    expect(new Set(sentences).size).toBe(sentences.length)
  })

  it('gives server_error its own prefix, not offline with an error inside', () => {
    const sentence = failureSentence('server_error', 'local')
    expect(sentence).toBe('Search failed: the RomM server answered with an error.')
    expect(sentence).not.toContain('offline')
  })

  it('splits not_configured on the source, because the remedy is a different field', () => {
    expect(failureSentence('not_configured', 'hosted')).toContain('Algolia keys')
    expect(failureSentence('not_configured', 'local')).toContain('RomM server address')
  })

  it('joins type names the way the sentences read them', () => {
    expect(typeList(['save', 'state'])).toBe('Saves and States')
    expect(typeList(['game'])).toBe('Games')
    expect(typeList(['game', 'soundtrack', 'bios'])).toBe('Games, Soundtracks and BIOS')
  })

  it('reads all-down as one failure, not a list of types', () => {
    const banner = bannerFor(body({
      counts: { game: null, soundtrack: null, save: null, state: null, bios: null, install: null },
      unavailable: {
        game: 'offline', soundtrack: 'offline', save: 'offline',
        state: 'offline', bios: 'offline', install: 'offline',
      },
    }))
    expect(banner?.kind).toBe('all')
    expect(banner?.sentence).toBe('Search is offline: the RomM server did not answer.')
    expect(banner?.action).toBe('retry')
  })

  it('reads some-down as "could not be read" and offers retry', () => {
    const banner = bannerFor(body({
      counts: { game: 3, soundtrack: 1, save: null, state: 2, bios: 0, install: 0 },
      unavailable: { save: 'server_error' },
    }))
    expect(banner?.kind).toBe('some')
    expect(banner?.sentence).toBe('Saves could not be read: the RomM server answered with an error.')
    expect(banner?.action).toBe('retry')
  })

  it('offers settings for auth and nothing for a missing endpoint', () => {
    expect(bannerFor(body({
      counts: { game: null }, unavailable: { game: 'auth' },
    }))?.action).toBe('settings')
    // A capability is an absence, not a failure: no retry, and it only speaks
    // when there is nothing else to show.
    const missing = bannerFor(body({
      counts: { game: null }, unavailable: { game: 'unavailable' },
    }), { hasRows: false })
    expect(missing?.kind).toBe('capability')
    expect(missing?.action).toBe('none')
  })

  it('reads a partial type as incomplete, and takes its action from the cause', () => {
    const partial = (cause: 'offline' | 'auth' | 'unavailable' | 'server_error') => bannerFor(body({
      counts: { game: 2, save: null },
      partial: { save: cause },
    }))
    expect(partial('offline')?.sentence).toBe('Saves are incomplete: some platforms did not answer.')
    expect(partial('offline')?.action).toBe('retry')
    expect(partial('server_error')?.action).toBe('retry')
    expect(partial('auth')?.action).toBe('settings')
    expect(partial('unavailable')?.action).toBe('none')
  })

  it('does not put a capability banner above rows that worked', () => {
    // A RomM without the music API answers every query like this.
    const capability = body({
      counts: { game: 4, soundtrack: null },
      unavailable: { soundtrack: 'unavailable' },
    })
    expect(bannerFor(capability, { hasRows: true })).toBeNull()
    expect(bannerFor(capability, { hasRows: false })?.kind).toBe('capability')
  })

  it('speaks about a capability when the person filtered to that type', () => {
    const capability = body({
      counts: { game: 0, soundtrack: null },
      unavailable: { soundtrack: 'unavailable' },
    })
    expect(bannerFor(capability, { hasRows: true, selectedTypes: ['soundtrack'] })?.kind)
      .toBe('capability')
  })

  it('keeps a capability out of a failure list', () => {
    // Saves failed, music is merely absent: the banner must name only the failure.
    const mixed = body({
      counts: { game: 1, save: null, soundtrack: null },
      unavailable: { save: 'offline', soundtrack: 'unavailable' },
    })
    const banner = bannerFor(mixed, { hasRows: true })
    expect(banner?.sentence).toBe('Saves could not be read: the RomM server did not answer.')
    expect(banner?.types).toEqual(['save'])
  })

  it('has no banner when every type answered', () => {
    expect(bannerFor(body())).toBeNull()
  })
})
