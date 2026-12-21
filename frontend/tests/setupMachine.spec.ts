/**
 * First run asks how the machine is played (#623): Arcade or Desktop, picked
 * with a mouse, the keyboard or a controller alone.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive, ref } from 'vue'
import type { PadEvent } from '@/lib/padIntent'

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
  setEmulationLayout: vi.fn(),
}))
vi.mock('@/api/client', () => ({ api }))

const configured = ref(false)
const config = ref<Record<string, unknown> | null>({})
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: ref({ get configured() { return configured.value } }),
    server: ref({ url: '', name: '' }),
    config,
    load: vi.fn(),
    windowPreview: ref(false),
  }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: vi.fn() }) }))

// The pad source is the composable's job (tested below); here the screen gets
// the edges directly, as the bridge or the engine poll would hand them over.
const pad = vi.hoisted(() => ({ send: null as null | ((event: PadEvent) => void) }))
vi.mock('@/composables/usePadInput', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/composables/usePadInput')>()
  return {
    ...actual,
    usePadInput: (onEvent: (event: PadEvent) => void) => {
      pad.send = onEvent
      return { padSeen: ref(false), poll: vi.fn() }
    },
  }
})

import SetupView from '@/views/SetupView.vue'

function render(props: Record<string, unknown> = {}) {
  return mount(SetupView, {
    props,
    attachTo: document.body,
    global: { stubs: { InputText: true, Select: true, AppIcon: true } },
  })
}

const focused = () => (document.activeElement as HTMLElement | null)?.dataset.machine

describe('SetupView, how will you play?', () => {
  beforeEach(() => {
    configured.value = false
    config.value = {}
    route.query = {}
    api.saveConfig.mockResolvedValue({ config: {} })
    api.linkOpen.mockResolvedValue({ url: 'u', qr_svg: '<svg></svg>', address: 'a:1', port: 1, name: 'cab', expires_in: 600, state: { phase: 'waiting' } })
    api.linkClose.mockResolvedValue({ ok: true })
    api.emulationLayout.mockResolvedValue(null)
  })
  afterEach(() => {
    document.body.innerHTML = ''
    vi.clearAllMocks()
  })

  it('a fresh config shows the two cards first, with focus on Arcade', async () => {
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).toContain('How will you play?')
    expect(wrapper.find('[data-machine="arcade"]').text()).toContain('opens in Big Picture every time')
    expect(wrapper.find('[data-machine="desktop"]').text()).toContain('Big Picture is one click away')
    expect(focused()).toBe('arcade')
    expect(wrapper.find('#setupUrl').exists()).toBe(false)
  })

  it('Arcade saves the machine and the start setting, then shows the phone screen', async () => {
    const wrapper = render()
    await flushPromises()
    await wrapper.get('[data-machine="arcade"]').trigger('click')
    await flushPromises()
    expect(api.saveConfig).toHaveBeenCalledWith({ setup: { machine: 'arcade' }, ui: { start_big_picture: true } })
    expect(api.linkOpen).toHaveBeenCalledOnce()
    expect(wrapper.text()).toContain('Set up with your phone')
  })

  it('Desktop saves its value and goes to the server step that exists today', async () => {
    const wrapper = render()
    await flushPromises()
    await wrapper.get('[data-machine="desktop"]').trigger('click')
    await flushPromises()
    expect(api.saveConfig).toHaveBeenCalledWith({ setup: { machine: 'desktop' }, ui: { start_big_picture: false } })
    expect(api.linkOpen).not.toHaveBeenCalled()
    expect(wrapper.find('#setupUrl').exists()).toBe(true)
  })

  it('an install that is already set up never sees the screen', async () => {
    configured.value = true
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).not.toContain('How will you play?')
    expect(wrapper.text()).toContain('3 · Where games live')
  })

  it('a controller alone picks Arcade: the D-pad moves between the cards and A picks', async () => {
    const wrapper = render()
    await flushPromises()
    pad.send!('right')
    expect(focused()).toBe('desktop')
    pad.send!('down')
    expect(focused()).toBe('desktop')
    pad.send!('left')
    expect(focused()).toBe('arcade')
    pad.send!('a')
    await flushPromises()
    expect(api.saveConfig).toHaveBeenCalledWith({ setup: { machine: 'arcade' }, ui: { start_big_picture: true } })
    expect(wrapper.text()).toContain('Set up with your phone')
  })

  it('A with nothing focused lands on a card instead of doing nothing', async () => {
    render()
    await flushPromises()
    ;(document.activeElement as HTMLElement | null)?.blur()
    pad.send!('a')
    expect(focused()).toBe('arcade')
    expect(api.saveConfig).not.toHaveBeenCalled()
  })

  it('the pad walks the phone screen, and B goes back to the cards', async () => {
    const wrapper = render()
    await flushPromises()
    pad.send!('a')
    await flushPromises()
    pad.send!('down')
    expect((document.activeElement as HTMLElement).dataset.test).toBe('without-phone')
    pad.send!('b-release')
    await flushPromises()
    expect(api.linkClose).toHaveBeenCalled()
    expect(wrapper.find('#setupUrl').exists()).toBe(true)
    pad.send!('b-release')
    await flushPromises()
    expect(wrapper.text()).toContain('How will you play?')
    expect(focused()).toBe('arcade')
  })

  it('the arrow keys move between the cards and Enter picks, like the pad', async () => {
    const wrapper = render()
    await flushPromises()
    await wrapper.get('[data-machine="arcade"]').trigger('keydown', { key: 'ArrowRight' })
    expect(focused()).toBe('desktop')
    await wrapper.get('[data-machine="desktop"]').trigger('keydown', { key: 'ArrowLeft' })
    expect(focused()).toBe('arcade')
  })

  it('the saved choice is focused when setup is opened again before finishing', async () => {
    config.value = { setup: { machine: 'desktop' } }
    render()
    await flushPromises()
    expect(focused()).toBe('desktop')
  })

  it('the first run is its own window: the frame, its brand and dots, no second brand', async () => {
    const wrapper = render({ firstRun: true })
    await flushPromises()
    expect(wrapper.find('[data-test="first-run"]').exists()).toBe(true)
    expect(wrapper.findAll('.boot-mark')).toHaveLength(1)
    const dots = () => wrapper.findAll('[data-test="first-run-dots"] i')
    expect(dots()).toHaveLength(4)
    expect(dots()[0].classes()).toContain('on')
    await wrapper.get('[data-machine="desktop"]').trigger('click')
    await flushPromises()
    expect(dots()[1].classes()).toContain('on')
    expect(dots()[0].classes()).toContain('past')
  })

  it('setup opened from the app is a page in it, without the first-run frame', async () => {
    const wrapper = render()
    await flushPromises()
    expect(wrapper.find('[data-test="first-run"]').exists()).toBe(false)
    expect(wrapper.find('.boot-mark').exists()).toBe(true)
  })
})
