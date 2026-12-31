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
  testServer: vi.fn(),
  pairStart: vi.fn(),
  pairPoll: vi.fn(),
  removeServer: vi.fn(),
  readLibrary: vi.fn(),
  libraryProgress: vi.fn(),
  themes: vi.fn(async () => ({ folder: '', themes: [] })),
  themeStore: vi.fn(async () => ({ themes: [] })),
}))
const { ApiError } = vi.hoisted(() => ({
  ApiError: class ApiError extends Error {
    constructor(message: string, readonly status = 0) { super(message) }
  },
}))
vi.mock('@/api/client', () => ({ api, ApiError }))

const configured = ref(false)
const config = ref<Record<string, unknown> | null>({})
const server = ref<Record<string, unknown>>({ url: '', name: '' })
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: ref({ get configured() { return configured.value } }),
    server,
    config,
    load: vi.fn(),
    windowPreview: ref(false),
  }),
}))
vi.mock('primevue/useconfirm', () => ({ useConfirm: () => ({ require: ({ accept }: { accept: () => void }) => accept() }) }))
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
    server.value = { url: '', name: '' }
    route.query = {}
    api.testServer.mockResolvedValue({ ok: true, server: { version: '5.5.0' } })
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

  it('Desktop saves its value and shows the phone screen too, which can be skipped', async () => {
    const wrapper = render()
    await flushPromises()
    await wrapper.get('[data-machine="desktop"]').trigger('click')
    await flushPromises()
    expect(api.saveConfig).toHaveBeenCalledWith({ setup: { machine: 'desktop' }, ui: { start_big_picture: false } })
    expect(api.linkOpen).toHaveBeenCalledOnce()
    expect(wrapper.text()).toContain('Set up with your phone')
    await wrapper.get('[data-test="without-phone"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('#setupUrl').exists()).toBe(true)
  })

  it('an install that is already set up never sees the screen', async () => {
    configured.value = true
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).not.toContain('How will you play?')
    expect(wrapper.text()).toContain('4 · Where games live')
    expect(api.readLibrary).not.toHaveBeenCalled()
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
    expect(dots()).toHaveLength(7)
    expect(dots()[0].classes()).toContain('on')
    await wrapper.get('[data-test="welcome-start"]').trigger('click')
    await flushPromises()
    expect(dots()[1].classes()).toContain('on')
    await wrapper.get('[data-machine="desktop"]').trigger('click')
    await flushPromises()
    expect(dots()[2].classes()).toContain('on')
    expect(dots()[1].classes()).toContain('past')
  })

  it('the first run opens on the welcome, once, and a controller gets past it', async () => {
    const wrapper = render({ firstRun: true })
    await flushPromises()
    expect(wrapper.text()).toContain('Welcome to RomMArcade')
    expect((document.activeElement as HTMLElement).dataset.test).toBe('welcome-start')
    pad.send!('a')
    await flushPromises()
    expect(focused()).toBe('arcade')
    pad.send!('b-release')
    await flushPromises()
    expect(wrapper.find('[data-test="welcome"]').exists()).toBe(true)
    expect(api.saveConfig).not.toHaveBeenCalled()
    wrapper.unmount()
    config.value = { setup: { machine: 'desktop' } }
    const again = render({ firstRun: true })
    await flushPromises()
    expect(again.find('[data-test="welcome"]').exists()).toBe(false)
    expect(focused()).toBe('desktop')
  })

  it('setup opened from the app is a page in it, without the first-run frame', async () => {
    const wrapper = render()
    await flushPromises()
    expect(wrapper.find('[data-test="first-run"]').exists()).toBe(false)
    expect(wrapper.find('.boot-mark').exists()).toBe(true)
  })
})

