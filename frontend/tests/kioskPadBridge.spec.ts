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
  // No Gamepad API at all: this is the engine that reports nothing, which is
  // the whole reason the bridge exists.
  Object.defineProperty(navigator, 'getGamepads', { configurable: true, value: undefined })
  vi.spyOn(Date, 'now').mockImplementation(() => clockMs)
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
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    // Before any pad event the bar teaches the keyboard.
    expect(wrapper.get('.kiosk-hint').text()).toContain('Ctrl+Alt+Shift+Q')
    bridge('a')
    await wrapper.vm.$nextTick()
    // The keyboard legend names four keys a cabinet does not have; the pad form
    // is the one that is true once the shell says a pad is in hand.
    expect(wrapper.get('.kiosk-hint').text()).toContain('Move · A play')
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
})
