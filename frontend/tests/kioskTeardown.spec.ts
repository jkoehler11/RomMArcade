/**
 * #360: main went red on a teardown race, not on an assertion.
 *
 * `Test Files 57 passed / Tests 398 passed / Errors 2`, both
 * `ReferenceError: document is not defined` raised from `items()` by a
 * `setTimeout` that outlived the component.  Seven call sites armed timers and
 * none of their ids were kept; two listeners were added and never removed.
 *
 * These rows make that deterministic on a fast box: fake timers fire every
 * queued call at once, and a dispatched `hashchange` exercises the half no
 * timer fix can reach.  Rendering `document` as absent is not something jsdom
 * can do, so the assertion is "nothing is armed and nothing runs", which is the
 * defect's cause rather than its symptom.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: state.status,
    fatal: ref(''),
    config: ref({}),
    load: async () => {},
    refreshStatus: async () => {},
  }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/api/client', () => ({
  api: {
    platforms: async () => ({ platforms: [] }),
    roms: async () => ({ items: [] }),
    installs: async () => ({ installs: [], history: [] }),
    kioskLock: async () => ({ lock: { authorized: false } }),
  },
}))
vi.mock('@tanstack/vue-query', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('@tanstack/vue-query')
  return {
    ...actual,
    useQuery: () => ({
      data: ref(null),
      isPending: ref(false),
      isSuccess: ref(true),
      isError: ref(false),
      refetch: vi.fn(),
    }),
  }
})

import KioskApp from '@/kiosk/KioskApp.vue'

let frames: Array<() => void> = []

function mountCabinet() {
  const queryClient = new QueryClient()
  return mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: {
        PlatformArt: true,
        CoverImage: true,
        ToastStack: true,
        AppIcon: true,
        PinDialog: { name: 'PinDialog', props: ['visible'], template: '<div />' },
      },
    },
  })
}

/** Mount, let the microtask queue settle, and unmount. */
async function mountedThenGone(): Promise<{ wrapper: ReturnType<typeof mountCabinet> }> {
  const wrapper = mountCabinet()
  await wrapper.vm.$nextTick()
  await Promise.resolve()
  wrapper.unmount()
  return { wrapper }
}

beforeEach(() => {
  // A live idle timer and the 20 s clock are both armed on mount, so "nothing
  // left" is a real claim rather than a claim about an empty set.
  state.status = ref({ configured: true, lock: { enabled: true, platforms: [], has_pin: true, idle_seconds: 30 } })
  frames = []
  vi.useFakeTimers()
  vi.stubGlobal('requestAnimationFrame', (callback: () => void) => {
    frames.push(callback)
    return frames.length
  })
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('the cabinet schedules nothing it does not own (#360)', () => {
  it('leaves no component timer armed when it unmounts', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    expect(vi.getTimerCount(), 'nothing was armed on mount, so the row proves nothing').toBeGreaterThan(0)

    wrapper.unmount()
    // Every queued focus call, the idle lock and the 20 s clock were ours.  The
    // query client keeps its own (a 30 s garbage-collection timer), so the claim
    // is that advancing the clock changes nothing: a surviving component timer
    // would fire here and leave the queue.
    const afterUnmount = vi.getTimerCount()
    vi.advanceTimersByTime(200)
    expect(vi.getTimerCount()).toBe(afterUnmount)
  })

  it('does not schedule work on a hashchange after unmount', async () => {
    await mountedThenGone()
    const before = vi.getTimerCount()

    window.dispatchEvent(new HashChangeEvent('hashchange'))
    // The handler stayed on `window` and scheduled a 30 ms focus call into a
    // component whose document was gone - the same ReferenceError, no timer
    // involved in arming it.
    expect(vi.getTimerCount()).toBe(before)
  })

  it('does not re-arm the idle lock from a pointer event after unmount', async () => {
    await mountedThenGone()
    const before = vi.getTimerCount()

    // The three passive listeners were never removed, and each re-armed the
    // idle timer, so a remount accumulated them.
    for (const type of ['pointerdown', 'wheel', 'touchstart']) {
      document.dispatchEvent(new Event(type))
    }
    expect(vi.getTimerCount()).toBe(before)
  })

  it('does not act on a key press after unmount', async () => {
    await mountedThenGone()
    const before = vi.getTimerCount()

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }))
    expect(vi.getTimerCount()).toBe(before)
  })

  it('takes every listener it added back off', async () => {
    // Nothing observes accumulation through behaviour, because each handler
    // guards on `unmounted`.  What is observable is the bookkeeping: a handler
    // that is added and never removed is how a remount stacks them, and it is
    // the half of #360 a timer fix cannot cover.
    const added: Array<[string, EventListenerOrEventListenerObject]> = []
    const removed: Array<[string, EventListenerOrEventListenerObject]> = []
    const track = (target: Window | Document): void => {
      const add = vi.spyOn(target, 'addEventListener')
      const remove = vi.spyOn(target, 'removeEventListener')
      add.mockImplementation((type: string, handler: EventListenerOrEventListenerObject) => {
        added.push([`${target === window ? 'window' : 'document'}:${type}`, handler])
      })
      remove.mockImplementation((type: string, handler: EventListenerOrEventListenerObject) => {
        removed.push([`${target === window ? 'window' : 'document'}:${type}`, handler])
      })
    }
    track(window)
    track(document)

    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    wrapper.unmount()

    expect(added.length).toBeGreaterThan(3)
    const unremoved = added.filter(([key, handler]) =>
      !removed.some(([otherKey, otherHandler]) => otherKey === key && otherHandler === handler))
    expect(unremoved.map(([key]) => key)).toEqual([])
  })

  it('stops the boot clock as well as the 20 s one', async () => {
    // #363: `bootClock` was its own timer, cleared only by the watcher that
    // stops it once the payload answers.  A screen that goes away while it is
    // still counting left a 1 s interval whose tick calls `window.clearInterval`
    // in an environment where `window` no longer exists.
    const clear = vi.spyOn(window, 'clearInterval')
    state.status = ref(null)   // nothing has answered: the boot clock is running
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    wrapper.unmount()

    // One cleared interval is the 20 s clock; the boot clock is the second.
    expect(clear.mock.calls.length).toBeGreaterThanOrEqual(2)
    const after = vi.getTimerCount()
    vi.advanceTimersByTime(5_000)
    expect(vi.getTimerCount()).toBe(after)
  })
})

describe('the global teardown (#363)', () => {
  // Deliberately ordered and deliberately coupled: the first row leaves a
  // wrapper mounted, and the second asks whether the setup file took it down.
  // Nothing else can observe this, because the leak it prevents only shows up
  // on a slow runner - which is how three reds in a row got through.
  let leftMounted: ReturnType<typeof mountCabinet> | undefined

  it('leaves a tree mounted on purpose', async () => {
    leftMounted = mountCabinet()
    await leftMounted.vm.$nextTick()
    expect(leftMounted.vm.$.isUnmounted).toBe(false)
  })

  it('has already unmounted it, without the spec asking', () => {
    expect(leftMounted?.vm.$.isUnmounted, 'tests/setup.ts stopped unmounting').toBe(true)
  })
})
