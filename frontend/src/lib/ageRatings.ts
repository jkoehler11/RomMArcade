/**
 * How an age rating is drawn: a small plaque with the rating on it and the
 * board's name at its foot, in the colour that board gives the rating.
 *
 * The boards' own artwork is not used. RomM links to IGDB's copies, and IGDB
 * answers 403 to anything outside its own site; a plaque drawn here also works
 * offline and covers a rating IGDB has no picture for.
 */
export interface AgeRating {
  category?: string
  label?: string
  rating?: string
}

export interface RatingPlaque {
  /** What the plaque says, without spaces: `MA15+`. */
  text: string
  /** The board's name at the foot, or '' when RomM does not know the board. */
  board: string
  fill: string
  ink: string
}

const WHITE = '#f6f8fb'
const BLACK = '#14161b'
const GREEN = '#3f9c35'
const YELLOW = '#f5d000'
const ORANGE = '#e98300'
const RED = '#d3202b'
const BLUE = '#1c78c0'
const NEUTRAL = '#26344f'

/** Keyed by the rating without its plus sign, so `12` and `12+` match. */
const BOARD_COLOURS: Record<string, Record<string, string>> = {
  PEGI: { 3: GREEN, 7: GREEN, 12: ORANGE, 16: ORANGE, 18: RED },
  USK: { 0: WHITE, 6: YELLOW, 12: GREEN, 16: BLUE, 18: RED },
  CERO: { A: BLACK, B: GREEN, C: BLUE, D: ORANGE, Z: RED },
  ACB: { G: GREEN, PG: YELLOW, M: BLUE, MA15: RED, R18: BLACK, RC: BLACK },
  CLASS_IND: { L: GREEN, 10: BLUE, 12: YELLOW, 14: ORANGE, 16: RED, 18: BLACK },
  GRAC: { ALL: GREEN, 12: BLUE, 15: YELLOW, 19: RED },
}

const BOARD_NAMES: Record<string, string> = { CLASS_IND: 'ClassInd' }

/** The plaque for a rating, or null when its text is too long to fit on one. */
export function ratingPlaque(row: AgeRating): RatingPlaque | null {
  const text = String(row.rating || '').replace(/\s+/g, '').toUpperCase()
  const category = String(row.category || '').trim().toUpperCase()
  if (!text || text.length > 5 || category.length > 9) return null
  // Every ESRB rating is the same black on white.
  const fill = category === 'ESRB' ? WHITE : BOARD_COLOURS[category]?.[text.replace('+', '')] || NEUTRAL
  return {
    text,
    board: BOARD_NAMES[category] || category,
    fill,
    ink: fill === WHITE || fill === YELLOW ? BLACK : WHITE,
  }
}
