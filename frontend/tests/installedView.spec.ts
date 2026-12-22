import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'

const state = vi.hoisted(() => ({
  installs: null as unknown as { value: Record<string, unknown>[] },
  history: null as unknown as { value: Record<string, unknown>[] },
  platforms: null as unknown as { value: Record<string, unknown>[] },
}))

vi.mock('@/composables/queries', () => ({
  useInstallsQuery: () => ({
    installs: state.installs,
    history: state.history,
    isPending: ref(false),
    refetch: async () => {},
  }),
  usePlatformsQuery: () => ({ platforms: state.platforms, refetch: async () => {} }),
}))
vi.mock('@/composables/useDownloads', () => ({
  useDownloadsStore: () => ({ jobs: ref([]) }),
}))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ emulationReady: ref(true) }),
}))
vi.mock('@/composables/useToasts', () => ({
  useToasts: () => ({ toast: () => {} }),
}))
vi.mock('@/api/client', () => ({ api: { repairInstalls: async () => ({ removed: 0 }) } }))

import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'
import { LETTERS_FROM } from '@/lib/letters'
import InstalledView from '@/views/InstalledView.vue'

function mountView() {
  return mount(InstalledView, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient: createQueryClient() }] as [typeof VueQueryPlugin, { queryClient: ReturnType<typeof createQueryClient> }]],
      stubs: {
        RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' },
        // The select is PrimeVue's; the test drives the model directly.
        Select: {
          name: 'Select',
          props: ['modelValue', 'options', 'optionLabel', 'optionValue'],
          emits: ['update:model-value'],
          template: '<div class="select-stub" :data-value="modelValue" />',
        },
        ViewToggle: true,
        // Cards need a router; the grid's order and headings are what matters.
        GameCard: { props: ['rom'], template: '<div class="game-card" :data-rom="rom.id" />' },
        GameRow: { props: ['rom'], template: '<div class="game-row" :data-rom="rom.id" />' },
      },
    },
  })
}

describe('InstalledView', () => {
  beforeEach(() => {
    localStorage.clear()
    // The service hands installs back newest first.
    state.installs = ref([
      { rom_id: 1, name: 'Zaxxon', platform: 'arcade', installed_at: '2026-12-08T10:00:00Z' },
      { rom_id: 2, name: 'After Burner II', platform: 'arcade', installed_at: '2026-12-07T10:00:00Z' },
      { rom_id: 3, name: '1080 Snowboarding', platform: 'n64', installed_at: '2026-12-06T10:00:00Z' },
    ])
    state.history = ref([])
    state.platforms = ref([
      { id: 1, slug: 'arcade', fs_slug: 'arcade', display_name: 'Arcade' },
      { id: 2, slug: 'n64', fs_slug: 'n64', display_name: 'Nintendo 64' },
    ])
  })

  it('keeps a short A–Z list in one grid', async () => {
    const wrapper = mountView()
    await nextTick()
    expect(wrapper.findAll('.letter-head')).toHaveLength(0)
    expect(wrapper.findAll('.game-card')).toHaveLength(3)
  })

  it('opens a recently played game, and names its platform', async () => {
    state.history = ref([{ rom_id: 3, name: '1080 Snowboarding', platform: 'n64', played_at: '2026-12-09T10:00:00Z' }])
    const wrapper = mountView()
    await nextTick()
    const row = wrapper.get('a.file-row')
    expect(row.attributes('href')).toBe('/game/3')
    expect(row.text()).toContain('Nintendo 64')
  })

  it('sections a long A–Z order under letters, # last', async () => {
    state.installs = ref([
      ...state.installs.value,
      ...Array.from({ length: LETTERS_FROM }, (_, n) => ({ rom_id: 100 + n, name: `Zed ${n}`, platform: 'arcade', installed_at: '2026-12-01T10:00:00Z' })),
    ])
    const wrapper = mountView()
    await nextTick()
    expect(wrapper.findAll('.letter-head .letter-mark').map((head) => head.text())).toEqual(['A', 'Z', '#'])
  })

  it('drops the headings and keeps install order when sorting by newest', async () => {
    const wrapper = mountView()
    await nextTick()

    wrapper.getComponent({ name: 'Select' }).vm.$emit('update:model-value', 'newest')
    await nextTick()

    expect(wrapper.findAll('.letter-head')).toHaveLength(0)
    expect(wrapper.findAll('.game-card').map((card) => card.attributes('data-rom'))).toEqual(['1', '2', '3'])
  })

  it('puts the largest game first when sorting by size, and an unknown size last', async () => {
    state.installs = ref([
      { rom_id: 1, name: 'Unknown', platform: 'arcade' },
      { rom_id: 2, name: 'Small', platform: 'arcade', size: 900 },
      { rom_id: 3, name: 'Tie B', platform: 'n64', size: 5_000 },
      { rom_id: 4, name: 'Tie A', platform: 'arcade', size: 5_000 },
      { rom_id: 5, name: 'Large', platform: 'n64', size: 4_000_000_000 },
    ])
    const wrapper = mountView()
    await nextTick()

    const select = wrapper.getComponent({ name: 'Select' })
    expect(select.props('options')).toContainEqual({ label: 'Largest first', value: 'size' })
    select.vm.$emit('update:model-value', 'size')
    await nextTick()

    expect(wrapper.findAll('.letter-head, .platform-head')).toHaveLength(0)
    expect(wrapper.findAll('.game-card').map((card) => card.attributes('data-rom'))).toEqual(['5', '4', '3', '2', '1'])
  })

  it('sections platform order under platform names, in the order the sort made', async () => {
    const wrapper = mountView()
    await nextTick()

    wrapper.getComponent({ name: 'Select' }).vm.$emit('update:model-value', 'platform')
    await nextTick()

    expect(wrapper.findAll('.platform-head .platform-mark').map((head) => head.text()))
      .toEqual(['Arcade', 'Nintendo 64'])
    expect(wrapper.findAll('.platform-head .count').map((count) => count.text()))
      .toEqual(['2 games', '1 game'])
    // Inside a platform the name decides: After Burner II before Zaxxon.
    expect(wrapper.findAll('.game-card').map((card) => card.attributes('data-rom'))).toEqual(['2', '1', '3'])
  })

  it('puts an install whose platform the catalogue does not list in the last bucket', async () => {
    state.platforms = ref([])
    const wrapper = mountView()
    await nextTick()

    wrapper.getComponent({ name: 'Select' }).vm.$emit('update:model-value', 'platform')
    await nextTick()

    // No platform row to resolve a display name from, so each install shows the
    // slug it was installed under, and nothing is dropped.
    expect(wrapper.findAll('.platform-head .platform-mark').map((head) => head.text()))
      .toEqual(['arcade', 'n64'])
    expect(wrapper.findAll('.game-card')).toHaveLength(3)
  })
})
