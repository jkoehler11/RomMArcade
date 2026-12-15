/**
 * #46: the Jukebox told the person their library was empty while the request
 * that would have filled it was still open.  "Loading", "empty" and "failed"
 * are three different claims, so each gets its own test — and the loading one
 * asserts the *absence* of the empty sentence, which is the bug a skeleton-only
 * test would walk straight past.
 *
 * Every wait here is on observable state (`vi.waitFor` against the DOM or the
 * query client's fetch count), never on a fixed tick: a gate that goes green
 * only when the machine is warm teaches people to re-run until it does.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'

const apiMock = vi.hoisted(() => ({
  musicHome: vi.fn(),
  musicFacet: vi.fn(async () => ({ items: [], total: 0 })),
  musicTracks: vi.fn(async () => ({ items: [], total: 0 })),
  musicFavorites: vi.fn(async () => ({ items: [], total: 0 })),
  musicPlaylistTracks: vi.fn(async () => ({ items: [], total: 0 })),
  deleteSoundtrack: vi.fn(),
}))

vi.mock('@/api/client', () => ({ api: apiMock }))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))

import JukeboxView from '@/views/JukeboxView.vue'

const TIMEOUT = { timeout: 5000 }

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (error: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

let queryClient: QueryClient

function mountView() {
  queryClient = new QueryClient({
    // The app's own policy (src/api/queryClient.ts) is one retry; the delay is
    // what makes the tests slow, not the count.
    defaultOptions: { queries: { retry: 1, retryDelay: 0, staleTime: 0 } },
  })
  return mount(JukeboxView, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { TrackList: true, Dialog: true },
    },
  })
}

const EMPTY_HOME = { tracks: 0, duration: 0, games: [], games_total: 0, playlists: [] }

describe('JukeboxView states', () => {
  beforeEach(() => {
    apiMock.musicHome.mockReset()
  })

  it('makes no claim about the library while the request is open', async () => {
    const home = deferred<typeof EMPTY_HOME>()
    apiMock.musicHome.mockReturnValue(home.promise)

    const wrapper = mountView()
    await flushPromises()

    const loading = wrapper.find('[data-testid="jukebox-loading"]')
    // The claim first, the placeholder second: the bug was the sentence, and a
    // skeleton that renders beside it would fix nothing.
    expect(wrapper.text()).not.toContain('No game has a soundtrack yet')
    expect(wrapper.text()).not.toContain('No soundtrack yet')
    expect(loading.exists()).toBe(true)
    expect(loading.attributes('aria-busy')).toBe('true')
    expect(loading.findAll('.jukebox-card.is-skeleton').length).toBeGreaterThan(0)

    home.resolve(EMPTY_HOME)
    await vi.waitFor(() => expect(wrapper.find('[data-testid="jukebox-loading"]').exists()).toBe(false), TIMEOUT)
  })

  it('offers the empty state, with an action, only after an answer with zero soundtracks', async () => {
    apiMock.musicHome.mockResolvedValue(EMPTY_HOME)

    const wrapper = mountView()
    await vi.waitFor(() => expect(wrapper.find('[data-testid="jukebox-empty"]').exists()).toBe(true), TIMEOUT)

    const empty = wrapper.find('[data-testid="jukebox-empty"]')
    expect(empty.text()).toContain('No soundtrack yet')
    expect(empty.find('button').text()).toContain('Check again')
    expect(wrapper.find('[data-testid="jukebox-error"]').exists()).toBe(false)
  })

  it('stops asserting the library is empty while a refetch is open', async () => {
    // @ux's 6 s `/api/music` frame: the panel had an answer of zero, then a new
    // request opened, and the empty sentence stayed up as if it were still true.
    apiMock.musicHome.mockResolvedValueOnce(EMPTY_HOME)
    const wrapper = mountView()
    await vi.waitFor(() => expect(wrapper.text()).toMatch(/No (game has a )?soundtrack yet/), TIMEOUT)

    const again = deferred<typeof EMPTY_HOME>()
    apiMock.musicHome.mockReturnValueOnce(again.promise)
    // Same frame the Refresh button produces, reached through the cache so the
    // test does not depend on a slot the wrapper does not search.
    void queryClient.invalidateQueries({ queryKey: ['music'] })
    await vi.waitFor(() => expect(wrapper.find('[data-testid="jukebox-loading"]').exists()).toBe(true), TIMEOUT)

    expect(wrapper.text()).not.toMatch(/No (game has a )?soundtrack yet/)

    again.resolve(EMPTY_HOME)
    await vi.waitFor(() => expect(wrapper.text()).toMatch(/No (game has a )?soundtrack yet/), TIMEOUT)
  })

  it('spends one attempt per endpoint on a click, not a retry fan-out', async () => {
    // @ux measured four requests for one click on "Try again": this is where
    // that stops.  The first load may retry; a person who already re-asked
    // gets one attempt each.
    apiMock.musicHome.mockRejectedValue(new Error('backend is down'))
    const wrapper = mountView()
    await vi.waitFor(() => expect(wrapper.find('[data-testid="jukebox-error"]').exists()).toBe(true), TIMEOUT)

    const homeBefore = apiMock.musicHome.mock.calls.length
    const facetBefore = apiMock.musicFacet.mock.calls.length
    await wrapper.find('[data-testid="jukebox-error"] button').trigger('click')

    // Wait for the click's own fetch to start and finish — not for a tick.  A
    // retry would have run before `isFetching` returns to 0, so the count below
    // reads every attempt the click caused.
    await vi.waitFor(() => {
      expect(queryClient.isFetching()).toBe(0)
      expect(apiMock.musicHome.mock.calls.length).toBeGreaterThan(homeBefore)
    }, TIMEOUT)

    expect(apiMock.musicHome.mock.calls.length - homeBefore, 'home: one click, one attempt').toBe(1)
    expect(apiMock.musicFacet.mock.calls.length - facetBefore, 'facet: one click, one attempt').toBe(1)
  })

  it('keeps the initial-load retry, so a flaky server needs no click', async () => {
    apiMock.musicHome
      .mockRejectedValueOnce(new Error('one dropped request'))
      .mockResolvedValueOnce(EMPTY_HOME)

    const wrapper = mountView()
    await vi.waitFor(() => expect(wrapper.find('[data-testid="jukebox-empty"]').exists()).toBe(true), TIMEOUT)

    expect(apiMock.musicHome).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[data-testid="jukebox-error"]').exists()).toBe(false)
  })

  it('shows a failed read as its own frame, not as an empty library', async () => {
    apiMock.musicHome.mockRejectedValue(new Error('music index is being rebuilt'))

    const wrapper = mountView()
    await vi.waitFor(() => expect(wrapper.find('[data-testid="jukebox-error"]').exists()).toBe(true), TIMEOUT)

    const error = wrapper.find('[data-testid="jukebox-error"]')
    expect(error.text()).toContain('music index is being rebuilt')
    expect(error.find('button').text()).toContain('Try again')
    expect(wrapper.find('[data-testid="jukebox-empty"]').exists()).toBe(false)
  })

  it('treats a soft error payload the same as a failed request', async () => {
    apiMock.musicHome.mockResolvedValue({ ...EMPTY_HOME, error: 'No music library is configured for this server' })

    const wrapper = mountView()
    await vi.waitFor(() => expect(wrapper.find('[data-testid="jukebox-error"]').exists()).toBe(true), TIMEOUT)

    const error = wrapper.find('[data-testid="jukebox-error"]')
    expect(error.text()).toContain('No music library is configured')
    expect(wrapper.find('[data-testid="jukebox-empty"]').exists()).toBe(false)
  })
})
