/** Helpers for the game page's play-time card. */

export interface PlayDay {
  /** Local midnight at the start of the day. */
  date: Date
  secs: number
  /** One-character weekday label under the bar. */
  letter: string
  /** Full label for the bar's tooltip. */
  label: string
}

/** The last 14 local days with each day's seconds from `[start, seconds]` sessions. */
export function playDays(sessions: Array<[number, number]>, now: Date = new Date()): PlayDay[] {
  const today = new Date(now)
  today.setHours(0, 0, 0, 0)
  const clean = (Array.isArray(sessions) ? sessions : []).filter(
    (pair): pair is [number, number] => Array.isArray(pair)
      && Number.isFinite(Number(pair[0])) && Number.isFinite(Number(pair[1]))
      && Number(pair[0]) > 0 && Number(pair[1]) > 0,
  )
  const days: PlayDay[] = []
  for (let offset = 13; offset >= 0; offset -= 1) {
    const date = new Date(today)
    date.setDate(today.getDate() - offset)
    const from = date.getTime() / 1000
    const to = from + 86400
    const secs = clean
      .filter(([start]) => Number(start) >= from && Number(start) < to)
      .reduce((sum, [, seconds]) => sum + Number(seconds), 0)
    days.push({
      date,
      secs,
      letter: date.toLocaleDateString(undefined, { weekday: 'narrow' }),
      label: date.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }),
    })
  }
  return days
}

/** Bar height percent: played days get at least 6%, zero days get none. */
export function playBarPercent(secs: number, max: number): number {
  if (!secs) return 0
  return Math.max(6, Math.round((secs / Math.max(60, max)) * 100))
}
