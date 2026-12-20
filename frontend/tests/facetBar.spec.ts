/** #192: the filters on the search page. */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import FacetBar from '@/components/search/FacetBar.vue'
import { chosenIn, culprit, describe as say, FACET_NAMES, withChosen, type Chosen, type Facets } from '@/lib/facets'

const FACETS: Facets = {
  platform: {
    values: [{ value: 'snes', label: 'Super Nintendo', count: 4 }, { value: 'nes', label: 'NES', count: 0 }],
    more: false, partial: false, total: 4,
  },
  genre: { values: [{ value: 'rpg', label: 'RPG', count: 4 }], more: false, partial: false, total: 4 },
  region: {
    values: [{ value: 'usa', label: 'USA', count: null }, { value: 'japan', label: 'Japan', count: null }],
    more: true, partial: true, total: null,
  },
  installed: { values: [{ value: '1', label: 'Installed', count: 2 }], more: false, partial: false, total: 4 },
  favorite: { values: [], more: false, partial: false, total: 4 },
}

const Stub = {
  name: 'MultiSelect',
  inheritAttrs: false,
  props: ['modelValue', 'options', 'placeholder', 'filter'],
  emits: ['show', 'hide', 'update:modelValue'],
  template: '<div class="list" :data-name="placeholder" />',
}

function bar(modelValue: Chosen = {}) {
  const wrapper = mount(FacetBar, { props: { facets: FACETS, modelValue }, global: { stubs: { MultiSelect: Stub } } })
  const list = (label: string) => wrapper.findAllComponents(Stub).find((item) => item.props('placeholder') === label)!
  const button = (label: string) => wrapper.findAll('button').find((item) => item.text().startsWith(label))
  return { wrapper, list, button }
}

describe('facet bar', () => {
  it('has the filters the server has', () => {
    const source = readFileSync(resolve(__dirname, '../../src-tauri/src/commands/facets.rs'), 'utf8')
    const names = /FACETS: \[&str; \d+\] = \[([^\]]+)\]/.exec(source)![1]!
    expect([...names.matchAll(/"(\w+)"/g)].map((match) => match[1]).sort()).toEqual([...FACET_NAMES].sort())
  })

  it('offers what narrows the list, with a number only where there is one', () => {
    const { wrapper, list, button } = bar()
    expect(wrapper.findAll('.list').map((item) => item.attributes('data-name'))).toEqual(['Platform', 'Region'])
    const labels = (name: string) => list(name).props('options').map((option: { label: string }) => option.label)
    expect(labels('Platform')).toEqual(['Super Nintendo · 4', 'NES · 0'])
    expect(labels('Region')).toEqual(['USA', 'Japan'])
    expect(button('Installed')!.text()).toBe('Installed · 2')
    expect(button('Favorite')).toBeUndefined()
    expect(button('Clear all')).toBeUndefined()
  })

  it('keeps a chosen filter on show although it has one value', () => {
    expect(bar({ genre: ['rpg'] }).list('Genre').props('modelValue')).toEqual(['rpg'])
  })

  it('sends several ticks once, when the list closes', async () => {
    const { wrapper, list } = bar({ region: ['usa'] })
    await list('Platform').vm.$emit('show')
    await list('Platform').vm.$emit('update:modelValue', ['snes'])
    await list('Platform').vm.$emit('update:modelValue', ['snes', 'nes'])
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    expect(list('Platform').props('modelValue')).toEqual(['snes', 'nes'])
    await list('Platform').vm.$emit('hide')
    expect(wrapper.emitted('update:modelValue')).toEqual([[{ region: ['usa'], platform: ['snes', 'nes'] }]])
  })

  it('sends nothing for a list that was only looked at', async () => {
    const { wrapper, list } = bar({ platform: ['snes'] })
    await list('Platform').vm.$emit('show')
    await list('Platform').vm.$emit('hide')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
  })

  it('turns a yes-or-no filter on and off, and clears everything', async () => {
    const off = bar({ platform: ['snes'] })
    expect(off.button('Installed')!.attributes('aria-pressed')).toBe('false')
    await off.button('Installed')!.trigger('click')
    expect(off.wrapper.emitted('update:modelValue')).toEqual([[{ platform: ['snes'], installed: ['1'] }]])
    const on = bar({ installed: ['1'] })
    expect(on.button('Installed')!.attributes('aria-pressed')).toBe('true')
    await on.button('Installed')!.trigger('click')
    await on.button('Clear all')!.trigger('click')
    expect(on.wrapper.emitted('update:modelValue')).toEqual([[{}], [{}]])
  })
})

describe('filters in the address', () => {
  it('survive the round trip and leave the rest alone', () => {
    const chosen = { platform: ['snes', 'nes'], installed: ['1'] }
    const query = withChosen({ other: 'x', genre: 'rpg' }, chosen)
    expect(query).toEqual({ other: 'x', platform: 'snes,nes', installed: '1' })
    expect(chosenIn(query)).toEqual(chosen)
    expect(chosenIn({ platform: ['snes', 'nes,snes'], region: '', other: 'x' })).toEqual({ platform: ['snes', 'nes'] })
  })

  it('name the one filter that hides the most', () => {
    const chosen = { platform: ['nes'], installed: ['1'], region: ['usa'] }
    const facets = { ...FACETS, installed: { ...FACETS.installed!, total: 1 } }
    expect(culprit(facets, chosen)).toEqual({ name: 'platform', total: 4 })
    expect(say('platform', facets, chosen)).toBe('Platform: NES')
    expect(say('installed', facets, chosen)).toBe('Installed')
    expect(culprit({}, chosen)).toBeNull()
  })
})
