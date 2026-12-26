/** Big Picture's screensaver: what can be picked, in Settings and in Big Picture's own menu. */
import type { AppConfig, ScreensaverKind } from '@/api/types'
import { plural } from './format'

export const SCREENSAVERS: ReadonlyArray<{ value: ScreensaverKind; label: string }> = [
  { value: 'art', label: 'Game art and banners' },
  { value: 'videos', label: 'Game videos' },
  { value: 'off', label: 'Nothing (off)' },
]

export interface ScreensaverChoice {
  shows: ScreensaverKind
  minutes: number
}

export function screensaverChoice(ui: AppConfig['ui']): ScreensaverChoice {
  return { shows: ui?.big_picture_screensaver ?? 'art', minutes: Number(ui?.big_picture_screensaver_minutes) || 5 }
}

/** The waits on offer.  One set in the file by hand is there too. */
export function screensaverWaits(minutes: number): Array<{ value: number; label: string }> {
  return [...new Set([1, 2, 3, 5, 10, 15, 30, 60, minutes])].sort((a, b) => a - b)
    .map((value) => ({ value, label: plural(value, 'minute') }))
}
