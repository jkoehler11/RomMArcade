import type { Core, CoreList } from '@/api/types'

/**
 * EmuLibrary lists every libretro core installed in RetroArch.  The page for a
 * platform must not offer an NES core while looking at Dreamcast, so keep the
 * ones the launch catalogue names for this platform.  Missing cores are
 * already platform-scoped by the API; this filters the installed side to the
 * same list.
 */
export function coresForPlatform(list: CoreList | null | undefined): Core[] {
  const preferred = new Set(list?.preferred || [])
  return (list?.installed || []).filter((core) => preferred.has(core.name))
}
