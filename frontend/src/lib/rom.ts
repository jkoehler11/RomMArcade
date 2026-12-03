import type { InstallJob, InstalledRom, Platform, PlatformMapping, Rom, UploadJob } from '@/api/types'

/** The one description of a game's install state, used by cards, rows and heroes. */
export interface GameState {
  installed: boolean
  installing: boolean
  canPlay: boolean
  job: InstallJob | null
}

/**
 * Why Play cannot start, or '' when it can.
 *
 * `launcher_ready` is about the app; RetroArch is one app that runs a platform
 * through a core, so a machine with RetroArch and no Saturn core reported ready
 * and failed on Play.  The provider now answers both, and a missing core is only
 * fatal when no other installed emulator could run the game.
 */
export function playBlocker(mapping?: PlatformMapping | null): '' | 'launcher' | 'emulator' | 'core' {
  if (!mapping?.launcher) return 'launcher'
  if (mapping.launcher_ready === false) return 'emulator'
  if (mapping.core_ready === false) return 'core'
  return ''
}

export function gameState(rom: Rom): GameState {
  const installed = Boolean(rom.installed)
  const job = rom.install_job ?? null
  return {
    installed,
    installing: Boolean(job),
    canPlay: !playBlocker(rom.mapping),
    job,
  }
}

export function withInstallJob(rom: Rom, jobs: InstallJob[]): Rom {
  const job = jobs.find((entry) => Number(entry.rom_id) === Number(rom.id)
    && ['queued', 'downloading', 'extracting'].includes(entry.status))
  return job ? { ...rom, install_job: job } : rom
}

export function platformForSlug(platforms: Platform[] | undefined, slug: string): Platform | undefined {
  return (platforms || []).find((platform) => (platform.fs_slug || platform.slug) === slug || platform.slug === slug)
}

/** A local install drawn as a game card: the library entry may not be loaded. */
export function pseudoRomFromInstall(entry: InstalledRom, platform?: Platform): Rom {
  return {
    id: entry.rom_id,
    name: entry.name,
    platform_name: platform?.display_name || entry.platform || '',
    platform_fs_slug: entry.platform,
    size: entry.size,
    cover: entry.cover || true,
    installed: entry,
    mapping: platform?.local || {},
  }
}

export function romRoute(rom: { id: number }): string {
  return `/game/${rom.id}`
}

export function platformRoute(platform: { fs_slug?: string; slug: string }): string {
  return `/platform/${encodeURIComponent(platform.fs_slug || platform.slug)}`
}

export function gameFolder(rom: Rom | import('@/api/types').RomDetail): string {
  return rom.mapping?.path || ('patch_folder' in rom ? rom.patch_folder || '' : '')
}

/** Active jobs are the only ones a card should draw over its cover. */
export function activeJob(jobs: UploadJob[] | InstallJob[], id: string | number): InstallJob | undefined {
  return (jobs as InstallJob[]).find((job) => String(job.id) === String(id))
}
