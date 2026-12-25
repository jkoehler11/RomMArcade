/**
 * #357: Exit is the first tab stop on the games cabinet, ahead of the games.
 *
 * The header precedes the shelf in DOM order, so Tab from page load landed on
 * Exit instead of the platform.  Exit stays visually top-right and moves
 * last in DOM order; these rows read the focus sequence from the document's
 * focusable order (jsdom does not move focus on Tab itself, so the walker
 * below is the browser's Tab rule: enabled, tabindex >= 0, DOM order).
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
        data: ref(isInstalls ? { installs: [], history: [] } : { platforms: state.platforms }),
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

const PinDialogStub = {
  name: 'PinDialog',
  props: ['visible'],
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

/** The browser's Tab rule for this page: enabled controls with tabindex >= 0, in DOM order. */
function tabStops(): HTMLElement[] {
  return Array.from(document.querySelectorAll<HTMLElement>('button, a[href], [tabindex]'))
    .filter((node) => !node.hasAttribute('disabled')
      && Number(node.getAttribute('tabindex') ?? '0') >= 0
      && node.getAttribute('aria-hidden') !== 'true')
}

beforeEach(() => {
  window.location.hash = ''
  state.status = ref({ configured: true, lock: { enabled: true, platforms: [], has_pin: true } })
  state.platforms = PLATFORMS
  frames = []
  vi.stubGlobal('requestAnimationFrame', (callback: () => void) => {
    frames.push(callback)
    return frames.length
  })
  Object.defineProperty(navigator, 'getGamepads', { configurable: true, value: () => [] })
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('the cabinet tab order starts on the platform, not on Exit (#357)', () => {
  it('puts the platform first and Exit last, and the arrows beside it stay out', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    const stops = tabStops()
    expect(stops[0]?.classList.contains('bp-platform'), 'first tab stop is not the platform').toBe(true)
    expect(stops[stops.length - 1]?.classList.contains('kiosk-exit'), 'Exit is not last in tab order').toBe(true)
    expect(stops.filter((node) => node.classList.contains('kiosk-exit')).length).toBe(1)

    // Walk N Tab presses from the document start: each stop the person reaches
    // is the one activeElement reports.
    const seen: HTMLElement[] = []
    for (let i = 0; i < 2; i += 1) {
      const next = stops[i]
      next?.focus()
      seen.push(document.activeElement as HTMLElement)
      await wrapper.vm.$nextTick()
    }
    expect(seen[0]?.classList.contains('bp-platform')).toBe(true)
    expect(seen[0]?.textContent?.trim()).not.toBe('Exit')
    wrapper.unmount()
  })

  it('keeps Exit visually in the header slot and still opens the PIN sheet', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    // The header holds only the disabled mirror: nothing focusable lives there.
    expect(document.querySelectorAll('.kiosk-head button:not([disabled])').length).toBe(0)
    expect(document.querySelectorAll('.kiosk-exit-slot').length).toBe(1)
    const exit = document.querySelector<HTMLElement>('.kiosk-exit')
    expect(exit?.textContent?.trim()).toBe('Exit')
    exit?.focus()
    expect(document.activeElement).toBe(exit)
    exit?.click()
    await wrapper.vm.$nextTick()
    expect(document.querySelector('.p-dialog')).not.toBeNull()
    wrapper.unmount()
  })
})
