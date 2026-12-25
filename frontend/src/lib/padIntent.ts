/**
 * #279: the cabinet is built for a controller, and #292's keyboard guard left
 * the pad path unguarded — a D-pad press while the PIN sheet was open scrolled
 * the shelf behind it and `B` walked out from under it.
 *
 * The decision is a pure function so the rule can be asserted without a
 * gamepad: who owns this press, the dialog or the shelf.
 */
export type PadName = 'up' | 'down' | 'left' | 'right' | 'a' | 'b' | 'lb' | 'rb' | 'exit' | 'start'

/**
 * `B` cannot be one event: a tap goes back and a hold leaves (#319), and which
 * one it was is only knowable on release.  So the edge function reports the
 * press and the release, and the screen - the only place with a clock - decides
 * which intent a short release means.
 */
export type PadEvent = PadName | 'a-release' | 'b-press' | 'b-release'

/** How long `B` has to be held to leave instead of going back (#319). */
export const HOLD_B_MS = 800

/** How long `A` has to be held on a game or a platform for its menu. */
export const HOLD_A_MS = 500

export type PadIntent =
  | 'dialog-focus'   // move focus inside the dialog's own controls
  | 'dialog-press'   // activate the focused control
  | 'dialog-cancel'  // close the dialog
  | 'shelf-move'
  | 'shelf-open'     // A on the shelf
  | 'shelf-back'
  | 'shelf-prev'     // LB
  | 'shelf-next'     // RB
  | 'exit-sheet'
  | 'ignored'

const DIRECTIONS: ReadonlySet<PadName> = new Set(['up', 'down', 'left', 'right'])

export function padIntent(name: PadName, dialogOpen: boolean): PadIntent {
  if (dialogOpen) {
    // One guard above every branch: while a dialog is up, nothing reaches the
    // shelf.  `exit` is ignored rather than opening the exit sheet on top of the
    // keypad — two sheets stacked is the state nobody can leave from a sofa.
    if (DIRECTIONS.has(name)) return 'dialog-focus'
    if (name === 'a') return 'dialog-press'
    if (name === 'b') return 'dialog-cancel'
    // The shoulders and Start are on the shelf, not in the sheet: a press that
    // changed the shelf behind a PIN prompt would move the page under the person.
    return 'ignored'
  }
  if (DIRECTIONS.has(name)) return 'shelf-move'
  if (name === 'a') return 'shelf-open'
  if (name === 'b') return 'shelf-back'
  if (name === 'lb') return 'shelf-prev'
  if (name === 'rb') return 'shelf-next'
  if (name === 'exit') return 'exit-sheet'
  // A single Start opens the same exit sheet as the operator chord: Start is
  // the controller's own way out, and while a game runs the service watches the
  // same press to end the emulator.
  if (name === 'start') return 'exit-sheet'
  return 'ignored'
}

/**
 * Row-major traversal of the dialog's focusable controls, wrapping at both
 * ends, so every key is reachable from every other one and `Unlock` never
 * needs a second gesture to find.
 */
export function nextIndex(current: number, total: number, step: 1 | -1): number {
  if (total <= 0) return 0
  if (current < 0) return step > 0 ? 0 : total - 1
  return (current + step + total) % total
}

/**
 * The keypad's traversal with its two edge rules (#279): digits and Clear/0/Back
 * sit in four rows of three, the action row sits below them, and
 *   down from any bottom-row key -> the action
 *   up from the action           -> `0`, the middle of that row
 * so the action is one press away from wherever a person is, and the way back
 * does not depend on which key they came from.
 */
export const KEYPAD_COLUMNS = 3
export const KEYPAD_DIGITS = 12 // 1-9, Clear, 0, Back

export function nextKeyIndex(
  current: number,
  direction: 'up' | 'down' | 'left' | 'right',
  actionIndex: number,
): number {
  const inActionRow = (index: number) => index >= KEYPAD_DIGITS
  if (current < 0) return 0
  if (direction === 'down') {
    if (inActionRow(current)) return current
    if (current >= KEYPAD_DIGITS - KEYPAD_COLUMNS) return actionIndex
    return current + KEYPAD_COLUMNS
  }
  if (direction === 'up') {
    if (inActionRow(current)) return KEYPAD_DIGITS - 2 // the middle of the bottom row: `0`
    return current - KEYPAD_COLUMNS >= 0 ? current - KEYPAD_COLUMNS : current
  }
  const step = direction === 'left' ? -1 : 1
  if (inActionRow(current)) return current
  const rowStart = Math.floor(current / KEYPAD_COLUMNS) * KEYPAD_COLUMNS
  const withinRow = (current - rowStart + step + KEYPAD_COLUMNS) % KEYPAD_COLUMNS
  return rowStart + withinRow
}

/** The four directional names, so a pad name can be narrowed to one. */
export function directionOf(name: PadName): 'up' | 'down' | 'left' | 'right' | undefined {
  return DIRECTIONS.has(name) ? (name as 'up' | 'down' | 'left' | 'right') : undefined
}

/** The subset of a Gamepad this file needs, so a spec can hand one in. */
export interface PadLike {
  axes: ArrayLike<number>
  buttons: ArrayLike<{ pressed?: boolean }>
}

/**
 * Edges for one frame: which intents this pad produced, given the previous
 * state.  Pure, so the mapping is testable without hardware — the wiring was
 * where a direction press became `undefined` for a whole release (#316).
 *
 * One press is one intent: a held button fires once and clears on release.
 * `profile` follows the hardware: a Switch pad's labelled A (east/button 1)
 * accepts, its labelled B (south/button 0) goes back.
 */
export function padEdges(
  pad: PadLike,
  state: Record<string, boolean>,
  profile = 'xbox',
): PadEvent[] {
  const axisX = pad.axes[0] || 0
  const axisY = pad.axes[1] || 0
  const pressed = (index: number): boolean => Boolean(pad.buttons[index]?.pressed)
  const nintendo = String(profile || '').toLowerCase() === 'nintendo'
  const acceptButton = nintendo ? 1 : 0
  const backButton = nintendo ? 0 : 1
  const signals: Array<[PadName, boolean]> = [
    ['left', axisX < -0.6 || pressed(14)],
    ['right', axisX > 0.6 || pressed(15)],
    ['up', axisY < -0.6 || pressed(12)],
    ['down', axisY > 0.6 || pressed(13)],
    ['a', pressed(acceptButton)],
    ['lb', pressed(4)],
    ['rb', pressed(5)],
    ['exit', pressed(8) && pressed(9)],
    ['start', pressed(9) && !pressed(8)],
  ]
  const fired: PadEvent[] = []
  for (const [name, active] of signals) {
    if (active && !state[name]) fired.push(name)
    if (name === 'a' && !active && state.a) fired.push('a-release')
    state[name] = active
  }
  // `B` is reported on both edges; the screen turns a short release into a tap.
  const b = pressed(backButton)
  if (b && !state.b) fired.push('b-press')
  if (!b && state.b) fired.push('b-release')
  state.b = b
  return fired
}
