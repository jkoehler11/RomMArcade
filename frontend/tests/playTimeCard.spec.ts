/** The game page's play-time card and its chart helpers. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import type { PlaytimeSummary } from '@/api/types'

const apiMock = vi.hoisted(() => ({
  romPlaytime: vi.fn(),
}))

vi.mock('@/api/client', () => ({ api: apiMock }))

import GamePlayTimeCard from '@/components/game/GamePlayTimeCard.vue'
import { playBarPercent, playDays } from '@/lib/playtime'

function summary(over: Partial<PlaytimeSummary> = {}): PlaytimeSummary {
  return {
    rom_id: 116,
    played_secs: 120,
    last_played: 1_800_000_000,
    sessions: 2,
    longest: 90,
    week_secs: 120,
    month_secs: 120,
    recent: [],
    ...over,
  }
}

function mountCard(id = 116) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 0 } } })
  return mount(GamePlayTimeCard, {
    props: { romId: id },
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
    },
  })
}

describe('play time helpers', () => {
  it('buckets sessions into the last 14 local days, oldest first', () => {
    const now = new Date(2026, 11, 15, 18, 0, 0)
    const today = new Date(2026, 11, 15, 0, 0, 0).getTime() / 1000
    const days = playDays([[today + 3600, 125], [today - 86400 + 60, 60]], now)
    expect(days).toHaveLength(14)
    expect(days[13]!.secs).toBe(125)
    expect(days[12]!.secs).toBe(60)
    expect(days[13]!.date.getDate()).toBe(15)
    expect(days[0]!.date.getDate()).toBe(2)
  })

  it('gives played days at least 6% and zero days none', () => {
    expect(playBarPercent(0, 600)).toBe(0)
    expect(playBarPercent(1, 60)).toBe(6)
    expect(playBarPercent(600, 600)).toBe(100)
    expect(playBarPercent(300, 600)).toBe(50)
  })
})

describe('GamePlayTimeCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('draws the two-week chart and the totals from the service', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2026, 11, 15, 18, 0, 0))
    const today = new Date(2026, 11, 15, 0, 0, 0).getTime() / 1000
    apiMock.romPlaytime.mockResolvedValue({
      playtime: summary({ recent: [[today + 3600, 90], [today - 86400, 30]] }),
    })
    const wrapper = mountCard()
    await flushPromises()

    expect(apiMock.romPlaytime).toHaveBeenCalledWith(116)
    expect(wrapper.get('.play-time-head').text()).toContain('Your Play Time')
    expect(wrapper.get('.play-time-head').text()).toContain('The Last Two Weeks')
    expect(wrapper.findAll('.play-bar')).toHaveLength(14)
    expect(wrapper.text()).toContain('2 min')
    expect(wrapper.text()).toContain('Sessions')
    expect(wrapper.findAll('.play-bar')[12]!.attributes('title')).toContain('1 min')
    expect(wrapper.find('.play-time-none').exists()).toBe(false)
  })

  it('stays hidden until there is a session to show', async () => {
    apiMock.romPlaytime.mockResolvedValue({
      playtime: summary({ played_secs: 0, sessions: 0, longest: 0, week_secs: 0, month_secs: 0, last_played: 0 }),
    })
    const wrapper = mountCard()
    await flushPromises()
    expect(wrapper.find('.play-time-card').exists()).toBe(false)
  })
})
