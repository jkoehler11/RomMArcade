import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'

const state = vi.hoisted(() => ({
  roms: null as unknown as { value: Record<string, unknown>[] },
  total: null as unknown as { value: number },
  params: null as unknown as { value: Record<string, unknown> },
}))

vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { kind: 'recent' }, query: {} }),
  RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' },
}))

vi.mock('@/composables/queries', () => ({
  useRomListQuery: (params: () => Record<string, unknown>) => {
    // The view builds its request from the picked sort, so the test reads the
    // request rather than trusting the grid to have asked for the right thing.
    state.params = { get value() { return params() } } as unknown as { value: Record<string, unknown> }
    return {
      roms: state.roms,
      total: state.total,
      isPending: ref(false),
      stale: ref(false),
      refetch: async () => {},
    }
  },
  useInstallsQuery: () => ({
    installs: ref([]),
    history: ref([]),
    isPending: ref(false),
    refetch: async () => {},
  }),
  useGenresQuery: () => ({ options: ref([]), data: ref(null) }),
}))

vi.mock('@/composables/useDownloads', () => ({ useDownloadsStore: () => ({ jobs: ref([]) }) }))
vi.mock('@/composables/useStatus', () => ({ useStatusStore: () => ({ emulationReady: ref(true) }) }))
vi.mock('@/api/client', () => ({ api: { virtualCollections: async () => ({ collections: [] }) } }))

import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'
import AllView from '@/views/AllView.vue'

function mountView() {
  return mount(AllView, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient: createQueryClient() }] as [typeof VueQueryPlugin, { queryClient: ReturnType<typeof createQueryClient> }]],
      stubs: {
        RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' },
        Select: {
          name: 'Select',
          props: ['modelValue', 'options', 'optionLabel', 'optionValue'],
          emits: ['update:model-value'],
          template: '<div class="select-stub" :data-value="modelValue" />',
        },
        ViewToggle: true,
        GameCard: { props: ['rom'], template: '<div class="game-card" :data-rom="rom.id" />' },
        GameRow: { props: ['rom'], template: '<div class="game-row" :data-rom="rom.id" />' },
        PageHeader: { props: ['eyebrow', 'title', 'sub'], template: '<header><slot name="actions" /></header>' },
        PageSkeleton: true,
        GenreFilter: true,
        EmptyState: true,
        CollectionCard: true,
      },
    },
  })
}

function rom(id: number, name: string, platform: string, slug: string): Record<string, unknown> {
  return { id, name, platform_name: platform, platform_fs_slug: slug }
}

describe('Recently added with a platform sort', () => {
  beforeEach(() => {
    localStorage.clear()
    // Already in the order the server sends for `sort=platform`: platform A–Z,
    // then name inside each, and the row with no platform last.
    state.roms = ref([
      rom(1, 'Sonic the Hedgehog', 'Genesis', 'genesis'),
      rom(2, 'Battletoads', 'NES', 'nes'),
      rom(3, 'Zelda II', 'NES', 'nes'),
      rom(4, 'Mystery Disc', '', ''),
    ])
    state.total = ref(4)
  })

  it('opens on newest and asks the server for it', async () => {
    const wrapper = mountView()
    await nextTick()
    expect(state.params.value.sort).toBe('newest')
    expect(wrapper.findAll('.platform-head')).toHaveLength(0)
    expect(wrapper.findAll('.letter-head')).toHaveLength(0)
  })

  it('asks for platform order and sections the page under platform headings', async () => {
    const wrapper = mountView()
    await nextTick()

    wrapper.getComponent({ name: 'Select' }).vm.$emit('update:model-value', 'platform')
    await nextTick()

    expect(state.params.value.sort).toBe('platform')
    expect(wrapper.findAll('.platform-head .platform-mark').map((head) => head.text()))
      .toEqual(['Genesis', 'NES', 'Other platforms'])
    expect(wrapper.findAll('.platform-head .count').map((count) => count.text()))
      .toEqual(['1 game', '2 games', '1 game'])
    expect(wrapper.findAll('.game-card').map((card) => card.attributes('data-rom'))).toEqual(['1', '2', '3', '4'])
  })

  it('links a heading to its platform and leaves the unplatformed heading plain', async () => {
    const wrapper = mountView()
    await nextTick()
    wrapper.getComponent({ name: 'Select' }).vm.$emit('update:model-value', 'platform')
    await nextTick()

    const links = wrapper.findAll('.platform-head a.platform-mark')
    expect(links.map((link) => link.text())).toEqual(['Genesis', 'NES'])
    expect(links.map((link) => link.attributes('href'))).toEqual(['/platform/genesis', '/platform/nes'])
    expect(wrapper.findAll('.platform-head span.platform-mark').map((mark) => mark.text())).toEqual(['Other platforms'])
  })

  it('keeps the pick across a reload, per shelf', async () => {
    const first = mountView()
    await nextTick()
    first.getComponent({ name: 'Select' }).vm.$emit('update:model-value', 'platform')
    await nextTick()
    first.unmount()

    const second = mountView()
    await nextTick()
    expect(state.params.value.sort).toBe('platform')
    expect(second.findAll('.platform-head')).toHaveLength(3)
  })

  it('says so when the shelf stops short of the whole library', async () => {
    state.total = ref(1204)
    const wrapper = mountView()
    await nextTick()
    expect(wrapper.text()).toContain('Showing the newest 4 of 1204 games.')
  })
})
