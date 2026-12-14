/**
 * #279: the cabinet opens on shelves rather than on the platform wall, and the
 * pad gains the two keys that walk them (#320) and the one that leaves (#319).
 *
 * The rows here are the ones a plausible shell fails without touching a
 * literal: the landing shelf has content, `RB` moves the grid rather than only
 * the tab style, `B` means back on a tap and leave on a hold, and the shoulders
 * do nothing while the PIN sheet is up.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const PLATFORMS = [
  { id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 9, local: { installed_count: 3 } },
  { id: 2, fs_slug: 'gba', display_name: 'Game Boy Advance', game_count: 5, local: { installed_count: 2 } },
]

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
  pressed: new Set<number>(),
  installs: [] as Array<Record<string, unknown>>,
  history: [] as Array<Record<string, unknown>>,
  platforms: [] as Array<Record<string, unknown>>,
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
    platforms: async () => ({ platforms: state.platforms }),
    roms: async () => ({ items: [] }),
    installs: async () => ({ installs: state.installs, history: state.history }),
    kioskLock: async () => ({ lock: { authorized: false } }),
    kioskUnlock: async () => ({ token: 't', expires_in: 60 }),
    kioskDisable: async () => ({}),
  },
}))
vi.mock('@tanstack/vue-query', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('@tanstack/vue-query')
  return {
    ...actual,
    // One query per key: the shelves read `/api/installs`, the wall reads
    // `/api/platforms`, and a mock that answered both with the same body would
    // make the shelf rows measure the platform list.
    useQuery: (options: { queryKey?: unknown }) => {
      // The key is a reactive array; stringifying it throws on the component's
      // own proxies, so the mock tests membership instead.
      const key = options?.queryKey
      const isInstalls = Array.isArray(key) && key.includes('installs')
      const data = isInstalls ? { installs: state.installs, history: state.history } : { platforms: state.platforms }
      return {
        data: ref(data),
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
// Mounted trees are unmounted after each row: the cabinet arms a 20 s clock and
// a rAF loop, and a timer that outlives the environment writes to `document`
// after vitest has torn it down, which CI counts as a failed run.
const mounted: Array<{ unmount: () => void }> = []

function fakePad(): Gamepad {
  const pressed = state.pressed
  return {
    axes: [0, 0, 0, 0],
    buttons: Array.from({ length: 17 }, (_, index) => ({ pressed: pressed.has(index) })),
    mapping: 'standard',
  } as unknown as Gamepad
}

function pump(rounds = 4): void {
  for (let i = 0; i < rounds; i += 1) {
    const pending = frames
    frames = []
    pending.forEach((callback) => callback())
  }
}

/** One pad press and release, with the clock moved between them. */
function press(button: number, holdMs = 120): void {
  state.pressed = new Set([button])
  pump()
  clockMs += holdMs
  state.pressed = new Set()
  pump()
}

/** The sheet's contract as this screen uses it: open or shut. */
const PinDialogStub = {
  name: 'PinDialog',
  props: ['visible', 'wait', 'refusal', 'available', 'busy'],
  template: '<div v-if="visible" class="p-dialog" role="dialog"><button class="btn">Cancel</button></div>',
}

function mountCabinet() {
  const queryClient = new QueryClient()
  const wrapper = mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { PlatformArt: true, CoverImage: true, ToastStack: true, AppIcon: true, PinDialog: PinDialogStub },
    },
  })
  mounted.push(wrapper)
  return wrapper
}

function cardNames(): string[] {
  return Array.from(document.querySelectorAll<HTMLElement>('.kiosk-card .n')).map((node) => node.textContent?.trim() || '')
}

beforeEach(() => {
  state.pressed = new Set()
  state.installs = [
    { rom_id: 11, name: 'Chrono Trigger', platform: 'snes', size: 4_194_304 },
    { rom_id: 12, name: 'Advance Wars', platform: 'gba', size: 8_388_608 },
  ]
  state.platforms = PLATFORMS
  state.history = [
    { rom_id: 12, played_at: '2026-12-13T10:00:00Z' },
    { rom_id: 11, played_at: '2026-12-12T10:00:00Z' },
    // Installed no longer: the cabinet says so with a sentence instead of
    // drawing a tile it cannot play.
    { rom_id: 99, played_at: '2026-12-11T10:00:00Z' },
  ]
  state.status = ref({ configured: true, lock: { enabled: true, platforms: [], has_pin: true } })
  frames = []
  clocckMsReset()
  vi.stubGlobal('requestAnimationFrame', (callback: () => void) => {
    frames.push(callback)
    return frames.length
  })
  Object.defineProperty(navigator, 'getGamepads', {
    configurable: true,
    value: () => [fakePad()],
  })
  vi.spyOn(Date, 'now').mockImplementation(() => clockMs)
  // `Hold B` is timed by the page's monotonic clock since #375: an edge that
  // arrived late is not a longer gesture, and a wall-clock step is not one at
  // all.
  vi.spyOn(performance, 'now').mockImplementation(() => clockMs)
})

