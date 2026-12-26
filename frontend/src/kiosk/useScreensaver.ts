import { onScopeDispose, ref, watch, type Ref } from 'vue'

export interface Screensaver {
  on: Readonly<Ref<boolean>>
  /**
   * Somebody pressed or moved something.  True when that ended the screensaver,
   * which is then all it does.
   */
  stir: () => boolean
}

/**
 * Big Picture's screensaver: on after `after()` milliseconds without input,
 * where 0 is never, and only while `allowed()`.
 */
export function useScreensaver(after: () => number, allowed: () => boolean): Screensaver {
  const on = ref(false)
  let last = performance.now()
  let timer: number | undefined

  function stop(): void {
    if (timer !== undefined) window.clearTimeout(timer)
    timer = undefined
  }
  // Input only notes the time: a stick or a mouse can speak hundreds of times a second.
  function wait(): void {
    stop()
    if (after() <= 0 || !allowed()) return
    const left = last + after() - performance.now()
    if (left <= 0) on.value = true
    else timer = window.setTimeout(wait, left)
  }
  function stir(): boolean {
    last = performance.now()
    if (!on.value) return false
    on.value = false
    wait()
    return true
  }
  watch([after, allowed], ([, may]) => {
    // Back from a game, the time starts again.
    last = performance.now()
    if (!may) on.value = false
    wait()
  }, { immediate: true })
  onScopeDispose(stop)
  return { on, stir }
}
