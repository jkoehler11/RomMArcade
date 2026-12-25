/** Big Picture on a TV: Android runs the game, and Back walks out. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const mocks = vi.hoisted(() => ({
  play: vi.fn(),
  windowFullscreen: vi.fn(),
  gameSession: vi.fn(),
  invoke: vi.fn(),
  toast: vi.fn(),
  installs: [] as Array<Record<string, unknown>>,
  library: true, lock: { enabled: false } as Record<string, unknown>,
  wait: undefined as Promise<void> | undefined,
}))
vi.mock('@/lib/tauri', async (original) => ({
  ...(await original<object>()), isTv: () => true, isAndroidShell: () => true, isTauri: () => true,
}))
vi.mock('@tauri-apps/api/core', () => ({ invoke: mocks.invoke }))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: mocks.toast }) }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: ref({ configured: true, server: {}, lock: mocks.lock }),
    fatal: ref(''), config: ref({}), load: async () => {}, refreshStatus: async () => {},
  }),
}))
vi.mock('@/api/client', () => ({
  api: {
    platforms: async () => (await mocks.wait, {
      platforms: mocks.library
        ? [{ id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 9, local: { installed_count: mocks.installs.length } }] : [],
    }),
    roms: async () => ({ items: [] }),
    installs: async () => ({ installs: mocks.installs, history: [] }),
    play: mocks.play, windowFullscreen: mocks.windowFullscreen, gameSession: mocks.gameSession,
  },
}))

import KioskApp from '@/kiosk/KioskApp.vue'
import { pressTvBack } from '@/lib/tvBack'

let wrapper: VueWrapper | undefined

async function open(): Promise<VueWrapper> {
  wrapper = mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient: new QueryClient() }]],
      stubs: { CoverImage: true, PlatformArt: true, PinDialog: true, ToastStack: true, InputHint: true },
    },
  })
  await flushPromises()
  await flushPromises()
  return wrapper
}

describe('Big Picture on a TV', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/bigpicture?free=1')
    window.location.hash = ''
    mocks.installs = [{ rom_id: 7, name: 'Chrono Trigger', platform: 'snes', size: 1 }]
    mocks.library = true
    mocks.lock = { enabled: false }
    mocks.play.mockResolvedValue({ launcher: 'retroarch' })
    mocks.invoke.mockResolvedValue({ handled: true })
  })
  afterEach(() => {
    wrapper?.unmount()
    window.history.replaceState(null, '', '/')
    vi.clearAllMocks()
  })

  it('shows a game a phone installed while it is open', async () => {
    mocks.installs = []
    vi.useFakeTimers({ toFake: ['setInterval', 'setTimeout', 'clearInterval', 'clearTimeout'] })
    try {
      const page = await open()
      expect(page.get('.kiosk-sub').text()).toContain('9 games to install')
      mocks.installs = [{ rom_id: 7, name: 'Bubble Bobble', platform: 'snes', size: 1 }]
      await vi.advanceTimersByTimeAsync(10_500)
      await flushPromises()
      expect(page.get('.kiosk-sub').text()).toContain('1 game')
      expect(page.get('.kiosk-sub').text()).not.toContain('install')
      await page.get('.bp-platform').trigger('click')
      expect(page.text()).toContain('Bubble Bobble')
    } finally {
      vi.useRealTimers()
    }
  })

  it('does not call a list it is still reading empty', async () => {
    mocks.installs = []
    mocks.wait = new Promise(() => {})
    const page = await open()
    mocks.wait = undefined
    expect(page.text()).toContain('Reading the shelves')
    expect(page.text()).not.toContain('No games on this TV yet')
  })

  it('puts the ring on a platform that comes late', async () => {
    let answer = (): void => {}
    mocks.wait = new Promise((resolve) => { answer = resolve })
    const page = await open()
    ;(document.activeElement as HTMLElement | null)?.blur()
    expect(page.find('.bp-platform').exists()).toBe(false)
    page.findAll('button').find((button) => button.text() === 'Library')!.element.focus()
    answer()
    mocks.wait = undefined
    await vi.waitFor(() => expect(document.activeElement?.className).toContain('bp-platform'))
  })

  it('names the keys of the remote', async () => {
    const { shelfHintText } = await import('@/lib/controllerProfile')
    expect(shelfHintText('keyboard')).toBe('Arrows to move · OK to play · Hold OK for menu · Back to go back')
    expect(shelfHintText('xbox')).toContain('A play')
  })

  it('hands the screen to the emulator, and sends its save when the player is back', async () => {
    const page = await open()
    await page.get('.bp-platform').trigger('click')
    await page.get('.bp-game').trigger('click')
    await flushPromises()
    expect(mocks.play).toHaveBeenCalledOnce()
    expect(page.find('.kiosk-playing').exists()).toBe(false)
    expect(mocks.invoke).not.toHaveBeenCalled()
    // The overlay takes the ring from the card; OK must work on the way back.
    ;(document.activeElement as HTMLElement | null)?.blur()
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(mocks.invoke).toHaveBeenCalledWith('core_play_returned')
    await vi.waitFor(() => expect(document.activeElement?.className).toContain('bp-game'))
    expect(mocks.toast).toHaveBeenCalledWith('Back from Chrono Trigger', 'good')
    // Once per game: another look at the app is not another return.
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(mocks.invoke).toHaveBeenCalledOnce()
    expect(mocks.gameSession).not.toHaveBeenCalled()
    expect(mocks.windowFullscreen).not.toHaveBeenCalled()
  })

  it('leaves a platform on Back, then the app', async () => {
    await open()
    window.location.hash = '#/snes'
    window.dispatchEvent(new Event('hashchange'))
    await flushPromises()
    expect(pressTvBack()).toBe(true)
    expect(window.location.hash).toBe('#/')
    expect(pressTvBack()).toBe(false)
  })

  it('points a locked TV with no games at the phone', async () => {
    mocks.installs = []
    mocks.lock = { enabled: true, has_pin: true }
    const page = await open()
    expect(page.text()).toContain('No games on this TV yet.')
  })

  it('says so when RomM itself has no games', async () => {
    mocks.installs = []
    mocks.library = false
    const page = await open()
    expect(page.text()).toContain('no games in your RomM library yet')
    expect(page.get('[data-kiosk-exit]').text()).toBe('Library')
  })
})
