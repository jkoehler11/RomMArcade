import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import SearchResults from '@/components/search/SearchResults.vue'
import type { SearchHit, SearchResponse } from '@/lib/search'

function hit(type: SearchHit['type'], id: string | number, title: string, extra: Partial<SearchHit> = {}): SearchHit {
  return {
    type, id, title, subtitle: '', platform: '', platform_slug: '', thumb: null,
    route: `/game/${id}`, score: 100, matched_field: 'title', unavailable: null, fields: [], ...extra,
  }
}

function body(overrides: Partial<SearchResponse> = {}): SearchResponse {
  return {
    query: 'zel',
    total: 0,
    groups: [],
    counts: { game: 0, soundtrack: 0, save: 0, state: 0, bios: 0, install: 0 },
    unavailable: {},
    partial: {},
    reason: '',
    source: 'local',
    ...overrides,
  }
}

afterEach(() => vi.useRealTimers())

describe('SearchResults', () => {
  it('renders a row > gridcell grid, grouped by type', () => {
    const wrapper = mount(SearchResults, {
      props: {
        body: body({
          total: 1,
          counts: { ...body().counts, game: 1 },
          groups: [{ type: 'game', count: 1, items: [hit('game', 7, 'Chrono Trigger')] }],
        }),
      },
    })
    expect(wrapper.find('[role="grid"]').exists()).toBe(true)
    const group = wrapper.get('[role="rowgroup"]')
    expect(group.attributes('aria-label')).toBe('Games')
    const rows = wrapper.findAll('.search-row')
    expect(rows).toHaveLength(1)
    expect(rows[0]!.attributes('role')).toBe('row')
    expect(rows[0]!.findAll('[role="gridcell"]')).toHaveLength(2)
    expect(rows[0]!.text()).toContain('Chrono Trigger')
  })

  it('marks the selected row by identity, not position', () => {
    const rows = [hit('game', 1, 'A'), hit('game', 2, 'B')]
    const wrapper = mount(SearchResults, {
      props: {
        body: body({ total: 2, counts: { ...body().counts, game: 2 }, groups: [{ type: 'game', count: 2, items: rows }] }),
        activeKey: 'game:2',
      },
    })
    const rendered = wrapper.findAll('.search-row')
    expect(rendered[0]!.attributes('aria-selected')).toBe('false')
    expect(rendered[1]!.attributes('aria-selected')).toBe('true')
    expect(rendered[1]!.attributes('id')).toBe('search-row-game-2')
  })

  it('shows a partial banner as a row inside the grid, above the rows it explains', () => {
    const wrapper = mount(SearchResults, {
      props: {
        body: body({
          total: 1,
          counts: { ...body().counts, save: null },
          partial: { save: 'offline' },
          groups: [{ type: 'save', count: null, items: [hit('save', 's1', 'Chrono Trigger (USA).srm')] }],
        }),
      },
    })
    expect(wrapper.get('.search-banner').text()).toContain('Saves are incomplete')
    expect(wrapper.get('.search-banner-row').attributes('role')).toBe('row')
    expect(wrapper.findAll('.search-row')).toHaveLength(1)
  })

  it('renders the failure as the only grid row when every type is down', () => {
    // Being a row is what keeps the walk alive: ↓ then → reaches Retry.
    const wrapper = mount(SearchResults, {
      props: {
        body: body({
          counts: { game: null, soundtrack: null, save: null, state: null, bios: null, install: null },
          unavailable: {
            game: 'offline', soundtrack: 'offline', save: 'offline',
            state: 'offline', bios: 'offline', install: 'offline',
          },
        }),
      },
    })
    expect(wrapper.get('.search-banner').text()).toContain('Search is offline')
    expect(wrapper.get('#search-banner-row').attributes('role')).toBe('row')
    expect(wrapper.findAll('.search-row')).toHaveLength(0)
    expect(wrapper.get('.banner-action').text()).toContain('Retry')
  })

  it('keeps a capability silent above working rows and in its own group header', () => {
    // The mock server has no music API: every query carries soundtrack down.
    const wrapper = mount(SearchResults, {
      props: {
        body: body({
          total: 1,
          counts: { ...body().counts, game: 1, soundtrack: null },
          unavailable: { soundtrack: 'unavailable' },
          groups: [{ type: 'game', count: 1, items: [hit('game', 7, 'Chrono Trigger')] }],
        }),
      },
    })
    expect(wrapper.find('.search-banner').exists()).toBe(false)
    const note = wrapper.get('.search-group-note')
    expect(note.text()).toBe('not available on this server')
    expect(wrapper.get('.search-capability-text').text())
      .toBe('This RomM server does not offer soundtracks, so there is nothing here to search.')
    expect(wrapper.find('.search-capability [tabindex]').exists()).toBe(false)
  })

  it('speaks about a capability when the query has no rows at all', () => {
    const wrapper = mount(SearchResults, {
      props: {
        body: body({
          total: 0,
          counts: { ...body().counts, game: 0, soundtrack: null },
          unavailable: { soundtrack: 'unavailable' },
        }),
      },
    })
    expect(wrapper.get('.search-banner').text()).toContain('Soundtracks are not available on this RomM server.')
    expect(wrapper.find('.search-capability').exists()).toBe(false)
  })

  it('renders a failure first and keeps a capability out of the sentence', () => {
    // hermes' fixture: saves failed, soundtracks merely absent, no rows.
    const wrapper = mount(SearchResults, {
      props: {
        body: body({
          total: 0,
          counts: { ...body().counts, save: null, soundtrack: null },
          unavailable: { save: 'offline', soundtrack: 'unavailable' },
        }),
      },
    })
    const banner = wrapper.get('.search-banner')
    expect(banner.text()).toContain('Saves could not be read: the RomM server did not answer.')
    expect(banner.text()).not.toContain('Soundtracks')
    expect(wrapper.get('.banner-action').text()).toContain('Retry')
    // Zero rows: no group header, so the capability says nothing here.
    expect(wrapper.find('.search-capability').exists()).toBe(false)
    expect(wrapper.find('.search-rowgroup').exists()).toBe(false)
  })

  it('shows recent searches and no banner for a query that was never sent', () => {
    // R2: below the floor nothing is asked, so a failure banner would describe
    // a request the user's typing did not cause.
    const wrapper = mount(SearchResults, {
      props: {
        body: body({
          query: 'z', reason: 'query too short',
          unavailable: { game: 'offline' },
          counts: { ...body().counts, game: null },
        }),
        recent: ['zelda', 'chrono'],
      },
    })
    expect(wrapper.find('.search-banner').exists()).toBe(false)
    expect(wrapper.findAll('.recent-item').map((item) => item.text())).toEqual(['zelda', 'chrono'])
  })

  it('prints a count only when it is a total, and names the other case for a reader', () => {
    const wrapper = mount(SearchResults, {
      props: {
        body: body({
          total: null,
          counts: { ...body().counts, save: null, game: 3 },
          partial: { save: 'offline' },
        }),
      },
    })
    const items = wrapper.findAll('.search-counts li')
    const saves = items.find((item) => item.text().includes('Saves'))!
    expect(saves.text()).not.toMatch(/\d/)
    expect(saves.attributes('aria-label')).toBe('Saves, count unavailable')
    const games = items.find((item) => item.text().includes('Games'))!
    expect(games.text()).toContain('3')
  })

  it('on a phone shows non-zero types only, at most three, and never a capability', () => {
    const wrapper = mount(SearchResults, {
      props: {
        narrow: true,
        body: body({
          total: 4,
          counts: { game: 4, soundtrack: null, save: 0, state: 0, bios: 0, install: 2 },
          unavailable: { soundtrack: 'unavailable' },
          groups: [{ type: 'game', count: 4, items: [hit('game', 7, 'Chrono Trigger')] }],
        }),
      },
    })
    const line = wrapper.get('.search-counts-line').text()
    expect(line).toContain('Games 4')
    expect(line).toContain('Installed 2')
    expect(line).not.toContain('Saves')
    expect(line).not.toContain('Soundtracks')
  })

  it('on a phone replaces the counts with the unavailable count', () => {
    const wrapper = mount(SearchResults, {
      props: {
        narrow: true,
        body: body({
          total: 0,
          counts: { ...body().counts, game: null },
          unavailable: { game: 'offline' },
        }),
      },
    })
    expect(wrapper.get('.search-counts-line').text()).toBe('1 of 6 types unavailable')
  })

  it('says no matches only for a body that answered, and announces it', async () => {
    vi.useFakeTimers()
    const wrapper = mount(SearchResults, { props: { body: body({ total: 0 }) } })
    expect(wrapper.get('.search-empty').text()).toBe('No matches for "zel".')
    await vi.advanceTimersByTimeAsync(300)
    // The original complaint was a zero-hit answer that said nothing to a reader.
    expect(wrapper.get('[role="status"]').text()).toBe('No matches for zel.')
  })

  it('keeps the previous rows while a request is out, and marks the panel busy', () => {
    const wrapper = mount(SearchResults, {
      props: {
        body: body({
          total: 1,
          counts: { ...body().counts, game: 1 },
          groups: [{ type: 'game', count: 1, items: [hit('game', 7, 'Chrono Trigger')] }],
        }),
        busy: true,
      },
    })
    expect(wrapper.findAll('.search-row')).toHaveLength(1)
    expect(wrapper.get('.search-panel').attributes('aria-busy')).toBe('true')
  })

  it('renders a manual field as a link with its href', () => {
    const wrapper = mount(SearchResults, {
      props: {
        body: body({
          total: 1,
          counts: { ...body().counts, game: 1 },
          groups: [{
            type: 'game', count: 1,
            items: [hit('game', 7, 'Contra', {
              fields: [{ label: 'Manual', value: 'PDF', state: 'value', href: '/api/media/7/manual' }],
            })],
          }],
        }),
      },
    })
    const manual = wrapper.get('a.search-action')
    expect(manual.text()).toBe('Manual · PDF')
    expect(manual.attributes('href')).toBe('/api/media/7/manual')
  })

  it('has exactly one live region, mounted even when there is nothing to say', async () => {
    const wrapper = mount(SearchResults, { props: { body: null } })
    expect(wrapper.findAll('[role="status"]')).toHaveLength(1)
    expect(wrapper.get('[role="status"]').text()).toBe('')
  })

  it('coalesces announcements so a burst of keystrokes is read once', async () => {
    vi.useFakeTimers()
    const wrapper = mount(SearchResults, {
      props: {
        body: body({
          total: 1,
          counts: { ...body().counts, game: 1 },
          groups: [{ type: 'game', count: 1, items: [hit('game', 7, 'Zelda')] }],
        }),
      },
    })
    await vi.advanceTimersByTimeAsync(100)
    expect(wrapper.get('[role="status"]').text()).toBe('')

    await wrapper.setProps({
      body: body({
        total: 2,
        counts: { ...body().counts, game: 2 },
        groups: [{ type: 'game', count: 2, items: [hit('game', 7, 'Zelda'), hit('game', 8, 'Zelda II')] }],
      }),
    })
    await vi.advanceTimersByTimeAsync(300)
    expect(wrapper.get('[role="status"]').text()).toBe('2 games')
  })
})
