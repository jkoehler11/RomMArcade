/**
 * The Overview's scraped metadata is a grid of small labelled cards — one card
 * per fact — matching the launcher's info-card shape.  These rows pin the
 * card markup and RomM's merged-Companies rule.
 */
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import type { RomDetail } from '@/api/types'
import GameInfoBlock from '@/components/game/GameInfoBlock.vue'

function detail(over: Record<string, unknown> = {}): RomDetail {
  return { id: 116, name: 'ActRaiser', ...over } as RomDetail
}

describe('GameInfoBlock cards', () => {
  it('renders one labelled card per fact with values or chips', () => {
    const wrapper = mount(GameInfoBlock, {
      props: {
        rom: detail({
          players: '1-2',
          age_ratings: [
            { category: 'ESRB', rating: 'T', label: 'ESRB: T' },
            { category: 'PEGI', rating: '12', label: 'PEGI: 12' },
            { category: '', rating: 'Everyone', label: 'Everyone' },
          ],
          genres: ['Action', 'Platform'],
          developers: ['Quintet'],
          publishers: ['Enix'],
          companies: ['Quintet', 'Enix'],
          franchises: ['ActRaiser'],
          meta_collections: ['Classics'],
        }),
      },
    })
    const cards = wrapper.findAll('.info-card')
    expect(cards).toHaveLength(7)
    const labels = cards.map((card) => card.get('.k').text())
    expect(labels).toEqual(['Players', 'Age rating', 'Genres', 'Developers', 'Publishers', 'Franchises', 'Collections'])
    expect(cards[0]!.get('.v').text()).toBe('1-2 players')
    expect(cards[1]!.findAll('svg.age-rating').map((badge) => badge.attributes('aria-label'))).toEqual(['ESRB: T', 'PEGI: 12'])
    // A rating with no plaque keeps its words, with a shield beside them.
    expect(cards[1]!.get('.age-rating-chip').text()).toBe('Everyone')
    expect(cards[1]!.find('.age-rating-chip svg').exists()).toBe(true)
    expect(cards[2]!.findAll('.info-chip').map((chip) => chip.text())).toEqual(['Action', 'Platform'])
    expect(labels).not.toContain('Companies')
  })

  it('falls back to the merged Companies card when developers and publishers are empty', () => {
    const wrapper = mount(GameInfoBlock, {
      props: { rom: detail({ companies: ['Quintet'], genres: ['Action'] }) },
    })
    expect(wrapper.findAll('.info-card').map((card) => card.get('.k').text())).toEqual(['Genres', 'Companies'])
  })

  it('renders nothing when there is no scraped metadata', () => {
    const wrapper = mount(GameInfoBlock, { props: { rom: detail() } })
    expect(wrapper.find('.game-info').exists()).toBe(false)
  })
})
