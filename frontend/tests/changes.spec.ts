/**
 * #325: the card's bullet set is data, and this is the rule the data obeys —
 * what changed since the version this person was last on.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { CHANGES, MIGRATED_SEEN_VERSION, changesSince, compareVersions } from '@/lib/changes'

function texts(previous: string, current: string, bigPicture = false): string[] {
  return changesSince({ previous, current, bigPicture }).map((line) => line.text)
}

describe('changesSince', () => {
  it('tells a home coming from 0.20.5 what 0.20.6 changed', () => {
    const lines = texts('0.20.5', '0.20.6')
    expect(lines).toHaveLength(1)
    expect(lines[0]).toContain('A new layout')
  })

  it('says nothing between 0.20.6 and 0.20.7, because 0.20.7 changes nothing visible', () => {
    expect(CHANGES['0.20.7']).toEqual([])
    expect(texts('0.20.6', '0.20.7')).toEqual([])
  })

  it('says nothing on a fresh install or on the same version twice', () => {
    expect(texts('', '0.20.7')).toEqual([])
    expect(texts('0.20.6', '0.20.6')).toEqual([])
  })

  it('does not show an entry from a release newer than the one running', () => {
    // 0.21.0's lines exist in the table before 0.21.0 ships; a 0.20.7 build
    // must not read them out.
    expect(texts('0.20.5', '0.20.7').join(' ')).not.toContain('10-foot shelf')
  })

  it('treats the migrated sentinel as the version it stores', () => {
    // The app writes the sentinel for a config that predates the field; if the
    // two drift, a migrating home reads the wrong bullets silently (#349).
    const source = readFileSync(resolve(__dirname, '../../src-tauri/src/domain/config.rs'), 'utf8')
    const written = /const MIGRATED_SEEN_VERSION: &str = "([^"]+)"/.exec(source)?.[1]
    expect(MIGRATED_SEEN_VERSION).toBe(written)
    expect(texts(MIGRATED_SEEN_VERSION, '0.20.6')).toEqual(texts('0.20.5', '0.20.6'))
  })

  it('gives a 0.20.5 home both releases when it upgrades straight to 0.21.0', () => {
    // ux's both-halves rule: the person never saw the 0.20.6 card, so one card
    // has to explain the layout they are looking at and the one that arrives.
    const lines = texts('0.20.5', '0.21.0')
    expect(lines.some((line) => line.includes('A new layout'))).toBe(true)
    expect(lines.some((line) => line.includes('10-foot shelf'))).toBe(true)
  })

  it('tells a home coming from 0.20.7 why the window was empty', () => {
    // #335: 0.20.6 and 0.20.7 drew the card instead of the page.  A home that
    // lived through that reads the reason here, and it is the only line it gets.
    const lines = texts('0.20.7', '0.20.8')
    expect(lines).toHaveLength(1)
    expect(lines[0]).toContain('drew this card instead of the page')
  })

  it('suppresses the 0.21.9 card and tells a 0.21.8 home only the wordmark change in 0.21.10', () => {
    // The 0.21.9 pywebview artifact cannot open a frameless window on a default
    // home, so its topbar chrome lines would describe something nobody sees.
    expect(CHANGES['0.21.9']).toEqual([])
    expect(texts('0.21.8', '0.21.9')).toEqual([])
    const lines = texts('0.21.8', '0.21.10')
    expect(lines).toHaveLength(1)
    expect(lines[0]).toContain('wordmark')
    expect(lines[0]).not.toContain('window controls')
  })

  it('draws the 0.21.24 card for the bar, Updates and cabinet fixes', () => {
    const home = texts('0.21.23', '0.21.24')
    expect(home).toHaveLength(2)
    expect(home.some((line) => line.includes('scrolls clear of the Jukebox bar'))).toBe(true)
    expect(home.some((line) => line.includes('raw error under Details'))).toBe(true)
    expect(home.join(' ')).not.toContain('Big Picture locked after inactivity')
    const cabinet = texts('0.21.23', '0.21.24', true)
    expect(cabinet).toHaveLength(3)
    expect(cabinet.some((line) => line.includes("'Big Picture locked after inactivity'"))).toBe(true)
    // A reader crossing from 0.21.22 or 0.21.21 still gets the 0.21.23 bar line.
    expect(texts('0.21.22', '0.21.24')).toHaveLength(3)
    expect(texts('0.21.21', '0.21.24')).toHaveLength(3)
    expect(texts('0.21.22', '0.21.24', true)).toHaveLength(4)
    expect(texts('0.21.20', '0.21.24')).toHaveLength(9)
    expect(texts('0.21.20', '0.21.24', true)).toHaveLength(11)
  })

  it('draws the 0.21.25 card for the small-display Windows window fix', () => {
    const home = texts('0.21.24', '0.21.25')
    expect(home).toHaveLength(1)
    expect(home[0]).toContain('opens fully on screen')
    // A reader crossing from 0.21.23 or 0.21.22 still sees 0.21.24 ahead of it.
    expect(texts('0.21.23', '0.21.25')).toHaveLength(3)
    expect(texts('0.21.22', '0.21.25')).toHaveLength(4)
    expect(texts('0.21.23', '0.21.25', true)).toHaveLength(4)
    expect(texts('0.21.24', '0.21.25', true)).toHaveLength(1)
  })

  it('adds no card for 0.21.26 and keeps the 0.21.25 line for an older reader', () => {
    expect(CHANGES['0.21.26']).toEqual([])
    expect(texts('0.21.25', '0.21.26')).toEqual([])
    const from24 = texts('0.21.24', '0.21.26')
    expect(from24).toHaveLength(1)
    expect(from24[0]).toContain('reopens at the same size and position')
    expect(texts('0.21.23', '0.21.26')).toHaveLength(3)
    expect(texts('0.21.24', '0.21.26', true)).toHaveLength(1)
  })

  it('adds no card for 0.21.27 and changes nothing for a reader from 0.21.26', () => {
    expect(CHANGES['0.21.27']).toEqual([])
    expect(texts('0.21.26', '0.21.27')).toEqual([])
  })

  it('orders versions numerically, not as strings', () => {
    expect(compareVersions('0.20.10', '0.20.9')).toBe(1)
    expect(compareVersions('0.9.0', '0.10.0')).toBe(-1)
    expect(compareVersions('v0.20.6', '0.20.6')).toBe(0)
  })
})
