/**
 * #46, Settings half: the Platforms tab read "No platforms yet." while its
 * query was still open — the same false statement the Jukebox made, one tab
 * over.  The states are driven through the query's own flags here because
 * PlatformSettings takes the query as a composable, not from the API client.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const queryState = vi.hoisted(() => ({
  platforms: null as unknown as { value: unknown[] },
  isPending: null as unknown as { value: boolean },
  isSuccess: null as unknown as { value: boolean },
  isError: null as unknown as { value: boolean },
  error: null as unknown as { value: Error | null },
  refetch: vi.fn(),
}))

vi.mock('@/composables/queries', () => ({ usePlatformsQuery: () => queryState }))
vi.mock('@/api/client', async (original) => ({
  ...(await original<typeof import('@/api/client')>()),
  api: { saveConfig: async () => ({}) },
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    config: ref({ platforms: { hidden: [] } }),
    status: ref({ hardware: { label: 'this host' } }),
    refreshConfig: async () => {},
  }),
}))

import { ApiError } from '@/api/client'
import PlatformSettings from '@/components/settings/PlatformSettings.vue'

function mountView() {
  const queryClient = new QueryClient()
  return mount(PlatformSettings, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { ToggleSwitch: true },
    },
  })
}

describe('PlatformSettings states', () => {
  beforeEach(() => {
    queryState.platforms = ref([])
    queryState.isPending = ref(false)
    queryState.isSuccess = ref(false)
    queryState.isError = ref(false)
    queryState.error = ref(null)
    queryState.refetch.mockReset()
  })

  it('shows a placeholder, not "No platforms yet", while the query is open', () => {
    queryState.isPending = ref(true)

    const wrapper = mountView()

    expect(wrapper.text()).not.toContain('No platforms yet')
    expect(wrapper.text()).toContain('Reading platforms from RomM')
    expect(wrapper.text()).not.toMatch(/0 hidden · 0 shown/)
    expect(wrapper.find('[aria-busy="true"]').exists()).toBe(true)
  })

  it('offers the empty state, with an action, only after a successful empty answer', () => {
    queryState.isSuccess = ref(true)

    const wrapper = mountView()

    const empty = wrapper.find('[data-testid="platforms-empty"]')
    expect(empty.exists()).toBe(true)
    expect(empty.find('button').text()).toContain('Check again')
  })

  it('does not claim the list is empty when the read failed', () => {
    queryState.isError = ref(true)
    queryState.error = ref(new ApiError('offline', 502))

    const wrapper = mountView()

    expect(wrapper.text()).toContain("The list of platforms didn't load")
    expect(wrapper.text()).not.toContain('PIN')
    expect(wrapper.find('[data-testid="platforms-empty"]').exists()).toBe(false)
  })

  it('asks for the PIN only when the cabinet lock refused the list', () => {
    queryState.isError = ref(true)
    queryState.error = ref(new ApiError('locked', 423, { kiosk: true }))

    expect(mountView().text()).toContain('Kiosk mode is on. Enter the PIN')
  })
})
