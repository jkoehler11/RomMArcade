/**
 * The columns RomM's list view shows, in its order.
 *
 * One config feeds the table header, every row's grid template and the
 * sortable header buttons so a column cannot exist in one and disappear from
 * another.  Tracks mirror RomM's gallery list: the title flexes, the metric
 * columns hold fixed widths and the language/region cells carry pills.
 */
export interface ListColumn {
  key: 'name' | 'platform_id' | 'fs_size_bytes' | 'created_at' | 'first_release_date' |
    'average_rating' | 'hltb_main_story' | 'languages' | 'regions' | 'actions'
  label: string
  align?: 'start' | 'end'
  sortable?: boolean
  numeric?: boolean
}

const COLUMNS: readonly ListColumn[] = [
  { key: 'name', label: 'Title', align: 'start', sortable: true },
  { key: 'platform_id', label: 'Platform', align: 'start', sortable: true },
  { key: 'fs_size_bytes', label: 'Size', align: 'end', sortable: true, numeric: true },
  { key: 'created_at', label: 'Added', align: 'end', sortable: true, numeric: true },
  { key: 'first_release_date', label: 'Released', align: 'end', sortable: true, numeric: true },
  { key: 'average_rating', label: 'Rating', align: 'end', sortable: true, numeric: true },
  { key: 'hltb_main_story', label: 'Length', align: 'end', sortable: true, numeric: true },
  { key: 'languages', label: 'Languages', align: 'start' },
  { key: 'regions', label: 'Regions', align: 'start' },
  { key: 'actions', label: '', align: 'end' },
]

export const LIST_GRID_GAP = 12
export const LIST_INNER_PAD = 12
const TITLE_MIN = 180

const TRACKS: Record<ListColumn['key'], string> = {
  name: `minmax(${TITLE_MIN}px, 1fr)`,
  platform_id: '150px',
  fs_size_bytes: '64px',
  created_at: '90px',
  first_release_date: '90px',
  average_rating: '64px',
  hltb_main_story: '64px',
  languages: '90px',
  regions: '90px',
  actions: '88px',
}

export const TRACK_PX: Record<ListColumn['key'], number> = {
  name: TITLE_MIN,
  platform_id: 150,
  fs_size_bytes: 64,
  created_at: 90,
  first_release_date: 90,
  average_rating: 64,
  hltb_main_story: 64,
  languages: 90,
  regions: 90,
  actions: 88,
}

/** The columns for this shelf; a single-platform page drops Platform like RomM. */
export function listColumns(showPlatform = true): ListColumn[] {
  return COLUMNS.filter((col) => showPlatform || col.key !== 'platform_id')
}

export function listGridTemplate(showPlatform = true): string {
  return listColumns(showPlatform).map((col) => TRACKS[col.key]).join(' ')
}

/** The table's natural width: tracks, gaps and the inner padding. */
export function listMinWidth(showPlatform = true): number {
  const columns = listColumns(showPlatform)
  const tracks = columns.reduce((sum, col) => sum + TRACK_PX[col.key], 0)
  return tracks + Math.max(0, columns.length - 1) * LIST_GRID_GAP + 2 * LIST_INNER_PAD
}
