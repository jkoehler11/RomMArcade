/**
 * Copy and payloads for the Tauri shell's no-backend state (#461).
 *
 * All strings are @ux's spec (`/opt/data/work/ux-no-backend/spec.md`, amended
 * on #461 and #462).  One builder makes the clipboard text and the Details
 * disclosure, so they cannot drift apart.
 */
import type { TauriAppStatus } from './tauri'

export const STATE_B_TITLE = "RomMArcade's service isn't answering"
export const STATE_B_BODY =
  "The local part of RomMArcade that talks to your RomM server didn't start, or stopped. Your library and settings are unchanged. Try again; if it keeps happening, copy the details below into a bug report."
export const STATE_B_PRIMARY = 'Try again'
export const STATE_B_TRYING = 'Trying again…'
export const STATE_B_COPY = 'Copy details'

/**
 * Machine lines behind State B's Details disclosure: the shell's error,
 * then any retry rejection.  The
 * body sentence is never one of them.
 */
export function detailsLines(status: TauriAppStatus | null, rejection = ''): string[] {
  const lines: string[] = []
  if (status?.backend_error) lines.push(status.backend_error)
  if (rejection) lines.push(rejection)
  return lines
}

/** What State B's "Copy details" writes: the build stamp and the detail lines. */
export function detailsPayload(status: TauriAppStatus): string {
  const header = `RomMArcade ${status.version} (${status.build}) · ${status.runtime}`
  return [header, ...detailsLines(status)].join('\n')
}
