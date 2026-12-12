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
    expect(bannerFor(body({
      counts: { game: null }, unavailable: { game: 'unavailable' },
    }))?.action).toBe('none')
  })

  it('reads a partial type as incomplete, never as unavailable', () => {
    const banner = bannerFor(body({
      counts: { game: 2, save: null },
      partial: { save: 'offline' },
    }))
    expect(banner?.kind).toBe('partial')
    expect(banner?.sentence).toBe('Saves are incomplete: some platforms did not answer.')
  })

  it('has no banner when every type answered', () => {
    expect(bannerFor(body())).toBeNull()
  })
})
