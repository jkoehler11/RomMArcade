/**
 * #335: the page must render on every launch, not only on the one that draws a
 * changelog card or an update banner.
 *
 * 0.20.6 and 0.20.7 put `WhatsNewCard` between the fatal `EmptyState` and the
 * `RouterView`, so the router took the card's `v-else`: with nothing to
 * announce — the normal state of every launch after the first — the card
 * rendered a comment and took the whole page with it.  The sidebar painted, the
 * view stayed empty, and `/api/roms` was never requested.
 *
 * These rows assert the rendered route node inside `.view`, not the card's own
 * flag: the card was behaving the whole time, the page was missing.  A test on
 * the flag passes on the broken tree.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { mount } from '@vue/test-utils'
import { createRouter, createWebHashHistory } from 'vue-router'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'

// The status payload is the input under test, so it is the one thing not
// mocked away: every mount reads it, and its `previous_version` decides whether
// the changelog card draws.
const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
  fatal: null as unknown as { value: string },
}))

// AppShell reads `server` and `windowPreview`; App reads `ready`, `fatal`,
// `kioskCabinet`, `configured` and `update.available`.  Stub every field the
// mount touches, not the ones the assertion mentions.
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: state.status,
    config: ref({}),
    server: ref({ reachable: true, name: 'Mock RomM', cause: 'ok' }),
    ready: ref(true),
    fatal: state.fatal,
    kioskCabinet: ref(false),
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
vi.mock('@/composables/useUpdates', () => ({
  useUpdatesStore: () => ({
    classes: ref({}),
    check: async () => {},
    loadEmulatorUpdates: async () => {},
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

/**
 * The real `AppShell` and the real `RouterView`: `.view` and the route's node
 * are the subject, so neither may be stubbed.  Everything else in the frame is
 * noise for this question and is stubbed to keep the mount cheap.
 */
async function mountApp() {
  const router = createRouter({
    history: createWebHashHistory(),
    routes: [{ path: '/', name: 'library', component: { template: '<div class="route-page">library</div>' } }],
  })
  // The first navigation resolves asynchronously; a `RouterView` mounted before
  // it settles renders nothing, which would make every row here pass for the
  // wrong reason on a fixed tree and fail for the wrong one on the broken tree.
  await router.push('/')
  await router.isReady()
  return mount(App, {
    global: {
      plugins: [router, [VueQueryPlugin, { queryClient: createQueryClient() }] as unknown as never],
      stubs: {
        UpdatePill: true,
        ServerPill: true,
        SearchBox: true,
        DownloadTray: true,
        ToastStack: true,
        UpdatesDialog: true,
        PlayerBar: true,
        SearchModal: true,
        ConfirmDialog: true,
      },
    },
  })
}

function baseStatus(overrides: Record<string, unknown> = {}) {
  return {
    version: '0.20.8',
    previous_version: '0.20.8',
    configured: true,
    update: { available: false },
    lock: { enabled: false },
    ...overrides,
  }
}

beforeEach(() => {
  state.status = ref(baseStatus())
  state.fatal = ref('')
})

describe('the page renders whatever else the launch draws', () => {
  it('renders the route on a repeat launch of the same version', async () => {
    // The failing state of 0.20.6/0.20.7: same version as last launch, no
    // update, so the card has nothing to say.
    const wrapper = await mountApp()
    await wrapper.vm.$nextTick()
    await wrapper.vm.$nextTick()

    expect(wrapper.get('.view').find('.route-page').exists()).toBe(true)
    expect(wrapper.find('.whats-new').exists()).toBe(false)
  })

  it('renders the route when an update is available', async () => {
    state.status = ref(baseStatus({ update: { available: true, version: '0.21.0' } }))
    const wrapper = await mountApp()
    await wrapper.vm.$nextTick()
    await wrapper.vm.$nextTick()

    expect(wrapper.get('.view').find('.route-page').exists()).toBe(true)
  })

  it('renders the route underneath the changelog card on a version crossing', async () => {
    // The fix must not trade one blank page for another: the card adds itself
    // over a page that is already there.
    state.status = ref(baseStatus({ version: '0.20.6', previous_version: '0.20.5' }))
    const wrapper = await mountApp()
    await wrapper.vm.$nextTick()
    await wrapper.vm.$nextTick()

    expect(wrapper.get('.view').find('.whats-new').exists()).toBe(true)
    expect(wrapper.get('.view').find('.route-page').exists()).toBe(true)
  })

  it('renders the route when the service is not answering', async () => {
    // `fatal` used to be chained to the page the same way; an apology drawn
    // over the view must not be the only thing in it.
    state.status = ref(baseStatus({ version: '', previous_version: '' }))
    state.fatal = ref('The RomMArcade service is not answering.')
    const wrapper = await mountApp()
    await wrapper.vm.$nextTick()
    await wrapper.vm.$nextTick()

    expect(wrapper.get('.view').text()).toContain("RomMArcade can't start")
    expect(wrapper.get('.view').find('.route-page').exists()).toBe(true)
  })
})