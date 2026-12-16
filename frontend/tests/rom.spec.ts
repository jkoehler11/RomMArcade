import { describe, expect, it } from 'vitest'
import type { InstallJob, InstalledRom, Platform, Rom } from '@/api/types'
import {
  activeJob,
  gameFolder,
  gameState,
  platformForSlug,
  platformRoute,
  playBlocker,
  pseudoRomFromInstall,
  romRoute,
  withInstallJob,
} from '@/lib/rom'

const baseRom: Rom = { id: 7, name: 'Sonic', installed: false }

function job(overrides: Partial<InstallJob> = {}): InstallJob {
  return {
    id: 'job-1',
    rom_id: 7,
    status: 'downloading',
    progress: 0.4,
    ...overrides,
  } as InstallJob
}

describe('gameState', () => {
  it('separates installed from installing', () => {
    const state = gameState({ ...baseRom, install_job: job() })
    expect(state.installed).toBe(false)
    expect(state.installing).toBe(true)
    expect(state.job?.id).toBe('job-1')
  })

  it('only promises play when a ready launcher is mapped', () => {
    expect(gameState({ ...baseRom, installed: true, mapping: { launcher: 'retroarch' } }).canPlay).toBe(true)
    expect(gameState({ ...baseRom, installed: true, mapping: { launcher: 'retroarch', launcher_ready: false } }).canPlay).toBe(false)
    expect(gameState({ ...baseRom, installed: true }).canPlay).toBe(false)
  })

  it('does not promise play when the launcher has no core', () => {
    // RetroArch installed and no Saturn core: the app is ready, the launch is not.
    const mapping = { launcher: 'retroarch', launcher_ready: true, core_ready: false, core_missing: ['mednafen_saturn'] }
    expect(gameState({ ...baseRom, installed: true, mapping }).canPlay).toBe(false)
    expect(playBlocker(mapping)).toBe('core')
  })

  it('keeps play when another emulator could run the platform', () => {
    // A missing core is only fatal with no alternative: the picker can switch.
    const mapping = { launcher: 'retroarch', launcher_ready: true, core_ready: true, core_missing: ['mednafen_psx'] }
    expect(gameState({ ...baseRom, installed: true, mapping }).canPlay).toBe(true)
    expect(playBlocker(mapping)).toBe('')
  })

  it('names the reason play is blocked', () => {
    expect(playBlocker(undefined)).toBe('launcher')
    expect(playBlocker({ launcher: 'retroarch', launcher_ready: false })).toBe('emulator')
    expect(playBlocker({ launcher: 'retroarch', launcher_ready: true })).toBe('')
  })

  it('is idle with no job', () => {
    expect(gameState(baseRom)).toEqual({ installed: false, installing: false, canPlay: false, job: null })
  })

  it('prefers a finished install over a stale active job', () => {
    const state = gameState({ ...baseRom, installed: true, install_job: job() })
    expect(state.installed).toBe(true)
    expect(state.installing).toBe(false)
    expect(state.job).toBeNull()
  })
})

describe('withInstallJob', () => {
  it('overlays an active job onto the library row', () => {
    const merged = withInstallJob(baseRom, [job()])
    expect(merged.install_job?.status).toBe('downloading')
    // The original is left alone, so TanStack's cached row is not mutated.
    expect(baseRom.install_job).toBeUndefined()
  })

  it('ignores finished jobs and other ROMs', () => {
    expect(withInstallJob(baseRom, [job({ status: 'done' })]).install_job).toBeUndefined()
    expect(withInstallJob(baseRom, [job({ rom_id: 99 })]).install_job).toBeUndefined()
  })

  it('does not mark an installed game as installing from a stale job list', () => {
    const installed = { ...baseRom, installed: true }
    expect(withInstallJob(installed, [job()]).install_job).toBeUndefined()
  })
})

describe('routes and folders', () => {
  it('prefers the filesystem slug and encodes it', () => {
    expect(platformRoute({ slug: 'nintendo-64', fs_slug: 'n64' })).toBe('/platform/n64')
    expect(platformRoute({ slug: 'sega saturn' })).toBe('/platform/sega%20saturn')
    expect(romRoute({ id: 42 })).toBe('/game/42')
  })

  it('reads the mapped folder before the patch folder', () => {
    expect(gameFolder({ ...baseRom, mapping: { path: '/roms/nes' } } as Rom)).toBe('/roms/nes')
    expect(gameFolder({ ...baseRom, patch_folder: '/ports' } as Rom)).toBe('/ports')
    expect(gameFolder(baseRom)).toBe('')
  })

  it('finds a platform by slug or filesystem slug', () => {
    const platforms = [{ id: 1, slug: 'snes', fs_slug: 'snes' }, { id: 2, slug: 'n64', fs_slug: 'nintendo-64' }] as Platform[]
    expect(platformForSlug(platforms, 'nintendo-64')?.slug).toBe('n64')
    expect(platformForSlug(platforms, 'snes')?.id).toBe(1)
    expect(platformForSlug(undefined, 'snes')).toBeUndefined()
  })
})

describe('pseudoRomFromInstall', () => {
  it('draws a local install as a card with the platform launcher mapping', () => {
    const entry: InstalledRom = { rom_id: 9, name: 'Chrono Trigger', platform: 'snes', size: 4_000_000, cover: '/cover.png' } as InstalledRom
    const platform = { id: 1, slug: 'snes', fs_slug: 'snes', display_name: 'Super Nintendo', local: { launcher: 'retroarch' } } as Platform
    const rom = pseudoRomFromInstall(entry, platform)
    expect(rom).toMatchObject({
      id: 9,
      name: 'Chrono Trigger',
      platform_name: 'Super Nintendo',
      platform_fs_slug: 'snes',
      size: 4_000_000,
      installed: entry,
      mapping: { launcher: 'retroarch' },
    })
  })

  it('still draws a card when the platform row is missing', () => {
    const entry: InstalledRom = { rom_id: 9, name: 'Mystery', platform: 'x' } as InstalledRom
    expect(pseudoRomFromInstall(entry).platform_name).toBe('x')
    expect(pseudoRomFromInstall(entry).mapping).toEqual({})
  })
})

describe('activeJob', () => {
  it('matches by string or number id', () => {
    const jobs = [job({ id: 'abc' })]
    expect(activeJob(jobs, 'abc')?.id).toBe('abc')
    expect(activeJob(jobs, 'nope')).toBeUndefined()
  })
})
