/**
 * #366: the shell pushes pad edges into the page.
 *
 * WebKitGTK 2.54.4 never exposes a pad that was attached before the page
 * loaded: the engine's own monitor holds the device while
 * `navigator.getGamepads()` reports zero, a udev add brings it in within three
 * seconds, and a reload or a second WebView stays at zero for the life of the
 * UI process.  So the shipped window reads the kernel and calls
 * `window.__rommarcadePad(name)` with the same names the page's own edge
 * function produces.
 *
 * These rows drive that entry point directly: the router has to be the same
 * one, not a second path that agrees by accident.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const PLATFORMS = [
  { id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 9, local: { installed_count: 3 } },
]

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
  pressed: new Set<number>(),
  padAvailable: false,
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
    platforms: async () => ({ platforms: PLATFORMS }),
    roms: async () => ({ items: [] }),
    installs: async () => ({ installs: [], history: [] }),
    kioskLock: async () => ({ lock: { authorized: false } }),
  },
}))
vi.mock('@tanstack/vue-query', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('@tanstack/vue-query')
  return {
    ...actual,
    useQuery: (options: { queryKey?: unknown }) => {
      const key = options?.queryKey
      const isInstalls = Array.isArray(key) && key.includes('installs')
      return {
        data: ref(isInstalls ? { installs: [], history: [] } : { platforms: PLATFORMS }),
        isPending: ref(false),
        isSuccess: ref(true),
        isError: ref(false),
        refetch: vi.fn(),
      }
    },
  }
})

import KioskApp from '@/kiosk/KioskApp.vue'

let frames: Array<() => void> = []
let clockMs = 1_000_000

const PinDialogStub = {
  name: 'PinDialog',
  props: ['visible', 'wait', 'refusal', 'available', 'busy'],
  template: '<div v-if="visible" class="p-dialog" role="dialog" />',
}

function pump(rounds = 3): void {
  for (let i = 0; i < rounds; i += 1) {
    const pending = frames
    frames = []
    pending.forEach((callback) => callback())
  }
}

function mountCabinet() {
  const queryClient = new QueryClient()
  return mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { PlatformArt: true, CoverImage: true, ToastStack: true, AppIcon: true, PinDialog: PinDialogStub },
    },
  })
}

/** A standard-mapping pad whose pressed buttons are `state.pressed`. */
function fakePad(): Gamepad {
  const pressed = state.pressed
  return {
    axes: [0, 0, 0, 0],
    buttons: Array.from({ length: 17 }, (_, index) => ({ pressed: pressed.has(index) })),
    mapping: 'standard',
  } as unknown as Gamepad
}

/** The hook the desktop shell calls. */
function bridge(name: string): void {
  const call = (window as unknown as { __rommarcadePad?: (name: string) => void }).__rommarcadePad
  if (!call) throw new Error('the shell has no pad hook to call')
  call(name)
}

