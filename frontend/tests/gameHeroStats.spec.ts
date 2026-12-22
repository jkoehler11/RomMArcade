/**
 * The line under the game's title: score, achievements and last played.  Each
 * part is a fact or is absent; none of them is ever a zero standing in for
 * "not known".
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'

const apiMock = vi.hoisted(() => ({ romAchievements: vi.fn(), romPlaytime: vi.fn() }))
vi.mock('@/api/client', () => ({ api: apiMock }))

import GameHeroStats from '@/components/game/GameHeroStats.vue'

async function mountStats(over: Record<string, unknown> = {}) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 0 } } })
  const wrapper = mount(GameHeroStats, {
    props: { rom: { id: 7, name: 'Crazy Taxi', ...over } as never },
    global: { plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]] },
  })
  await flushPromises()
  return wrapper
}

describe('GameHeroStats', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    apiMock.romPlaytime.mockResolvedValue({ playtime: { last_played: 0, sessions: 0 } })
    apiMock.romAchievements.mockResolvedValue({ linked: true, earned: 10, count: 40 })
  })

  it('draws nothing for a game with no score, achievements or play', async () => {
    const wrapper = await mountStats()
    expect(wrapper.find('.hero-stats').exists()).toBe(false)
    expect(apiMock.romAchievements).not.toHaveBeenCalled()
  })

  it('shows the score out of 100, the achievements earned and the last play', async () => {
    apiMock.romPlaytime.mockResolvedValue({ playtime: { last_played: Date.now() / 1000 - 2 * 86400, sessions: 1 } })
    const wrapper = await mountStats({ average_rating: 87.4, achievement_count: 40 })
    const stats = wrapper.findAll('.hero-stat').map((stat) => stat.text().replace(/\s+/g, ' '))
    expect(stats).toEqual(['87/ 100', '10/ 40 achievements', 'Last played 2d ago'])
    expect(wrapper.get('.hero-stat-bar i').attributes('style')).toContain('25%')
  })

  it('claims no achievements progress without a RetroAchievements account', async () => {
    apiMock.romAchievements.mockResolvedValue({ linked: false, earned: 0, count: 40 })
    const wrapper = await mountStats({ average_rating: 60, achievement_count: 40 })
    expect(wrapper.findAll('.hero-stat')).toHaveLength(1)
  })
})
