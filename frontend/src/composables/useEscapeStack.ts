/**
 * One Escape, one layer.
 *
 * Every overlay that closes on Escape registers while it is open, and only the
 * top of the stack is called.  A document listener per overlay is how a
 * two-layer bug becomes a four-layer one: with a drawer open under a modal, the
 * modal's Escape closed both (#247), and the drawer disappeared without ever
 * being seen to close.
 *
 * Capture phase, so the app's own stack wins over a widget library's document
 * listener; `defaultPrevented` is respected so a layer that already handled the
 * key does not get a second pass.
 */

const layers: Array<() => void> = []
let bound = false

function onKeydown(event: KeyboardEvent): void {
  if (event.key !== 'Escape' || event.defaultPrevented) return
  const top = layers[layers.length - 1]
  if (!top) return
  event.preventDefault()
  top()
}

/** Register a layer; the returned function unregisters it. */
export function registerEscape(handler: () => void): () => void {
  if (!bound) {
    document.addEventListener('keydown', onKeydown, true)
    bound = true
  }
  layers.push(handler)
  let live = true
  return () => {
    if (!live) return
    live = false
    const index = layers.lastIndexOf(handler)
    if (index >= 0) layers.splice(index, 1)
  }
}

/** How many layers are open; for tests and for a component that needs to know. */
export function escapeDepth(): number {
  return layers.length
}
