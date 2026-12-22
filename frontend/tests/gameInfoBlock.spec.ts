/**
 * The Overview's scraped metadata is a grid of small labelled cards — one card
 * per fact — matching the launcher's info-card shape.  These rows pin the
 * card markup and RomM's merged-Companies rule.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import type { RomDetail } from '@/api/types'

const apiMock = vi.hoisted(() => ({ virtualCollections: vi.fn() }))
vi.mock('@/api/client', () => ({ api: apiMock }))

import GameInfoBlock from '@/components/game/GameInfoBlock.vue'

function detail(over: Record<string, unknown> = {}): RomDetail {
  return { id: 116, name: 'ActRaiser', ...over } as RomDetail
}

function mountBlock(rom: RomDetail) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 0 } } })
  return mount(GameInfoBlock, {
    props: { rom },
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { RouterLink: { props: ['to'], template: '<a :data-to="JSON.stringify(to)"><slot /></a>' } },
    },
  })
}

function groups(found: Record<string, string[]>) {
  apiMock.virtualCollections.mockImplementation(async (kind: string) => ({
    collections: (found[kind] || []).map((name) => ({ id: `${kind}:${name}`, name })),
  }))
}

beforeEach(() => {
  vi.clearAllMocks()
  groups({})
})

describe('GameInfoBlock cards', () => {
  it('renders one labelled card per fact with values or chips', () => {
    const wrapper = mountBlock(detail({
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
        }))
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
    const wrapper = mountBlock(detail({ companies: ['Quintet'], genres: ['Action'] }))
    expect(wrapper.findAll('.info-card').map((card) => card.get('.k').text())).toEqual(['Genres', 'Companies'])
  })

  it('renders nothing when there is no scraped metadata', () => {
    const wrapper = mountBlock(detail())
    expect(wrapper.find('.game-info').exists()).toBe(false)
  })
})

describe('GameInfoBlock links', () => {
  const linked = (wrapper: ReturnType<typeof mountBlock>) => Object.fromEntries(
    wrapper.findAll('a.info-chip').map((chip) => [chip.text(), JSON.parse(chip.attributes('data-to')!)]),
  )

  it('links a genre to its page, and a name only when RomM has a group for it', async () => {
    groups({ developer: ['Quintet'], franchise: [] })
    const wrapper = mountBlock(detail({ genres: ['Role-playing (RPG)'], developers: ['quintet'], franchises: ['ActRaiser'] }))
    // Before the lists answer, only the genre is known to lead anywhere.
    expect(Object.keys(linked(wrapper))).toEqual(['Role-playing (RPG)'])
    await flushPromises()
    expect(linked(wrapper)).toEqual({
      'Role-playing (RPG)': `/genre/${encodeURIComponent('Role-playing (RPG)')}`,
      quintet: { path: `/collection/${encodeURIComponent('developer:Quintet')}`, query: { virtual: '1', type: 'developer' } },
    })
    expect(wrapper.text()).toContain('ActRaiser')
    // The developer was found, so the company list was never asked for.
    expect(apiMock.virtualCollections.mock.calls.map(([kind]) => kind).sort()).toEqual(['developer', 'franchise'])
  })

  it('falls back to the company group on a RomM without developer groups', async () => {
    groups({ company: ['Enix'] })
    const wrapper = mountBlock(detail({ publishers: ['Enix'] }))
    await flushPromises()
    await flushPromises()
    expect(linked(wrapper).Enix.query).toEqual({ virtual: '1', type: 'company' })
  })

  it('keeps plain chips when RomM does not answer', async () => {
    apiMock.virtualCollections.mockRejectedValue(new Error('down'))
    const wrapper = mountBlock(detail({ franchises: ['ActRaiser'] }))
    await flushPromises()
    expect(wrapper.find('a.info-chip').exists()).toBe(false)
    expect(wrapper.get('.info-chip').text()).toBe('ActRaiser')
  })
})