describe('SetupView, signing in', () => {
  const field = (wrapper: ReturnType<typeof render>, id: string, value: string) => {
    wrapper.findAllComponents({ name: 'InputText' }).find((input) => input.attributes('id') === id)!.vm.$emit('update:modelValue', value)
    return flushPromises()
  }
  const primary = (wrapper: ReturnType<typeof render>) => wrapper.findAll('button.primary').at(-1)!
  const press = async (wrapper: ReturnType<typeof render>) => { await primary(wrapper).trigger('click'); await flushPromises() }
  const problem = (wrapper: ReturnType<typeof render>) => wrapper.find('[data-test="setup-problem"]')

  /** Past the cards and the address, on the sign-in step. */
  async function signInStep(mode = 'pair') {
    const wrapper = render({ firstRun: true })
    await flushPromises()
    await wrapper.get('[data-test="welcome-start"]').trigger('click')
    await wrapper.get('[data-machine="desktop"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-test="without-phone"]').trigger('click')
    await flushPromises()
    await field(wrapper, 'setupUrl', 'http://romm:8080')
    await press(wrapper)
    api.saveConfig.mockClear()
    api.testServer.mockClear()
    if (mode !== 'pair') {
      wrapper.findComponent({ name: 'Select' }).vm.$emit('update:modelValue', mode)
      await flushPromises()
    }
    return wrapper
  }

  beforeEach(() => {
    configured.value = false
    config.value = {}
    server.value = { url: '', name: '' }
    route.query = {}
    api.readLibrary.mockResolvedValue({ games: 1204, platforms: 23 })
    api.libraryProgress.mockResolvedValue({ reading: false, read: 0, total: 0 })
    api.saveConfig.mockResolvedValue({ config: {} })
    api.testServer.mockResolvedValue({ ok: true, server: { version: '5.5.0' } })
    api.emulationLayout.mockResolvedValue({ presets: [], preset: 'emulibrary', root: '/r' })
    api.setEmulationLayout.mockResolvedValue({})
    api.pairStart.mockResolvedValue({ user_code: 'ABCD', device_code: 'd', verification_url: 'http://romm/pair', interval: 5, expires_in: 600 })
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    document.body.innerHTML = ''
    vi.clearAllMocks()
  })

  it('an address that does not answer is not saved unless you say so', async () => {
    const wrapper = render({ firstRun: true })
    await flushPromises()
    await wrapper.get('[data-test="welcome-start"]').trigger('click')
    await wrapper.get('[data-machine="desktop"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-test="without-phone"]').trigger('click')
    await flushPromises()
    api.saveConfig.mockClear()
    api.testServer.mockRejectedValue(new Error("RomM didn't answer"))
    await field(wrapper, 'setupUrl', 'http://romm:8080')
    await press(wrapper)
    expect(problem(wrapper).text()).toContain("RomM didn't answer. Nothing is saved yet.")
    expect(api.saveConfig).not.toHaveBeenCalled()
    await wrapper.get('[data-test="save-anyway"]').trigger('click')
    await flushPromises()
    expect(api.saveConfig).toHaveBeenCalledExactlyOnceWith({ server: { url: 'http://romm:8080', name: '' }, setup: { finished: false } })
    expect(wrapper.text()).toContain('2 · How RomMArcade signs in')
  })

  it('pairing can be started, and a code that ran out can be replaced', async () => {
    const wrapper = await signInStep()
    expect(primary(wrapper).text()).toBe('Start pairing')
    expect(primary(wrapper).attributes('disabled')).toBeUndefined()
    vi.useFakeTimers()
    api.pairPoll.mockResolvedValue({ status: 'expired' })
    await press(wrapper)
    expect(wrapper.find('.pair-code').text()).toBe('ABCD')
    expect(primary(wrapper).attributes('disabled')).toBeDefined()
    await vi.advanceTimersByTimeAsync(5000)
    expect(wrapper.find('.pair-wait').text()).toContain('This code expired')
    expect(wrapper.find('.pair-wait .spinner').exists()).toBe(false)
    expect(primary(wrapper).text()).toBe('New code')
    await press(wrapper)
    expect(api.pairStart).toHaveBeenCalledTimes(2)
    // RomM lists the device by the computer's own name, not the server's.
    expect(Object.keys(api.pairStart.mock.calls[0]![0])).toEqual(['url'])
  })

  it('a client token is tried, then saved', async () => {
    const wrapper = await signInStep('token')
    await field(wrapper, 'setupToken', ' rmm_1 ')
    await press(wrapper)
    const auth = { mode: 'token', token: 'rmm_1' }
    expect(api.testServer).toHaveBeenCalledWith({ url: 'http://romm:8080', auth })
    expect(api.saveConfig).toHaveBeenCalledWith({ server: { url: 'http://romm:8080', name: '', auth }, setup: { finished: false } })
    expect(wrapper.get('[data-test="library-total"]').text()).toBe('1,204 games on 23 platforms')
    await press(wrapper)
    expect(wrapper.text()).toContain('4 · Where games live')
  })

  it('a refused account stays on the step, unsaved, and says what to check', async () => {
    const wrapper = await signInStep('password')
    await field(wrapper, 'setupUser', 'sam')
    await field(wrapper, 'setupPass', 'wrong')
    api.testServer.mockRejectedValue(new ApiError('The RomM server refused those credentials.', 401))
    await press(wrapper)
    expect(problem(wrapper).text()).toContain('refused those credentials. Nothing is saved yet. Check the username and password')
    expect(api.saveConfig).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('2 · How RomMArcade signs in')
  })

  it('opens where it was closed: signing in, or the library once that is done', async () => {
    configured.value = true
    server.value = { url: 'http://romm:8080', name: '' }
    const saved = (secret: boolean) => ({
      setup: { machine: 'desktop', finished: false }, active_server: 's', servers: [{ id: 's', url: 'http://romm:8080', auth: { mode: 'token', has_secret: secret } }],
    })
    config.value = saved(false)
    const first = render({ firstRun: true })
    await flushPromises()
    expect(first.text()).toContain('2 · How RomMArcade signs in')
    first.unmount()
    config.value = saved(true)
    api.readLibrary.mockResolvedValue({ games: 0, platforms: 0 })
    const second = render({ firstRun: true })
    await flushPromises()
    expect(second.text()).toContain('3 · Your library')
    expect(second.find('[data-test="empty-library"]').text()).toContain('it has no games yet')
  })

  it('a saved address that cannot be used is shown first, with its reason and Remove', async () => {
    configured.value = true
    server.value = { url: 'http://romm..local', name: 'nas' }
    config.value = {
      active_server: 'bad',
      servers: [
        { id: 'bad', url: 'http://romm..local', problem: 'The server URL has an empty part in its host name.', auth: { mode: 'token', has_secret: true } },
        { id: 'ok', url: 'http://romm:8080', auth: { mode: 'none' } },
      ],
    }
    api.removeServer.mockImplementation(async () => { server.value = { url: 'http://romm:8080', name: 'den' } })
    const wrapper = render({ firstRun: true })
    await flushPromises()
    expect(wrapper.text()).toContain('1 · The RomM server')
    const listed = wrapper.get('[data-test="bad-servers"]')
    expect(listed.findAll('.bad-server')).toHaveLength(1)
    expect(listed.text()).toContain('http://romm..local')
    expect(listed.text()).toContain('an empty part in its host name')
    await listed.get('button').trigger('click')
    await flushPromises()
    expect(api.removeServer).toHaveBeenCalledExactlyOnceWith('bad')
    // The field shows the server that is active now, which is what a save changes.
    const input = wrapper.findAllComponents({ name: 'InputText' }).find((field) => field.attributes('id') === 'setupUrl')!
    expect(input.attributes('modelvalue') ?? input.props('modelValue')).toBe('http://romm:8080')
  })

  it.each([
    ['?then=kiosk', '/kiosk'],
    ['?then=bigpicture', '/bigpicture?free=1'],
  ])('hands over to what the command line asked for: %s', async (search, page) => {
    const go = vi.fn()
    vi.stubGlobal('location', { search, replace: go })
    vi.stubGlobal('window', Object.assign(Object.create(window), { location: { search, replace: go } }))
    configured.value = true
    config.value = { setup: { machine: 'desktop', finished: false }, servers: [{ id: 's', url: 'u', auth: { mode: 'token', has_secret: true } }] }
    const wrapper = render({ firstRun: true })
    await flushPromises()
    expect(wrapper.find('.whole-screen').exists()).toBe(true)
    await press(wrapper)
    await press(wrapper)
    expect(api.setEmulationLayout).toHaveBeenCalledOnce()
    expect(api.saveConfig).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('5 · How it looks')
    await press(wrapper)
    expect(api.saveConfig).toHaveBeenCalledExactlyOnceWith({ setup: { finished: true } })
    expect(go).toHaveBeenCalledWith(page)
  })
})
