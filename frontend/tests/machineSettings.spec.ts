/** Settings can change the machine later; that only flips the start setting (#623). */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { ref } from 'vue'
import PrimeVue from 'primevue/config'

const config = ref<Record<string, any>>({ setup: { machine: 'desktop' }, ui: { start_big_picture: false } })
const saveConfig = vi.fn(async (patch: Record<string, any>) => {
  config.value = { setup: { ...config.value.setup, ...patch.setup }, ui: { ...config.value.ui, ...patch.ui } }
  return config.value
})
vi.mock('@/composables/useStatus', () => ({ useStatusStore: () => ({ config, saveConfig }) }))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: vi.fn() }) }))

import MachineSettings from '@/components/settings/MachineSettings.vue'

describe('MachineSettings', () => {
  afterEach(() => vi.clearAllMocks())

  it('switching to Arcade turns on Big Picture at start, and nothing else', async () => {
    const wrapper = mount(MachineSettings, { global: { plugins: [PrimeVue] } })
    expect(wrapper.get('[data-machine="desktop"]').attributes('aria-checked')).toBe('true')
    await wrapper.get('[data-machine="arcade"]').trigger('click')
    await flushPromises()
    expect(saveConfig).toHaveBeenCalledWith({ setup: { machine: 'arcade' }, ui: { start_big_picture: true } })
    expect(wrapper.get('[data-machine="arcade"]').attributes('aria-checked')).toBe('true')
  })

  it('the start setting flips on its own without changing the machine', async () => {
    config.value = { setup: { machine: 'arcade' }, ui: { start_big_picture: true } }
    const wrapper = mount(MachineSettings, { global: { plugins: [PrimeVue] } })
    await wrapper.get('[data-test="start-big-picture"] input').setValue(false)
    await flushPromises()
    expect(saveConfig).toHaveBeenCalledWith({ ui: { start_big_picture: false } })
  })
})
