/**
 * Controller input for a desktop page (#623): the first-run screen has to
 * work with only a pad or an arcade stick in hand.
 *
 * The same two sources Big Picture reads, with the same rule: on Linux the
 * app's own reader (`GET /api/pad/edges`) is exclusive once it can see a pad,
 * because WebKitGTK reports none and a hot-plug would otherwise deliver one
 * press twice (#366, #370); everywhere else the page polls `getGamepads()`.
 * Each edge is handed to `onEvent` once, as `padEdges` names it.
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import type { PadEvent } from '@/lib/padIntent'
import { padEdges } from '@/lib/padIntent'
import { useStatusStore } from '@/composables/useStatus'

export interface PadInputOptions {
  /** `nintendo` swaps A and B as the hardware is labelled. */
  profile?: () => string
}

export function usePadInput(onEvent: (event: PadEvent) => void, options: PadInputOptions = {}) {
  const status = useStatusStore()
  const padSeen = ref(false)
  const states = new Map<string, Record<string, boolean>>()
  const client = `page-${Math.random().toString(36).slice(2)}-${Date.now()}`
  let frame = 0
  let timer: ReturnType<typeof setTimeout> | undefined
  let cursor = 0
  let bridgePads: number | null = null
  let stopped = false

  const profile = (): string => options.profile?.() || status.status.value?.controller?.profile || 'xbox'
  const bridgeOn = (): boolean => Boolean(status.status.value?.pad?.bridge)
  const bridgeLive = (): boolean => bridgeOn() && Number(bridgePads ?? status.status.value?.pad?.pads ?? 0) > 0

  function emit(event: string): void {
    padSeen.value = true
    onEvent(event as PadEvent)
  }

  async function pullBridge(): Promise<void> {
    if (stopped) return
    if (!bridgeOn()) {
      timer = setTimeout(() => void pullBridge(), 500)
      return
    }
    let failed = false
    try {
      const visible = document.visibilityState === 'hidden' ? '0' : '1'
      const response = await fetch(
        `/api/pad/edges?since=${cursor}&wait=250&client=${encodeURIComponent(client)}&visible=${visible}`,
        { headers: { Accept: 'application/json' } },
      )
      if (response.ok) {
        const data = (await response.json()) as { edges?: Array<{ seq?: number; name?: string }>; pads?: number }
        if (typeof data?.pads === 'number') bridgePads = data.pads
        for (const edge of data?.edges || []) {
          if (typeof edge.seq === 'number' && edge.seq > cursor) cursor = edge.seq
          if (!stopped && typeof edge.name === 'string') emit(edge.name)
        }
      } else {
        failed = true
      }
    } catch {
      failed = true
    }
    if (!stopped) timer = setTimeout(() => void pullBridge(), failed ? 1000 : 0)
  }

  /** One frame of the engine's pads; a spec can hand pads in. */
  function poll(pads: Array<Gamepad | null> = Array.from(navigator.getGamepads?.() || [])): void {
    const present = new Set<string>()
    if (!bridgeLive()) {
      for (const pad of pads) {
        if (!pad) continue
        const key = `${pad.index ?? 0}:${pad.id ?? ''}`
        present.add(key)
        let held = states.get(key)
        if (!held) {
          held = {}
          states.set(key, held)
        }
        for (const event of padEdges(pad, held, profile())) emit(event)
      }
    }
    for (const key of Array.from(states.keys())) if (!present.has(key)) states.delete(key)
  }

  function loop(): void {
    if (stopped) return
    poll()
    frame = requestAnimationFrame(loop)
  }

  onMounted(() => {
    stopped = false
    if (typeof navigator !== 'undefined' && typeof navigator.getGamepads === 'function') {
      frame = requestAnimationFrame(loop)
    }
    void pullBridge()
  })
  onBeforeUnmount(() => {
    stopped = true
    cancelAnimationFrame(frame)
    clearTimeout(timer)
  })

  return { padSeen, poll }
}

/**
 * Move focus to the next or previous control inside `root`, wrapping at the
 * ends: a pad's directions walk the controls of a card in reading order.
 */
export function focusStep(root: HTMLElement | null, step: 1 | -1): void {
  if (!root) return
  const controls = Array.from(
    root.querySelectorAll<HTMLElement>('button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), [tabindex="0"]'),
  ).filter((element) => !element.closest('[hidden]') && element.getAttribute('aria-hidden') !== 'true')
  if (!controls.length) return
  const current = controls.indexOf(document.activeElement as HTMLElement)
  const next = current < 0 ? (step > 0 ? 0 : controls.length - 1) : (current + step + controls.length) % controls.length
  controls[next]?.focus()
}