function clocckMsReset(): void {
  clockMs = 1_000_000
}

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('the cabinet opens on shelves (#279)', () => {
  it('lands on what was played, in play order, restricted to what is installed', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('Recently played')
    expect(wrapper.get('.kiosk-sub').text()).toBe('Installed only')
    // History order, and rom 99 drops out because nothing can play it here.
    expect(cardNames()).toEqual(['Advance Wars', 'Chrono Trigger'])
    const tabs = wrapper.findAll('[role="tab"]')
    expect(tabs.map((tab) => tab.text())).toEqual(['Recently played', 'Installed', 'Platforms'])
    expect(tabs[0]?.attributes('aria-selected')).toBe('true')
  })

  it('opens on Platforms when this machine has never played anything', async () => {
    state.installs = []
    state.history = []
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('Platforms')
    expect(wrapper.findAll('.kiosk-tile')).toHaveLength(2)
  })

  it('moves the grid, not only the tab style, when RB is pressed', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    press(5)   // RB
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('Installed')
    // Alphabetical on that shelf, and both games are installed.
    expect(cardNames()).toEqual(['Advance Wars', 'Chrono Trigger'])
    const tabs = wrapper.findAll('[role="tab"]')
    expect(tabs[1]?.attributes('aria-selected')).toBe('true')

    press(4)   // LB, back the other way
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('Recently played')
  })

  it('wraps from the first shelf to the last, so one key reaches every shelf', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    press(4)   // LB from Recently played
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('Platforms')
    expect(wrapper.findAll('.kiosk-tile')).toHaveLength(2)
  })
})

describe('B is a tap or a hold (#319)', () => {
  it('leaves on a hold and opens the PIN sheet', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    press(1, 1_200)   // B held past the threshold
    await wrapper.vm.$nextTick()
    const sheet = wrapper.findComponent({ name: 'PinDialog' })
    expect(sheet.exists()).toBe(true)
    expect(sheet.props('visible')).toBe(true)
  })

  it('does not leave on a tap', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    press(1, 120)
    await wrapper.vm.$nextTick()
    const sheet = wrapper.findComponent({ name: 'PinDialog' })
    expect(sheet.props('visible')).toBe(false)
    // A tap on the top level is "back" with nothing to go back to, so the
    // shelf is still the shelf rather than a sheet.
    expect(wrapper.get('.kiosk-title').text()).toBe('Recently played')
  })

  it('dismisses the sheet on either gesture instead of leaving from under it', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    press(1, 1_200)   // open the exit sheet
    await wrapper.vm.$nextTick()
    const sheet = wrapper.findComponent({ name: 'PinDialog' })
    expect(sheet.props('visible')).toBe(true)

    press(1, 1_200)   // a hold while it is up closes it, it does not re-enter
    await wrapper.vm.$nextTick()
    expect(sheet.props('visible')).toBe(false)
  })
})

describe('the shoulders belong to the shelf (#320)', () => {
  it('does nothing while the PIN sheet is up', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    press(1, 1_200)   // exit sheet
    await wrapper.vm.$nextTick()
    const sheet = wrapper.findComponent({ name: 'PinDialog' })
    expect(sheet.props('visible')).toBe(true)

    press(5)   // RB with the sheet up: the page under it must not move
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('Recently played')
    expect(sheet.props('visible')).toBe(true)
  })

  it('advertises the shoulders only while there is a shelf to walk', async () => {
    // Nothing installed and no platform with games: the shelf area is gone, so
    // `LB/RB shelves` would be an entry for a key that does nothing (#328).
    state.installs = []
    state.history = []
    state.platforms = []
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    state.pressed = new Set([13])   // any pad edge: the legend flips to the pad's
    pump()
    await wrapper.vm.$nextTick()
    const hint = wrapper.get('.kiosk-hint').text()
    expect(hint).toContain('Hold B exit')
    expect(hint).not.toContain('LB/RB')
  })
})
