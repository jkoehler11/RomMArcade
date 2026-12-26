import type { QueryClient } from '@tanstack/vue-query'
import { keys } from '@/api/keys'
import { kept } from '@/lib/kept'
import { isTv } from '@/lib/tauri'

/**
 * Drop every cached answer that embeds an emulator mapping.
 *
 * Installing or removing an emulator, or a libretro core, changes
 * `launcher_ready`/`core_ready` on the platform row and on every game page.
 * The game detail lives in its own `['rom', id]` entry with a 30 s stale time,
 * so a core installed from the emulator panel would leave the game page
 * promising the core is still missing until that entry expired.  RomM's game
 * metadata did not change, so only the mapping-bearing answers go.
 */
export function invalidateEmulatorState(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: keys.romRoot })
  void queryClient.invalidateQueries({ queryKey: keys.platforms })
  void queryClient.invalidateQueries({ queryKey: keys.emulation })
}

export interface InstallMethodLike {
  id?: string
  type?: string
  applicable?: boolean
  available?: boolean
  source?: string | null
  /** Android: the emulator's own build for this processor. */
  apk?: unknown
  /** A TV has no web browser to open `source` with. */
  needs_browser?: boolean
}

type InstallableRow = { install_methods?: InstallMethodLike[] | null; install_state?: string }

/**
 * The install method that can run here without the player leaving the app.
 * A manual method (Android's only kind) has `applicable: true` but
 * `available: false`, so it is not one of these.
 */
export function installJobMethod(row: InstallableRow): InstallMethodLike | null {
  return (row.install_methods || []).find((method) => method.applicable && method.available) ?? null
}

function isStore(source: string | null | undefined): boolean {
  return /^https:\/\/play\.google\.com\//i.test(source || '')
}

/**
 * The emulator's own build, which the app downloads and hands to Android on a
 * TV.  A phone keeps its two ways, the store and the download page.
 */
export function apkMethod(row: InstallableRow): InstallMethodLike | null {
  if (!isTv() || installJobMethod(row)) return null
  return (row.install_methods || []).find((method) => method.applicable && method.apk) ?? null
}

/** The emulator's own install page, when Android can only hand it to a browser/store. */
export function installSource(row: InstallableRow, android: boolean): string | null {
  if (!android || installJobMethod(row)) return null
  const method = (row.install_methods || []).find((entry) =>
    entry.applicable &&
      entry.type === 'manual' &&
      !entry.needs_browser &&
      // On a TV a web page is no way to install: only the store opens there.
      !(isTv() && !isStore(entry.source)) &&
      typeof entry.source === 'string' &&
      /^https?:\/\//i.test(entry.source))
  return method?.source ?? null
}

/**
 * Whether this machine has any way to install the emulator.  On Android a
 * manual method still counts when it points at the Play Store or the
 * emulator's download page: the row opens that page instead of running an
 * install job.
 */
export function installable(row: InstallableRow, android = false): boolean {
  return Boolean(installJobMethod(row) || installSource(row, android) || apkMethod(row))
}

/** Whether EmuLibrary can remove this install: a user Flatpak, an AppImage or the user's own Mac app. */
export function uninstallable(row: { installed?: boolean; installs?: { kind?: string; removable?: boolean }[] }): boolean {
  const install = row.installed ? row.installs?.[0] : undefined
  return ['flatpak', 'appimage'].includes(String(install?.kind || '')) || install?.removable === true
}

/** The button's word: Install for a job, Play Store for Google Play, Open page otherwise. */
export function installLabel(row: InstallableRow, android: boolean): string {
  const source = installSource(row, android)
  if (!source) return 'Install'
  try {
    return new URL(source).hostname === 'play.google.com' ? 'Play Store' : 'Open page'
  } catch {
    return 'Open page'
  }
}

/** The message for an installed RetroArch whose build has no core for the platform. */
export const OTHER_BUILD_TEXT = 'The Play Store version has no core for this platform. '
  + 'Install RetroArch from its own website; both versions can stay installed.'

const SETUP_DONE = 'rommarcade.emulatorSetupDone'

function setupDone(): string[] {
  try {
    const steps = JSON.parse(kept.getItem(SETUP_DONE) || '[]')
    return Array.isArray(steps) ? steps : []
  } catch {
    return []
  }
}

/** The one-time steps not ticked off yet. The same step for two platforms counts once. */
export function pendingSetup(steps: string[] | null | undefined): string[] {
  const done = setupDone()
  return (steps || []).filter((step) => !done.includes(step))
}

export function finishSetup(steps: string[]): void {
  try {
    kept.setItem(SETUP_DONE, JSON.stringify([...new Set([...setupDone(), ...steps])]))
  } catch {
    // Without storage the steps show again, which is harmless.
  }
}

/** The row's line when nothing can install it here. */
export function notInstallableLine(android: boolean, row: InstallableRow = {}): string {
  if (row.install_state === 'unsupported_cpu') return `Not made for this ${isTv() ? 'TV' : 'device'}'s processor`
  if (isTv()) return 'No version for TVs'
  return android ? 'No Android version' : 'Not available for this system'
}
