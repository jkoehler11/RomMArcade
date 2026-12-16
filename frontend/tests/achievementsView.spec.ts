/**
 * The Achievements page: RetroAchievements as a library-wide trophy case.
 * These rows pin the four states the page can be in (loading, failed, empty,
 * populated), the unlinked banner, the filters and the link to each game tab.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { mount, RouterLinkStub } from '@vue/test-utils'
import type { AchievementsOverview } from '@/api/types'

const qs = vi.hoisted(() => ({ query: null as unknown as Record<string, unknown> }))
vi.mock('@/composables/queries', () => ({
  useAchievementsQuery: () => qs.query,
}))

import AchievementsView from '@/views/AchievementsView.vue'

function overview(over: Partial<AchievementsOverview> = {}): AchievementsOverview {
  return {
    ra_username: 'jkoehler',
    linked: true,
    totals: {
      games: 3, played: 2, completed: 1, earned: 3, total: 19, hardcore: 2,
      points: 71, points_earned: 31, percent: 16, points_percent: 44,
    },
    games: [
      {
        id: 2, name: 'All Done', platform_name: 'Arcade', platform_fs_slug: 'arcade',
        cover: true, ra_id: 4000, earned: 1, total: 1, hardcore: 1,
        points: 25, points_earned: 25, percent: 100, completed: true,
        last_awarded: '2026-12-02T19:00:00+00:00',
      },
      {
        id: 1, name: 'Crazy Taxi', platform_name: 'Arcade', platform_fs_slug: 'arcade',
        cover: true, ra_id: 3399, earned: 2, total: 16, hardcore: 1,
        points: 16, points_earned: 6, percent: 13, completed: false,
        last_awarded: '2026-12-07T23:41:52+00:00',
      },
      {
        id: 3, name: 'Unplayed', platform_name: 'Dreamcast', platform_fs_slug: 'dreamcast',
        cover: false, ra_id: 5000, earned: 0, total: 2, hardcore: 0,
        points: 30, points_earned: 0, percent: 0, completed: false,
        last_awarded: '',
      },
    ],
    ...over,
  }
}

function makeQuery(
  data: AchievementsOverview | null,
  { error = null as Error | null, pending = false } = {},
) {
  return {
    isPending: ref(pending),
    isError: ref(Boolean(error)),
    isFetching: ref(false),
    error: ref(error),
    refetch: vi.fn(async () => {}),
    overview: ref(data),
  }
}

function mountView() {
  return mount(AchievementsView, {
    global: {
      stubs: { RouterLink: RouterLinkStub, PageSkeleton: true },
    },
  })
}

describe('AchievementsView', () => {
  beforeEach(() => {
    qs.query = makeQuery(overview())
  })

  it('says it is reading while the first request is in flight', () => {
    qs.query = makeQuery(null, { pending: true })
    const wrapper = mountView()
    expect(wrapper.find('page-skeleton-stub').exists()).toBe(true)
    expect(wrapper.text()).toContain('Reading achievements from RomM…')
    expect(wrapper.find('.empty').exists()).toBe(false)
  })

  it('keeps a failed read distinct from an empty trophy case and retries it', async () => {
    qs.query = makeQuery(null, { error: new Error('RomM timed out reading the library.') })
    const wrapper = mountView()
    expect(wrapper.find('.empty').exists()).toBe(true)
    expect(wrapper.get('.empty h3').text()).toBe("Achievements didn't load")
    expect(wrapper.get('.empty').text()).toContain('RomM timed out reading the library.')
    expect(wrapper.get('details .raw').text()).toContain('GET /api/achievements')
    expect(wrapper.text()).not.toContain('No achievements in this library yet')

    const retry = wrapper.findAll('.empty button').find((button) => button.text().trim() === 'Retry')!
    await retry.trigger('click')
    expect((qs.query.refetch as ReturnType<typeof vi.fn>)).toHaveBeenCalledTimes(1)
  })

  it('shows the trophy case totals, rows and links each row to its game tab', () => {
    const wrapper = mountView()

    expect(wrapper.get('.page-title').text()).toBe('Trophy case')
    expect(wrapper.text()).toContain('RetroAchievements synced as jkoehler')
    expect(wrapper.get('.ach-user').text()).toContain('jkoehler')
    expect(wrapper.find('.bios-banner').exists()).toBe(false)

    const scoreEls = wrapper.findAll('.ach-score')
    const scores = scoreEls.map((card) => card.text().replace(/\s+/g, ' '))
    expect(scores[0]).toContain('3 / 19')
    expect(scores[0]).toContain('achievements · 16%')
    expect(scoreEls[0]!.get('.ach-bar i').attributes('style')).toContain('width: 16%')
    expect(scores[1]).toContain('31 / 71')
    expect(scores[1]).toContain('points · 44%')
    expect(scores[2]).toContain('2 / 3')
    expect(scores[3]).toContain('1')
    expect(scores[4]).toContain('2')

    const rows = wrapper.findAll('.ach-game')
    expect(rows).toHaveLength(3)
    expect(rows[0]!.findComponent(RouterLinkStub).props('to')).toBe('/game/2/achievements')
    expect(rows[0]!.text()).toContain('All Done')
    expect(rows[0]!.text()).toContain('Completed')
    expect(rows[0]!.text()).toContain('100%')
    expect(rows[0]!.get('img').attributes('src')).toBe('/api/cover/2?size=small')
    expect(rows[0]!.get('.ach-game-bar i').attributes('style')).toContain('width: 100%')
    expect(rows[0]!.text()).toContain('Last award')

    expect(rows[1]!.text()).toContain('Crazy Taxi')
    expect(rows[1]!.text()).toContain('2 / 16 achievements')
    expect(rows[1]!.text()).toContain('13%')
    expect(rows[1]!.get('.ach-game-bar i').attributes('style')).toContain('width: 13%')
    expect(rows[1]!.find('.ach-complete').exists()).toBe(false)

    expect(rows[2]!.text()).toContain('Unplayed')
    expect(rows[2]!.find('.ach-game-cover img').exists()).toBe(false)
    expect(rows[2]!.get('.ach-game-bar i').attributes('style')).toContain('width: 0%')
  })

  it('filters games between in progress, completed and not started', async () => {
    const wrapper = mountView()
    const buttons = wrapper.findAll('.ach-filter')
    expect(buttons.map((button) => button.text())).toEqual([
      'All · 3', 'In progress · 1', 'Completed · 1', 'Not started · 1',
    ])

    await buttons[1]!.trigger('click')
    expect(wrapper.findAll('.ach-game').map((row) => row.text().split('\n')[0])).toHaveLength(1)
    expect(wrapper.get('.ach-game').text()).toContain('Crazy Taxi')
    expect(wrapper.get('.ach-filter.active').attributes('aria-pressed')).toBe('true')

    await buttons[2]!.trigger('click')
    expect(wrapper.get('.ach-game').text()).toContain('All Done')

    await buttons[3]!.trigger('click')
    expect(wrapper.get('.ach-game').text()).toContain('Unplayed')
  })

  it('shows a banner instead of a username when RomM has no linked RetroAchievements account', () => {
    qs.query = makeQuery(overview({ linked: false, ra_username: '' }))
    const wrapper = mountView()
    expect(wrapper.get('.bios-banner').text()).toContain('RetroAchievements is not linked to RomM')
    expect(wrapper.find('.ach-user').exists()).toBe(false)
    expect(wrapper.text()).toContain('Waiting for RomM to link a RetroAchievements account')
    expect(wrapper.findAll('.ach-game')).toHaveLength(3)
  })

  it('shows the true-empty state when no game has an achievement set', () => {
    qs.query = makeQuery(overview({
      games: [],
      totals: {
        games: 0, played: 0, completed: 0, earned: 0, total: 0, hardcore: 0,
        points: 0, points_earned: 0, percent: 0, points_percent: 0,
      },
    }))
    const wrapper = mountView()
    expect(wrapper.get('.empty h3').text()).toBe('No achievements in this library yet')
    expect(wrapper.text()).not.toContain("Achievements didn't load")
    expect(wrapper.findAllComponents(RouterLinkStub).map((link) => link.props('to'))).toContain('/library')
  })
})
