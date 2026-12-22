/**
 * #267: Big Picture is a route in the main bundle, not a second app.
 *
 * Rows: the route record is lazy and points at BigPictureView, the view lands
 * on the installed wall with the ring on the first tile, Enter opens the
 * focused game, Escape returns to the library, and App.vue draws the route
 * without the shell.  The hero band and detail line follow the focused tile
 * (focus change, not activation), and the wall's loading / error+retry / empty
 * / populated states each draw what @ux's empty-state spec asks for.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { createRouter, createWebHashHistory, routerKey } from 'vue-router'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'

const state = vi.hoisted(() => ({
  installs: null as unknown as { value: Array<Record<string, unknown>> },
  history: null as unknown as { value: Array<Record<string, unknown>> },
  platforms: null as unknown as { value: Array<Record<string, unknown>> },
  pending: null as unknown as { value: boolean },
  error: null as unknown as { value: boolean },
  fetching: null as unknown as { value: boolean },
  refetches: 0,
  status: null as unknown as { value: Record<string, unknown> | null },
  fatal: null as unknown as { value: string },
  push: [] as string[][],
}))

vi.mock('@/composables/queries', () => ({
  useInstallsQuery: () => ({
    installs: state.installs,
    history: state.history,
    isPending: state.pending,
    isError: state.error,
    isFetching: state.fetching,
    refetch: () => { state.refetches += 1 },
  }),
  usePlatformsQuery: () => ({ platforms: state.platforms }),
}))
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

interface Seed {
  installs: Array<Record<string, unknown>>
  history?: Array<Record<string, unknown>>
  platforms?: Array<Record<string, unknown>>
  pending?: boolean
  error?: boolean
  fetching?: boolean
}

function seed(options: Seed): void {
  state.installs = ref(options.installs)
  state.history = ref(options.history ?? [])
  state.platforms = ref(options.platforms ?? [])
  state.pending = ref(options.pending ?? false)
  state.error = ref(options.error ?? false)
  state.fetching = ref(options.fetching ?? false)
  state.refetches = 0
  state.status = ref({ version: '0.25.1', previous_version: '0.25.1', configured: true, update: { available: false }, lock: { enabled: false }, controller: { profile: 'keyboard' } })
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

/** happy-dom has no layout: hand the tiles boxes so the ring can move. */
function layOutTiles(): void {
  const tiles = Array.from(document.querySelectorAll<HTMLElement>('[data-focus-item]'))
  tiles.forEach((element, index) => {
    const left = index * 120
    element.getBoundingClientRect = () => ({
      left, top: 0, width: 100, height: 140, right: left + 100, bottom: 140, x: left, y: 0, toJSON: () => ({}),
    }) as DOMRect
  })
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
    seed({
      installs: [
        { rom_id: 2, name: 'Zelda', platform: 'snes', cover: true },
        { rom_id: 1, name: 'Chrono Trigger', platform: 'snes', cover: true },
      ],
    })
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
    layOutTiles()
    // The ring starts on Chrono Trigger; move right to Zelda.
    key('ArrowRight')
    expect((document.activeElement as HTMLElement).dataset.romId).toBe('2')
    key('Enter')
    expect(state.push).toEqual([['/game/2']])
    key('Escape')
    expect(state.push).toEqual([['/game/2'], ['/']])
  })

  it('says so instead of drawing an empty wall', async () => {
    seed({ installs: [] })
    const wrapper = mountView()
    await nextTick()
    expect(wrapper.findAll('[data-focus-item]').length).toBe(0)
    expect(wrapper.text()).toContain('No games installed yet')
  })
})

