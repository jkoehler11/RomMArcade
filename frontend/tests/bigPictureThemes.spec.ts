/** Big Picture's Themes screen: the ones here, the store, and putting one on. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const mocks = vi.hoisted(() => ({
  toast: vi.fn(), saveConfig: vi.fn(), themeStore: vi.fn(), themeInstall: vi.fn(), themeRemove: vi.fn(),
  mine: [] as Array<Record<string, unknown>>, lock: { enabled: false } as Record<string, unknown>,
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: mocks.toast }) }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: ref({ configured: true, server: {}, controller_info: { profile: 'xbox' }, pad: { bridge: true, pads: 1 }, lock: mocks.lock }),
    fatal: ref(''), config: ref({}), load: async () => {}, refreshStatus: async () => {}, saveConfig: mocks.saveConfig,
  }),
}))
vi.mock('@/api/client', () => ({
  api: {
    platforms: async () => ({ platforms: [{ id: 2, slug: 'nes', fs_slug: 'nes', display_name: 'NES', game_count: 1, local: { installed_count: 1 } }] }),
    installs: async () => ({ installs: [{ rom_id: 1, name: 'Contra', platform: 'nes', platform_slug: 'nes' }], history: [] }),
    downloads: async () => ({ downloads: [] }), emulationPlatform: async () => ({ emulators: [] }),
    windowFullscreen: async () => ({ supported: true }),
    themes: async () => ({ folder: '/t', themes: mocks.mine }),
    themeStore: mocks.themeStore, themeInstall: mocks.themeInstall, themeRemove: mocks.themeRemove,
  },
}))

import KioskApp from '@/kiosk/KioskApp.vue'

const theme = (id: string, more: Record<string, unknown> = {}) => ({
  id, manifest: { name: id.toUpperCase(), colors: { accent: '#123456' } }, files: [], error: '', ...more,
})
const offer = (id: string, state = '') => ({ id, name: id.toUpperCase(), author: 'Ann', description: `About ${id}`, colors: {}, preview: true, size: 2048, state })

let page: VueWrapper
async function pad(name: string): Promise<void> {
  ;(window as unknown as { __rommarcadePad: (name: string) => void }).__rommarcadePad(name)
  await vi.advanceTimersByTimeAsync(40)
}
async function menu(): Promise<string[]> {
  page = mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient: new QueryClient({ defaultOptions: { queries: { retry: false } } }) }]],
      stubs: { CoverImage: true, PlatformArt: true, PinDialog: true, ToastStack: true, AppIcon: true, StockBanner: true },
    },
  })
  await flushPromises()
  await vi.advanceTimersByTimeAsync(200)
  await pad('a')
  await vi.advanceTimersByTimeAsync(600)
  await pad('a-release')
  return page.findAll('.bp-menu-item').map((item) => item.attributes('data-item')!)
}
async function open(): Promise<void> {
  await menu()
  await page.get('[data-item=themes]').trigger('click')
  await vi.advanceTimersByTimeAsync(40)
}
const ring = (): string => document.activeElement?.textContent?.trim() || ''
const rows = (): string[] => page.findAll('.bp-theme-row').map((row) => row.text())
const on = (): string | undefined => document.documentElement.dataset.theme

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'performance'] })
  window.history.replaceState(null, '', '/kiosk.html?free=1')
  vi.stubGlobal('fetch', () => new Promise(() => {}))
  mocks.lock = { enabled: false }
  mocks.mine = [theme('night'), theme('dusk', { store: true })]
  mocks.saveConfig.mockResolvedValue({})
  mocks.themeStore.mockImplementation(async () => ({ themes: [offer('dawn', mocks.mine.some((one) => one.id === 'dawn') ? 'installed' : ''), offer('dusk', 'update'), offer('night', 'taken')] }))
  mocks.themeInstall.mockImplementation(async (id: string) => { mocks.mine = [...mocks.mine.filter((one) => one.id !== id), theme(id, { store: true })] })
  mocks.themeRemove.mockImplementation(async (id: string) => { mocks.mine = mocks.mine.filter((one) => one.id !== id) })
})
afterEach(() => {
  page.unmount()
  window.history.replaceState(null, '', '/')
  document.body.innerHTML = ''
  document.head.innerHTML = ''
  delete document.documentElement.dataset.theme
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('the Themes screen', () => {
  it('puts a theme on at once, keeps it, and leaves on B', async () => {
    await open()
    expect(rows()).toEqual(['RomMArcadeIn use', 'NIGHT', 'DUSK'])
    expect(ring()).toContain('RomMArcade')
    await pad('down')
    await pad('a')
    expect(mocks.saveConfig).toHaveBeenCalledWith({ ui: { big_picture_theme: 'night' } })
    expect(on()).toBe('night')
    expect(rows()[1]).toBe('NIGHTIn use')
    // A folder of the person's own is theirs to remove.
    expect(page.find('[data-act=remove]').exists()).toBe(false)
    await pad('b-press')
    await pad('b-release')
    expect(page.find('.bp-themes').exists()).toBe(false)
    expect(document.activeElement?.className).toContain('bp-platform')
    expect(on()).toBe('night')
  })

  it('gets a theme from the store and puts it on, and updates another', async () => {
    await open()
    expect(mocks.themeStore).not.toHaveBeenCalled()
    await pad('rb')
    expect(rows()).toEqual(['DAWN', 'DUSKUpdate', 'NIGHT'])
    expect(ring()).toBe('DAWN')
    expect(page.get('.bp-theme-about').text()).toContain('By Ann · 2 KB')
    await pad('a')
    expect(mocks.themeInstall).toHaveBeenCalledWith('dawn')
    expect(on()).toBe('dawn')
    expect(rows()[0]).toBe('DAWNIn use')
    await pad('down')
    await pad('a')
    expect(mocks.themeInstall).toHaveBeenLastCalledWith('dusk')
    expect(on()).toBe('dusk')
    // The person's own folder with the same name stays.
    await pad('down')
    await pad('a')
    expect(mocks.themeInstall).toHaveBeenCalledTimes(2)
    expect(mocks.toast.mock.calls.at(-1)![0]).toContain('already have a theme folder called night')
  })

  it('removes a theme from the store, taking it off first', async () => {
    await open()
    await pad('down')
    await pad('down')
    await pad('a')
    expect(on()).toBe('dusk')
    await pad('right')
    expect(ring()).toBe('Remove')
    await pad('a')
    expect(mocks.saveConfig).toHaveBeenLastCalledWith({ ui: { big_picture_theme: '' } })
    expect(mocks.themeRemove).toHaveBeenCalledWith('dusk')
    expect(on()).toBe('rommarcade')
    expect(rows()).toEqual(['RomMArcadeIn use', 'NIGHT'])
    expect(document.activeElement?.className).toContain('bp-theme-row')
  })

  it('keeps the look when a theme does not come, and asks a silent store again', async () => {
    mocks.themeStore.mockRejectedValueOnce(new Error("The theme store didn't answer."))
    await open()
    await pad('rb')
    expect(page.get('.bp-theme-empty').text()).toContain("didn't answer")
    expect(ring()).toBe('Try again')
    await pad('a')
    expect(ring()).toBe('DAWN')
    mocks.themeInstall.mockRejectedValueOnce(new Error("The theme didn't download."))
    await pad('a')
    expect(mocks.toast.mock.calls.at(-1)).toEqual(["The theme didn't download.", 'bad', 8000])
    expect(mocks.saveConfig).not.toHaveBeenCalled()
    expect(on()).toBe('rommarcade')
  })

  it('names what is wrong with a broken one', async () => {
    mocks.mine = [theme('torn', { error: "theme.json isn't valid JSON" })]
    await open()
    expect(rows()[1]).toBe('tornBroken')
    await pad('down')
    await pad('a')
    expect(mocks.toast.mock.calls.at(-1)![0]).toContain("isn't valid JSON")
    expect(mocks.saveConfig).not.toHaveBeenCalled()
  })

  it('is not in the menu of a locked cabinet', async () => {
    mocks.lock = { enabled: true, has_pin: true }
    expect(await menu()).not.toContain('themes')
  })
})
