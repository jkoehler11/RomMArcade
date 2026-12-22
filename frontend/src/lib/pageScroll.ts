/**
 * Only the page scrolls, inside the shell; the top bar and sidebar sit outside
 * it.  They used to be pinned over a scrolling window, and WebKitGTK moves the
 * window a frame or more before it puts pinned parts back, so they jumped.
 */
let scroller: HTMLElement | null = null

export function setPageScroller(el: HTMLElement | null): void {
  scroller = el
}

export function pageScroll(): number {
  return scroller?.scrollTop ?? 0
}

export function scrollPageTo(top: number): void {
  if (scroller) scroller.scrollTop = top
}

/** Scroll so that `el` starts `gap` px below the top of the page's box. */
export function scrollPageToElement(el: HTMLElement, gap = 0): void {
  if (!scroller) return
  const from = el.getBoundingClientRect().top - scroller.getBoundingClientRect().top
  scroller.scrollTop = Math.max(0, scroller.scrollTop + from - gap)
}

/**
 * A window scrolls by keyboard wherever focus is; a box only while focus is
 * inside it.  Pass the keys on when focus is on the shell around the page, such
 * as the sidebar link that was just clicked.
 */
export function scrollPageByKey(event: KeyboardEvent): void {
  if (!scroller || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
  const target = event.target
  if (!(target instanceof Element) || scroller.inert) return
  const onShell = target === document.body || target.closest('.sidebar, .topbar')
  if (!onShell || target.closest('input, textarea, select, [contenteditable="true"]')) return
  const page = scroller.clientHeight * 0.9
  const top = {
    ArrowDown: scroller.scrollTop + 40,
    ArrowUp: scroller.scrollTop - 40,
    PageDown: scroller.scrollTop + page,
    PageUp: scroller.scrollTop - page,
    Home: 0,
    End: scroller.scrollHeight,
  }[event.key]
  if (top === undefined) return
  event.preventDefault()
  scroller.scrollTop = Math.max(0, top)
}
