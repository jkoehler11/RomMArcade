/**
 * #462 rows 5-7: the cabinet owns the locked state.  `kioskCabinet` flips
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
}))

// Every field App and AppShell read on mount, and no more.
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: state.status,
    config: ref({}),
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
vi.mock('@/api/client', () => ({
  ApiError: class ApiError extends Error {},
  api: {
    libraryRefresh: async () => ({}),
    windowFullscreen: async () => ({ supported: true }),
  },
}))

import App from '@/App.vue'

const mounted: Array<{ unmount: () => void }> = []

async function mountApp() {
  const router = createRouter({
    history: createWebHashHistory(),
    routes: [{ path: '/', name: 'library', component: { template: '<div class="route-page">library</div>' } }],
  })
  await router.push('/')
  await router.isReady()
  const wrapper = mount(App, {
    attachTo: document.body,
    global: {
      plugins: [router, [VueQueryPlugin, { queryClient: createQueryClient() }] as unknown as never],
      stubs: {
        UpdateAnnouncementModal: true,
        SearchBox: true,
        DownloadTray: true,
        ToastStack: true,
        PlayerBar: true,
        SearchModal: true,
        ConfirmDialog: true,
        GameActionMenu: true, SaveOwnerPrompt: true,
      },
    },
  })
  mounted.push(wrapper)
  return wrapper
}

function statusPayload(authorized: boolean) {
  return {
    version: '0.21.16',
    previous_version: '0.21.16',
    configured: true,
    update: { available: false },
    lock: { enabled: true, authorized },
  }
}

beforeEach(() => {
  state.status = ref(statusPayload(true))
  state.fatal = ref('')
  state.ready = ref(true)
  state.kioskCabinet = ref(false)
})

afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
})

describe('locked shell swap', () => {
  it('keeps the overlay done and the shell visible when kioskCabinet flips mid-session, and leaves for /kiosk', async () => {
    const replaced: string[] = []
    const spy = vi.spyOn(window.location, 'replace').mockImplementation(((url: string) => {
      replaced.push(url)
    }) as never)
    try {
      const wrapper = await mountApp()
      await nextTick()
      expect(wrapper.find('.boot').classes()).toContain('done')
      expect(wrapper.find('.app-frame').exists()).toBe(true)

      // A lowering save's refreshStatus / an expired operator window: the
      // store recomputes `kioskCabinet = enabled && !authorized`.
      state.status.value = statusPayload(false)
      state.kioskCabinet.value = true
      await nextTick()
      await nextTick()

      // The overlay stayed done: it is not re-shown over the shell that was
      // mid-session, and the app leaves for the cabinet entry.
      expect(wrapper.find('.boot').classes()).toContain('done')
      expect(replaced).toEqual(['/kiosk'])
    } finally {
      spy.mockRestore()
    }
  })

  it('keeps the overlay up on a cold boot into a locked cabinet until the shelf redirect', async () => {
    const replaced: string[] = []
    const spy = vi.spyOn(window.location, 'replace').mockImplementation(((url: string) => {
      replaced.push(url)
    }) as never)
    try {
      state.status = ref(statusPayload(false))
      state.kioskCabinet = ref(true)
      const wrapper = await mountApp()
      await nextTick()
      await nextTick()
      // The redirect ran, and the desktop shell never painted ahead of it.
      expect(replaced).toEqual(['/kiosk'])
      expect(wrapper.find('.boot').classes()).not.toContain('done')
      expect(wrapper.find('.app-frame').exists()).toBe(false)
    } finally {
      spy.mockRestore()
    }
  })

  it('does not leave for /kiosk while the cabinet is unlocked', async () => {
    const replaced: string[] = []
    const spy = vi.spyOn(window.location, 'replace').mockImplementation(((url: string) => {
      replaced.push(url)
    }) as never)
    try {
      await mountApp()
      await nextTick()
      await nextTick()
      expect(replaced).toEqual([])
    } finally {
      spy.mockRestore()
    }
  })
})
