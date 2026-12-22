/**
 * The filter dropdowns take several picks and the pills say what they are.
 * PrimeVue's own MultiSelect is mounted here: the single-pick control this
 * replaced went blank after a pick, which a stub cannot show.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import GenreFilter from '@/components/ui/GenreFilter.vue'
import { anyOf } from '@/lib/filters'
import { useCatalogFilters } from '@/lib/storage'

const options = [{ name: 'Action', count: 6 }, { name: 'RPG', count: 3 }, { name: 'Strategy', count: 2 }]

function mountFilter(start: string[] = []) {
  const picked = ref(start)
  const wrapper = mount(defineComponent({
    components: { GenreFilter },
    setup: () => ({ picked, options }),
    template: '<GenreFilter v-model="picked" :options="options" />',
  }), { global: { plugins: [PrimeVue], stubs: { teleport: true } } })
  const rows = () => wrapper.findAll('.p-multiselect-option')
  const row = (name: string) => rows().find((entry) => entry.text().includes(name))!
  return { wrapper, picked, rows, row }
}

beforeEach(() => {
  localStorage.clear()
  window.matchMedia ??= vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })) as never
})

describe('GenreFilter', () => {
  it('takes several picks from one open list, and keeps its name on the control', async () => {
    const { wrapper, picked, rows, row } = mountFilter()
    const label = () => wrapper.get('.p-multiselect-label').text()
    expect(label()).toBe('Genres')

    await wrapper.get('.p-multiselect').trigger('click')
    await nextTick()
    expect(rows().map((entry) => entry.text())).toEqual(['Action6', 'RPG3', 'Strategy2'])

    await row('Action').trigger('click')
    await row('Strategy').trigger('click')
    expect(picked.value).toEqual(['Action', 'Strategy'])
    expect(rows(), 'a pick stays in the list, so it can be unpicked there').toHaveLength(3)
    expect(label()).toBe('Genres2')
    expect(wrapper.findAll('.filter-pill').map((pill) => pill.text())).toEqual(['Action ×', 'Strategy ×'])

    await row('Action').trigger('click')
    expect(picked.value).toEqual(['Strategy'])
  })

  it('takes one pill off, or all of them', async () => {
    const { wrapper, picked } = mountFilter(['Action', 'RPG', 'Gone'])
    await wrapper.get('[aria-label="Stop filtering by RPG"]').trigger('click')
    expect(picked.value).toEqual(['Action', 'Gone'])
    await wrapper.findAll('button').find((button) => button.text() === 'Clear')!.trigger('click')
    expect(picked.value).toEqual([])
    expect(wrapper.find('.filter-pill').exists()).toBe(false)
  })
})

it('reads the one platform and genre an older version saved, and saves lists', async () => {
  localStorage.setItem('rommarcade.catalog', JSON.stringify({ platform: 'snes', genre: 'Action', sort: 'size' }))
  const filters = useCatalogFilters()
  expect([filters.platforms.value, filters.genres.value, filters.sort.value]).toEqual([['snes'], ['Action'], 'size'])
  filters.setPlatforms([])
  await nextTick()
  expect(JSON.parse(localStorage.getItem('rommarcade.catalog')!)).toEqual({ platforms: [], genres: ['Action'], sort: 'size' })
})

it('joins names the way a sentence does', () => {
  expect([anyOf([]), anyOf(['A']), anyOf(['A', 'B']), anyOf(['A', 'B', 'C'])]).toEqual(['', 'A', 'A or B', 'A, B or C'])
})