describe('the Big Picture hero and detail bands (#267)', () => {
  const hoursAgo = (hours: number): string => new Date(Date.now() - hours * 3600_000).toISOString()

  beforeEach(() => {
    seed({
      installs: [
        {
          rom_id: 1,
          name: 'Chrono Trigger',
          platform: 'snes',
          cover: true,
          size: 1288490188,
          genres: ['RPG', 'Adventure', 'Fantasy', 'Time Travel'],
          installed_at: '2026-12-03T10:00:00.000Z',
        },
        {
          rom_id: 2,
          name: 'Zelda',
          platform: 'snes',
          cover: 'snes/zelda.png',
          size: 1048576,
          genres: ['Action'],
          installed_at: '2026-12-04T10:00:00.000Z',
        },
      ],
      history: [{ rom_id: 1, played_at: hoursAgo(2), playtime: 12000 }],
      platforms: [{ slug: 'snes', fs_slug: 'snes', name: 'SNES', display_name: 'Super Nintendo Entertainment System' }],
    })
  })

  it('reads out the focused game and updates on focus move, not activation', async () => {
    const wrapper = mountView()
    await nextTick()
    expect(wrapper.find('.bp-hero-name').text()).toBe('Chrono Trigger')
    expect(wrapper.find('.bp-hero-meta').text()).toBe('Super Nintendo Entertainment System · RPG, Adventure, Fantasy +1 · 1.2 GB')
    const detail = wrapper.find('#bp-detail').text()
    expect(detail).toContain('Last played 2h ago · 3h 20m · Installed ')
    expect(detail).toMatch(/Installed [A-Z][a-z]{2} 2026$/)
    // cover: true is a flag, not an image path: flat panel, no img, no scrim.
    expect(wrapper.find('.bp-hero-art').exists()).toBe(false)
    expect(wrapper.find('.bp-hero-scrim').exists()).toBe(false)
    // Readouts: the tiles point aria-describedby at the detail line; the
    // hero and detail are not live regions (they would re-announce each move).
    for (const tile of wrapper.findAll('[data-focus-item]')) {
      expect(tile.attributes('aria-describedby')).toBe('bp-detail')
    }
    expect(wrapper.find('.bp-hero').attributes('aria-live')).toBeUndefined()
    expect(wrapper.find('#bp-detail').attributes('aria-live')).toBeUndefined()
    expect(wrapper.find('.bp-hero').attributes('tabindex')).toBeUndefined()

    layOutTiles()
    key('ArrowRight')
    await nextTick()
    expect((document.activeElement as HTMLElement).dataset.romId).toBe('2')
    expect(state.push).toEqual([])
    expect(wrapper.find('.bp-hero-name').text()).toBe('Zelda')
    expect(wrapper.find('.bp-hero-meta').text()).toBe('Super Nintendo Entertainment System · Action · 1 MB')
    expect(wrapper.find('#bp-detail').text()).toContain('Not played yet · Installed ')
    const art = wrapper.find('.bp-hero-art')
    expect(art.exists()).toBe(true)
    expect(art.attributes('src')).toBe('/api/cover/2?size=large')
    expect(art.attributes('alt')).toBe('')
    expect(wrapper.find('.bp-hero-scrim').exists()).toBe(true)
  })

  it('falls back to a flat panel when the hero art fails to load', async () => {
    // Zelda (with a cover path) sorts after Chrono Trigger: focus it first.
    const wrapper = mountView()
    await nextTick()
    layOutTiles()
    key('ArrowRight')
    await nextTick()
    expect(wrapper.find('.bp-hero-art').exists()).toBe(true)
    await wrapper.find('.bp-hero-art').trigger('error')
    expect(wrapper.find('.bp-hero-art').exists()).toBe(false)
    expect(wrapper.find('.bp-hero-scrim').exists()).toBe(false)
    expect(wrapper.find('.bp-hero-name').text()).toBe('Zelda')
  })

  it('keeps the hero on the last focused game when focus is lost', async () => {
    const wrapper = mountView()
    await nextTick()
    layOutTiles()
    key('ArrowRight')
    await nextTick()
    ;(document.activeElement as HTMLElement).blur()
    await nextTick()
    expect(wrapper.find('.bp-hero-name').text()).toBe('Zelda')
    expect(wrapper.find('#bp-detail').exists()).toBe(true)
  })

  it('follows the ring across ten tiles without drifting out of sync', async () => {
    seed({
      installs: Array.from({ length: 10 }, (_, index) => ({
        rom_id: index + 1,
        name: `Game ${String(index + 1).padStart(2, '0')}`,
        platform: 'snes',
        cover: true,
      })),
    })
    const wrapper = mountView()
    await nextTick()
    layOutTiles()
    for (let step = 1; step < 10; step += 1) {
      key('ArrowRight')
      await nextTick()
      expect((document.activeElement as HTMLElement).dataset.romId).toBe(String(step + 1))
      expect(wrapper.find('.bp-hero-name').text()).toBe(`Game ${String(step + 1).padStart(2, '0')}`)
    }
    // The last tile has nothing to its right: the key is not eaten and the
    // readout stays on Game 10.
    expect(key('ArrowRight').defaultPrevented).toBe(false)
    expect(wrapper.find('.bp-hero-name').text()).toBe('Game 10')
  })
})

describe('the Big Picture wall states (#267)', () => {
  it('draws a status line while loading, with no hero and no input hints yet', async () => {
    seed({ installs: [], pending: true })
    const wrapper = mountView()
    await nextTick()
    const line = wrapper.find('.bp-empty')
    expect(line.attributes('role')).toBe('status')
    expect(line.text()).toBe('Reading installed games…')
    expect(wrapper.find('.bp-hero').exists()).toBe(false)
    expect(wrapper.find('.bp-hints').text()).toBe('')
  })

  it('names the failure, offers Try again, and keeps the back hint', async () => {
    seed({ installs: [], error: true })
    const wrapper = mountView()
    await nextTick()
    const alert = wrapper.find('.bp-error')
    expect(alert.attributes('role')).toBe('alert')
    expect(alert.text()).toContain("Couldn't read installed games.")
    expect(wrapper.find('.bp-hero').exists()).toBe(false)
    expect(wrapper.find('.bp-hints').text()).toContain('Esc')
    expect(wrapper.find('.bp-hints').text()).not.toContain('Arrows')
    expect(wrapper.find('.bp-hints').text()).not.toContain('Enter')
    await wrapper.find('.bp-retry').trigger('click')
    expect(state.refetches).toBe(1)
  })

  it('shows the empty-state line with only the back hint', async () => {
    seed({ installs: [] })
    const wrapper = mountView()
    await nextTick()
    expect(wrapper.find('.bp-empty').text()).toBe('No games installed yet. Go back to the library to install one.')
    expect(wrapper.find('.bp-hero').exists()).toBe(false)
    expect(wrapper.find('#bp-detail').exists()).toBe(false)
    expect(wrapper.find('.bp-hints').text()).toContain('Esc')
    expect(wrapper.find('.bp-hints').text()).not.toContain('Arrows')
    expect(wrapper.find('.bp-hints').text()).not.toContain('Enter')
  })
})

describe('App.vue on /bigpicture', () => {
  it('draws the route without the shell, and still draws the shell on /', async () => {
    seed({ installs: [] })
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
