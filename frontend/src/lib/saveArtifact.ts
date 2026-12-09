import { shortDate } from './format'

/**
 * EmuLibrary artefacts and RomM saves spell their identity differently:
 * `filename` + `emulator_name` + `size_bytes` + `mtime` on one side, `name` +
 * `emulator` + `size` + `updated_at` on the other.  These helpers keep every
 * save list showing the same four facts instead of a row of blanks.
 *
 * The parameter is a shape, not `Record<string, unknown>`: the callers pass
 * typed interfaces (`SaveRow`, `LocalSave`) and a type with an index signature
 * would reject them — which is how two real type errors sat unnoticed behind a
 * `vue-tsc --noEmit` that was checking zero files.
 */
export interface SaveArtifact {
  filename?: unknown
  name?: unknown
  title_id?: unknown
  path?: unknown
  emulator_name?: unknown
  emulator?: unknown
  size_bytes?: unknown
  size?: unknown
  mtime?: unknown
  modified_at?: unknown
  updated_at?: unknown
}

export function saveArtifactName(row: SaveArtifact): string {
  const explicit = String(row.filename || row.name || row.title_id || '').trim()
  if (explicit) return explicit
  const path = String(row.path || '').trim()
  if (path) return path.split('/').filter(Boolean).pop() || path
  return 'Save'
}

export function saveArtifactEmulator(row: SaveArtifact): string {
  return String(row.emulator_name || row.emulator || '').trim()
}

export function saveArtifactSize(row: SaveArtifact): number {
  return Number(row.size_bytes ?? row.size ?? 0) || 0
}

export function saveArtifactDate(row: SaveArtifact): string {
  const raw = String(row.mtime || row.modified_at || row.updated_at || '').trim()
  return shortDate(raw) || 'Date unknown'
}
