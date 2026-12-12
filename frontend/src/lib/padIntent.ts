/**
 * #279: the cabinet is built for a controller, and #292's keyboard guard left
 * the pad path unguarded — a D-pad press while the PIN sheet was open scrolled
 * the shelf behind it and `B` walked out from under it.
 *
 * The decision is a pure function so the rule can be asserted without a
 * gamepad: who owns this press, the dialog or the shelf.
 */
export type PadName = 'up' | 'down' | 'left' | 'right' | 'a' | 'b' | 'exit'

export type PadIntent =
  | 'dialog-focus'   // move focus inside the dialog's own controls
  | 'dialog-press'   // activate the focused control
  | 'dialog-cancel'  // close the dialog
  | 'shelf-move'
  | 'shelf-open'     // A on the shelf
  | 'shelf-back'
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
    return 'ignored'
  }
  if (DIRECTIONS.has(name)) return 'shelf-move'
  if (name === 'a') return 'shelf-open'
  if (name === 'b') return 'shelf-back'
  if (name === 'exit') return 'exit-sheet'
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
