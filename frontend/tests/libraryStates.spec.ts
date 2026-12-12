/**
 * #75: the Library page had no error state, so a failed `/api/platforms` read
 * rendered "This library is empty" — a fact the app never established.  Three
 * branches: error with nothing to show, error with rows still useful, and the
 * true-empty case, which must stay byte-identical.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount, RouterLinkStub } from '@vue/test-utils'

const qs = vi.hoisted(() => ({
  platforms: null as unknown as Record<string, unknown>,
  installs: null as unknown as Record<string, unknown>,
  roms: null as unknown as Record<string, unknown>,
  shelves: null as unknown as Record<string, unknown>,
}))

vi.mock('@/composables/queries', () => ({
  usePlatformsQuery: () => qs.platforms,
  useInstallsQuery: () => qs.installs,
  useRomListQuery: () => qs.roms,
  useGenreShelvesQuery: () => qs.shelves,
}))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ emulationReady: ref(true), status: ref(null) }),
}))
vi.mock('@/composables/useDownloads', () => ({
  useDownloadsStore: () => ({ jobs: ref([]) }),
}))

import LibraryView from '@/views/LibraryView.vue'

/** Every shape the view reads, from one query object. */
function makeQuery(
  rows: Record<string, unknown>[] = [],
  { error = null as Error | null, pending = false } = {},
) {
  return {
    isPending: ref(pending),
    isError: ref(Boolean(error)),
    error: ref(error),
    refetch: vi.fn(),
    platforms: ref(rows),
    roms: ref(rows),
    installs: ref(rows),
    history: ref([]),
    total: ref(rows.length),
    rows: ref(rows),
    basis: ref('library'),
    played: ref(0),
    params: ref({}),
    isLoading: ref(pending),
    isSuccess: ref(!error && !pending),
    stale: ref(false),
  }
}

function mountView() {
  return mount(LibraryView, {
    global: {
      stubs: {
        HeroBanner: true,
        PlatformCard: true,
        GameCard: true,
        PageSkeleton: true,
        RouterLink: RouterLinkStub,
      },
    },
  })
}

