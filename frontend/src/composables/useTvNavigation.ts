/**
 * The whole app from a TV remote: four directions, OK and Back.
 *
 * Big Picture is built for that; the library, the settings and the emulators
 * page are built for a mouse.  On a TV this moves the focus to the nearest
 * control in the direction pressed, inside the menu or dialog that is open, and
 * scrolls when there is none.  A controller does the same.
 */
import { onBeforeUnmount, onMounted } from 'vue'
import { api } from '@/api/client'
import { usePadInput } from '@/composables/usePadInput'
import { useTvBack } from '@/lib/tvBack'
import { openOverlay } from '@/lib/overlayPad'
import type { PadEvent } from '@/lib/padIntent'

export type Direction = 'left' | 'right' | 'up' | 'down'

export interface Box {
  left: number
  top: number
  right: number
  bottom: number
}

const KEYS: Record<string, Direction> = {
  ArrowLeft: 'left',
  ArrowRight: 'right',
  ArrowUp: 'up',
  ArrowDown: 'down',
}

const CONTROLS = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), '
  + 'textarea:not([disabled]), [role="combobox"], [tabindex="0"]'
/** Widgets that walk their own rows with the arrow keys. */
const OWN_KEYS = '[role="combobox"][aria-expanded="true"], [role="listbox"], [role="menu"], [role="slider"]'

/** Boxes may overlap by a border and still be beside each other. */
const OVERLAP_PX = 4
/** A control beside the line costs more than one further along it. */
const ASIDE_WEIGHT = 2.5

/**
 * The control to go to: the nearest edge in that direction, with one in line
 * ahead of one to the side.  Measured edge to edge, so a wide search box above
 * a row of covers is as near to the first cover as to the last.
 */
export function nearestBox(from: Box, boxes: Box[], direction: Direction): number {
  const across = direction === 'left' || direction === 'right'
  let best = -1
  let bestScore = Infinity
  boxes.forEach((box, index) => {
    const ahead = direction === 'right' ? box.left - from.right
      : direction === 'left' ? from.left - box.right
        : direction === 'down' ? box.top - from.bottom
          : from.top - box.bottom
    if (ahead < -OVERLAP_PX) return
    const [start, end, boxStart, boxEnd] = across
      ? [from.top, from.bottom, box.top, box.bottom]
      : [from.left, from.right, box.left, box.right]
    const aside = Math.max(0, boxStart - end, start - boxEnd)
    // Among controls in line, the one whose start is nearest: the first column
    // stays the first column.
    const score = Math.max(0, ahead) + aside * ASIDE_WEIGHT + Math.abs(boxStart - start) * 0.1
    if (score < bestScore) {
      bestScore = score
      best = index
    }
  })
  return best
}

function shown(element: HTMLElement): boolean {
  if (element.closest('[inert], [hidden], [aria-hidden="true"]')) return false
  return element.getClientRects().length > 0 && getComputedStyle(element).visibility !== 'hidden'
}

function controls(): HTMLElement[] {
  const scope: ParentNode = openOverlay() ?? document
  return Array.from(scope.querySelectorAll<HTMLElement>(CONTROLS)).filter(shown)
}

function isText(element: Element | null): element is HTMLInputElement | HTMLTextAreaElement {
  if (element instanceof HTMLTextAreaElement) return true
  return element instanceof HTMLInputElement
    && !['checkbox', 'radio', 'button', 'submit', 'range', 'file', 'color'].includes(element.type)
}

function keepKeyboardShut(element: EventTarget | null): void {
  if (!(element instanceof Element) || !isText(element) || element.inputMode === 'none') return
  element.dataset.tvInput = element.inputMode
  element.inputMode = 'none'
}

/**
 * Put the ring on a control.  A text field that gets the focus opens the TV's
 * keyboard over half the page, so one that is only passed by does not: OK opens
 * it.
 */
export function focusFromRemote(element: HTMLElement): void {
  keepKeyboardShut(element)
  element.focus({ preventScroll: true })
  element.scrollIntoView({ block: 'nearest', inline: 'nearest' })
}

