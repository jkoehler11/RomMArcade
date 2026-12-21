/**
 * #267: Big Picture is a route in the main bundle, not a second app.
 *
 * First slice rows: the route record is lazy and points at BigPictureView, the
 * view lands on the installed wall with the ring on the first tile, Enter opens
 * the focused game, Escape returns to the library, and App.vue draws the route
 * without the shell.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { createRouter, createWebHashHistory, routerKey } from 'vue-router'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'

const state = vi.hoisted(() => ({
  installs: null as unknown as { value: Array<Record<string, unknown>> },
  status: null as unknown as { value: Record<string, unknown> | null },
  fatal: null as unknown as { value: string },
  push: [] as string[][],
}))

vi.mock('@/composables/queries', () => ({ useInstallsQuery: () => ({ installs: state.installs }) }))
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
vi.mock('@/composables/useUploads', () => ({ useUploadsStore: () => ({ items: ref([]) }) }))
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
  api: { libraryRefresh: async () => ({}), windowFullscreen: async () => ({ supported: true }) },
}))

import { router } from '@/router'
import BigPictureView from '@/views/BigPictureView.vue'
import App from '@/App.vue'

const mounted: Array<{ unmount: () => void }> = []

function installs(rows: Array<Record<string, unknown>>): void {
  state.installs = ref(rows)
  state.status = ref({ version: '0.25.0', previous_version: '0.25.0', configured: true, update: { available: false }, lock: { enabled: false }, controller: { profile: 'xbox' } })
  state.fatal = ref('')
  state.push.length = 0
}

function mountView() {
  // `useRouter()` is `inject(routerKey)`: a recording router goes in through
  // the real key so the module itself is not mocked (RouterView uses it).
  const recorder = { push: (to: string) => { state.push.push([to]); return Promise.resolve() } }
  const wrapper = mount(BigPictureView, {
    attachTo: document.body,
    global: { provide: { [routerKey as symbol]: recorder } },
  })
  mounted.push(wrapper)
  return wrapper
}

function key(name: string): KeyboardEvent {
  const event = new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true })
  document.dispatchEvent(event)
  return event
}

afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
  document.body.innerHTML = ''
  localStorage.clear()
})

describe('the /bigpicture route', () => {
  it('is a named route behind a lazy import of BigPictureView', async () => {
    const record = router.getRoutes().find((entry) => entry.name === 'bigpicture')
    expect(record).toBeTruthy()
    expect(record?.path).toBe('/bigpicture')
    // A lazy record: the component is the loader, not an eagerly imported SFC.
    const loader = record?.components?.default
    expect(typeof loader).toBe('function')
    const loaded = await (loader as () => Promise<{ default: { __name?: string } }>)()
    expect(loaded.default).toBe(BigPictureView)
    expect(loaded.default.__name).toBe('BigPictureView')
  })
})

describe('BigPictureView', () => {
  beforeEach(() => {
    installs([
      { rom_id: 2, name: 'Zelda', platform: 'snes', cover: true },
      { rom_id: 1, name: 'Chrono Trigger', platform: 'snes', cover: true },
    ])
  })

  it('draws the installed wall sorted by name and puts the ring on the first tile', async () => {
    const wrapper = mountView()
    await nextTick()
    const tiles = wrapper.findAll('[data-focus-item]')
    expect(tiles.map((tile) => tile.attributes('data-rom-id'))).toEqual(['1', '2'])
    expect(tiles[0]?.text()).toContain('Chrono Trigger')
    expect(document.activeElement).toBe(tiles[0]?.element)
    expect(wrapper.find('.bp-count').text()).toContain('2 installed')
  })

  it('opens the focused game on Enter and returns to the library on Escape', async () => {
    mountView()
    await nextTick()
    // happy-dom has no layout: hand the two tiles their boxes so the ring has
    // geometry to move across, the same way the focus-grid spec does.
    const tiles = Array.from(document.querySelectorAll<HTMLElement>('[data-focus-item]'))
    tiles.forEach((element, index) => {
      const left = index * 120
      element.getBoundingClientRect = () => ({
        left, top: 0, width: 100, height: 140, right: left + 100, bottom: 140, x: left, y: 0, toJSON: () => ({}),
      }) as DOMRect
    })
    // The ring starts on Chrono Trigger; move right to Zelda.
    key('ArrowRight')
    expect((document.activeElement as HTMLElement).dataset.romId).toBe('2')
    key('Enter')
    expect(state.push).toEqual([['/game/2']])
    key('Escape')
    expect(state.push).toEqual([['/game/2'], ['/']])
  })

  it('says so instead of drawing an empty wall', async () => {
    installs([])
    const wrapper = mountView()
    await nextTick()
    expect(wrapper.findAll('[data-focus-item]').length).toBe(0)
    expect(wrapper.text()).toContain('No games installed yet')
  })
})

describe('App.vue on /bigpicture', () => {
  it('draws the route without the shell, and still draws the shell on /', async () => {
    installs([])
    const routes = [
      { path: '/', name: 'home', component: { template: '<div class="home-stub">home</div>' } },
      { path: '/bigpicture', name: 'bigpicture', component: { template: '<div class="bp-stub">big picture</div>' } },
    ]
    const vueRouter = createRouter({ history: createWebHashHistory(), routes })
    await vueRouter.push('/bigpicture')
    await vueRouter.isReady()
    const wrapper = mount(App, {
      attachTo: document.body,
      global: {
        plugins: [vueRouter, [VueQueryPlugin, { queryClient: createQueryClient() }] as unknown as never],
        stubs: {
          UpdateAnnouncementModal: true,
          SearchBox: true,
          DownloadTray: true,
          ToastStack: true,
          PlayerBar: true,
          SearchModal: true,
          ConfirmDialog: true,
          GameActionMenu: true,
          WhatsNewCard: true,
        },
      },
    })
    mounted.push(wrapper)
    await nextTick()
    expect(wrapper.find('.bp-stub').exists()).toBe(true)
    expect(wrapper.find('.sidebar').exists()).toBe(false)

    await vueRouter.push('/')
    await nextTick()
    expect(wrapper.find('.home-stub').exists()).toBe(true)
    expect(wrapper.find('.sidebar').exists()).toBe(true)
  })
})
