/**
 * #316: the component half of the pad.  The pure helpers were covered and the
 * wiring was not, which is how the pad's directions shipped inert — `move()`
 * and `moveInDialog()` were never reached, and every row was green.
 *
 * jsdom has no layout (every rect is 0×0), so the shelf's geometric step cannot
 * be asserted here; what can be asserted is that a direction press reaches the
 * dialog's own traversal, which is the same wiring on the same lines.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const PLATFORMS = [
  { id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 4, local: { installed_count: 3 } },
  { id: 2, fs_slug: 'gba', display_name: 'Game Boy Advance', game_count: 2, local: { installed_count: 1 } },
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
    kioskLock: async () => ({ lock: { authorized: false } }),
  },
}))
vi.mock('@tanstack/vue-query', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('@tanstack/vue-query')
  return {
    ...actual,
    useQuery: () => ({
      data: ref({ platforms: PLATFORMS }),
      isPending: ref(false),
      isSuccess: ref(true),
      isError: ref(false),
      refetch: vi.fn(),
    }),
  }
})

import KioskApp from '@/kiosk/KioskApp.vue'

let frames: Array<() => void> = []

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

/** PrimeVue's Dialog needs its plugin; this stub carries the contract the
 * traversal reads (a real dialog root with focusable `.pin-key` controls). */
const PinDialogStub = {
  name: 'PinDialog',
  props: ['visible'],
  template:
    '<div v-if="visible" class="p-dialog">'
    + '<button class="pin-key">1</button><button class="pin-key">2</button>'
    + '<button class="btn">Unlock</button></div>',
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

beforeEach(() => {
  state.pressed = new Set()
  // A PIN exists: without one the exit leaves directly instead of opening a
  // sheet it could not fill (#333), and these rows are about the sheet.
  state.status = ref({ configured: true, lock: { enabled: true, platforms: [], has_pin: true } })
  frames = []
  vi.stubGlobal('requestAnimationFrame', (callback: () => void) => {
    frames.push(callback)
    return frames.length
  })
  // jsdom has no Gamepad API, which is part of why no row could see this.
  Object.defineProperty(navigator, 'getGamepads', {
    configurable: true,
    value: () => [fakePad()],
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

async function openExitSheet(wrapper: ReturnType<typeof mountCabinet>) {
  pump()
  // Back+Start opens the exit sheet (the operator chord).
  state.pressed = new Set([8, 9])
  pump()
  await wrapper.vm.$nextTick()
  return Array.from(document.querySelectorAll<HTMLElement>('.pin-key'))
}

describe('hint bar follows the device (#321)', () => {
  it('names the keyboard until a pad has actually been used', async () => {
    const wrapper = mountCabinet()
    await new Promise((resolve) => setTimeout(resolve, 60))
    pump()
    const hint = wrapper.get('.kiosk-hint').text()
    expect(hint).toContain('Arrows to move')
    expect(hint).not.toContain('Move · A play')
  })

  it('switches to the three keys that work once a pad is seen', async () => {
    const wrapper = mountCabinet()
    await new Promise((resolve) => setTimeout(resolve, 60))
    pump()
    state.pressed = new Set([15])   // any pad edge
    pump()
    await wrapper.vm.$nextTick()
    const hint = wrapper.get('.kiosk-hint').text()
    // `LB`/`RB` and `Hold B` are not wired, so they must not be advertised.
    expect(hint).toContain('Move · A play · B back')
    expect(hint).not.toContain('Ctrl+Alt+Shift+Q')
    expect(hint).not.toContain('LB')
  })

  it('stays on the pad line when a keyboard key follows', async () => {
    const wrapper = mountCabinet()
    await new Promise((resolve) => setTimeout(resolve, 60))
    pump()
    state.pressed = new Set([15])
    pump()
    await wrapper.vm.$nextTick()
    const onPad = wrapper.get('.kiosk-hint').text()
    // An operator nudging a keyboard must not flip the bar in front of a player.
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft' }))
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-hint').text()).toBe(onPad)
    expect(onPad).toContain('Move · A play · B back')
  })
})

describe('pad wiring in the cabinet (#316)', () => {
  it('moves focus inside a dialog when a direction is pressed', async () => {
    const wrapper = mountCabinet()
    await new Promise((resolve) => setTimeout(resolve, 60))
    const keys = await openExitSheet(wrapper)
    expect(keys.length, 'the keypad did not render').toBeGreaterThan(1)

    keys[0]?.focus()
    state.pressed = new Set([13])   // D-pad down, chord released first
    pump()
    // The shipped bug: `DIRECTIONS['down']` was undefined, so nothing moved.
    expect(document.activeElement).not.toBe(keys[0])
    expect(document.activeElement?.classList.contains('pin-key')).toBe(true)
  })

  it('does not move twice while the button is held', async () => {
    const wrapper = mountCabinet()
    await new Promise((resolve) => setTimeout(resolve, 60))
    const keys = await openExitSheet(wrapper)
    keys[0]?.focus()
    state.pressed = new Set([13])
    pump()
    const landed = document.activeElement
    pump()   // still held
    expect(document.activeElement).toBe(landed)
  })
})
