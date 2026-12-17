/**
 * #528: Big Picture is locked to fullscreen.  Entering asserts it, F11 is
 * consumed without toggling, and only the exit path releases fullscreen before
 * returning to the windowed shell.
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
const calls = vi.hoisted(() => ({ fullscreen: [] as Array<boolean | null>, order: [] as string[] }))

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
vi.mock('@/api/client', () => ({
  api: {
    platforms: async () => ({ platforms: [] }),
    roms: async () => ({ items: [] }),
    windowFullscreen: async (on: boolean | null) => {
      calls.fullscreen.push(on)
      calls.order.push(on === false ? 'off' : 'on')
      return { supported: true, fullscreen: Boolean(on) }
    },
    kioskUnlock: async () => ({}),
    kioskDisable: async () => ({}),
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
  calls.fullscreen = []
  calls.order = []
  state.fatal = ref('')
  state.status = ref({ configured: true, lock: { enabled: false, platforms: [] } })
  state.platforms = ref({ platforms: [] })
  state.roms = ref({ items: [] })
})

afterEach(() => {
  vi.unstubAllGlobals()
  if (typeof document !== 'undefined') document.body.innerHTML = ''
})

describe('Big Picture fullscreen lock', () => {
  it('asserts fullscreen on entry and consumes F11 without toggling', async () => {
    const replace = vi.fn()
    vi.stubGlobal('location', { hash: '', search: '?free=1', replace, assign: vi.fn() })
    const wrapper = mountApp()
    await settle()
    expect(calls.fullscreen).toContain(true)

    calls.fullscreen = []
    const key = new KeyboardEvent('keydown', { key: 'F11', cancelable: true, bubbles: true })
    document.dispatchEvent(key)
    await settle()
    expect(key.defaultPrevented).toBe(true)
    expect(calls.fullscreen).not.toContain(false)
    wrapper.unmount()
  })

  it('keeps asking the shell for fullscreen while the cabinet is open', async () => {
    const replace = vi.fn()
    vi.stubGlobal('location', { hash: '', search: '?free=1', replace, assign: vi.fn() })
    const wrapper = mountApp()
    await settle()
    calls.fullscreen = []
    await new Promise((resolve) => setTimeout(resolve, 1100))
    expect(calls.fullscreen.filter((value) => value === true).length).toBeGreaterThan(0)
    wrapper.unmount()
  })

  it('releases fullscreen before the free-view Exit returns to the app', async () => {
    const replace = vi.fn(() => { calls.order.push('replace /') })
    vi.stubGlobal('location', { hash: '', search: '?free=1', replace, assign: vi.fn() })
    const wrapper = mountApp()
    await settle()
    calls.order = []

    await wrapper.get('[data-kiosk-exit]').trigger('click')
    await settle()
    expect(replace).toHaveBeenCalledWith('/')
    expect(calls.order).toEqual(['off', 'replace /'])
    wrapper.unmount()
  })
})
