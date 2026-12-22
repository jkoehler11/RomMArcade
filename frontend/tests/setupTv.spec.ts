/**
 * A TV's first run: an arcade with the phone's code showing from the start, and
 * Android's file permission in place of the game folders.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { reactive, ref } from 'vue'

const route = reactive({ query: {} as Record<string, string> })
vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return { ...actual, useRoute: () => route, useRouter: () => ({ replace: vi.fn() }) }
})
vi.mock('@/lib/tauri', async (original) => ({
  ...(await original<object>()), isTv: () => true, isPhone: () => false, isAndroidShell: () => true, isTauri: () => true,
}))
vi.mock('@/lib/setupThen', () => ({ setupThen: () => 'bigpicture' }))

const api = vi.hoisted(() => ({
  linkOpen: vi.fn(),
  linkStatus: vi.fn(),
  linkClose: vi.fn(),
  emulationLayout: vi.fn(),
  setEmulationLayout: vi.fn(),
  saveConfig: vi.fn(),
  androidStorage: vi.fn(),
  androidAskStorage: vi.fn(),
}))
vi.mock('@/api/client', () => ({ api, ApiError: class extends Error {} }))

const status = ref<Record<string, unknown>>({ configured: false })
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status, server: ref({ url: '', name: '' }), config: ref({}), windowPreview: ref(false), load: vi.fn(), setFullscreen: vi.fn(),
  }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: vi.fn() }) }))

import SetupView from '@/views/SetupView.vue'
import { pressTvBack } from '@/lib/tvBack'

const code = (id: string) => ({
  url: 'rommarcade://link?v=1', qr_svg: `<svg data-qr="${id}"></svg>`, address: '192.168.1.5:41234', port: 41234,
  name: 'Living Room TV', expires_in: 600, state: { phase: 'waiting', expires_in: 600 },
})
const went = vi.fn()
let wrapper: VueWrapper | undefined

async function open(): Promise<VueWrapper> {
  wrapper = mount(SetupView, {
    props: { firstRun: true },
    attachTo: document.body,
    global: { stubs: { InputText: true, Select: true, AppIcon: true } },
  })
  await flushPromises()
  return wrapper
}

async function linked(): Promise<void> {
  api.linkStatus.mockResolvedValue({ phase: 'linked', server: 'http://romm.local', user: 'me' })
  await vi.advanceTimersByTimeAsync(1000)
  await vi.advanceTimersByTimeAsync(1500)
  await flushPromises()
}

describe('the first run on a TV', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    status.value = { configured: false }
    api.linkOpen.mockResolvedValue(code('1'))
    api.linkClose.mockResolvedValue({ ok: true })
    api.linkStatus.mockResolvedValue({ phase: 'waiting', expires_in: 500 })
    api.emulationLayout.mockResolvedValue({ preset: 'default', root: '/storage/emulated/0/RomMArcade', presets: [] })
    api.setEmulationLayout.mockResolvedValue({})
    api.saveConfig.mockResolvedValue({ config: {} })
    api.androidStorage.mockResolvedValue({ granted: true })
    vi.stubGlobal('location', { ...window.location, replace: went })
  })
  afterEach(() => {
    wrapper?.unmount()
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.clearAllMocks()
  })

  it('is an arcade with the code already up, and asks nothing first', async () => {
    const page = await open()
    expect(api.saveConfig).toHaveBeenCalledWith({ setup: { machine: 'arcade' }, ui: { start_big_picture: true } })
    expect(page.find('[data-qr="1"]').exists()).toBe(true)
    expect(page.find('[data-machine]').exists()).toBe(false)
    expect(page.text()).toContain('Living Room TV')
  })

  it('shows the code even when the choice could not be saved', async () => {
    api.saveConfig.mockRejectedValueOnce(new Error('disk full'))
    expect((await open()).find('[data-qr="1"]').exists()).toBe(true)
  })

  it('puts up a new code when the old one runs out', async () => {
    const page = await open()
    api.linkOpen.mockResolvedValue(code('2'))
    api.linkStatus.mockResolvedValueOnce({ phase: 'expired' })
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(page.find('[data-qr="2"]').exists()).toBe(true)
  })

  it('goes on to Big Picture by itself when emulators can read the games', async () => {
    await open()
    await linked()
    expect(api.setEmulationLayout).toHaveBeenCalledOnce()
    expect(api.saveConfig).toHaveBeenCalledWith({ setup: { finished: true } })
    expect(went).toHaveBeenCalledWith('/bigpicture?free=1')
  })

  it('asks for file access, and goes on when it comes back allowed', async () => {
    api.androidStorage.mockResolvedValue({ granted: false })
    api.androidAskStorage.mockResolvedValue({ opened: true })
    const page = await open()
    await linked()
    expect(went).not.toHaveBeenCalled()
    expect((document.activeElement as HTMLElement).dataset.test).toBe('allow-files')
    await page.get('[data-test="allow-files"]').trigger('click')
    await flushPromises()
    expect(page.find('[data-test="tv-files-command"]').exists()).toBe(false)
    api.androidStorage.mockResolvedValue({ granted: true })
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(went).toHaveBeenCalledWith('/bigpicture?free=1')
  })

  it('names the command on a TV without the page, and can be put off', async () => {
    api.androidStorage.mockResolvedValue({ granted: false })
    api.androidAskStorage.mockResolvedValue({ opened: false, command: 'adb shell appops set' })
    const page = await open()
    await linked()
    expect((document.activeElement as HTMLElement).dataset.test).toBe('allow-files')
    await page.get('[data-test="allow-files"]').trigger('click')
    await flushPromises()
    expect(page.get('[data-test="tv-files-command"]').text()).toBe('adb shell appops set')
    expect((document.activeElement as HTMLElement).dataset.test).toBe('tv-finish')
    await page.get('[data-test="tv-finish"]').trigger('click')
    await flushPromises()
    expect(api.setEmulationLayout).not.toHaveBeenCalled()
    expect(went).toHaveBeenCalledWith('/bigpicture?free=1')
  })

  it('goes back from typing the address to the code, and from the code out of the app', async () => {
    const page = await open()
    expect(pressTvBack()).toBe(false)
    await page.get('[data-test="without-phone"]').trigger('click')
    await flushPromises()
    expect(page.find('#setupUrl').exists()).toBe(true)
    expect(pressTvBack()).toBe(true)
    await flushPromises()
    expect(page.find('[data-qr="1"]').exists()).toBe(true)
  })
})
