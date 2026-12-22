import type { GenreCount } from '@/api/types'

/** One row of a filter dropdown. */
export interface FilterOption {
  label: string
  value: string
  /** How many games carry it. */
  count?: number
}

export function genreFilterOptions(genres: GenreCount[]): FilterOption[] {
  return genres.map((genre) => ({ label: genre.name, value: genre.name, count: genre.count }))
}

/** A pick's name; one the list no longer offers still reads as itself. */
export function optionLabel(options: FilterOption[], value: string): string {
  return options.find((option) => option.value === value)?.label || value
}

/** `A`, `A or B`, `A, B or C`. */
export function anyOf(names: string[]): string {
  if (names.length < 2) return names[0] || ''
  return `${names.slice(0, -1).join(', ')} or ${names[names.length - 1]}`
}
