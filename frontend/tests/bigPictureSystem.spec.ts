/** Big Picture's system menu: its button, its PIN, and the lock behind it. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { reactive, ref, type Ref } from 'vue'

type Lock = { enabled: boolean; has_pin: boolean; authorized?: boolean; platforms: string[]; idle_seconds?: number }
const mocks = vi.hoisted(() => ({
  lock: {} as Lock, ui: {} as Record<string, unknown>, video: true, session: false,
  status: null as unknown as Ref, config: null as unknown as Ref,
  toast: vi.fn(), save: vi.fn(), unlock: vi.fn(), relock: vi.fn(), order: [] as string[],
}))
const payload = () => ({
  configured: true, server: {}, controller_info: { profile: 'xbox' }, pad: { bridge: true, pads: 1 }, jukebox: { video: mocks.video },
  lock: { ...mocks.lock, authorized: mocks.lock.enabled ? mocks.session : undefined },
})
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: mocks.toast }) }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: mocks.status, fatal: ref(''), config: mocks.config, saveConfig: mocks.save, load: async () => {},
    refreshStatus: async () => { mocks.status.value = payload() },
  }),
}))
vi.mock('@/api/client', () => ({
  ApiError: class extends Error {},
  api: {
    platforms: async () => ({ platforms: [
      { id: 1, slug: 'nes', fs_slug: 'nes', display_name: 'NES', game_count: 9, local: { installed_count: 2 } },
      { id: 2, slug: 'ps2', fs_slug: 'ps2', display_name: 'PlayStation 2', game_count: 9, local: { installed_count: 0 } },
    ] }),
    installs: async () => ({ installs: [1, 2].map((id) => ({ rom_id: id, name: `Game ${id}`, platform: 'nes', platform_slug: 'nes' })), history: [] }),
    downloads: async () => ({ downloads: [] }), rom: async (id: number) => ({ rom: { id, name: 'x' } }),
    romPlaytime: async () => ({ playtime: {} }), windowFullscreen: async () => ({ supported: true }),
    kioskUnlock: mocks.unlock, kioskLock: mocks.relock,
  },
}))

import KioskApp from '@/kiosk/KioskApp.vue'

let page: VueWrapper
async function wait(ms = 60): Promise<void> {
  await vi.advanceTimersByTimeAsync(ms)
  await flushPromises()
}
async function open(): Promise<void> {
  mocks.status = ref(payload())
  mocks.config = ref({ ui: reactive({ ...mocks.ui }) })
  page = mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient: new QueryClient({ defaultOptions: { queries: { retry: false } } }) }]],
      stubs: { CoverImage: true, PlatformArt: true, PinDialog: true, ToastStack: true, AppIcon: true, StockBanner: true },
    },
  })
  await flushPromises()
  await wait(200)
}
async function pad(name: string): Promise<void> {
  ;(window as unknown as { __rommarcadePad: (name: string) => void }).__rommarcadePad(name)
  await wait()
}
async function back(): Promise<void> {
  await pad('b-press')
  await pad('b-release')
}
const rows = (): string[] => page.findAll('.bp-menu-item').map((row) => `${row.get('.n').text()}: ${row.find('.h').exists() ? row.get('.h').text() : ''}`)
const ring = (): string => document.activeElement?.textContent?.trim() || ''
const sheet = () => page.findAllComponents({ name: 'PinDialog' }).find((one) => one.props('title') === 'System menu')!
async function press(): Promise<void> {
  await page.get('.kiosk-system').trigger('click')
  await wait()
}
async function enter(pin = '1234'): Promise<void> {
  sheet().vm.$emit('submit', pin)
  await wait()
}
async function pick(id: string): Promise<void> {
  await page.get(`[data-item=${id}]`).trigger('click')
  await wait()
}
const locked = (idle = 0): void => { mocks.lock = { enabled: true, has_pin: true, platforms: [], idle_seconds: idle } }

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'performance'] })
  window.history.replaceState(null, '', '/kiosk.html?free=1')
  vi.stubGlobal('fetch', () => new Promise(() => {}))
  mocks.lock = { enabled: false, has_pin: false, platforms: [] }
  mocks.ui = {}
  mocks.video = true
  mocks.session = false
  mocks.order = []
  mocks.save.mockImplementation(async (next: { ui: Record<string, unknown> }) => {
    mocks.order.push('save')
    Object.assign(mocks.config.value.ui, next.ui)
  })
  mocks.unlock.mockImplementation(async () => { mocks.session = true })
  mocks.relock.mockImplementation(async () => {
    mocks.order.push('lock')
    mocks.session = false
    return { lock: { authorized: false } }
  })
})
afterEach(() => {
  page.unmount()
  document.body.innerHTML = ''
  window.history.replaceState(null, '', '/')
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('without a lock', () => {
  it('is left of Exit for a pad, and opens without a PIN', async () => {
    await open()
    await pad('up')
    expect(ring()).toBe('Exit')
    await pad('left')
    expect(ring()).toBe('System')
    await pad('right')
    expect(ring()).toBe('Exit')
    await pad('left')
    await pad('a')
    expect(sheet().props('visible')).toBe(false)
    expect(rows()).toEqual(['Game videos: On', 'Screensaver: Game art'])
    await back()
    expect(page.find('.bp-menu').exists()).toBe(false)
    expect(mocks.relock).not.toHaveBeenCalled()
  })

  it('turns the videos off and on, and stays up', async () => {
    await open()
    await press()
    await pick('videos')
    expect(mocks.save).toHaveBeenLastCalledWith({ ui: { big_picture_videos: false } })
    expect(rows()[0]).toBe('Game videos: Off')
    await pick('videos')
    expect(mocks.save).toHaveBeenLastCalledWith({ ui: { big_picture_videos: true } })
    expect(rows()[0]).toBe('Game videos: On')
  })

  it('says so where videos cannot play', async () => {
    mocks.video = false
    await open()
    await press()
    expect(rows()[0]).toBe('Game videos: Can\'t play here')
    expect(ring()).toContain('Screensaver')
  })

  it('goes back one menu at a time, and returns to it after a pick', async () => {
    await open()
    await press()
    await pick('screensaver')
    await pick('wait')
    await back()
    expect(rows()[0]).toContain('Game art and banners')
    await back()
    expect(ring()).toContain('Screensaver')
    await pick('screensaver')
    await pick('off')
    expect(mocks.save).toHaveBeenLastCalledWith({ ui: { big_picture_screensaver: 'off' } })
    expect(rows()).toEqual(['Game videos: On', 'Screensaver: Off'])
  })
})

describe('on a cabinet locked with a PIN', () => {
  it('asks for the PIN, and locks again when the menu closes', async () => {
    locked()
    await open()
    await press()
    expect(page.find('.bp-menu').exists()).toBe(false)
    expect(sheet().props('visible')).toBe(true)
    await enter()
    expect(mocks.unlock).toHaveBeenCalledWith('1234')
    expect(sheet().props('visible')).toBe(false)
    expect(rows()).toEqual(['Game videos: On', 'Screensaver: Game art'])
    await pick('screensaver')
    expect(mocks.relock).not.toHaveBeenCalled()
    await back()
    await back()
    expect(mocks.relock).toHaveBeenCalledTimes(1)
    expect(mocks.session).toBe(false)
    expect(mocks.toast).not.toHaveBeenCalled()
    await press()
    expect(sheet().props('visible')).toBe(true)
  })

  it('keeps the shelf a locked one meanwhile', async () => {
    locked()
    await open()
    const years = page.get('.bp-years').text()
    await press()
    await enter()
    expect(mocks.session).toBe(true)
    expect(page.get('.bp-years').text()).toBe(years)
  })

  it('saves a change before it locks', async () => {
    locked()
    await open()
    await press()
    await enter()
    let saved = (): void => {}
    mocks.save.mockImplementation(() => new Promise<void>((resolve) => { saved = () => { mocks.order.push('save'); resolve() } }))
    await pick('videos')
    await back()
    expect(mocks.relock).not.toHaveBeenCalled()
    saved()
    await wait()
    expect(mocks.order).toEqual(['save', 'lock'])
  })

  it('stays shut on a wrong PIN, and says why', async () => {
    locked()
    mocks.unlock.mockRejectedValue(new Error('Wrong PIN. 2 tries left.'))
    await open()
    await press()
    await enter('0000')
    expect(sheet().props('refusal')).toBe('Wrong PIN. 2 tries left.')
    expect(page.find('.bp-menu').exists()).toBe(false)
    expect(mocks.relock).not.toHaveBeenCalled()
  })

  it('locks when the sheet is dismissed before the answer', async () => {
    locked()
    let answer = (): void => {}
    mocks.unlock.mockImplementation(() => new Promise<void>((resolve) => { answer = () => { mocks.session = true; resolve() } }))
    await open()
    await press()
    await enter()
    await back()
    answer()
    await wait()
    expect(page.find('.bp-menu').exists()).toBe(false)
    expect(mocks.session).toBe(false)
  })

  it('locks once, and says so, when it is left alone', async () => {
    locked(60)
    await open()
    await press()
    await enter()
    await wait(61_000)
    expect(page.find('.bp-menu').exists()).toBe(false)
    expect(mocks.relock).toHaveBeenCalledTimes(1)
    expect(mocks.toast.mock.lastCall?.[0]).toBe('Big Picture locked after inactivity.')
  })

  it('shuts and locks under the screensaver', async () => {
    locked()
    mocks.ui = { big_picture_screensaver_minutes: 1 }
    await open()
    await press()
    await enter()
    await wait(61_000)
    expect(page.find('.bp-menu').exists()).toBe(false)
    expect(mocks.session).toBe(false)
  })

  it('needs no PIN while an operator is signed in, and leaves that session be', async () => {
    locked()
    mocks.session = true
    await open()
    await press()
    expect(rows()).toHaveLength(2)
    await back()
    expect(mocks.relock).not.toHaveBeenCalled()
  })
})
