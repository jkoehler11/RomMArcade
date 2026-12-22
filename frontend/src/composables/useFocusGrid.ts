/**
 * The focus ring for a ten-foot grid (#267).
 *
 * Big Picture is a mode of the main app, and a couch is driven with four
 * directions and two buttons: the ring is not tab order, it is the nearest tile
 * in the direction pressed.  The scoring rule is the one the cabinet wall
 * already uses; it lives here as a pure function so a spec can hand in rects
 * instead of guessing at layout, and the DOM half reads layout and moves focus.
 */
import { onBeforeUnmount, onMounted, shallowRef } from 'vue'
import type { PadEvent } from '@/lib/padIntent'
import { usePadInput } from '@/composables/usePadInput'

export type GridDirection = 'left' | 'right' | 'up' | 'down'

export interface GridRect {
  left: number
  top: number
  width: number
  height: number
}

/** A tile has to start at least this far ahead to count as "that way". */
export const MIN_PRIMARY_PX = 4
/** Cross-axis offset counts more than forward distance, so the tile in line wins. */
export const CROSS_WEIGHT = 1.6

const DIRECTIONS: Record<string, GridDirection> = {
  ArrowLeft: 'left',
  ArrowRight: 'right',
  ArrowUp: 'up',
  ArrowDown: 'down',
}

/** Index of the nearest candidate in `direction`, or -1 when none lies that way. */
export function nearestInDirection(
  from: GridRect,
  candidates: GridRect[],
  direction: GridDirection,
): number {
  const originX = from.left + from.width / 2
  const originY = from.top + from.height / 2
  let best = -1
  let bestScore = Infinity
  candidates.forEach((box, index) => {
    const dx = box.left + box.width / 2 - originX
    const dy = box.top + box.height / 2 - originY
    const primary = direction === 'left' ? -dx : direction === 'right' ? dx : direction === 'up' ? -dy : dy
    if (primary <= MIN_PRIMARY_PX) return
    const cross = direction === 'left' || direction === 'right' ? Math.abs(dy) : Math.abs(dx)
    const score = primary + cross * CROSS_WEIGHT
    if (score < bestScore) {
      bestScore = score
      best = index
    }
  })
  return best
}

export interface FocusGridOptions {
  /** Attribute marking a tile; defaults to `data-focus-item`. */
  selector?: string
  /** Where to look for tiles; defaults to the whole document. */
  root?: () => ParentNode | null
  /** While this answers false a press is ignored (a dialog or sheet owns input). */
  enabled?: () => boolean
  /** A press on the focused tile. Defaults to clicking it. */
  onActivate?: (tile: HTMLElement) => void
  /** B, Escape or Backspace. */
  onBack?: () => void
  /** Start. */
  onMenu?: () => void
}

function isEditable(target: EventTarget | null): boolean {
  const element = target as HTMLElement | null
  if (!element || typeof element.closest !== 'function') return false
  return Boolean(element.closest('input, textarea, select, [contenteditable="true"]'))
}

export function useFocusGrid(options: FocusGridOptions = {}) {
  const selector = options.selector ?? '[data-focus-item]'
  const enabled = (): boolean => options.enabled?.() ?? true
  /**
   * The tile the readout follows (#267): set when a tile takes focus and kept
   * when focus is lost (window blur, pointer in the shell), so a hero does not
   * blank or jump back.  A ref, not a query, so a readout updates on focus
   * change rather than on activation.
   */
  const focused = shallowRef<HTMLElement | null>(null)

  /** Tiles on screen, in DOM order.  No offsetParent filter: a fixed or
   *  transformed fullscreen root makes offsetParent null for its children. */
  function tiles(): HTMLElement[] {
    if (typeof document === 'undefined') return []
    const scope: ParentNode = options.root?.() ?? document
    return Array.from(scope.querySelectorAll<HTMLElement>(selector))
      .filter((element) => !element.closest('[hidden]') && !element.closest('[aria-hidden="true"]'))
  }

  function focusedTile(list: HTMLElement[] = tiles()): HTMLElement | null {
    const active = document.activeElement as HTMLElement | null
    if (!active || typeof active.closest !== 'function') return null
    const tile = active.closest<HTMLElement>(selector)
    return tile && list.includes(tile) ? tile : null
  }

  function focusFirst(): boolean {
    const first = tiles()[0]
    if (!first) return false
    first.focus({ preventScroll: true })
    focused.value = first
    return true
  }

  /** Move the ring one step; true when it moved.  A direction with nothing
   *  that way is not consumed, so a key that moved nothing stays a key. */
  function move(direction: GridDirection): boolean {
    if (!enabled()) return false
    const list = tiles()
    if (!list.length) return false
    const tile = focusedTile(list)
    if (!tile) return focusFirst()
    const rects = list.map((element) => element.getBoundingClientRect())
    const from = rects[list.indexOf(tile)]
    if (!from) return false
    const best = nearestInDirection(from, rects, direction)
    const next = best >= 0 ? list[best] : undefined
    if (!next) return false
    next.focus({ preventScroll: false })
    focused.value = next
    return true
  }

  /** Activate the focused tile; true when there was one. */
  function activate(): boolean {
    if (!enabled()) return false
    const tile = focusedTile()
    if (!tile) return false
    if (options.onActivate) options.onActivate(tile)
    else tile.click()
    return true
  }

  function onPad(event: PadEvent): void {
    if (!enabled()) return
    if (event === 'up' || event === 'down' || event === 'left' || event === 'right') {
      move(event)
      return
    }
    if (event === 'a') {
      activate()
      return
    }
    if (event === 'b-release') {
      options.onBack?.()
      return
    }
    if (event === 'start') options.onMenu?.()
  }

  function onKeydown(event: KeyboardEvent): void {
    if (!enabled() || event.defaultPrevented || isEditable(event.target)) return
    const direction = DIRECTIONS[event.key]
    if (direction) {
      if (move(direction)) event.preventDefault()
      return
    }
    if (event.key === 'Enter' || event.key === ' ') {
      // Activate once, whichever kind of element the tile is: preventing the
      // key's default also stops the browser's own click on a <button>.
      if (activate()) event.preventDefault()
      return
    }
    if (event.key === 'Escape' || event.key === 'Backspace') {
      if (!options.onBack) return
      event.preventDefault()
      options.onBack()
    }
  }

  function onFocusIn(): void {
    const tile = focusedTile()
    if (tile) focused.value = tile
  }

  onMounted(() => {
    if (typeof document !== 'undefined') {
      document.addEventListener('keydown', onKeydown, true)
      document.addEventListener('focusin', onFocusIn, true)
      const current = focusedTile()
      if (current) focused.value = current
    }
  })
  onBeforeUnmount(() => {
    if (typeof document !== 'undefined') {
      document.removeEventListener('keydown', onKeydown, true)
      document.removeEventListener('focusin', onFocusIn, true)
    }
  })
  usePadInput(onPad)

  return { tiles, focusedTile, focused, move, activate, focusFirst }
}
