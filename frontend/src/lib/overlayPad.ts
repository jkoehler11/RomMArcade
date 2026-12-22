import type { PadEvent } from '@/lib/padIntent'

const OVERLAY = '.game-menu, [role="alertdialog"], [role="dialog"]'
const CONTROL = 'button:not([disabled]), a[href], input:not([disabled])'

/** The menu or dialog on top of the page, if one is open. */
export function openOverlay(): HTMLElement | null {
  if (typeof document === 'undefined') return null
  const open = document.querySelectorAll<HTMLElement>(OVERLAY)
  return open[open.length - 1] ?? null
}

/**
 * A controller inside a menu or dialog (#267).  Those are built for a mouse and
 * keyboard: the D-pad steps through their controls, A presses the one it is on,
 * and B closes, as Escape does.  True when an overlay took the press.
 */
export function padInOverlay(event: PadEvent): boolean {
  const overlay = openOverlay()
  if (!overlay) return false
  const controls = Array.from(overlay.querySelectorAll<HTMLElement>(CONTROL))
  const at = controls.indexOf(document.activeElement as HTMLElement)
  if (event === 'down' || event === 'right') {
    controls[(at + 1) % controls.length]?.focus()
  } else if (event === 'up' || event === 'left') {
    controls[(Math.max(at, 0) - 1 + controls.length) % controls.length]?.focus()
  } else if (event === 'a') {
    controls[at]?.click()
  } else if (event === 'b-release') {
    const target = overlay.contains(document.activeElement) ? document.activeElement! : overlay
    target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true }))
  }
  return true
}
