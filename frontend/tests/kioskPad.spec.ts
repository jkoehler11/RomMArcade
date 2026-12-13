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
import { mount, flushPromises } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const PLATFORMS = [
  { id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 4, local: { installed_count: 3 } },
  { id: 2, fs_slug: 'gba', display_name: 'Game Boy Advance', game_count: 2, local: { installed_count: 1 } },
]

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
  pressed: new Set<number>(),
  disableError: null as unknown,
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
vi.mock('@/api/client', () => {
  // The refusal class travels with the api: the wait clock reads
  // `retry_after` through `instanceof`, so this must be one class shared by the
  // component and the row that throws it.
  class ApiError extends Error {
    status: number
    payload: Record<string, unknown>
    constructor(message: string, status = 0, payload: Record<string, unknown> = {}) {
      super(message)
      this.name = 'ApiError'
      this.status = status
      this.payload = payload
    }
    get retryAfter(): number | undefined {
      const value = this.payload.retry_after
      return typeof value === 'number' ? value : undefined
    }
  }
  return {
    ApiError,
    api: {
      platforms: async () => ({ platforms: PLATFORMS }),
      roms: async () => ({ items: [] }),
      kioskLock: async () => ({ lock: { authorized: false } }),
      kioskDisable: async () => {
        if (state.disableError) throw state.disableError
        return {}
      },
    },
  }
})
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
  props: ['visible', 'wait', 'refusal', 'available', 'busy'],
  // The real sheet in shape: a header Close that is a PrimeVue button, twelve
  // keypad keys that a lockout disables, and the Cancel action.
  template:
    '<div v-if="visible" class="p-dialog" role="dialog">'
    + '<button class="p-button" aria-label="Close">x</button>'
    + '<button v-for="n in 12" :key="n" class="pin-key" :disabled="wait > 0">{{ n }}</button>'
    + '<button class="btn">Cancel</button></div>',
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
  state.disableError = null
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
    // #319/#320 are wired in this build, so the bar names them - and still
    // does not name the four keyboard keys.
    expect(hint).toContain('Move · A play · B back · Hold B exit · LB/RB shelves')
    expect(hint).not.toContain('Ctrl+Alt+Shift+Q')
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

  it('counts the dialog header Close, so a direction press can reach it', async () => {
    const wrapper = mountCabinet()
    await new Promise((resolve) => setTimeout(resolve, 60))
    await openExitSheet(wrapper)
    const close = document.querySelector<HTMLElement>('.p-dialog .p-button')
    const cancel = document.querySelector<HTMLElement>('.p-dialog .btn')
    expect(close, 'the stub has no Close').not.toBeNull()

    // Cancel is the last control, so a wrap lands on the first one. With the
    // old class whitelist `button, .pin-key, .btn` the Close was invisible to
    // the pad: focus entered at it, `indexOf` was -1, and the ring could never
    // get back to it.
    cancel?.focus()
    state.pressed = new Set([13])   // D-pad down
    pump()
    expect(document.activeElement).toBe(close)
  })

  it('keeps the pad off a keypad a lockout has disabled', async () => {
    const wrapper = mountCabinet()
    await new Promise((resolve) => setTimeout(resolve, 60))
    await openExitSheet(wrapper)
    const sheet = wrapper.findComponent({ name: 'PinDialog' })
    const { ApiError } = await import('@/api/client')
    state.disableError = new ApiError(
      'Wrong PIN. Wait 30 seconds before trying again.',
      401,
      { attempts: 3, retry_after: 30 },
    )
    sheet.vm.$emit('submit', '9999')
    await flushPromises()
    await wrapper.vm.$nextTick()

    expect(sheet.props('wait')).toBe(30)
    const keys = Array.from(document.querySelectorAll<HTMLButtonElement>('.pin-key'))
    expect(keys.length).toBe(12)
    expect(keys.every((key) => key.disabled), 'a dead key is still a tab stop').toBe(true)

    // Two enabled controls left: Close and Cancel. Every direction stays on
    // them, because a disabled key must never take the ring.
    const close = document.querySelector<HTMLElement>('.p-dialog .p-button')
    close?.focus()
    state.pressed = new Set([13])
    pump()
    expect(document.activeElement?.classList.contains('pin-key')).toBe(false)
    const afterDown = document.activeElement
    state.pressed = new Set()
    pump()
    const cancel = document.querySelector<HTMLElement>('.p-dialog .btn')
    expect(document.activeElement).toBe(cancel)
    state.pressed = new Set([13])
    pump()
    expect(document.activeElement).toBe(close)
    expect(afterDown).not.toBe(close)
  })
})
