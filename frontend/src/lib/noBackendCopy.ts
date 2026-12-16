/**
 * Copy and payloads for the Tauri shell's two no-backend states (#461).
 *
 * All strings are @ux's spec (`/opt/data/work/ux-no-backend/spec.md`, amended
 * on #461 and #462).  The payload builders are shared by both states so the
 * clipboard text and the Details disclosure cannot drift from the screen.
 */
import type { TauriAppStatus } from './tauri'

export const STATE_A_TITLE = 'This build has no service yet'
export const STATE_A_BODY =
  "This is the RomMArcade Tauri shell preview. It draws the window and its controls; the part that talks to your RomM server isn't included yet. Nothing is broken, and your settings and library haven't been touched."
export const STATE_A_PRIMARY = 'Close RomMArcade'
export const STATE_A_COPY = 'Copy build info'

export const STATE_B_TITLE = "RomMArcade's service isn't answering"
export const STATE_B_BODY =
  "The local part of RomMArcade that talks to your RomM server didn't start, or stopped. Your library and settings are unchanged. Try again; if it keeps happening, copy the details below into a bug report."
export const STATE_B_PRIMARY = 'Try again'
export const STATE_B_TRYING = 'Trying again…'
export const STATE_B_COPY = 'Copy details'

/** The quiet line under State A's body. */
export function previewMeta(status: Pick<TauriAppStatus, 'version' | 'build'>): string {
  return `RomMArcade ${status.version} (${status.build}) · shell preview`
}

/** What State A's "Copy build info" writes to the clipboard. */
export function buildInfoPayload(status: Pick<TauriAppStatus, 'version' | 'build'>): string {
  return `RomMArcade ${status.version} (${status.build}) · tauri shell`
}

/**
 * Machine lines behind State B's Details disclosure: the supervisor's error,
 * the log path when the ready file named one, then any retry rejection.  The
 * body sentence is never one of them.
 */
export function detailsLines(status: TauriAppStatus | null, rejection = ''): string[] {
  const lines: string[] = []
  if (status?.backend_error) lines.push(status.backend_error)
  if (status?.log_path) lines.push(status.log_path)
  if (rejection) lines.push(rejection)
  return lines
}

/** What State B's "Copy details" writes: the build stamp and the detail lines. */
export function detailsPayload(status: TauriAppStatus): string {
  const header = `RomMArcade ${status.version} (${status.build}) · ${status.runtime}`
  return [header, ...detailsLines(status)].join('\n')
}
