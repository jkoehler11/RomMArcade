import type { Media } from '@/api/types'

export interface Shot {
  key: string
  url: string
  label: string
  id: number
  mine: boolean
}

/**
 * One gallery over both lists: a screenshot is a thing to look at, and the
 * scrape/users split is only how RomM stores it.
 */
export function shotsOf(screenshots?: Media['screenshots'] | null): Shot[] {
  const scraped = (screenshots?.scraped || []).map((shot, index) => ({
    key: `scrape-${index}-${shot.url}`,
    url: shot.url,
    label: shot.path || shot.url,
    id: 0,
    mine: false,
  }))
  const user = (screenshots?.user || []).map((shot) => ({
    key: `user-${shot.id}`,
    url: shot.url,
    label: shot.file_name || '',
    id: Number(shot.id),
    mine: true,
  }))
  return [...scraped, ...user]
}
