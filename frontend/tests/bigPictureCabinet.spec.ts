/**
 * #279: the cabinet's allowlist is a scope, and a scope has three states that
 * used to paint the same: not asked yet, scoped to nothing, and genuinely
 * empty.  The first two must not render a full library on a ten-foot screen,
 * and the middle one has to say why it is empty.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
  platforms: null as unknown as { value: unknown },
  roms: null as unknown as { value: unknown },
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ status: state.status, refreshStatus: async () => {} }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/api/client', () => ({
  api: {
    platforms: async () => ({ platforms: [] }),
    roms: async () => ({ items: [] }),
    kioskDisable: async () => ({}),
    kioskUnlock: async () => ({}),
  },
}))
vi.mock('@tanstack/vue-query', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('@tanstack/vue-query')
  return {
    ...actual,
    // The two reads are stubbed so each state can be set exactly.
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
  { id: 2, fs_slug: 'gba', display_name: 'Game Boy Advance', game_count: 2, local: { installed_count: 1 } },
]

function mountApp() {
  const queryClient = new QueryClient()
  return mount(KioskApp, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { PlatformArt: true, CoverImage: true, PinDialog: true, ToastStack: true },
    },
  })
}

beforeEach(() => {
  location.hash = ''
})

describe('Big Picture scope', () => {
  it('paints no platform before the status payload arrives', async () => {
    state.status = ref(null)
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 30))
    // An absent allowlist reads as empty, and empty admits everything.
    expect(wrapper.findAll('[data-kiosk-item]')).toHaveLength(0)
    expect(wrapper.text()).toContain('Reading the shelves')
  })

  it('says why a scoped cabinet is empty instead of blaming the library', async () => {
    state.status = ref({ lock: { enabled: true, platforms: ['n64'] } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 30))
    expect(wrapper.findAll('[data-kiosk-item]')).toHaveLength(0)
    expect(wrapper.text()).toContain('limited to platforms your RomM library no longer has')
    expect(wrapper.text()).toContain('Change it in Settings on the desktop.')
    // Not the empty-library sentence, which would send the operator to the wrong problem.
    expect(wrapper.text()).not.toContain('no games installed yet')
  })

  it('still honours the old key the alias exists for', async () => {
    state.status = ref({ kiosk: { enabled: true, platforms: ['snes'] } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 30))
    const tiles = wrapper.findAll('[data-kiosk-item]')
    expect(tiles).toHaveLength(1)
    expect(tiles[0]?.text()).toContain('SNES')
  })

  it('shows the whole library when the allowlist is empty', async () => {
    state.status = ref({ lock: { enabled: true, platforms: [] } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 30))
    expect(wrapper.findAll('[data-kiosk-item]')).toHaveLength(2)
  })
})