beforeEach(() => {
  // The hash survives between tests in one jsdom document, and the cabinet
  // reads its route from it: a row that navigates would hand the next row a
  // platform page instead of the shelf.
  window.location.hash = ''
  state.pressed = new Set()
  state.status = ref({ configured: true, lock: { enabled: true, platforms: [], has_pin: true } })
  frames = []
  clockMs = 1_000_000
  vi.stubGlobal('requestAnimationFrame', (callback: () => void) => {
    frames.push(callback)
    return frames.length
  })
  // No Gamepad API at all by default: this is the engine that reports nothing,
  // which is the whole reason the bridge exists.  The rows about the
  // two-source state turn it on per test.
  // A function, not a captured value: the rows that need the engine turn it on
  // inside the test, after this hook runs.
  Object.defineProperty(navigator, 'getGamepads', {
    configurable: true,
    value: () => (state.padAvailable ? [fakePad()] : []),
  })
  vi.spyOn(Date, 'now').mockImplementation(() => clockMs)
  // The hold is timed by the page's monotonic clock since #375: the press is
  // stamped where the kernel edge happened, not where the wall clock stood.
  vi.spyOn(performance, 'now').mockImplementation(() => clockMs)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('pad edges pushed in from the shell (#366)', () => {
  it('installs the hook, and A on a focused tile opens it', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    const tiles = Array.from(document.querySelectorAll<HTMLElement>('.kiosk-tile'))
    expect(tiles.length).toBeGreaterThan(0)
    tiles[0]?.focus()

    // A direction press cannot be asserted here: `move()` is nearest-neighbour
    // on measured rects and jsdom gives every tile a 0x0 box, so it takes its
    // no-move branch on a correct tree.  That row is the desktop pass.  A does
    // travel without layout: it clicks the focused tile.
    bridge('a')
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('SNES')
  })

  it('latches the legend to the pad on the first edge', async () => {
    // A shell that can push edges is the bridged one, and `/api/status` says so:
    // the bar flips on presence for the engine and on the bridge for this path
    // (#375), so a row with no `pad` block describes a session that cannot push.
    state.status = ref({
      configured: true,
      lock: { enabled: true, platforms: [], has_pin: true },
      pad: { bridge: true, pads: 1 },
    })
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    // Before any pad event the bar teaches the keyboard, and names no chord
    // that Exit on screen makes redundant (#369).
    const keyboardHint = wrapper.get('.kiosk-hint').text()
    expect(keyboardHint).toContain('Esc to go back')
    expect(keyboardHint).not.toContain('Ctrl+Alt+Shift+Q')
    bridge('a')
    await wrapper.vm.$nextTick()
    // The keyboard legend names four keys a cabinet does not have; the pad form
    // is the one that is true once the shell says a pad is in hand.
    expect(wrapper.get('.kiosk-hint').text()).toContain('D-pad to move · A play')
  })

  it('treats a hold as leave and a tap as back', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    const sheet = wrapper.findComponent({ name: 'PinDialog' })

    bridge('b-press')
    clockMs += 1_200
    bridge('b-release')
    await wrapper.vm.$nextTick()
    expect(sheet.props('visible'), 'a hold should open the exit sheet').toBe(true)

    bridge('b-press')
    clockMs += 120
    bridge('b-release')
    await wrapper.vm.$nextTick()
    expect(sheet.props('visible'), 'a tap should dismiss, not re-open').toBe(false)
  })

  it('switches shelves on the shoulders', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    // Nothing installed, so the booking shelf is Platforms (index 2): one step
    // forward wraps to the first shelf, one step back wraps to the last.
    expect(wrapper.get('.kiosk-title').text()).toBe('Platforms')
    bridge('rb')
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('Recently played')
    bridge('lb')
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('Platforms')
  })

  it('takes the hook away with the screen', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    expect((window as unknown as { __rommarcadePad?: unknown }).__rommarcadePad).toBeTypeOf('function')
    wrapper.unmount()
    // A shell that pushes an edge into a screen that is gone must find nothing
    // to call, not a router holding a dead tree.
    expect((window as unknown as { __rommarcadePad?: unknown }).__rommarcadePad).toBeUndefined()
  })

  it('ignores the engine while the bridge can see a pad', async () => {
    // The two-source session is real on Linux: a hot-plug makes the engine
    // speak, and that is the workaround 0.21.0 documents.  One press from two
    // sources is not noise - a B tap goes back twice, an RB press skips a
    // shelf, and a hold never registers because a second press pair lands
    // inside the hold window.
    state.padAvailable = true
    state.status = ref({
      configured: true,
      pad: { bridge: true, pads: 1 },
      lock: { enabled: true, platforms: [], has_pin: true },
    })
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    const tiles = Array.from(document.querySelectorAll<HTMLElement>('.kiosk-tile'))
    tiles[0]?.focus()

    // The engine reports A held; the router must not act on it.
    state.pressed = new Set([0])
    pump()
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('Platforms')

    // The bridge's own edge still acts, once.
    bridge('a')
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('SNES')
  })

  it('uses the engine when no bridge is attached', async () => {
    // A browser, or a build with `web.pad.bridge` off: the DOM is the source.
    state.padAvailable = true
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    const tiles = Array.from(document.querySelectorAll<HTMLElement>('.kiosk-tile'))
    tiles[0]?.focus()

    state.pressed = new Set([0])   // A
    pump()
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('SNES')
  })

  it('installs the hook before the status request answers', async () => {
    // A press that lands while the payload is in flight used to be dropped on
    // the floor: the hook was installed after the first await in onMounted, so
    // a bridge delivering into a cabinet that was already drawing got `false`
    // back and the status counted it as dropped (#366).
    const wrapper = mountCabinet()
    // `mount()` returns as soon as the first `await` inside `onMounted`
    // suspends, so this line is exactly the state a press during boot meets.
    expect((window as unknown as { __rommarcadePad?: unknown }).__rommarcadePad).toBeTypeOf('function')
    await wrapper.vm.$nextTick()
  })
})

