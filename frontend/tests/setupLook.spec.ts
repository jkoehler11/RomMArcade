/** The setup's last step (#268): a theme and how much the app moves. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { ref } from 'vue'

const api = vi.hoisted(() => ({ themes: vi.fn(), themeStore: vi.fn(), themeInstall: vi.fn(), saveConfig: vi.fn() }))
vi.mock('@/api/client', () => ({ api }))
const config = ref<Record<string, unknown>>({})
vi.mock('@/composables/useStatus', () => ({ useStatusStore: () => ({ config }) }))

import LookStep from '@/components/setup/LookStep.vue'

const colors = { background: '#170b2b', panel: '#241340', text: '#fff3fb', accent: '#ff6ec7' }
const entry = (id: string) => ({ id, manifest: { name: id, colors }, files: [], error: '' })
const offer = (id: string) => ({ id, name: id, author: '', description: '', colors, preview: false, size: 1, state: '' })

let step: VueWrapper
async function open(props: Record<string, unknown> = {}): Promise<void> {
  step = mount(LookStep, { props, global: { stubs: { AppIcon: true } } })
  await flushPromises()
}
const press = async (selector: string) => { await step.get(selector).trigger('click'); await flushPromises() }
const checked = () => step.findAll('[aria-checked="true"]').map((one) => one.attributes('data-theme-id') ?? one.attributes('data-effects'))

describe('the look step', () => {
  beforeEach(() => {
    config.value = {}
    api.themes.mockResolvedValue({ folder: '', themes: [entry('mine')] })
    api.themeStore.mockResolvedValue({ themes: [offer('dusk')] })
    api.themeInstall.mockResolvedValue({ ok: true })
    api.saveConfig.mockResolvedValue({ config: {} })
  })
  afterEach(() => { step.unmount(); vi.resetAllMocks() })

  it('starts on what is set, and writes nothing when that stays', async () => {
    await open()
    expect(checked()).toEqual(['', ''])
    await press('[data-test="look-done"]')
    expect(api.saveConfig).not.toHaveBeenCalled()
    expect(step.emitted('done')).toHaveLength(1)
  })

  it('gets a store theme and saves only once the step is confirmed', async () => {
    await open()
    await press('[data-theme-id="dusk"]')
    await press('[data-effects="low"]')
    expect(checked()).toEqual(['dusk', 'low'])
    expect(api.themeInstall).not.toHaveBeenCalled()
    await press('[data-test="look-done"]')
    expect(api.themeInstall).toHaveBeenCalledExactlyOnceWith('dusk')
    expect(api.saveConfig).toHaveBeenCalledExactlyOnceWith({ ui: { app_theme: 'dusk', perf: 'low' } })
    expect(step.emitted('done')).toHaveLength(1)
  })

  it('dresses Big Picture too on an arcade', async () => {
    await open({ arcade: true })
    await press('[data-theme-id="mine"]')
    await press('[data-test="look-done"]')
    expect(api.themeInstall).not.toHaveBeenCalled()
    expect(api.saveConfig).toHaveBeenCalledWith({ ui: { app_theme: 'mine', big_picture_theme: 'mine' } })
  })

  it('goes on without the store, and stays when a theme cannot be fetched', async () => {
    api.themeStore.mockRejectedValueOnce(new Error("The theme store didn't answer"))
    await open()
    expect(step.get('[data-test="store-problem"]').text()).toContain("The theme store didn't answer. So only")
    expect(step.find('[data-theme-id=""]').exists()).toBe(true)
    step.unmount()
    api.themeInstall.mockRejectedValue(new Error('No connection'))
    await open()
    await press('[data-theme-id="dusk"]')
    await press('[data-test="look-done"]')
    expect(step.get('[data-test="look-problem"]').text()).toContain("No connection. The look isn't saved.")
    expect(api.saveConfig).not.toHaveBeenCalled()
    expect(step.emitted('done')).toBeUndefined()
  })
})
