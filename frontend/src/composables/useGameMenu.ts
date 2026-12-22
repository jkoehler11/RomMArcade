import { createGlobalState } from '@vueuse/core'
import { ref } from 'vue'
import type { Rom } from '@/api/types'

export interface GameMenuTarget {
  rom: Rom
  /** Viewport coordinates where the menu's corner wants to sit. */
  x: number
  y: number
  /** 'right' hangs the menu's right edge on x (button-anchored); 'left' starts at x. */
  align: 'left' | 'right'
  /** The element to return focus to when the menu closes. */
  opener: HTMLElement | null
  restoreFocus: boolean
  /** Opened from the game's own page, which already shows most of the actions. */
  onGamePage: boolean
}

/**
 * One menu instance for the whole window.  Every card's right-click and the
 * game page's `...` button open it through this store.  Both read the same
 * registry; the game page's list leaves out what the page itself shows.
 */
export const useGameMenu = createGlobalState(() => {
  const target = ref<GameMenuTarget | null>(null)

  function open(rom: Rom, x: number, y: number, options: {
    align?: 'left' | 'right'
    opener?: HTMLElement | null
    restoreFocus?: boolean
    onGamePage?: boolean
  } = {}): void {
    target.value = {
      rom,
      x,
      y,
      align: options.align || 'left',
      opener: options.opener || null,
      restoreFocus: options.restoreFocus !== false,
      onGamePage: options.onGamePage === true,
    }
  }

  /** A right-click (or the Context Menu key) on a card or row. */
  function openFromPointer(rom: Rom, event: MouseEvent): void {
    const element = event.currentTarget instanceof HTMLElement ? event.currentTarget : null
    const keyboard = event.clientX === 0 && event.clientY === 0
    if (keyboard && element) {
      const rect = element.getBoundingClientRect()
      open(rom, rect.left, rect.bottom, { opener: element, restoreFocus: true })
      return
    }
    open(rom, event.clientX, event.clientY, { opener: element, restoreFocus: false })
  }

  /** The `...` buttons: hang the menu's right edge under the trigger. */
  function openFromButton(rom: Rom, element: HTMLElement, options: { onGamePage?: boolean } = {}): void {
    const rect = element.getBoundingClientRect()
    open(rom, rect.right, rect.bottom, { ...options, align: 'right', opener: element, restoreFocus: true })
  }

  function close(): void {
    target.value = null
  }

  return { target, open, openFromPointer, openFromButton, close }
})
