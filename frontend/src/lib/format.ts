/** Human formatting shared by every screen. */

export function fmtBytes(bytes: number | null | undefined): string {
  const value = Number(bytes) || 0
  if (value < 1024) return `${value} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let n = value / 1024
  let i = 0
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024
    i += 1
  }
  return `${n >= 10 ? n.toFixed(0) : n.toFixed(1).replace(/\.0$/, '')} ${units[i]}`
}

export function fmtSpeed(bytesPerSecond: number | null | undefined): string {
  if (!bytesPerSecond) return ''
  return `${fmtBytes(bytesPerSecond)}/s`
}

export function installLabel(job: { status?: string; progress?: number } | null | undefined): string {
  if (!job) return 'Installing'
  if (job.status === 'extracting') return 'Extracting'
  if (job.status === 'queued') return 'Queued'
  const pct = Math.max(0, Math.min(100, Math.round(Number(job.progress || 0) * 100)))
  return pct > 0 ? `Installing ${pct}%` : 'Installing'
}

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return ''
  const then = new Date(iso).getTime()
  if (Number.isNaN(then)) return ''
  const seconds = Math.max(1, Math.round((Date.now() - then) / 1000))
  if (seconds < 60) return 'just now'
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  const days = Math.round(hours / 24)
  if (days < 30) return `${days}d ago`
  return new Date(then).toLocaleDateString()
}

export function sinceLabel(iso: string | null | undefined): string {
  const when = Date.parse(iso || '')
  if (!Number.isFinite(when)) return 'recently'
  const seconds = Math.max(0, Math.round((Date.now() - when) / 1000))
  if (seconds < 90) return 'just now'
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'} ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`
  const days = Math.round(hours / 24)
  return `${days} day${days === 1 ? '' : 's'} ago`
}

export function shortDate(iso: string | null | undefined): string {
  if (!iso) return ''
  const date = new Date(iso)
  return Number.isNaN(date.getTime())
    ? ''
    : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

/** A list-table date: RomM writes "Feb 14, 2026", with a two-digit day. */
export function tableDate(iso: string | null | undefined): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleDateString(undefined, { day: '2-digit', month: 'short', year: 'numeric' })
}

/**
 * A `first_release_date` epoch (milliseconds) as RomM's short UTC date.
 * Release dates are stored at UTC midnight, so a local-zone conversion shows
 * the previous day west of Greenwich.
 */
export function releaseDate(ms: number | null | undefined): string {
  const stamp = Number(ms)
  if (!stamp) return '—'
  const date = new Date(stamp)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleDateString(undefined, {
    day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC',
  })
}

/** A 0–10 average rating, one decimal; an em dash when RomM has none. */
export function ratingLabel(value: number | null | undefined): string {
  const number = Number(value)
  return Number.isFinite(number) && number > 0 ? number.toFixed(1) : '—'
}

/** HowLongToBeat main-story seconds, as RomM's list shows it ("12.5h"). */
export function hltbLabel(seconds: number | null | undefined): string {
  const total = Number(seconds)
  if (!Number.isFinite(total) || total <= 0) return '—'
  const minutes = Math.round(total / 60)
  if (minutes < 60) return `${minutes}m`
  const hours = Math.round((total / 3600) * 2) / 2
  return `${hours.toFixed(1).replace(/\.0$/, '')}h`
}

export function initials(name: string | null | undefined): string {
  const letters = String(name || '')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word[0])
    .join('')
    .toUpperCase()
  return letters || '?'
}

export function hostOf(url: string | null | undefined): string {
  try {
    return new URL(String(url || '')).host || ''
  } catch {
    return String(url || '')
  }
}

/** Seconds of play time as "12h 04m", "4m", or an em dash. */
export function fmtPlaytime(seconds: number | null | undefined): string {
  const total = Math.max(0, Math.round(Number(seconds) || 0))
  if (!total) return '—'
  const hours = Math.floor(total / 3600)
  const minutes = Math.round((total % 3600) / 60)
  if (hours) return `${hours}h ${String(minutes).padStart(2, '0')}m`
  return `${minutes}m`
}

export function fmtMinutes(seconds: number | null | undefined): string {
  const total = Math.max(0, Math.round(Number(seconds) || 0))
  if (!total) return '0m'
  const hours = Math.floor(total / 3600)
  const minutes = Math.round((total % 3600) / 60)
  return hours ? `${hours}h ${minutes}m` : `${minutes}m`
}

/** Seconds of play time in words for the play-time card: "2 min", "1 hr 5 min". */
export function fmtPlaytimeWords(seconds: number | null | undefined): string {
  const total = Math.max(0, Math.round(Number(seconds) || 0))
  if (!total) return '0 min'
  const hours = Math.floor(total / 3600)
  const minutes = Math.round((total % 3600) / 60)
  if (!hours) return `${Math.max(1, minutes)} min`
  const label = `${hours} hr${hours === 1 ? '' : 's'}`
  return minutes && hours < 100 ? `${label} ${minutes} min` : label
}

export function plural(count: number, singular: string, pluralForm = `${singular}s`): string {
  return `${count} ${count === 1 ? singular : pluralForm}`
}

/**
 * `0.19.1 (abc1234)` — the one version line every panel renders.
 *
 * Two builds of one version are indistinguishable by number, so the build stamp
 * is the part that names the binary.  A checkout has no stamp and gets the bare
 * number with no parentheses.  About and UpdateCard share this so one panel
 * cannot show the same value in two formats.
 */
export function versionLine(version: string | null | undefined, build?: string | null): string {
  const number = String(version || '').trim()
  if (!number) return '—'
  const stamp = String(build || '').trim()
  return stamp ? `${number} (${stamp})` : number
}