/*
 * #375: the clock `Hold B` depends on, and the pair that produces it.
 *
 * Both rows are page facts, so they run through the same hook the shell calls.
 * What they pin is that a held B is a gesture on a visible cabinet and nothing
 * else — the release is not allowed to invent a duration it did not measure.
 */
describe('the hold clock and its pair (#375)', () => {
  function setVisibility(state: 'hidden' | 'visible'): void {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state })
    document.dispatchEvent(new Event('visibilitychange'))
  }

  it('does not turn a release after a hidden window into a hold', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    const sheet = wrapper.findComponent({ name: 'PinDialog' })

    // Pressed, then the window goes away for 3.8 s: the person held B in
    // another window, so the release on restore is not a hold on this one.
    bridge('b-press')
    setVisibility('hidden')
    clockMs += 3_800
    setVisibility('visible')
    bridge('b-release')
    await wrapper.vm.$nextTick()
    expect(sheet.props('visible'), 'a hold across a hidden window opened the sheet').toBe(false)

    // And the pad still works afterwards: the guard drops one gesture, not the
    // device.
    bridge('b-press')
    clockMs += 1_200
    bridge('b-release')
    await wrapper.vm.$nextTick()
    expect(sheet.props('visible'), 'the pad stopped holding after a hidden window').toBe(true)
  })

  it('ignores a release with no press the page saw', async () => {
    // A platform page, so a spurious tap has somewhere to go: `held = 0` is the
    // tap branch, and on this route a tap navigates back off the shelf.
    window.location.hash = '#/snes'
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    await wrapper.vm.$nextTick()
    const before = wrapper.get('.kiosk-title').text()
    const sheet = wrapper.findComponent({ name: 'PinDialog' })
    // A reader restart, an unplug, or a hidden window can lose the press.
    bridge('b-release')
    await wrapper.vm.$nextTick()
    expect(sheet.props('visible')).toBe(false)
    expect(wrapper.get('.kiosk-title').text(), 'a release with no press navigated back').toBe(before)
    window.location.hash = ''
  })
})

/*
 * #375: the page pulls edges from `GET /api/pad/edges` instead of the shell
 * pushing them through `evaluate_js`, and each edge carries how long it waited.
 * A press and release delivered in the same poll batch is still an 800 ms hold
 * when the edge ages say so — the whole point of the age field.
 */
describe('pad edges pulled from the bridge (#375)', () => {
  it('measures a same-batch hold from the edge ages, not arrival', async () => {
    state.status = ref({
      configured: true,
      pad: { bridge: true, pads: 1 },
      lock: { enabled: true, platforms: [], has_pin: true },
    })
    const calls: string[] = []
    let first = true
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      calls.push(String(url))
      const payload = first
        ? { edges: [{ seq: 1, name: 'b-press', age_ms: 800 }, { seq: 2, name: 'b-release', age_ms: 0 }], cursor: 2 }
        : { edges: [], cursor: 2 }
      first = false
      return { ok: true, json: async () => payload }
    }))
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    for (let i = 0; i < 4; i += 1) await Promise.resolve()
    await wrapper.vm.$nextTick()
    const sheet = wrapper.findComponent({ name: 'PinDialog' })
    expect(sheet.props('visible'), 'a same-batch 800 ms hold read as a tap').toBe(true)
    expect(calls.length).toBeGreaterThan(0)
    expect(calls[0]).toContain('/api/pad/edges?since=0')
    wrapper.unmount()
  })
})
