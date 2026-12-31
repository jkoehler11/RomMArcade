/** #679: changing who plays from Big Picture's System menu. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref, type Ref } from 'vue'

const mocks = vi.hoisted(() => ({
  lock: {} as Record<string, unknown>, session: false, order: [] as string[], saved: null as unknown,
  status: null as unknown as Ref, config: null as unknown as Ref,
  toast: vi.fn(), load: vi.fn(), use: vi.fn(), installs: vi.fn(), relock: vi.fn(),
}))
const payload = () => ({
  configured: true, server: {}, controller_info: { profile: 'xbox' }, pad: { bridge: true, pads: 1 }, jukebox: { video: true },
  lock: { ...mocks.lock, authorized: mocks.lock.enabled ? mocks.session : undefined },
})
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: mocks.toast }) }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: mocks.status, fatal: ref(''), config: mocks.config, saveConfig: vi.fn(), load: mocks.load,
    refreshStatus: async () => { mocks.status.value = payload() },
  }),
}))
vi.mock('@/api/client', () => ({
  ApiError: class extends Error {},
  api: {
    platforms: async () => ({ platforms: [{ id: 1, slug: 'nes', fs_slug: 'nes', display_name: 'NES', game_count: 9, local: { installed_count: 1 } }] }),
    installs: mocks.installs, downloads: async () => ({ downloads: [] }), windowFullscreen: async () => ({ supported: true }),
    kioskUnlock: async () => { mocks.session = true }, kioskLock: mocks.relock, useAccount: mocks.use,
  },
}))

const people = [{ id: 1, name: 'alice', own: false }, { id: 2, name: 'bob', own: true }]
const servers = (account: number, accounts: unknown[] = people) => ({ ui: {}, active_server: 's', servers: [{ id: 's', accounts, account }] })

let page: VueWrapper
async function wait(ms = 60): Promise<void> {
  await vi.advanceTimersByTimeAsync(ms)
  await flushPromises()
}
async function pad(name: string): Promise<void> {
  ;(window as unknown as { __rommarcadePad: (name: string) => void }).__rommarcadePad(name)
  await wait()
}
async function back(): Promise<void> {
  await pad('b-press')
  await pad('b-release')
}
async function open(config: unknown = servers(1)): Promise<void> {
  mocks.status = ref(payload())
  mocks.saved = config
  mocks.config = ref(config)
  // The accounts are shared for the life of the page; each row gets a new page.
  vi.resetModules()
  const KioskApp = (await import('@/kiosk/KioskApp.vue')).default
  page = mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient: new QueryClient({ defaultOptions: { queries: { retry: false } } }) }]],
      stubs: { CoverImage: true, PlatformArt: true, PinDialog: true, ToastStack: true, AppIcon: true, StockBanner: true },
    },
  })
  await flushPromises()
  await wait(200)
  await page.get('.kiosk-system').trigger('click')
  await wait()
}
const rows = (): string[] => page.findAll('.bp-menu-item').map((row) => `${row.get('.n').text()}: ${row.find('.h').exists() ? row.get('.h').text() : ''}`)
const ring = (): string => document.activeElement?.textContent?.trim() || ''

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'performance'] })
  window.history.replaceState(null, '', '/kiosk.html?free=1')
  vi.stubGlobal('fetch', () => new Promise(() => {}))
  mocks.lock = { enabled: false, has_pin: false, platforms: [] }
  mocks.session = false
  mocks.order = []
  mocks.installs.mockResolvedValue({ installs: [{ rom_id: 1, name: 'Game 1', platform: 'nes', platform_slug: 'nes' }], history: [] })
  mocks.use.mockImplementation(async (id: number) => { mocks.saved = servers(id) })
  mocks.load.mockImplementation(async () => { mocks.config.value = mocks.saved })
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

describe('who is playing, in the System menu', () => {
  it('is not there for one player', async () => {
    await open(servers(1, []))
    expect(rows().join()).not.toContain('playing')
  })

  it('switches with a pad, and reads the games again', async () => {
    await open()
    expect(rows()[0]).toBe('Who\'s playing: alice')
    await pad('a')
    expect(rows()).toEqual(['alice: Playing', 'bob: '])
    expect(ring()).toContain('alice')
    const read = mocks.installs.mock.calls.length
    await pad('down')
    await pad('a')
    expect(mocks.use).toHaveBeenCalledWith(2)
    expect(mocks.installs.mock.calls.length).toBeGreaterThan(read)
    expect(rows()[0]).toBe('Who\'s playing: bob')
    expect(ring()).toContain('Who\'s playing')
    expect(mocks.toast).toHaveBeenCalledWith('Now playing as bob.', 'good', 3500)
  })

  it('asks nothing of RomM for the one who plays already', async () => {
    await open()
    await pad('a')
    await pad('a')
    expect(mocks.use).not.toHaveBeenCalled()
    expect(rows()[0]).toBe('Who\'s playing: alice')
  })

  it('says why a switch was refused, and leaves the player', async () => {
    mocks.use.mockRejectedValue(new Error('A game is running. Close it, then switch.'))
    await open()
    await pad('a')
    await pad('down')
    await pad('a')
    expect(mocks.toast.mock.lastCall?.slice(0, 2)).toEqual(['A game is running. Close it, then switch.', 'bad'])
    expect(rows()[0]).toBe('Who\'s playing: alice')
  })

  it('finishes the switch before a locked cabinet locks again', async () => {
    mocks.lock = { enabled: true, has_pin: true, platforms: [], idle_seconds: 0 }
    let switched = (): void => {}
    mocks.use.mockImplementation(() => new Promise<void>((resolve) => { switched = () => { mocks.order.push('switch'); resolve() } }))
    await open()
    expect(page.find('.bp-menu').exists()).toBe(false)
    page.findAllComponents({ name: 'PinDialog' }).find((one) => one.props('title') === 'System menu')!.vm.$emit('submit', '1234')
    await wait()
    await pad('a')
    await pad('down')
    await pad('a')
    expect(rows()[0]).toBe('Who\'s playing: Switching…')
    await back()
    expect(mocks.relock).not.toHaveBeenCalled()
    switched()
    await wait()
    expect(mocks.order).toEqual(['switch', 'lock'])
  })
})
