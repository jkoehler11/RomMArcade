import type { QueryClient } from '@tanstack/vue-query'
import { keys } from '@/api/keys'
import type { EmulationJob } from '@/api/types'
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
  /** Why it is not `available`, as a code. */
  reason?: string | null
  /** What the install adds to the system first: `flatpak`, or `libraries` for an AppImage. */
  setup?: string
  /** The desktop asks for an administrator's password before it starts. */
  needs_admin?: boolean
}

type InstallableRow = { install_methods?: InstallMethodLike[] | null; install_state?: string; homepage?: string }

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

/** Whether EmuLibrary can remove this install: a user Flatpak, an AppImage, the user's own Mac app or a winget install. */
export function uninstallable(row: { installed?: boolean; installs?: { kind?: string; removable?: boolean }[] }): boolean {
  const install = row.installed ? row.installs?.[0] : undefined
  return ['flatpak', 'appimage'].includes(String(install?.kind || '')) || install?.removable === true
}

/** What the Uninstall dialog asks. */
export function uninstallQuestion(row: { name?: string; installs?: { manager?: string }[] }, machine: string): string {
  const windows = row.installs?.[0]?.manager === 'winget' ? ' Windows may ask for permission.' : ''
  return `Remove ${row.name} from ${machine}? Its saves and settings stay where they are.${windows}`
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

function hostName(url: string | undefined): string {
  try {
    return new URL(url || '').hostname.replace(/^www\./, '')
  } catch {
    return ''
  }
}

/** The row's line when nothing can install it here. */
export function notInstallableLine(android: boolean, row: InstallableRow = {}): string {
  if (row.install_state === 'unsupported_cpu') return `Not made for this ${isTv() ? 'TV' : 'device'}'s processor`
  if (isTv()) return 'No version for TVs'
  if (android) return 'No Android version'
  if ((row.install_methods || []).some((method) => method.applicable && method.reason === 'FLATPAK_NOT_AVAILABLE')) {
    return 'Needs Flatpak. Install the flatpak package, then refresh.'
  }
  if (row.install_state === 'manual_required') {
    const site = hostName(row.homepage)
    return site ? `Install it yourself from ${site}` : 'Install it yourself'
  }
  return 'Not available for this system'
}

/** What an install adds to the system first, or '' when it adds nothing. */
export function setupText(name: string, method: InstallMethodLike): string {
  const password = method.needs_admin ? ', and your system asks for your password' : ''
  if (method.setup === 'flatpak') {
    return `${name} is installed through Flatpak, and this system doesn't have it yet. RomMArcade adds Flatpak first${password}. This happens once.`
  }
  if (method.setup === 'libraries') {
    return `${name} needs a system library that isn't installed yet. RomMArcade adds it first${password}.`
  }
  return ''
}

/** Why a job failed, with what to do about it when EmuLibrary knows. */
export function jobError(job: EmulationJob | undefined, fallback: string): string {
  const error = job?.error
  if (typeof error === 'string') return error
  if (!error?.message) return fallback
  const message = error.message.trim().replace(/[.]?$/, '.')
  return error.remediation ? `${message[0]!.toUpperCase()}${message.slice(1)} ${error.remediation}` : error.message
}
