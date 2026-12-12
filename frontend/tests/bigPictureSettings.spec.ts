/**
 * #279: the cabinet's platform list used to express "everything" as an empty
 * multi-select, which is the widest possible setting reached by clearing the
 * last box.  It is an explicit choice now, and clearing the last tick is
 * refused in words rather than silently meaning "all".
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { computed, ref } from 'vue'

const state = vi.hoisted(() => ({
  platforms: null as unknown as { value: unknown[] },
  saveConfig: null as unknown as ReturnType<typeof vi.fn>,
  status: null as unknown as { value: Record<string, unknown> },
}))

const saveConfig = vi.fn(async (_body: unknown) => ({}))

vi.mock('@/composables/queries', () => ({ usePlatformsQuery: () => state }))
vi.mock('@/api/client', () => ({ api: { saveConfig: (body: unknown) => saveConfig(body) } }))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: state.status,
    config: ref({}),
    refreshStatus: async () => {},
  }),
}))
vi.mock('@/api/keys', () => ({ keys: { platforms: ['platforms'] } }))

import KioskSettings from '@/components/settings/KioskSettings.vue'

function mountView(kiosk: Record<string, unknown>) {
  state.status = ref({ kiosk })
  state.platforms = ref([
    { id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 4 },
    { id: 2, fs_slug: 'gba', display_name: 'Game Boy Advance', game_count: 2 },
  ])
  const queryClient = new QueryClient()
  return mount(KioskSettings, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { ToggleSwitch: true, PinDialog: true },
    },
  })
}

beforeEach(() => {
  saveConfig.mockClear()
})

describe('Big Picture settings', () => {
  it('names the screen Big Picture and offers the wide state as a choice', () => {
    const wrapper = mountView({ enabled: true, has_pin: true, platforms: ['snes'] })
    expect(wrapper.text()).toContain('Big Picture')
    expect(wrapper.text()).toContain('All platforms')
    // The cabinet curates the RomM library, not the machine: "device" sent an
    // operator looking at the wrong box.
    expect(wrapper.text()).toContain('show every platform in your RomM library')
    // Checked state is derived from the empty allowlist, not a second setting.
    const toggles = wrapper.findAllComponents({ name: 'ToggleSwitch' })
    expect(toggles.at(0)?.props('modelValue')).toBe(false)
  })

  it('shows All platforms as on when the allowlist is empty', () => {
    const wrapper = mountView({ enabled: true, has_pin: true, platforms: [] })
    const toggles = wrapper.findAllComponents({ name: 'ToggleSwitch' })
    expect(toggles.at(0)?.props('modelValue')).toBe(true)
  })

  it('refuses to empty the list in words, and saves nothing', async () => {
    const wrapper = mountView({ enabled: true, has_pin: true, platforms: ['gba'] })
    const toggles = wrapper.findAllComponents({ name: 'ToggleSwitch' })
    // Untick the only allowed platform (GBA, the second row): that would mean
    // "everything", so it is refused in words instead.
    await toggles.at(2)?.vm.$emit('update:modelValue', false)
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('Tick All platforms to show everything, or pick at least one.')
    expect(saveConfig).not.toHaveBeenCalled()
  })

  it('turning All platforms on writes the empty allowlist', async () => {
    const wrapper = mountView({ enabled: true, has_pin: true, platforms: ['gba'] })
    const all = wrapper.findAllComponents({ name: 'ToggleSwitch' }).at(0)
    await all?.vm.$emit('update:modelValue', true)
    expect(saveConfig).toHaveBeenCalledWith({ lock: { platforms: [] } })
  })
})
