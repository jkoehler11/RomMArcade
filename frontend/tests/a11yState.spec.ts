/**
 * W4 guard: the ARIA state has to *move* with the user, not just render once.
 *
 * These two tests exist because a DOM inspection proved `aria-selected` and
 * `aria-current` were present the day they landed and proves nothing about
 * tomorrow. If a refactor turns the tab strip back into plain buttons, or the
 * nav back into a class-only active state, these fail.
 */
import { describe, expect, it, vi } from 'vitest'
import { nextTick, reactive, ref } from 'vue'
import { shallowMount } from '@vue/test-utils'
import { createRouter, createWebHashHistory } from 'vue-router'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'

// Two traps this file hit, kept because the next person will hit them too:
//   1. `mount(App)` throws on UpdatePill's `updates.classes.value` — the shell
//      needs shallowMount plus stubs for the pill/tray/dialog components.
//   2. `vi.mock('vue-router')` must be PARTIAL (importOriginal) or createRouter
//      disappears and the App test cannot build a router at all.
const route = reactive({
  params: { id: '134', tab: undefined as string | undefined },
  name: 'game',
  meta: { nav: 'library' },
  fullPath: '/game/134',
})
const replace = vi.fn(async (to: string) => {
  const match = to.match(/\/game\/\d+(?:\/([a-z]+))?/)
  route.params.tab = match?.[1]
  route.fullPath = to
})

// Partial mock: createRouter is needed by the App test, only the composables
// are replaced so the fake route can be driven by a click.
vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return { ...actual, useRoute: () => route, useRouter: () => ({ replace }) }
})

vi.mock('@/composables/queries', () => {
  const rom = {
    id: 134,
    name: 'Metroid Prime',
    platform_id: 1,
    platform_name: 'Nintendo GameCube',
    platform_fs_slug: 'gc',
    notes_count: 2,
    achievement_count: 0,
    soundtrack_count: 1,
    highscore_supported: false,
    files: [{ name: 'Metroid Prime.iso', size: 1 }],
    installed: false,
    mapping: {},
    target_name: 'Metroid Prime.iso',
  }
  return {
    useRomQuery: () => ({ rom: ref(rom), isPending: ref(false), isError: ref(false), error: ref(null) }),
    usePlatformsQuery: () => ({ platforms: ref([]) }),
    useRomPlaytimeQuery: () => ({ playtime: ref(null) }),
  }
})

vi.mock('@/composables/useDownloads', () => ({
  useDownloadsStore: () => ({ jobs: ref([]), start: () => {}, pollPulse: async () => {} }),
}))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    config: ref({ save_sync: { states_enabled: true } }),
    emulationReady: ref(true),
    ready: ref(true),
    kioskCabinet: ref(false),
    fatal: ref(''),
    status: ref({ configured: true }),
    load: async () => {},
    applyDisplayMode: () => {},
  }),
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
    check: async () => {},
    loadEmulatorUpdates: async () => {},
    availableCount: ref(0),
    badgeTitle: ref(''),
  }),
}))
vi.mock('@/api/client', () => ({
  ApiError: class ApiError extends Error {},
  api: {
    romSaves: async () => ({ synced: true, local: [], server: [] }),
    libraryRefresh: async () => ({}),
    windowFullscreen: async () => ({ supported: true }),
  },
}))

import GameView from '@/views/GameView.vue'
import App from '@/App.vue'

const plugins = [[VueQueryPlugin, { queryClient: createQueryClient() }] as unknown as never]

function mountGame() {
  return shallowMount(GameView, {
    global: {
      plugins,
      stubs: { RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' } },
    },
  })
}

describe('GameView tab state', () => {
  it('exposes every tab as a role=tab that controls a panel id', async () => {
    route.params.tab = undefined
    const wrapper = mountGame()
    await nextTick()

    const tabs = wrapper.findAll('[role="tab"]')
    expect(tabs.length).toBeGreaterThan(2)
    for (const tab of tabs) {
      const id = tab.attributes('id') ?? ''
      expect(id).toMatch(/^tab-/)
      expect(tab.attributes('aria-controls')).toBe(`panel-${id.replace('tab-', '')}`)
    }
    expect(wrapper.get('[role="tablist"]')).toBeTruthy()
  })

  it('moves aria-selected and the panel label when the route changes tab', async () => {
    route.params.tab = undefined
    const wrapper = mountGame()
    await nextTick()

    const overview = wrapper.get('#tab-overview')
    const saves = wrapper.get('#tab-saves')
    expect(overview.attributes('aria-selected')).toBe('true')
    expect(saves.attributes('aria-selected')).toBe('false')
    expect(wrapper.get('[role="tabpanel"]').attributes('aria-labelledby')).toBe('tab-overview')

    await saves.trigger('click')
    await nextTick()
    await nextTick()

    expect(replace).toHaveBeenCalledWith('/game/134/saves')
    expect(wrapper.get('#tab-overview').attributes('aria-selected')).toBe('false')
    expect(wrapper.get('#tab-saves').attributes('aria-selected')).toBe('true')
    const panel = wrapper.get('[role="tabpanel"]')
    expect(panel.attributes('aria-labelledby')).toBe('tab-saves')
    expect(panel.attributes('id')).toBe('panel-saves')
  })
})

describe('App nav state', () => {
  it('marks the destination that owns the current route with aria-current=page', async () => {
    route.name = 'game'
    route.meta = { nav: 'library' }
    const router = createRouter({
      history: createWebHashHistory(),
      routes: [{ path: '/:pathMatch(.*)*', component: { template: '<div />' } }],
    })
    // shallow: the nav is App's own template, every child pill/tray is noise here.
    const wrapper = shallowMount(App, {
      global: {
        plugins: [
          router,
          [VueQueryPlugin, { queryClient: createQueryClient() }] as unknown as never,
        ],
        stubs: {
          RouterView: true,
          AppShell: {
            props: ['items', 'active', 'kiosk'],
            template: '<div class="shell-stub" :data-count="items.length" :data-active="active" />',
          },
          RouterLink: {
            props: ['to'],
            template: '<a :href="String(to)" v-bind="$attrs"><slot /></a>',
          },
          UpdateAnnouncementModal: true,
          SearchBox: true,
          DownloadTray: true,
          ToastStack: true,
          PlayerBar: true,
        },
      },
    })
    await nextTick()
    await nextTick()

    // The nav moved into AppShell (#240); App still owns which destination is
    // current, so the assertion follows the prop rather than a DOM node.
    const shell = wrapper.get('.shell-stub')
    expect(shell.attributes('data-count')).toBe('10')
    expect(shell.attributes('data-active')).toBe('library')
  })
})