describe('Library read states', () => {
  beforeEach(() => {
    qs.platforms = makeQuery()
    qs.installs = makeQuery()
    qs.roms = makeQuery()
    qs.shelves = makeQuery()
  })

  it('does not claim an empty library when the platform read failed', async () => {
    qs.platforms = makeQuery([], { error: new Error('the RomM server at http://nas:7676 timed out.') })

    const wrapper = mountView()

    expect(wrapper.find('.empty').text()).toContain("Your library didn't load")
    expect(wrapper.text()).not.toContain('This library is empty')
    expect(wrapper.text()).not.toContain('NO GAMES YET')
    const body = wrapper.get('.empty p')
    expect(body.text()).toContain('The library could not be read.')
    expect(body.attributes('role')).toBe('status')
    // The server's own words are one click down, not the sentence.
    expect(wrapper.get('details .raw').text()).toContain('GET /api/platforms · the RomM server at http://nas:7676 timed out.')

    await wrapper.get('.empty button.btn').trigger('click')
    expect(qs.platforms.refetch).toHaveBeenCalledTimes(1)
    expect(qs.installs.refetch).not.toHaveBeenCalled()
    expect(qs.roms.refetch).not.toHaveBeenCalled()
  })

  it('keeps the rows and names the missing one when only the newest games failed', () => {
    qs.platforms = makeQuery([
      { id: 1, fs_slug: 'nes', name: 'NES', game_count: 12, is_game_platform: true },
    ])
    qs.roms = makeQuery([], { error: new Error('RomM answered with something that was not JSON.') })

    const wrapper = mountView()

    expect(wrapper.text()).toContain("Some of this page didn't load.")
    expect(wrapper.text()).toContain(
      "Platforms and installed games are here. The newest games didn't come back, so that row is missing.",
    )
    expect(wrapper.find('.empty').exists()).toBe(false)
    // The failure is announced, not shouted over the rows.
    expect(wrapper.find('[aria-live="polite"]').exists()).toBe(true)
    // #87: and the hero does not claim "no games yet, connect a server" over it.
    expect(wrapper.find('hero-banner-stub').exists()).toBe(false)
  })

  it('retries only the query that failed', async () => {
    qs.platforms = makeQuery([
      { id: 1, fs_slug: 'nes', name: 'NES', game_count: 12, is_game_platform: true },
    ])
    qs.roms = makeQuery([], { error: new Error('no JSON') })

    const wrapper = mountView()
    await wrapper.get('.bios-banner button.btn').trigger('click')

    expect(qs.roms.refetch).toHaveBeenCalledTimes(1)
    expect(qs.platforms.refetch).not.toHaveBeenCalled()
    expect(qs.installs.refetch).not.toHaveBeenCalled()
  })

  it('keeps the error on screen while a retry runs, instead of flashing the skeleton', async () => {
    qs.platforms = makeQuery([], { error: new Error('dead') })
    const wrapper = mountView()
    expect(wrapper.find('.empty').exists()).toBe(true)
    const platforms = qs.platforms as unknown as ReturnType<typeof makeQuery>

    // A dataless query goes back to `pending` while TanStack retries it; that
    // used to replace the whole page with the skeleton for the retry's length.
    platforms.isError.value = false
    platforms.isPending.value = true
    await nextTick()
    expect(wrapper.find('.empty').exists()).toBe(true)
    expect(wrapper.text()).toContain("Your library didn't load")

    // The retry succeeds: the error block gives way to the rows.
    platforms.isPending.value = false
    platforms.platforms.value = [
      { id: 1, fs_slug: 'nes', name: 'NES', game_count: 3, is_game_platform: true },
    ]
    await nextTick()
    expect(wrapper.text()).not.toContain("Your library didn't load")
  })

  it('says the rail is the last copy RomM sent, instead of claiming an empty library', () => {
    qs.platforms = makeQuery([
      { id: 1, fs_slug: 'nes', name: 'NES', game_count: 12, is_game_platform: true },
    ])
    qs.roms = makeQuery([
      {
        id: 7, name: 'Sonic', platform_slug: 'genesis', platform_fs_slug: 'genesis',
        files: [{ file_name: 'Sonic.bin', is_top_level: true, category: 'game' }],
      },
    ])
    ;(qs.roms as unknown as ReturnType<typeof makeQuery>).stale.value = true

    const wrapper = mountView()

    expect(wrapper.text()).toContain("Showing the last copy RomM sent. The newest games couldn't be re-read just now.")
    expect(wrapper.text()).not.toContain('This library is empty')
    // A rail hint, not a page banner: there is something to play.
    expect(wrapper.find('.bios-banner').exists()).toBe(false)
  })

  it('keeps the hero when a failure still leaves a real game to feature', () => {
    // qa's case 3: the rom list failed mid-session but a local install can
    // still be featured, so the hero shows that game rather than disappearing.
    qs.platforms = makeQuery([
      { id: 6, fs_slug: 'n64', name: 'Nintendo 64', game_count: 12, is_game_platform: true },
    ])
    qs.installs = makeQuery([
      { rom_id: 7, name: 'Perfect Dark', platform: 'n64', size: 1024, cover: '' },
    ])
    qs.roms = makeQuery([], { error: new Error('Bad Gateway') })

    const wrapper = mountView()

    expect(wrapper.text()).toContain("Some of this page didn't load.")
    expect(wrapper.find('hero-banner-stub').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('NO GAMES YET')
  })

  it('keeps the true-empty state when every query answered', () => {
    const wrapper = mountView()

    // The one zero-state (#249): the server answered and has nothing.  The
    // wording has to keep it distinct from the failed read, which says the
    // server did not answer.
    expect(wrapper.text()).toContain('No games yet')
    expect(wrapper.text()).toContain('This RomM server answered, and it has no games for this account.')
    expect(wrapper.text()).not.toContain("didn't load")
    expect(wrapper.get('.empty').classes()).not.toContain('bad')
    // Both actions exist in the app today: the copy may not name a control
    // nothing produces.
    const actions = wrapper.findAll('.empty a, .empty button').map((node) => node.text())
    expect(actions.join(' ')).toContain('Refresh')
    expect(actions.join(' ')).toContain('Server settings')
    // The hero does not render over an empty library: one card, one voice.
    expect(wrapper.find('hero-banner-stub').exists()).toBe(false)
  })
})
