import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { ref } from 'vue'
import type { AppConfig, RemoteInstallStatus } from '@/api/types'

const remoteInstalls = vi.hoisted(() => vi.fn())
const saveConfig = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => vi.fn())
const shell = vi.hoisted(() => ({ phone: false }))
const config = ref<AppConfig>({})
vi.mock('@/api/client', () => ({ api: { remoteInstalls } }))
vi.mock('@/composables/useStatus', () => ({ useStatusStore: () => ({ config, saveConfig }) }))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast }) }))
vi.mock('@/lib/tauri', () => ({ isPhone: () => shell.phone }))

import RemoteInstalls from '@/components/settings/RemoteInstalls.vue'

const ToggleSwitch = {
  props: ['modelValue', 'disabled'],
  emits: ['update:modelValue'],
  template: '<input type="checkbox" :checked="modelValue" :disabled="disabled" @change="$emit(\'update:modelValue\', !modelValue)" />',
}

async function show(state: RemoteInstallStatus['state'], device: string | null = 'Den') {
  remoteInstalls.mockResolvedValue({ enabled: true, state, device })
  const wrapper = mount(RemoteInstalls, { props: { signIn: 'a' }, global: { stubs: { ToggleSwitch } } })
  await flushPromises()
  return wrapper
}

describe('installs sent from RomM', () => {
  beforeEach(() => {
    remoteInstalls.mockReset()
    saveConfig.mockReset()
    toast.mockReset()
    config.value = {}
    shell.phone = false
  })

  it('is on without being chosen, and names the machine as RomM does', async () => {
    const wrapper = await show('on')
    expect((wrapper.get('[data-test="remote-installs"]').element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.get('[data-test="remote-state"]').text()).toBe('Ready. RomM lists this machine as Den.')
    expect(wrapper.find('[data-test="remote-pair"]').exists()).toBe(false)
  })

  it('offers pairing only when that is what is missing', async () => {
    const wrapper = await show('pair', null)
    expect(wrapper.get('[data-test="remote-state"]').text()).toContain('was paired with it')
    await wrapper.get('[data-test="remote-pair"]').trigger('click')
    expect(wrapper.emitted('pair')).toHaveLength(1)

    for (const [state, words] of [['old', '5.4.0'], ['disabled', 'turned off'], ['offline', "didn't answer"], ['storage', 'Android']] as const) {
      const other = await show(state)
      expect(other.get('[data-test="remote-state"]').text()).toContain(words)
      expect(other.find('[data-test="remote-pair"]').exists()).toBe(false)
    }
  })

  it('saves the switch, then asks RomM again', async () => {
    const wrapper = await show('on')
    saveConfig.mockImplementation(async (next: AppConfig) => { config.value = next })
    await wrapper.get('[data-test="remote-installs"]').trigger('change')
    await flushPromises()
    expect(saveConfig).toHaveBeenCalledWith({ downloads: { from_romm: false } })
    expect(remoteInstalls).toHaveBeenCalledTimes(2)
    // Off says nothing about RomM: there is nothing to put right.
    expect(wrapper.find('[data-test="remote-state"]').exists()).toBe(false)
  })

  it('stays as it was when saving is refused', async () => {
    const wrapper = await show('on')
    saveConfig.mockRejectedValue(new Error('Enter the PIN first.'))
    await wrapper.get('[data-test="remote-installs"]').trigger('change')
    await flushPromises()
    expect(toast).toHaveBeenCalledWith('Enter the PIN first.', 'bad')
    expect(remoteInstalls).toHaveBeenCalledTimes(1)
  })

  it('asks again after a new sign-in, and says when that fails', async () => {
    const wrapper = await show('pair')
    remoteInstalls.mockRejectedValue(new Error('RomM did not answer.'))
    await wrapper.setProps({ signIn: 'b' })
    await flushPromises()
    expect(remoteInstalls).toHaveBeenCalledTimes(2)
    expect(wrapper.get('[data-test="remote-state"]').text()).toBe('RomM did not answer.')
  })

  it('says what a phone needs', async () => {
    shell.phone = true
    const wrapper = await show('on')
    expect(wrapper.text()).toContain('running and open')
    expect(wrapper.text()).toContain('lists this phone as Den')
  })
})