/** The page is as high as the screen, less the keyboard (MainActivity.kt). */
let fullHeight = 0
function keyboardOpen(): boolean {
  fullHeight = Math.max(fullHeight, window.innerHeight)
  return window.innerHeight < fullHeight * 0.75
}

/** OK on a text field opens the keyboard, which only Android can do by then. */
function type(element: HTMLElement): void {
  element.inputMode = element.dataset.tvInput ?? ''
  void api.androidKeyboard().catch(() => {})
}

/**
 * PrimeVue's select, which on Android drops the arrow keys and takes Enter
 * twice, so that a list opens and shuts again: here it gets the mouse's events.
 */
function isSelect(element: Element | null): element is HTMLElement {
  return !!element?.matches('.p-select [role="combobox"]')
}

/** The search box a long select has over its rows, which gets the focus. */
function isSelectSearch(element: Element | null): element is HTMLInputElement {
  return isText(element) && !!element.closest('.p-select-overlay')
}

/** The rows of an open select, or null when it is shut. */
function openRows(element: Element | null): HTMLElement[] | null {
  let list: Element | null
  if (isSelectSearch(element)) list = element.closest('.p-select-overlay')
  else if (isSelect(element) && element.getAttribute('aria-expanded') === 'true') {
    list = document.getElementById(element.getAttribute('aria-controls') || '')
  } else return null
  return Array.from(list?.querySelectorAll<HTMLElement>('[role="option"][aria-label]:not([aria-disabled="true"])') ?? [])
}

function rowAt(rows: HTMLElement[]): number {
  const focused = rows.findIndex((row) => row.dataset.pFocused === 'true')
  return focused >= 0 ? focused : rows.findIndex((row) => row.getAttribute('aria-selected') === 'true')
}

/** Where the ring was last. */
let last: HTMLElement | null = null

/**
 * A button that is off while it works, as Install is, loses the focus and does
 * not get it back: the next key finds it where it was.
 */
function comeBack(): boolean {
  if (document.activeElement && document.activeElement !== document.body) return false
  if (!last || !controls().includes(last)) return false
  focusFromRemote(last)
  return true
}

/** The scroller the focus is in, or the page's own. */
function scroller(from: Element | null): Element | null {
  for (let node = from; node; node = node.parentElement) {
    if (node.scrollHeight > node.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(node).overflowY)) return node
  }
  return document.querySelector('main') ?? document.scrollingElement
}

/** Move the focus one step; without a control that way, scroll. */
export function moveFocus(direction: Direction): void {
  comeBack()
  const rows = openRows(document.activeElement)
  if (rows) {
    const step = direction === 'down' ? 1 : direction === 'up' ? -1 : 0
    const active = document.activeElement
    // Up from the first row is to the search box.
    if (direction === 'up' && rowAt(rows) <= 0 && isSelectSearch(active)) return type(active)
    const row = rows[Math.min(rows.length - 1, Math.max(0, rowAt(rows) + step))]
    if (step) row?.dispatchEvent(new MouseEvent('mousemove', { bubbles: true }))
    return
  }
  const list = controls()
  const active = document.activeElement as HTMLElement | null
  if (!active || active === document.body || !list.includes(active)) {
    // The page itself has the focus: start at the first control in sight.
    const start = list.find((element) => {
      const box = element.getBoundingClientRect()
      return box.bottom > 0 && box.top < window.innerHeight && !element.closest('aside, nav, header')
    }) ?? list[0]
    if (start) focusFromRemote(start)
    return
  }
  // Up and down stay in the menu or in the page beside it: the menu's entries
  // are always lower than something, and the end of a page is to scroll to.
  const upDown = direction === 'up' || direction === 'down'
  const others = list.filter((element) => element !== active && !active.contains(element) && !element.contains(active)
    && (!upDown || !!element.closest('aside') === !!active.closest('aside')))
  const next = others[nearestBox(active.getBoundingClientRect(), others.map((element) => element.getBoundingClientRect()), direction)]
  if (next) {
    focusFromRemote(next)
  } else if (upDown) {
    const by = window.innerHeight * 0.5
    scroller(active)?.scrollBy({ top: direction === 'down' ? by : -by })
  }
}

