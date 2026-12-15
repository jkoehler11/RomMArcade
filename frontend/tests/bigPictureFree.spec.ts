/**
 * Big Picture opened from the sidebar's lower-left button is a view, not a
 * locked kiosk: with kiosk mode off it opens free and Exit returns straight
 * to the app.  A real kiosk lock keeps its PIN rules even when the query is
 * present by hand.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
  fatal: null as unknown as { value: string },
  platforms: null as unknown as { value: unknown },
  roms: null as unknown as { value: unknown },
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: state.status,
    fatal: state.fatal,
    config: ref({}),
    load: async () => {},
    refreshStatus: async () => {},
  }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: vi.fn() }) }))
const calls = vi.hoisted(() => ({ unlock: 0, disable: 0, lock: 0 }))
vi.mock('@/api/client', () => ({
  api: {
    platforms: async () => ({ platforms: [] }),
    roms: async () => ({ items: [] }),
    kioskUnlock: async () => { calls.unlock += 1; return {} },
    kioskDisable: async () => { calls.disable += 1; return {} },
    kioskLock: async () => { calls.lock += 1; return { lock: { authorized: false } } },
  },
}))
vi.mock('@tanstack/vue-query', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('@tanstack/vue-query')
  return {
    ...actual,
    useQuery: (options: { queryKey: unknown }) => {
      const isRoms = Array.isArray(options.queryKey) && options.queryKey.includes('roms')
      return isRoms
        ? { data: state.roms, isPending: ref(false), isSuccess: ref(true), isError: ref(false), refetch: vi.fn() }
        : { data: state.platforms, isPending: ref(false), isSuccess: ref(true), isError: ref(false), refetch: vi.fn() }
    },
  }
})

import KioskApp from '@/kiosk/KioskApp.vue'

const PLATFORMS = [
  { id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 4, local: { installed_count: 3 } },
]

function mountApp() {
  return mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient: new QueryClient() }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { PlatformArt: true, CoverImage: true, PinDialog: true, ToastStack: true },
    },
  })
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 60))

beforeEach(() => {
  calls.unlock = 0
  calls.disable = 0
  calls.lock = 0
  state.fatal = ref('')
  state.platforms = ref({ platforms: PLATFORMS })
  state.roms = ref({ items: [] })
})

afterEach(() => {
  vi.unstubAllGlobals()
  if (typeof document !== 'undefined') document.body.innerHTML = ''
})

describe('Big Picture free view', () => {
  it('opens with kiosk mode off and exits straight back to the app', async () => {
    const replace = vi.fn()
    vi.stubGlobal('location', { hash: '', search: '?free=1', replace, assign: vi.fn() })
    state.status = ref({ configured: true, lock: { enabled: false, platforms: [] } })
    const wrapper = mountApp()
    await settle()
    expect(replace).not.toHaveBeenCalled()
    expect(wrapper.findAll('[data-kiosk-item]').length).toBeGreaterThan(0)

    await wrapper.get('[data-kiosk-exit]').trigger('click')
    expect(replace).toHaveBeenCalledWith('/')
    expect(calls.unlock).toBe(0)
    expect(calls.disable).toBe(0)
  })

  it('does not let the query bypass a real kiosk lock', async () => {
    const replace = vi.fn()
    vi.stubGlobal('location', { hash: '', search: '?free=1', replace, assign: vi.fn() })
    state.status = ref({ configured: true, lock: { enabled: true, platforms: [], has_pin: false } })
    const wrapper = mountApp()
    await settle()
    expect(replace).not.toHaveBeenCalled()
    await wrapper.get('[data-kiosk-exit]').trigger('click')
    await settle()
    // A kiosk visit still takes the kiosk unlock route, not the free bypass.
    expect(calls.unlock).toBe(1)
    expect(replace).toHaveBeenCalledWith('/')
  })

  it('still redirects to the app when kiosk is off and no free view was asked for', async () => {
    const replace = vi.fn()
    vi.stubGlobal('location', { hash: '', search: '', replace, assign: vi.fn() })
    state.status = ref({ configured: true, lock: { enabled: false, platforms: [] } })
    mountApp()
    await settle()
    expect(replace).toHaveBeenCalledWith('/')
  })
})
