/**
 * Set up with your phone (#624): the setup wizard's QR screen opens the
 * arcade's link listener, follows its state, and closes it on the way out.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive, ref } from 'vue'

const route = reactive({ query: {} as Record<string, string> })
const replace = vi.fn()
vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return { ...actual, useRoute: () => route, useRouter: () => ({ replace }) }
})

const api = vi.hoisted(() => ({
  linkOpen: vi.fn(),
  linkStatus: vi.fn(),
  linkClose: vi.fn(),
  emulationLayout: vi.fn(),
  saveConfig: vi.fn(),
  readLibrary: vi.fn(async () => ({ games: 3, platforms: 1 })),
  libraryProgress: vi.fn(),
}))
vi.mock('@/api/client', () => ({ api }))

const load = vi.fn()
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: ref({ configured: false }),
    server: ref({ url: '', name: '' }),
    load,
  }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: vi.fn() }) }))

import SetupView from '@/views/SetupView.vue'

const opened = {
  url: 'rommarcade://link?v=1',
  qr_svg: '<svg data-qr="1"></svg>',
  address: '192.168.1.5:41234',
  port: 41234,
  name: 'cabinet',
  expires_in: 600,
  state: { phase: 'waiting', expires_in: 600 },
}

function render() {
  return mount(SetupView, {
    global: { stubs: { InputText: true, Select: true, AppIcon: true } },
  })
}

describe('SetupView, set up with your phone', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    route.query = {}
    api.linkOpen.mockResolvedValue(opened)
    api.linkClose.mockResolvedValue({ ok: true })
    api.emulationLayout.mockResolvedValue(null)
    api.saveConfig.mockResolvedValue({ config: {} })
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.clearAllMocks()
  })

  it('shows the QR code, the name and the address when Desktop is picked', async () => {
    const wrapper = render()
    await flushPromises()
    await wrapper.get('[data-machine="desktop"]').trigger('click')
    await flushPromises()
    expect(api.linkOpen).toHaveBeenCalledOnce()
    expect(wrapper.find('[data-qr="1"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('cabinet')
    expect(wrapper.text()).toContain('Scan this with the RomMArcade app on your phone.')
    expect(wrapper.text()).toContain('192.168.1.5:41234')
  })

  it('opens straight on the phone screen when asked to, and closes the port without a phone', async () => {
    route.query = { phone: '1' }
    const wrapper = render()
    await flushPromises()
    expect(api.linkOpen).toHaveBeenCalledOnce()
    await wrapper.get('[data-test="without-phone"]').trigger('click')
    await flushPromises()
    expect(api.linkClose).toHaveBeenCalledOnce()
    expect(wrapper.find('#setupUrl').exists()).toBe(true)
  })

  it('follows the pairing to linked and goes on to the library and the game folders', async () => {
    route.query = { phone: '1' }
    api.linkStatus
      .mockResolvedValueOnce({ phase: 'pairing', server: 'https://romm.home', user_code: 'WXYZ-1234' })
      .mockResolvedValueOnce({ phase: 'linked', server: 'https://romm.home', user: 'james' })
    const wrapper = render()
    await flushPromises()
    await vi.advanceTimersByTimeAsync(1000)
    expect(wrapper.text()).toContain('WXYZ-1234')
    expect(wrapper.text()).toContain('Approve this machine on your phone')
    await vi.advanceTimersByTimeAsync(1000)
    expect(wrapper.get('[data-test="link-line"]').text()).toBe('Linked to https://romm.home as james')
    expect(load).toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1500)
    expect(wrapper.get('[data-test="library-total"]').text()).toBe('3 games on 1 platform')
    await wrapper.get('[data-test="library-next"]').trigger('click')
    await vi.advanceTimersByTimeAsync(0)
    expect(wrapper.text()).toContain('4 · Where games live')
  })

  it('says when the phone declined and offers a new code', async () => {
    route.query = { phone: '1' }
    api.linkStatus.mockResolvedValueOnce({ phase: 'denied' })
    const wrapper = render()
    await flushPromises()
    await vi.advanceTimersByTimeAsync(1000)
    expect(wrapper.text()).toContain('Your phone declined.')
    expect(wrapper.find('[data-qr="1"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('New code')
  })

  it('closes the listener when the screen goes away', async () => {
    route.query = { phone: '1' }
    const wrapper = render()
    await flushPromises()
    wrapper.unmount()
    await flushPromises()
    expect(api.linkClose).toHaveBeenCalledOnce()
  })
})