function press(element: Element | null): void {
  if (comeBack()) return press(document.activeElement)
  const rows = openRows(element)
  const row = rows?.[rowAt(rows)]
  if (row) row.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
  else if (isText(element)) type(element)
  else if (element instanceof HTMLElement && element !== document.body) element.click()
}

/** Close the open menu, dialog or list, as Escape does. */
function closeOverlay(): boolean {
  const select = document.activeElement
  if (isSelect(select) && openRows(select)) {
    // A press on an open select shuts it, and changes nothing.
    select.click()
    return true
  }
  const list = document.activeElement?.matches('[aria-expanded="true"]') ? document.activeElement : null
  const overlay = openOverlay()
  const target = list ?? (isSelectSearch(select) ? select : null) ?? (overlay?.contains(document.activeElement) ? document.activeElement : overlay)
  if (!target) return false
  target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true }))
  return true
}

export interface TvNavigationOptions {
  /** Only on a TV: a desktop keeps the keys its browser has. */
  enabled: boolean
  /** A page that reads the controller itself, as the setup does. */
  ownPad: () => boolean
  /** Back with nothing open. True when it went somewhere. */
  onBack: () => boolean
}

export function useTvNavigation(options: TvNavigationOptions): void {
  if (!options.enabled) return

  function onKeydown(event: KeyboardEvent): void {
    if (event.altKey || event.ctrlKey || event.metaKey) return
    const target = event.target as Element | null
    if (target?.closest?.(OWN_KEYS) && !isSelect(target)) return
    const direction = KEYS[event.key]
    if (direction) {
      // Left and right still move the cursor in a text that has one.
      if (isText(target) && target.value && (direction === 'left' || direction === 'right')) return
      event.preventDefault()
      event.stopImmediatePropagation()
      moveFocus(direction)
    } else if (event.key === 'Enter' && (isSelect(target) || (isSelectSearch(target) && !keyboardOpen()))) {
      event.preventDefault()
      event.stopImmediatePropagation()
      if (!event.repeat) press(target)
    } else if (event.key === 'Enter' && target === document.body && comeBack()) {
      event.preventDefault()
      press(document.activeElement)
    } else if (event.key === 'Enter' && target instanceof HTMLInputElement && /^(checkbox|radio)$/.test(target.type)) {
      // OK is Enter, which a browser gives no meaning on a switch.
      event.preventDefault()
      target.click()
    } else if (event.key === 'Enter' && isText(target) && !keyboardOpen()) {
      // With the keyboard open, Enter is its own key: next field, or search.
      event.preventDefault()
      event.stopImmediatePropagation()
      type(target)
    }
  }

  // The keyboard halves the page: the field being typed in goes to the middle.
  const onResize = (): void => {
    if (keyboardOpen() && isText(document.activeElement)) document.activeElement.scrollIntoView({ block: 'center' })
  }
  const onFocus = (event: FocusEvent): void => {
    keepKeyboardShut(event.target)
    if (event.target instanceof HTMLElement) last = event.target
  }

  onMounted(() => {
    keyboardOpen()
    document.addEventListener('keydown', onKeydown, true)
    // A dialog that puts the focus in its own field opens no keyboard either.
    document.addEventListener('focusin', onFocus)
    window.addEventListener('resize', onResize)
  })
  onBeforeUnmount(() => {
    document.removeEventListener('keydown', onKeydown, true)
    document.removeEventListener('focusin', onFocus)
    window.removeEventListener('resize', onResize)
  })
  useTvBack(() => closeOverlay() || options.onBack())
  usePadInput((event: PadEvent) => {
    if (options.ownPad()) return
    if (event === 'up' || event === 'down' || event === 'left' || event === 'right') moveFocus(event)
    else if (event === 'a') press(document.activeElement)
    else if (event === 'b-release' && !closeOverlay()) options.onBack()
  })
}
