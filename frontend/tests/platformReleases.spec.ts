/** Big Picture's order: when each platform was first sold. */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import type { Platform } from '@/api/types'
import { byRelease, PLATFORM_RELEASES, releasedOn } from '@/lib/platformReleases'

const platform = (slug: string, extra: Partial<Platform> = {}): Platform => ({ id: 1, name: slug, slug, ...extra })

describe('platform release dates', () => {
  it('puts the platforms in the order they came out', () => {
    const slugs = ['switch', 'ps3', 'wii', 'saturn', 'psx', 'gb', 'snes', 'genesis', 'nes', 'famicom', 'atari2600', 'xbox360']
    expect(slugs.map((slug) => platform(slug)).sort(byRelease).map((entry) => entry.slug)).toEqual([
      'atari2600', 'famicom', 'nes', 'genesis', 'gb', 'snes', 'saturn', 'psx', 'xbox360', 'ps3', 'wii', 'switch',
    ])
  })

  it('puts platforms nobody dated last, by name', () => {
    const list = [platform('zeta'), platform('alpha'), platform('switch')]
    expect(list.sort(byRelease).map((entry) => entry.slug)).toEqual(['switch', 'alpha', 'zeta'])
  })

  it("finds a renamed folder by RomM's slug, and an odd slug by EmuLibrary's id", () => {
    expect(releasedOn(platform('snes', { fs_slug: 'my-games' }))).toBe('1991-08')
    expect(releasedOn(platform('ngc', { local: { platform: 'gc' } }))).toBe('2001-09')
    expect(releasedOn(platform('constructor'))).toBe('')
  })

  it('holds only dates that sort', () => {
    for (const [slug, date] of Object.entries(PLATFORM_RELEASES)) expect(date, slug).toMatch(/^(19|20)\d\d(-[01]\d(-[0-3]\d)?)?$/)
  })

  it('knows the platforms EmuLibrary can play', () => {
    const catalog = JSON.parse(readFileSync(resolve(__dirname, '../../rommarcade/native/catalog.json'), 'utf8')) as {
      platforms: Array<{ id: string }>
    }
    const undated = catalog.platforms.map((entry) => entry.id).filter((id) => !PLATFORM_RELEASES[id])
    // Software and handheld families without one date worth the claim.
    expect(undated.sort()).toEqual([
      'chailove', 'commander-x16', 'handheld-electronic-lcd', 'j2me', 'lowresnx', 'openbor', 'solarus', 'symbian', 'vircon32',
    ])
  })
})
