/**
 * #252: every banner the search panel can show is one some answer produces,
 * drawn with its own class and its own button.
 *
 * The two tables are `Record`s over the union types, so a kind or an action
 * without a row does not typecheck, and each row asserts on the mounted panel.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import SearchResults from '@/components/search/SearchResults.vue'
import type { SearchCause, SearchResponse, SearchType } from '@/lib/search'
import type { BannerAction, BannerKind } from '@/lib/searchCopy'

const TYPES: SearchType[] = ['game', 'soundtrack', 'save', 'state', 'bios', 'install']

function answer(causes: Partial<SearchResponse>): SearchResponse {
  const counts = Object.fromEntries(TYPES.map((type) => [type, 0])) as SearchResponse['counts']
  return { query: 'zel', total: 0, groups: [], counts, unavailable: {}, partial: {}, reason: '', source: 'local', ...causes }
}

function allDown(cause: SearchCause): SearchResponse {
  return answer({ unavailable: Object.fromEntries(TYPES.map((type) => [type, cause])) })
}

const KINDS: Record<BannerKind, { body: SearchResponse; says: string }> = {
  all: { body: allDown('offline'), says: 'Search is offline' },
  some: { body: answer({ unavailable: { save: 'offline' } }), says: 'Saves could not be read' },
  partial: { body: answer({ partial: { bios: 'offline' } }), says: 'BIOS are incomplete' },
  capability: { body: answer({ unavailable: { soundtrack: 'unavailable' } }), says: 'Soundtracks are not available' },
}

const ACTIONS: Record<BannerAction, { body: SearchResponse; label: string; event: string }> = {
  retry: { body: allDown('offline'), label: 'Retry', event: 'retry' },
  settings: { body: allDown('auth'), label: 'Server settings', event: 'settings' },
  none: { body: KINDS.capability.body, label: '', event: '' },
}

const source = readFileSync(resolve(__dirname, '../src/components/search/SearchResults.vue'), 'utf8')

describe('search banner', () => {
  it.each(Object.entries(KINDS))('draws %s in its own style', (kind, row) => {
    const banner = mount(SearchResults, { props: { body: row.body } }).get('.search-banner')
    expect(banner.classes()).toContain(`is-${kind}`)
    expect(banner.text()).toContain(row.says)
    expect(source).toMatch(new RegExp(`\\.search-banner\\.is-${kind}[ ,{]`))
  })

  it.each(Object.entries(ACTIONS))('offers %s as a button that does it', async (_action, row) => {
    const wrapper = mount(SearchResults, { props: { body: row.body } })
    const button = wrapper.find('.banner-action')
    expect(button.exists()).toBe(Boolean(row.label))
    if (!row.label) return
    expect(button.text()).toContain(row.label)
    await button.trigger('click')
    expect(wrapper.emitted(row.event)).toHaveLength(1)
  })
})
