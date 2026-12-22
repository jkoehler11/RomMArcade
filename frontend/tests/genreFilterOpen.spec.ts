/**
 * Picking a genre re-reads the list.  The page used to put a skeleton in place
 * of everything while it did, which closed the genre dropdown after one pick.
 */
import { expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { VueQueryPlugin } from '@tanstack/vue-query'

const h = vi.hoisted(() => ({ roms: vi.fn<(params: unknown) => Promise<unknown>>() }))
vi.mock('@/composables/useDownloads', () => ({ useDownloadsStore: () => ({ jobs: ref([]) }) }))
vi.mock('@/composables/useStatus', () => ({ useStatusStore: () => ({ emulationReady: ref(true) }) }))
vi.mock('vue-router', () => ({ useRoute: () => ({ params: { query: 'mario', kind: 'recent' }, query: {} }) }))
vi.mock('@/api/client', () => ({
  api: {
    roms: (params: unknown) => h.roms(params),
    genres: async () => ({ genres: [{ name: 'Action', count: 1 }] }),
    installs: async () => ({ installs: [], history: [] }),
  },
}))

import AllView from '@/views/AllView.vue'
import SearchView from '@/views/SearchView.vue'

it.each([['Recently added', AllView], ['Search', SearchView]])('%s keeps its genre filter while a pick loads', async (_name, view) => {
  localStorage.clear()
  h.roms.mockReset().mockImplementation(async () => ({ items: [{ id: 1, name: 'Mario' }], total: 1 }))
  const wrapper = mount(view, {
    props: view === AllView ? { kind: 'recent' } : {},
    global: {
      plugins: [VueQueryPlugin],
      stubs: { GameGrid: true, Select: true, RouterLink: true, ViewToggle: true, GenreFilter: { name: 'GenreFilter', template: '<i class="genre-stub" />' } },
    },
  } as never)
  await flushPromises()
  const before = wrapper.get('.genre-stub').element

  h.roms.mockImplementation(() => new Promise(() => {}))
  wrapper.getComponent({ name: 'GenreFilter' }).vm.$emit('update:modelValue', ['Action'])
  await flushPromises()
  expect(h.roms).toHaveBeenLastCalledWith(expect.objectContaining({ genre: ['Action'] }))
  expect(wrapper.find('.genre-stub').element).toBe(before)
})
