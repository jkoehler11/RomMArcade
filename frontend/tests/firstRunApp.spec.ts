/**
 * The first run is its own window: setup without the app's shell around it.
 * (Harness from appLockLanding.spec.ts.)
 *
 * #462 rows 5-7 (see that file):  `kioskCabinet` flips
 * mid-session when a lowering timing save revokes the token or the operator
 * window lapses; that flips shells, and it must not put the boot overlay back
 * over an AppShell left at `v-show=false` (row 6: the shell vanished behind
 * the splash and never came back).  A cold boot into a locked cabinet keeps
 * the overlay up until the `/kiosk` redirect, so the library never flashes
 * ahead of the shelf (row 7).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { createRouter, createWebHashHistory } from 'vue-router'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
  fatal: null as unknown as { value: string },
  ready: null as unknown as { value: boolean },
  kioskCabinet: null as unknown as { value: boolean },
  config: null as unknown as { value: Record<string, unknown> },
}))

// Every field App and AppShell read on mount, and no more.
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: state.status,
    config: state.config,
    server: ref({ reachable: true, name: 'Mock RomM', cause: 'ok' }),
    ready: state.ready,
    fatal: state.fatal,
    kioskCabinet: state.kioskCabinet,
    windowPreview: ref(false),
    load: async () => {},
    applyDisplayMode: () => {},
    refreshStatus: async () => {},
  }),
}))
vi.mock('@/composables/useDownloads', () => ({
  useDownloadsStore: () => ({ jobs: ref([]), start: () => {}, pollPulse: async () => {} }),
}))
vi.mock('@/composables/useRomActions', () => ({
  useRomActions: () => ({ playError: ref(null), playRom: async () => {}, installRom: async () => {} }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/composables/useUploads', () => ({
  useUploadsStore: () => ({ items: ref([]) }),
}))
vi.mock('@/composables/useUpdates', () => ({
  useUpdatesStore: () => ({
    classes: ref({}),
    check: async () => {},
    loadEmulatorUpdates: async () => {},
    availableCount: ref(0),
    badgeTitle: ref(''),
  }),
}))
vi.mock('@/lib/tauri', () => ({
  isTauri: () => false,
  isAndroidShell: () => false,
  isPhone: () => false,
  isTv: () => false,
  tauriOnTrayNavigate: async () => () => {},
  tauriWindowFullscreen: async () => ({ supported: true, fullscreen: false }),
}))
vi.mock('@/api/client', () => ({
  ApiError: class ApiError extends Error {},
  api: {
    libraryRefresh: async () => ({}),
    windowFullscreen: async () => ({ supported: true }),
  },
}))

import App from '@/App.vue'

const mounted: Array<{ unmount: () => void }> = []

async function mountApp(start: string) {
  const router = createRouter({
    history: createWebHashHistory(),
    routes: [
      { path: '/', name: 'library', component: { template: '<div class="route-page">library</div>' } },
      {
        path: '/setup',
        name: 'setup',
        component: {
          props: { firstRun: Boolean },
          template: '<div class="setup-page" :data-first-run="String(firstRun)">setup</div>',
        },
      },
    ],
  })
  await router.push(start)
  await router.isReady()
  const wrapper = mount(App, {
    attachTo: document.body,
    global: {
      plugins: [router, [VueQueryPlugin, { queryClient: createQueryClient() }] as unknown as never],
      stubs: {
        UpdateAnnouncementModal: true, SearchBox: true, DownloadTray: true, ToastStack: true,
        PlayerBar: true, SearchModal: true, ConfirmDialog: true, GameActionMenu: true, SaveOwnerPrompt: true,
      },
    },
  })
  mounted.push(wrapper)
  return { wrapper, router }
}

const settle = async () => {
  for (let i = 0; i < 4; i += 1) await nextTick()
  await new Promise((resolve) => setTimeout(resolve, 0))
}

beforeEach(() => {
  state.status = ref({ version: '0.24.0', configured: false, update: { available: false }, lock: { enabled: false } })
  state.fatal = ref('')
  state.ready = ref(true)
  state.kioskCabinet = ref(false)
  state.config = ref({})
})

afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
})

describe('first-run window', () => {
  it('a machine with no server opens setup alone, without the app shell', async () => {
    const { wrapper, router } = await mountApp('/setup')
    await settle()
    expect(router.currentRoute.value.name).toBe('setup')
    expect(wrapper.find('.setup-page').attributes('data-first-run')).toBe('true')
    expect(wrapper.find('.app-frame').exists()).toBe(false)
  })

  it('a start anywhere else with no server is sent to the first-run window', async () => {
    const { wrapper, router } = await mountApp('/')
    await settle()
    expect(router.currentRoute.value.name).toBe('setup')
    expect(wrapper.find('.setup-page').attributes('data-first-run')).toBe('true')
    expect(wrapper.find('.app-frame').exists()).toBe(false)
  })

  it('leaving setup ends the first run: the library opens in the shell', async () => {
    const { wrapper, router } = await mountApp('/setup')
    await settle()
    state.status.value = { ...state.status.value, configured: true }
    await router.replace('/')
    await settle()
    expect(wrapper.find('.app-frame').exists()).toBe(true)
    expect(wrapper.find('.route-page').exists()).toBe(true)
  })

  it('a setup closed half way opens again, though its server is saved', async () => {
    state.status = ref({ version: '0.24.0', configured: true, update: { available: false }, lock: { enabled: false } })
    state.config.value = { setup: { machine: 'desktop', finished: false } }
    const { wrapper, router } = await mountApp('/')
    await settle()
    expect(router.currentRoute.value.name).toBe('setup')
    expect(wrapper.find('.setup-page').attributes('data-first-run')).toBe('true')
  })

  describe('started as a cabinet from the command line', () => {
    const cabinet = (hasPin: boolean, search: string) => {
      state.status = ref({ version: '0.24.0', configured: false, update: { available: false }, lock: { enabled: true, forced: true, authorized: false, has_pin: hasPin } })
      state.kioskCabinet = ref(true)
      const replace = vi.fn()
      vi.stubGlobal('location', { search, hash: '', pathname: '/setup', replace, reload: vi.fn() })
      return replace
    }
    afterEach(() => { vi.unstubAllGlobals() })

    it('is set up first when it has no PIN', async () => {
      const replace = cabinet(false, '?then=kiosk')
      const { wrapper } = await mountApp('/setup')
      await settle()
      expect(replace).not.toHaveBeenCalled()
      expect(wrapper.find('.setup-page').attributes('data-first-run')).toBe('true')
      expect(wrapper.find('.boot').classes()).toContain('done')
    })

    it('asks for its PIN before anything can be set up', async () => {
      const replace = cabinet(true, '?then=kiosk')
      await mountApp('/setup')
      await settle()
      expect(replace).toHaveBeenCalledWith('/kiosk')
    })
  })

  it('setup opened from a configured app is a page in the shell', async () => {
    state.status = ref({ version: '0.24.0', configured: true, update: { available: false }, lock: { enabled: false } })
    const { wrapper } = await mountApp('/setup')
    await settle()
    expect(wrapper.find('.app-frame').exists()).toBe(true)
    expect(wrapper.find('.setup-page').attributes('data-first-run')).toBe('false')
  })
})
