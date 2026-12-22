import type { ObjectDirective } from 'vue'

/** The width of the fade in arcade.css. */
const FADE = 44

interface Watched extends HTMLElement {
  _fade?: { update: () => void; wheel: (event: WheelEvent) => void; sizes?: ResizeObserver; shown?: HTMLElement }
}

function mark(el: HTMLElement): void {
  const rest = el.scrollWidth - el.clientWidth
  el.classList.toggle('fade-start', rest > 1 && el.scrollLeft > 1)
  el.classList.toggle('fade-end', rest > 1 && el.scrollLeft < rest - 1)
}

/** The chosen tab is in view, clear of the fade, however it was chosen. */
function reveal(el: Watched): void {
  const active = el.querySelector<HTMLElement>('.active')
  if (!active || !el._fade || el._fade.shown === active) return
  el._fade.shown = active
  const box = el.getBoundingClientRect()
  const item = active.getBoundingClientRect()
  if (item.left < box.left + FADE) el.scrollLeft = Math.max(0, el.scrollLeft + item.left - box.left - FADE)
  else if (item.right > box.right - FADE) el.scrollLeft += item.right - box.right + FADE
}

function turn(el: HTMLElement, event: WheelEvent): void {
  if (event.ctrlKey || Math.abs(event.deltaX) >= Math.abs(event.deltaY)) return
  const rest = el.scrollWidth - el.clientWidth
  // At either end the wheel goes back to scrolling the page.
  if (rest <= 1 || (event.deltaY < 0 ? el.scrollLeft <= 0 : el.scrollLeft >= rest - 1)) return
  event.preventDefault()
  el.scrollLeft += event.deltaY
}

/**
 * A strip that scrolls sideways with its scrollbar hidden (tabs, pills) says
 * so: the edge with more behind it fades, and a mouse wheel over the strip
 * moves it, since a mouse has no other way to reach what is cut off.
 */
export const vScrollFade: ObjectDirective<Watched> = {
  mounted(el) {
    const update = (): void => mark(el)
    const wheel = (event: WheelEvent): void => turn(el, event)
    el.addEventListener('scroll', update, { passive: true })
    el.addEventListener('wheel', wheel, { passive: false })
    const sizes = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(update)
    sizes?.observe(el)
    el._fade = { update, wheel, sizes }
    reveal(el)
    update()
  },
  updated(el) {
    reveal(el)
    el._fade?.update()
  },
  beforeUnmount(el) {
    if (!el._fade) return
    el.removeEventListener('scroll', el._fade.update)
    el.removeEventListener('wheel', el._fade.wheel)
    el._fade.sizes?.disconnect()
    delete el._fade
  },
}
