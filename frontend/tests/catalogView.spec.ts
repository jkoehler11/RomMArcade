/**
 * The catalog page: a filter strip above the whole-library cover grid.  Every
 * control has to reach the request `/api/roms` actually takes (platform, genre,
 * sort), the choice has to survive a reload, and the zero/error states have to
 * name what happened instead of drawing an empty shelf.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'

const h = vi.hoisted(() => ({
  platforms: null as unknown as Record<string, unknown>,
  genres: null as unknown as Record<string, unknown>,
  roms: null as unknown as Record<string, unknown>,
  lastOptions: null as unknown as Record<string, unknown>,
  apiRoms: null as unknown as ReturnType<typeof vi.fn>,
}))

vi.mock('@tanstack/vue-query', () => ({
  useInfiniteQuery: (options: Record<string, unknown>) => {
    h.lastOptions = options
    return h.roms
  },
}))
vi.mock('@/composables/queries', () => ({
  usePlatformsQuery: () => h.platforms,
  useGenresQuery: () => h.genres,
}))
vi.mock('@/composables/useDownloads', () => ({
  useDownloadsStore: () => ({ jobs: ref([]) }),
}))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ emulationReady: ref(true) }),
}))
vi.mock('@/api/client', () => ({
  api: {
    roms: (params: unknown) => (h.apiRoms as unknown as (p: unknown) => unknown)(params),
  },
}))

import LibraryView from '@/views/LibraryView.vue'

function makeQuery(options: {
  items?: Array<Record<string, unknown>>
  total?: number
  pending?: boolean
  error?: Error | null
  hasNextPage?: boolean
} = {}) {
  const items = options.items ?? []
  const total = options.total ?? items.length
  const pending = options.pending ?? false
  const error = options.error ?? null
  const hasNextPage = options.hasNextPage ?? false
  return {
    data: ref({ pages: [{ items, total, limit: 150, offset: 0 }] }),
    isPending: ref(pending),
    isError: ref(Boolean(error)),
    error: ref(error),
    hasNextPage: ref(hasNextPage),
    isFetchingNextPage: ref(false),
    fetchNextPage: vi.fn(),
    refetch: vi.fn(),
  }
}

function mountView() {
  return mount(LibraryView, {
    global: {
      stubs: {
        RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' },
        Select: {
          name: 'Select',
          props: ['modelValue', 'options', 'optionLabel', 'optionValue', 'placeholder'],
          emits: ['update:model-value'],
          template: '<div class="select-stub" :data-value="modelValue" />',
        },
        FilterSelect: {
          name: 'FilterSelect',
          props: ['modelValue', 'options', 'label'],
          emits: ['update:model-value'],
          template: '<div class="filter-stub" />',
        },
        GameGrid: {
          props: ['roms', 'mode', 'showPlay', 'grouping'],
          template: '<div class="grid-stub" :data-count="roms.length" :data-sort="grouping" />',
        },
        ViewToggle: true,
        PageSkeleton: true,
      },
    },
  })
}

function store(data: Record<string, unknown>): void {
  localStorage.setItem('rommarcade.catalog', JSON.stringify({ platforms: [], genres: [], sort: 'name', ...data }))
}

function saved(): Record<string, unknown> {
  return JSON.parse(localStorage.getItem('rommarcade.catalog') || '{}')
}

type View = ReturnType<typeof mountView>

const filter = (wrapper: View, label: string) => wrapper.findAllComponents({ name: 'FilterSelect' })
  .find((entry) => entry.props('label') === label)!

const pills = (wrapper: View) => wrapper.findAll('.filter-pill').map((pill) => pill.text().replace(' ×', ''))

async function pick(wrapper: View, label: string, values: string[]): Promise<void> {
  filter(wrapper, label).vm.$emit('update:model-value', values)
  await nextTick()
}

async function sortBy(wrapper: View, value: string): Promise<void> {
  wrapper.getComponent({ name: 'Select' }).vm.$emit('update:model-value', value)
  await nextTick()
}

describe('LibraryView catalog', () => {
  beforeEach(() => {
    localStorage.clear()
    h.apiRoms = vi.fn(async () => ({ items: [], total: 0, limit: 150, offset: 0 }))
    h.platforms = {
      platforms: ref([
        { id: 13, name: 'NES', slug: 'nes', fs_slug: 'nes', game_count: 10 },
        { id: 6, name: 'SNES', slug: 'snes', fs_slug: 'snes', game_count: 8 },
        { id: 11, name: 'Dreamcast', slug: 'dreamcast', fs_slug: 'dreamcast', game_count: 0 },
        { id: 1, name: 'Tools', slug: 'tools', fs_slug: 'tools', game_count: 4, is_game_platform: false },
      ]),
      refetch: vi.fn(),
    }
    h.genres = {
      options: ref([
        { name: 'Action', count: 6 },
        { name: 'Strategy', count: 2 },
      ]),
      refetch: vi.fn(),
    }
    h.roms = makeQuery({
      items: [
        { id: 1, name: 'ActRaiser', platform_name: 'Super Nintendo Entertainment System' },
        { id: 2, name: '1942', platform_name: 'Nintendo Entertainment System' },
      ],
      total: 18,
    })
  })

  it('offers only game platforms and asks /api/roms for every one picked', async () => {
    const wrapper = mountView()
    await nextTick()
    expect(filter(wrapper, 'Platforms').props('options')).toEqual([
      { label: 'NES', value: 'nes', count: 10 },
      { label: 'SNES', value: 'snes', count: 8 },
    ])
    expect(pills(wrapper)).toEqual([])

    await pick(wrapper, 'Platforms', ['snes', 'nes'])
    expect(pills(wrapper)).toEqual(['SNES', 'NES'])
    expect(saved().platforms).toEqual(['snes', 'nes'])
    const options = h.lastOptions as { queryKey: { value: unknown[] }; queryFn: (ctx: { pageParam: number }) => Promise<unknown> }
    expect(JSON.stringify(options.queryKey.value)).toContain('"platform":["snes","nes"]')
    await options.queryFn({ pageParam: 0 })
    expect(h.apiRoms).toHaveBeenLastCalledWith(expect.objectContaining({
      platform: ['snes', 'nes'], limit: 150, offset: 0, sort: 'name', genre: [],
    }))

    await wrapper.get('[aria-label="Stop filtering by SNES"]').trigger('click')
    expect(saved().platforms).toEqual(['nes'])
    expect(pills(wrapper)).toEqual(['NES'])
  })

  it('sends genres and sort through the same query', async () => {
    const wrapper = mountView()
    await nextTick()
    expect(filter(wrapper, 'Genres').props('options')).toEqual([
      { label: 'Action', value: 'Action', count: 6 },
      { label: 'Strategy', value: 'Strategy', count: 2 },
    ])
    await pick(wrapper, 'Genres', ['Action', 'Strategy'])

    const sort = wrapper.getComponent({ name: 'Select' })
    expect(sort.props('modelValue')).toBe('name')
    expect((sort.props('options') as Array<{ value: string }>).map((option) => option.value))
      .toEqual(['name', 'newest', 'released', 'rating', 'length', 'size', 'platform'])
    await sortBy(wrapper, 'newest')
    expect(sort.props('modelValue')).toBe('newest')

    const options = h.lastOptions as { queryFn: (ctx: { pageParam: number }) => Promise<unknown> }
    await options.queryFn({ pageParam: 150 })
    expect(h.apiRoms).toHaveBeenLastCalledWith(expect.objectContaining({
      platform: [], genre: ['Action', 'Strategy'], limit: 150, offset: 150, sort: 'newest',
    }))
    expect(saved()).toMatchObject({ genres: ['Action', 'Strategy'], sort: 'newest' })
    expect(wrapper.text()).toContain('18 games match the current filters')
  })

  it('keeps the genres when the platforms change, with both still shown as pills', async () => {
    store({ genres: ['Action'] })
    const wrapper = mountView()
    await nextTick()
    await pick(wrapper, 'Platforms', ['snes'])
    expect(saved()).toMatchObject({ platforms: ['snes'], genres: ['Action'] })
    expect(pills(wrapper)).toEqual(['SNES', 'Action'])
  })

  it('names the active filters when nothing matches and clears them on request', async () => {
    store({ platforms: ['snes', 'nes'], genres: ['Action'] })
    h.roms = makeQuery({ items: [], total: 0 })
    const wrapper = mountView()
    await nextTick()

    expect(wrapper.text()).toContain('No games match these filters')
    expect(wrapper.text()).toContain('No game in this library matches platform SNES or NES and genre Action.')

    const clear = wrapper.findAll('button').find((button) => button.text().startsWith('Clear filters'))!
    await clear.trigger('click')
    await nextTick()
    expect(saved()).toMatchObject({ platforms: [], genres: [] })
    expect(wrapper.text()).toContain('No games yet')
  })

  it('keeps the strip visible and shows the read error with Retry when /api/roms fails', async () => {
    h.roms = makeQuery({ pending: false, error: new Error('The RomM server did not answer.') })
    ;(h.roms as { isError: { value: boolean } }).isError.value = true
    const wrapper = mountView()
    await nextTick()

    expect(wrapper.find('.filter-strip').exists()).toBe(true)
    expect(wrapper.text()).toContain("Your library didn't load")
    expect(wrapper.text()).toContain('The RomM server did not answer.')
    const retry = wrapper.findAll('button').find((button) => button.text().trim() === 'Retry')!
    await retry.trigger('click')
    expect((h.roms as { refetch: ReturnType<typeof vi.fn> }).refetch).toHaveBeenCalled()
  })

  it('loads the next page from the end of the grid and groups by platform only for that sort', async () => {
    h.roms = makeQuery({
      items: [
        { id: 1, name: 'ActRaiser', platform_name: 'Super Nintendo Entertainment System' },
        { id: 2, name: '1942', platform_name: 'Nintendo Entertainment System' },
      ],
      total: 5,
      hasNextPage: true,
    })
    const wrapper = mountView()
    await nextTick()
    expect(wrapper.get('.grid-stub').attributes('data-sort')).toBe('none')
    expect(wrapper.text()).toContain('5 games in this RomM library')
    const more = wrapper.findAll('button').find((button) => button.text().startsWith('Load 3 more'))!
    await more.trigger('click')
    expect((h.roms as { fetchNextPage: ReturnType<typeof vi.fn> }).fetchNextPage).toHaveBeenCalled()

    await sortBy(wrapper, 'platform')
    expect(wrapper.get('.grid-stub').attributes('data-sort')).toBe('platform')
  })
})
