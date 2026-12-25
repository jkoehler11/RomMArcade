/**
 * Big Picture controller hardware: the legend follows the attached hardware
 * and a running game shows the Start prompt next to "exit game".
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'
import type { ControllerStatus, GameSession } from '@/api/types'

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
  controller: null as unknown as ControllerStatus | null,
  session: { active: false } as GameSession,
  playCalls: [] as Array<unknown[]>,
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
    platforms: async () => ({ platforms: [{ id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 4, local: { installed_count: 3 } }] }),
    roms: async () => ({ items: [] }),
    installs: async () => ({ installs: [{ rom_id: 11, name: 'Chrono Trigger', platform: 'snes', size: 4096 }], history: [] }),
    kioskLock: async () => ({ lock: { authorized: false } }),
    controllers: async () => state.controller,
    gameSession: async () => state.session,
    play: async (...args: unknown[]) => {
      state.playCalls.push(args)
      return { launcher: 'retroarch', core: 'snes9x' }
    },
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
        data: ref(isInstalls
          ? { installs: [{ rom_id: 11, name: 'Chrono Trigger', platform: 'snes', size: 4096 }], history: [] }
          : { platforms: [{ id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 4, local: { installed_count: 3 } }] }),
        isPending: ref(false),
        isSuccess: ref(true),
        isError: ref(false),
        refetch: vi.fn(),
      }
    },
  }
})

import KioskApp from '@/kiosk/KioskApp.vue'

function controller(profile: string, overrides: Partial<ControllerStatus> = {}): ControllerStatus {
  return {
    profile,
    profile_label: profile,
    override: profile,
    controllers: [{ name: `${profile} controller`, kind: profile, path: `/dev/input/event1` }],
    labels: { move: 'D-pad', accept: 'A', back: 'B', prev: 'LB', next: 'RB', start: 'Start' },
    mappings: [],
    profiles: [],
    start_exits_game: true,
    ...overrides,
  }
}

function mountCabinet() {
  const queryClient = new QueryClient()
  return mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { PlatformArt: true, CoverImage: true, ToastStack: true, AppIcon: true, PinDialog: true },
    },
  })
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 40))

beforeEach(() => {
  if (typeof location !== 'undefined') location.hash = ''
  state.status = ref({ configured: true, lock: { enabled: true, platforms: [], has_pin: true } })
  state.controller = null
  state.session = { active: false }
  state.playCalls = []
  Object.defineProperty(navigator, 'getGamepads', { configurable: true, value: () => [] })
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('Big Picture controller hardware', () => {
  it('shows arcade stick labels instead of Xbox A/B', async () => {
    state.controller = controller('arcade', {
      labels: { move: 'Stick', accept: 'Button 1', back: 'Button 2', start: 'Start' },
    })
    const wrapper = mountCabinet()
    await settle()
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-hint').text()).toBe('Stick to change platform · Button 1 open · Hold Button 1 menu · Hold Button 2 exit')
    await wrapper.get('.bp-platform').trigger('click')
    expect(wrapper.get('.kiosk-hint').text()).toBe('Stick to move · Button 1 play · Hold Button 1 menu · Button 2 back · Hold Button 2 exit')
  })

  it('shows PlayStation labels for a DualSense-style profile', async () => {
    state.controller = controller('playstation', {
      labels: { move: 'D-pad', accept: 'Cross', back: 'Circle', prev: 'L1', next: 'R1', start: 'Start' },
    })
    const wrapper = mountCabinet()
    await settle()
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-hint').text()).toBe('D-pad to change platform · Cross open · Hold Cross menu · Hold Circle exit')
  })

  it('takes an arcade keyboard encoder buttons as confirm and back', async () => {
    const wrapper = mountCabinet()
    await settle()
    await wrapper.vm.$nextTick()
    const tile = document.querySelector<HTMLElement>('.bp-platform')
    tile?.focus()
    document.dispatchEvent(new KeyboardEvent('keydown', { code: 'ControlLeft', key: 'Control', bubbles: true, cancelable: true }))
    const accept = new KeyboardEvent('keyup', { code: 'ControlLeft', key: 'Control', bubbles: true, cancelable: true })
    document.dispatchEvent(accept)
    await wrapper.vm.$nextTick()
    expect(accept.defaultPrevented).toBe(true)
    expect(wrapper.find('.bp-games').exists()).toBe(true)
    document.dispatchEvent(new KeyboardEvent('keydown', { code: 'AltLeft', key: 'Alt', bubbles: true, cancelable: true }))
    const back = new KeyboardEvent('keyup', { code: 'AltLeft', key: 'Alt', bubbles: true, cancelable: true })
    document.dispatchEvent(back)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.bp-stage').exists()).toBe(true)
  })

  it('launches in game mode and shows Start next to exit while playing', async () => {
    state.controller = controller('xbox')
    state.session = { active: true, rom_id: 11, name: 'Chrono Trigger', game_mode: true }
    const wrapper = mountCabinet()
    await settle()
    pumpFrames()
    await wrapper.get('.bp-platform').trigger('click')
    document.querySelector<HTMLElement>('.bp-game')?.click()
    await flushPromises()
    expect(state.playCalls[0].slice(0, 4)).toEqual([11, false, true, true])
    expect(state.playCalls[0][4]).toBeInstanceOf(AbortSignal)
    expect(wrapper.find('.kiosk-playing').exists()).toBe(true)
    expect(wrapper.get('.kiosk-playing').text()).toContain('Playing Chrono Trigger')
    expect(wrapper.get('.kiosk-playing').text()).toContain('Start exit game')
  })
})

function pumpFrames(): void {
  // No rAF loop needed for the click path; kept for symmetry with the pad specs.
}
