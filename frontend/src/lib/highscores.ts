import type { HiScoreTable } from '@/api/types'

/**
 * Table titles are optional in a description: a game with one board has none,
 * a game with a main and a beginner table names both.
 */
export function tableTitle(tables: HiScoreTable[], index: number): string {
  return tables[index]?.id || (tables.length > 1 ? `Table ${index + 1}` : 'High scores')
}

/**
 * A column of numbers is right-aligned, so its header has to be too — otherwise
 * RANK sits over the left edge of a right-aligned column.  The first rows say
 * what the column holds; a level name like "1" is still text, so only a column
 * whose every sampled cell is a plain number is treated as numbers.
 */
export function numericColumn(table: HiScoreTable, position: number): boolean {
  const sample = table.rows.slice(0, 10).map((row) => (row[position] || '').trim()).filter(Boolean)
  return sample.length > 0 && sample.every((cell) => /^[-+]?\d+$/.test(cell))
}
