/**
 * Big Picture shows one platform at a time, oldest first, and a list of games
 * with the highlighted one told beside it.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const mocks = vi.hoisted(() => ({
  play: vi.fn(), rom: vi.fn(), themes: vi.fn(), toast: vi.fn(),
  config: {} as Record<string, unknown>,
  gbaGames: 25,
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: mocks.toast }) }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: ref({ configured: true, server: {}, pad: { bridge: true, pads: 1 }, lock: { enabled: true, platforms: [], has_pin: true } }),
    fatal: ref(''), config: ref(mocks.config), load: async () => {}, refreshStatus: async () => {},
  }),
}))
vi.mock('@/api/client', () => ({
  api: {
    platforms: async () => ({ platforms: [
      { id: 1, slug: 'gba', fs_slug: 'gba', display_name: 'Game Boy Advance', family_name: 'Nintendo', game_count: 40, local: { installed_count: mocks.gbaGames } },
      { id: 2, slug: 'nes', fs_slug: 'nes', display_name: 'NES', family_name: 'Nintendo', game_count: 9, local: { installed_count: 2 } },
      { id: 3, slug: 'ps2', fs_slug: 'ps2', display_name: 'PlayStation 2', game_count: 9, local: { installed_count: 0 } },
    ] }),
    installs: async () => ({
      installs: [
        { rom_id: 1, name: 'Metroid', platform: 'nes', platform_slug: 'nes' },
        { rom_id: 2, name: 'Contra', platform: 'nes', platform_slug: 'nes' },
        ...Array.from({ length: mocks.gbaGames }, (_, at) => ({ rom_id: 100 + at, name: `Game ${String(at).padStart(2, '0')}`, platform: 'gba', platform_slug: 'gba' })),
      ],
      history: [{ rom_id: 1, played_at: '' }],
    }),
    rom: mocks.rom, play: mocks.play, themes: mocks.themes,
    romPlaytime: async () => ({ playtime: { last_played: 0 } }),
    windowFullscreen: async () => ({ supported: true }),
  },
}))

import KioskApp from '@/kiosk/KioskApp.vue'

let page: VueWrapper
async function open(): Promise<void> {
  page = mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient: new QueryClient({ defaultOptions: { queries: { retry: false } } }) }]],
      stubs: { CoverImage: true, PlatformArt: true, PinDialog: true, ToastStack: true, AppIcon: true, StockBanner: true },
    },
  })
  await flushPromises()
  await vi.advanceTimersByTimeAsync(200)
}
async function key(name: string, repeat = false): Promise<boolean> {
  const event = new KeyboardEvent('keydown', { key: name, repeat, bubbles: true, cancelable: true })
  document.dispatchEvent(event)
  // An arrow that isn't held is let go.
  if (!repeat && name.startsWith('Arrow')) document.dispatchEvent(new KeyboardEvent('keyup', { key: name, bubbles: true }))
  await vi.advanceTimersByTimeAsync(40)
  return event.defaultPrevented
}
async function pad(name: string): Promise<void> {
  ;(window as unknown as { __rommarcadePad: (name: string) => void }).__rommarcadePad(name)
  await flushPromises()
}
const title = (): string => page.get('.kiosk-title').text()
const ring = (): string => document.activeElement?.textContent?.trim() || ''
const press = async (): Promise<void> => {
  (document.activeElement as HTMLElement).click()
  await vi.advanceTimersByTimeAsync(40)
}

beforeEach(async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'performance'] })
  window.location.hash = ''
  // The app's own reader is there, with nothing to tell.
  vi.stubGlobal('fetch', () => new Promise(() => {}))
  mocks.config = {}
  mocks.rom.mockImplementation(async (id: number) => ({ rom: {
    id, name: 'x', summary: `About ${id}`, release_year: '1986', developers: ['Nintendo'], publishers: ['Nintendo'], genres: ['Action'], players: '1',
  } }))
  mocks.play.mockImplementation(() => new Promise(() => {}))
})
afterEach(() => {
  page.unmount()
  document.body.innerHTML = ''
  document.head.innerHTML = ''
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('the platforms', () => {
  it('opens on the oldest one with games here, and says when and whose', async () => {
    await open()
    expect(title()).toBe('NES')
    expect(page.get('.kiosk-sub').text()).toBe('1985 · Nintendo · 2 games')
    expect(page.findAll('.bp-year span').map((year) => year.text())).toEqual(['1985', '2001', 'Recent', 'All'])
    expect(document.activeElement?.className).toBe('bp-platform')
    expect(page.get('[role=status]').text()).toContain('NES, 1985, Nintendo, 2 games. 1 of 4.')
  })

  it('walks one at a time, both ways and round the ends', async () => {
    await open()
    expect(await key('ArrowRight')).toBe(true)
    expect(title()).toBe('Game Boy Advance')
    await key('ArrowRight')
    expect(title()).toBe('Recently played')
    await key('ArrowRight')
    await key('ArrowRight')
    expect(title()).toBe('NES')
    await key('ArrowLeft')
    expect(title()).toBe('All games')
    await pad('rb')
    expect(title()).toBe('NES')
    await page.findAll('.bp-year')[1]!.trigger('click')
    expect(title()).toBe('Game Boy Advance')
    await page.get('.bp-side.left').trigger('click')
    expect(title()).toBe('NES')
  })

  it('has Exit above it, and down comes back', async () => {
    await open()
    expect(await key('ArrowDown')).toBe(false)
    expect(await key('ArrowUp')).toBe(true)
    expect(ring()).toBe('Exit')
    expect(await key('ArrowRight')).toBe(false)
    expect(title()).toBe('NES')
    expect(await key('ArrowDown')).toBe(true)
    expect(document.activeElement?.className).toBe('bp-platform')
  })
})

describe('the games', () => {
  it('lists the platform and tells the highlighted game once the ring rests', async () => {
    await open()
    await press()
    expect(page.findAll('.bp-game .n').map((row) => row.text())).toEqual(['Contra', 'Metroid'])
    expect(ring()).toBe('Contra')
    await key('ArrowDown')
    expect(ring()).toBe('Metroid')
    expect(page.get('.bp-info h2').text()).toBe('Metroid')
    await vi.advanceTimersByTimeAsync(400)
    await flushPromises()
    expect(page.get('.bp-info-summary').text()).toBe('About 1')
    // The publisher that is the developer too is said once.
    expect(page.findAll('.bp-facts dt').map((label) => label.text())).toEqual(['Released', 'Developer', 'Genre', 'Players'])
    await press()
    expect(mocks.play).toHaveBeenCalledWith(1, false, true, true, expect.any(AbortSignal))
  })

  it('goes back to the platform it came from, and to the game it left', async () => {
    await open()
    await key('ArrowRight')
    await press()
    await key('ArrowDown')
    await key('Escape')
    expect(page.find('.bp-stage').exists()).toBe(true)
    expect(title()).toBe('Game Boy Advance')
    await press()
    expect(ring()).toBe('Game 01')
  })

  it('changes platform from inside a list, and Back still leads out', async () => {
    await open()
    await press()
    await key('ArrowRight')
    expect(page.find('.bp-games').exists()).toBe(true)
    expect(title()).toBe('Game Boy Advance')
    expect(ring()).toBe('Game 00')
    await key('Escape')
    expect(page.find('.bp-stage').exists()).toBe(true)
    expect(title()).toBe('Game Boy Advance')
  })

  it('jumps ten games, and stops at the ends', async () => {
    await open()
    await key('ArrowRight')
    await press()
    await pad('rb')
    expect(ring()).toBe('Game 10')
    await key('PageDown')
    await key('PageDown')
    expect(ring()).toBe('Game 24')
    expect(await key('ArrowDown')).toBe(false)
    await pad('lb')
    expect(ring()).toBe('Game 14')
  })

  it('runs through the list while a direction is held, never on to Exit', async () => {
    await open()
    await key('ArrowRight')
    await press()
    await pad('down')
    expect(ring()).toBe('Game 01')
    await vi.advanceTimersByTimeAsync(1000)
    const reached = Number(ring().slice(5))
    expect(reached).toBeGreaterThan(5)
    await pad('release')
    await vi.advanceTimersByTimeAsync(1000)
    expect(ring()).toBe(`Game ${String(reached).padStart(2, '0')}`)
    await pad('up')
    await vi.advanceTimersByTimeAsync(5000)
    expect(ring()).toBe('Game 00')
    expect(await key('ArrowUp', true)).toBe(false)
    document.dispatchEvent(new KeyboardEvent('keyup', { key: 'ArrowUp', bubbles: true }))
    await key('ArrowUp')
    expect(ring()).toBe('Exit')
  })
})

describe('a theme of the person', () => {
  it('is worn', async () => {
    mocks.config = { ui: { big_picture_theme: 'night' } }
    mocks.themes.mockResolvedValue({ folder: '/t', themes: [{ id: 'night', error: '', files: ['logo.svg'], manifest: { images: { logo: 'logo.svg' }, layout: { timeline: false }, platforms: { gba: { released: '1970' } } } }] })
    await open()
    expect(page.get('.bp-brand').attributes('src')).toBe('/api/themes/night/logo.svg')
    expect(page.find('.bp-years').exists()).toBe(false)
    expect(title()).toBe('Game Boy Advance')
    expect(mocks.toast).not.toHaveBeenCalled()
  })

  it('that is broken or gone leaves the built-in look, and says so', async () => {
    mocks.config = { ui: { big_picture_theme: 'night' } }
    mocks.themes.mockResolvedValue({ folder: '/t', themes: [] })
    await open()
    expect(title()).toBe('NES')
    expect(mocks.toast.mock.calls[0]?.[0]).toBe("The theme night didn't load, so Big Picture has its own look. Its folder is gone.")
  })
})
