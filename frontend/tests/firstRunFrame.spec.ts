/**
 * The first-run window is always a window: it leaves full screen, even on a
 * machine set to open in Big Picture, and Big Picture takes the screen after.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { ref } from 'vue'

const tauri = vi.hoisted(() => ({ fullscreen: vi.fn(), android: false }))
vi.mock('@/lib/tauri', () => ({
  isTauri: () => true,
  isAndroidShell: () => tauri.android,
  tauriWindowFullscreen: tauri.fullscreen,
}))
const setFullscreen = vi.fn()
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ status: ref({}), windowPreview: ref(false), setFullscreen }),
}))

import FirstRunFrame from '@/components/setup/FirstRunFrame.vue'

const mountFrame = () => mount(FirstRunFrame, {
  props: { steps: 4, current: 2 },
  slots: { default: '<p class="inside">setup</p>' },
  global: { stubs: { WindowControls: true, TauriResizeEdges: true } },
})

describe('FirstRunFrame', () => {
  it('leaves full screen and draws the setup with its own window controls', async () => {
    tauri.fullscreen.mockResolvedValue({ supported: true, fullscreen: false })
    const wrapper = mountFrame()
    await flushPromises()
    expect(tauri.fullscreen).toHaveBeenCalledWith(false)
    expect(setFullscreen).toHaveBeenCalledWith(false)
    expect(wrapper.find('.inside').exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'WindowControls' }).exists()).toBe(true)
    const dots = wrapper.findAll('[data-test="first-run-dots"] i')
    expect(dots.map((dot) => dot.classes().join(' '))).toEqual(['past', 'past', 'on', ''])
  })

  it('still shows the setup when the window cannot leave full screen', async () => {
    tauri.fullscreen.mockRejectedValue(new Error('no'))
    const wrapper = mountFrame()
    await flushPromises()
    expect(wrapper.find('.inside').exists()).toBe(true)
  })
})
