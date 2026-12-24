/**
 * #267: Big Picture is a route in the main bundle, not a second app.
 *
 * The route record is lazy and points at BigPictureView, the view lands on the
 * installed wall with the ring on the first tile, Enter plays the focused game,
 * `1` opens its menu, Escape returns to the library, each state says what it is,
 * and App.vue draws the route without the shell.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { computed, nextTick, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createRouter, createWebHashHistory, routerKey } from 'vue-router'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'

const state = vi.hoisted(() => ({
  installs: null as unknown as { value: Array<Record<string, unknown>> },
  status: null as unknown as { value: Record<string, unknown> | null },
  fatal: null as unknown as { value: string },
  push: [] as string[][],
  pending: false,
  error: null as Error | null,
  refetch: vi.fn(),
  play: vi.fn(),
  busy: null as unknown as { value: number },
  playError: null as unknown as { value: { romId: number; message: string } | null },
  updatePrompt: null as unknown as { value: { romId: number; pending: Record<string, unknown> } | null },
  detail: {} as Record<number, Record<string, unknown>>,
}))

vi.mock('@/composables/queries', () => ({
  useInstallsQuery: () => ({
    installs: state.installs,
    isPending: ref(state.pending),
    isError: ref(Boolean(state.error)),
    error: ref(state.error),
    refetch: state.refetch,
  }),
  useRomQuery: (id: () => number) => ({ rom: computed(() => state.detail[id()] ?? null) }),
}))
vi.mock('@/components/game/GameHeroStats.vue', () => ({ default: { template: '<i class="stats-stub" />' } }))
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
  useRomActions: () => ({
    playError: state.playError,
    updatePrompt: state.updatePrompt,
    playRom: state.play,
    isBusy: (id: number) => state.busy.value === id,
    installRom: async () => {},
  }),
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
import { useGameMenu } from '@/composables/useGameMenu'
import { padInOverlay } from '@/lib/overlayPad'

const mounted: Array<{ unmount: () => void }> = []

function installs(rows: Array<Record<string, unknown>>): void {
  state.installs = ref(rows)
  state.status = ref({ version: '0.25.0', previous_version: '0.25.0', configured: true, update: { available: false }, lock: { enabled: false }, controller: { profile: 'xbox' } })
  state.fatal = ref('')
  state.push.length = 0
  state.pending = false
  state.error = null
  state.detail = {}
  state.busy = ref(0)
  state.playError = ref(null)
  state.updatePrompt = ref(null)
  state.refetch.mockReset()
  state.play.mockReset()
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
  useGameMenu().close()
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

  it('names each tile with its platform for assistive tech, from the install record (#267)', async () => {
    installs([
      { rom_id: 1, name: 'Chrono Trigger', platform: 'snes', platform_name: 'Super Nintendo', cover: true },
      { rom_id: 2, name: 'Zelda', platform: 'snes', cover: true },
    ])
    const wrapper = mountView()
    await nextTick()
    const tiles = wrapper.findAll('.bp-tile')
    expect(tiles[0]?.attributes('aria-label')).toBe('Chrono Trigger, Super Nintendo')
    // No platform name in the record: the game name alone, never "undefined".
    expect(tiles[1]?.attributes('aria-label')).toBe('Zelda')
    // The facts trail focus by 250 ms, so no tile points a description at them.
    expect(wrapper.find('.bp-tile').attributes('aria-describedby')).toBeUndefined()
  })

  it('plays the focused game on Enter and returns to the library on Escape', async () => {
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
    expect(state.play).toHaveBeenCalledExactlyOnceWith(2, { allowOutdated: false })
    expect(state.push).toEqual([])
    key('Escape')
    expect(state.push).toEqual([['/']])
  })

  it('says so instead of drawing an empty wall', async () => {
    installs([])
    const wrapper = mountView()
    await nextTick()
    expect(wrapper.find('.bp-tile').exists()).toBe(false)
    expect(wrapper.text()).toContain('No games installed yet')
    expect(wrapper.find('.bp-hints').text()).not.toContain('play')
    // A controller has somewhere to go from here.
    key('Enter')
    expect(state.push).toEqual([['/']])
  })

  it('does not call a list that is loading, or that failed, empty', async () => {
    installs([])
    state.pending = true
    const loading = mountView()
    await nextTick()
    expect(loading.find('[role="status"]').text()).toContain('Reading your installed games')
    expect(loading.text()).not.toContain('No games installed')
    mounted.pop()?.unmount()

    installs([])
    state.error = new Error('boom')
    const failed = mountView()
    await nextTick()
    expect(failed.text()).toContain("Your installed games didn't load")
    expect(failed.text()).not.toContain('No games installed')
    expect((document.activeElement as HTMLElement).textContent).toBe('Try again')
    key('Enter')
    expect(state.refetch).toHaveBeenCalledTimes(1)
  })

  it('tells the game under the ring in full, and never the last one it read', async () => {
    vi.useFakeTimers()
    try {
      state.detail = { 1: { id: 1, summary: 'Time travel.', release_year: '1995', platform_name: 'Super Nintendo', genres: ['RPG'] } }
      const wrapper = mountView()
      await vi.advanceTimersByTimeAsync(300)
      const hero = wrapper.find('.bp-hero')
      expect(hero.find('h2').text()).toBe('Chrono Trigger')
      expect(hero.text()).toContain('Time travel.')
      expect(hero.find('.bp-hero-facts').text()).toBe('1995 · RPG')
      wrapper.findAll<HTMLElement>('.bp-tile')[1]!.element.focus()
      await nextTick()
      // The name follows the ring at once; the old summary does not stay with it.
      expect(hero.find('h2').text()).toBe('Zelda')
      expect(hero.text()).not.toContain('Time travel.')
    } finally {
      vi.useRealTimers()
    }
  })

  it('starts one game at a time and says why one did not start', async () => {
    const wrapper = mountView()
    await nextTick()
    state.busy.value = 1
    await nextTick()
    expect(wrapper.find('.bp-hero').text()).toContain('Starting')
    key('Enter')
    expect(state.play).not.toHaveBeenCalled()
    state.busy.value = 0
    state.playError.value = { romId: 1, message: 'RetroArch has no core for this game.' }
    await nextTick()
    expect(wrapper.find('[role="alert"]').text()).toContain('RetroArch has no core for this game.')
  })

  it('offers to play on when an emulator update holds the game back', async () => {
    const wrapper = mountView()
    await nextTick()
    state.updatePrompt.value = { romId: 1, pending: { name: 'RetroArch', latest_version: '1.20' } }
    await nextTick()
    expect(wrapper.find('[role="alert"]').text()).toContain("RetroArch can be updated to 1.20, so the game didn't start.")
    const button = wrapper.find<HTMLElement>('[role="alert"] button')
    button.element.focus()
    key('Enter')
    expect(state.play).toHaveBeenCalledExactlyOnceWith(1, { allowOutdated: true })
    await flushPromises()
    // The button is gone with its message; the ring is back on the game.
    expect((document.activeElement as HTMLElement).dataset.romId).toBe('1')
  })

  it("opens the game's menu on 1 and leaves the keys to it while it is open", async () => {
    mountView()
    await nextTick()
    key('1')
    expect(useGameMenu().target.value?.rom.id).toBe(1)
    const overlay = document.createElement('div')
    overlay.className = 'game-menu'
    document.body.append(overlay)
    key('Enter')
    key('Backspace')
    expect(state.play).not.toHaveBeenCalled()
    expect(state.push).toEqual([])
  })
})

describe('a controller inside a menu', () => {
  it('steps through the items, presses one, and closes on B', () => {
    expect(padInOverlay('a')).toBe(false)
    document.body.innerHTML = '<div class="game-menu"><button>One</button><button disabled>Off</button><button>Two</button></div>'
    const [one, , two] = Array.from(document.querySelectorAll('button'))
    const clicked = vi.fn()
    const closed = vi.fn()
    two!.addEventListener('click', clicked)
    document.addEventListener('keydown', closed, { once: true })
    one!.focus()
    expect(padInOverlay('down')).toBe(true)
    expect(document.activeElement).toBe(two)
    padInOverlay('a')
    expect(clicked).toHaveBeenCalledTimes(1)
    padInOverlay('down')
    expect(document.activeElement).toBe(one)
    padInOverlay('up')
    expect(document.activeElement).toBe(two)
    padInOverlay('b-release')
    expect((closed.mock.calls[0]![0] as KeyboardEvent).key).toBe('Escape')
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
          GameActionMenu: true, SaveOwnerPrompt: true,
          WhatsNewModal: true,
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
