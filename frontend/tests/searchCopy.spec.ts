import { describe, expect, it } from 'vitest'
import { SEARCH_CAUSES } from '@/lib/search'
import type { SearchResponse } from '@/lib/search'
import { actionFor, bannerFor, CAUSE_COPY, chipFor, failureSentence, plainFor, settingsTarget, statusFor, typeList } from '@/lib/searchCopy'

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

  it('never calls a server that answered "offline", for every cause', () => {
    // The prefix names what the app did; the clause names what the server did.
    expect(failureSentence('server_error', 'local')).toBe('Search failed: the RomM server answered with an error.')
    expect(failureSentence('auth', 'local')).toBe('Search cannot sign in: the RomM server rejected the saved token.')
    expect(failureSentence('offline', 'local')).toBe('Search is offline: the RomM server did not answer.')
    expect(failureSentence('unavailable', 'local')).toBe('Search is not available on this RomM server.')
    for (const cause of ['server_error', 'auth'] as const) {
      expect(failureSentence(cause, 'local')).not.toContain('offline')
    }
  })

  it('gives a rejected token the one second line, because the next step is a guess', () => {
    const banner = bannerFor(body({
      counts: { game: null }, unavailable: { game: 'auth' },
    }), { hasRows: false })
    expect(banner?.action).toBe('settings')
    expect(banner?.detail).toContain('revoked in RomM')
    expect(bannerFor(body({ counts: { game: null }, unavailable: { game: 'offline' } }))?.detail)
      .toBeUndefined()
  })

  it('names RomMArcade for its own switch, and points at the action', () => {
    // The only sentence allowed to name the app: emulation_off is our toggle.
    expect(failureSentence('emulation_off', 'local'))
      .toBe('Saves, states and BIOS could not be read: the emulator manager is turned off in RomMArcade.')
    expect(actionFor('emulation_off')).toBe('settings')
    const banner = bannerFor(body({
      counts: { game: 4, soundtrack: null, save: null, state: null, bios: null, install: 0 },
      unavailable: { save: 'emulation_off', state: 'emulation_off', bios: 'emulation_off' },
    }), { hasRows: true })
    expect(banner?.kind).toBe('some')
    expect(banner?.sentence).toBe('Saves, BIOS and states could not be read: the emulator manager is turned off in RomMArcade.'.replace('Saves, BIOS and states', 'Saves, states and BIOS'))
    expect(banner?.action).toBe('settings')
    // The three emulation types share one banner and one action, not three.
    expect(banner?.types).toEqual(['save', 'state', 'bios'])
  })

  it('names the missing folder as ours, and never as a server fault', () => {
    expect(failureSentence('emulation_not_configured', 'local'))
      .toBe('Saves, states and BIOS could not be read: RomMArcade has no EmuDeck folder set.')
    expect(actionFor('emulation_not_configured')).toBe('settings')
    const banner = bannerFor(body({
      counts: { game: 4, soundtrack: null, save: null, state: null, bios: null, install: 0 },
      unavailable: { save: 'emulation_not_configured', state: 'emulation_not_configured', bios: 'emulation_not_configured' },
    }), { hasRows: true })
    expect(banner?.cause).toBe('emulation_not_configured')
    expect(banner?.sentence).toContain('no EmuDeck folder set')
    expect(banner?.sentence).not.toContain('RomM server')
  })

  it('answers for every cause from one literal table', () => {
    // A table of answers, not a copy of the rule: a new cause whose remedy the
    // naming convention does not imply has to be decided here (#230, qa).
    const ANSWERS: Record<string, { action: string; sentence: string; route?: string; label?: string }> = {
      offline: {
        action: 'retry',
        sentence: 'Search is offline: the RomM server did not answer.',
      },
      auth: {
        action: 'settings',
        sentence: 'Search cannot sign in: the RomM server rejected the saved token.',
        route: '/settings', label: 'Server settings',
      },
      server_error: {
        action: 'retry',
        sentence: 'Search failed: the RomM server answered with an error.',
      },
      unavailable: {
        action: 'none',
        sentence: 'Search is not available on this RomM server.',
      },
      not_configured: {
        action: 'none',
        sentence: 'Search is not configured: fix the RomM server address.',
      },
      emulation_off: {
        action: 'settings',
        sentence: 'Saves, states and BIOS could not be read: the emulator manager is turned off in RomMArcade.',
        route: '/emulators', label: 'Open Emulators',
      },
      emulation_not_configured: {
        action: 'settings',
        sentence: 'Saves, states and BIOS could not be read: RomMArcade has no EmuDeck folder set.',
        route: '/emulators', label: 'Open Emulators',
      },
    }
    // One row feeds three registers: the chip, the sidebar and the sentence.
    const REGISTERS: Record<string, { chip: string; status: string; plain: string }> = {
      offline: { chip: 'Offline', status: 'Not connected', plain: 'The RomM server did not answer.' },
      auth: { chip: 'Sign-in', status: 'Signed out', plain: 'The RomM server rejected the saved token.' },
      server_error: { chip: 'Error', status: 'Connected, with errors', plain: 'The RomM server answered with an error.' },
      unavailable: { chip: 'Limited', status: 'Connected', plain: 'This RomM server does not offer that.' },
      not_configured: { chip: 'Setup', status: 'Not set up', plain: 'This RomM server address is not set up.' },
      emulation_off: { chip: 'Setup', status: 'Connected', plain: 'The emulator manager is turned off in RomMArcade.' },
      emulation_not_configured: { chip: 'Setup', status: 'Connected', plain: 'RomMArcade has no EmuDeck folder set.' },
    }
    for (const cause of SEARCH_CAUSES) {
      expect(CAUSE_COPY[cause].chip, cause).toBe(REGISTERS[cause].chip)
      expect(CAUSE_COPY[cause].status, cause).toBe(REGISTERS[cause].status)
      expect(plainFor(cause), cause).toBe(REGISTERS[cause].plain)
      expect(chipFor(cause), cause).toBe(REGISTERS[cause].chip)
      expect(statusFor(cause), cause).toBe(REGISTERS[cause].status)
    }

    // No host, port or local path in anything a person reads (#183, #251).
    for (const cause of SEARCH_CAUSES) {
      for (const text of [CAUSE_COPY[cause].plain, CAUSE_COPY[cause].chip, CAUSE_COPY[cause].status, failureSentence(cause, 'local')]) {
        expect(text, cause).not.toMatch(/https?:\/\/|:\d{2,5}\b|\/api\//)
      }
    }

    // Completeness against the wire vocabulary, not against a prefix.
    expect(Object.keys(CAUSE_COPY).sort()).toEqual([...SEARCH_CAUSES].sort())
    expect(Object.keys(ANSWERS).sort()).toEqual([...SEARCH_CAUSES].sort())
    for (const cause of SEARCH_CAUSES) {
      const row = CAUSE_COPY[cause]
      const answer = ANSWERS[cause]
      expect(row.action, cause).toBe(answer.action)
      expect(failureSentence(cause, 'local'), cause).toBe(answer.sentence)
      expect(settingsTarget(cause), cause).toEqual(answer.route
        ? { route: answer.route, label: answer.label }
        : { route: '/settings', label: 'Server settings' })
      // A target exists exactly when there is a button to carry it.
      expect(Boolean(row.target), cause).toBe(answer.action === 'settings')
    }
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
    const empty = bannerFor(capability, { hasRows: false })
    expect(empty?.kind).toBe('capability')
    // #215: five types answered and only soundtracks is missing, so the banner
    // is type-scoped; the broad "search is not available" claim would be false.
    expect(empty?.sentence).toBe('Soundtracks are not available on this RomM server.')
    expect(empty?.detail).toBeUndefined()
  })

  it('uses the broad sentence only when every asked type is a capability', () => {
    const all = body({
      counts: { soundtrack: null, save: null },
      unavailable: { soundtrack: 'unavailable', save: 'unavailable' },
    })
    const banner = bannerFor(all, { hasRows: false, selectedTypes: ['soundtrack', 'save'] })
    expect(banner?.sentence).toBe('Soundtracks and Saves are not available on this RomM server.')
    expect(banner?.detail).toBe('Nothing is wrong with your library.')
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
