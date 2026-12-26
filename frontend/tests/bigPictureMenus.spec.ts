/** The tabs of a platform, the menus a held A opens, and the picture of the controller. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const mocks = vi.hoisted(() => ({
  play: vi.fn(), rom: vi.fn(), themes: vi.fn(), toast: vi.fn(),
  config: {} as Record<string, unknown>,
  gbaGames: 3, lock: { enabled: false, platforms: [], has_pin: false } as Record<string, unknown>,
  roms: vi.fn(), install: vi.fn(), uninstall: vi.fn(), cancelDownload: vi.fn(), setFavorite: vi.fn(), setPlayNext: vi.fn(),
  emulationPlatform: vi.fn(), emulationChooseEmulator: vi.fn(), romHighscores: vi.fn(), save: vi.fn(),
  gone: new Set<number>(), jobs: [] as Array<Record<string, unknown>>,
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: mocks.toast }) }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: ref({ configured: true, server: {}, controller_info: { profile: 'xbox' }, pad: { bridge: true, pads: 1 }, lock: mocks.lock }),
    fatal: ref(''), config: ref(mocks.config), saveConfig: mocks.save, load: async () => {}, refreshStatus: async () => {},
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
      ].filter((game) => !mocks.gone.has(game.rom_id)),
      history: [{ rom_id: 1, played_at: '' }],
    }),
    roms: mocks.roms, install: mocks.install, uninstall: mocks.uninstall, cancelDownload: mocks.cancelDownload,
    setFavorite: mocks.setFavorite, setPlayNext: mocks.setPlayNext,
    emulationPlatform: mocks.emulationPlatform, emulationChooseEmulator: mocks.emulationChooseEmulator,
    downloads: async () => ({ downloads: mocks.jobs.map((job) => ({ ...job })) }),
    rom: mocks.rom, play: mocks.play, themes: mocks.themes, romHighscores: mocks.romHighscores,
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
const PAGE = [1, 2, 11, 12, 13].map((id) => ({ id, name: `Rom ${id}`, size: 2048, installed: id < 3 }))
const tabs = (): string[] => page.findAll('.bp-games .bp-tab').map((tab) => `${tab.text()}${tab.attributes('aria-selected') === 'true' ? ' *' : ''}`)
const menu = (): string[] => page.findAll('.bp-menu-item').map((item) => item.get('.n').text())
async function hold(ms = 600): Promise<void> {
  await pad('a')
  await vi.advanceTimersByTimeAsync(ms)
  await pad('a-release')
  await vi.advanceTimersByTimeAsync(40)
}
async function pick(id: string): Promise<void> {
  await page.get(`[data-item=${id}]`).trigger('click')
  await vi.advanceTimersByTimeAsync(40)
}
/** The NES games, on the tab that isn't installed. */
async function openMissing(): Promise<void> {
  await open()
  await press()
  await pad('rb')
  await vi.advanceTimersByTimeAsync(40)
}
const press = async (): Promise<void> => {
  (document.activeElement as HTMLElement).click()
  await vi.advanceTimersByTimeAsync(40)
}

beforeEach(async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'performance'] })
  window.history.replaceState(null, '', '/kiosk.html?free=1')
  // The app's own reader is there, with nothing to tell.
  vi.stubGlobal('fetch', () => new Promise(() => {}))
  mocks.config = {}
  mocks.lock = { enabled: false, platforms: [], has_pin: false }
  mocks.gone.clear()
  mocks.jobs = []
  mocks.roms.mockImplementation(async ({ offset }: { offset: number }) => ({ items: PAGE.slice(offset, offset + 2), total: PAGE.length }))
  mocks.uninstall.mockResolvedValue({})
  mocks.setFavorite.mockResolvedValue({})
  mocks.cancelDownload.mockResolvedValue({})
  mocks.emulationChooseEmulator.mockResolvedValue({})
  mocks.emulationPlatform.mockResolvedValue({ emulator: { id: 'retroarch' }, emulators: [
    { id: 'retroarch', name: 'RetroArch', installed: true }, { id: 'ares', name: 'ares', installed: true }, { id: 'x', name: 'Other', installed: false }] })
  mocks.rom.mockImplementation(async (id: number) => ({ rom: {
    id, name: 'x', summary: `About ${id}`, release_year: '1986', developers: ['Nintendo'], publishers: ['Nintendo'], genres: ['Action'], players: '1',
  } }))
  mocks.play.mockImplementation(() => new Promise(() => {}))
})
afterEach(() => {
  page.unmount()
  window.history.replaceState(null, '', '/')
  document.body.innerHTML = ''
  document.head.innerHTML = ''
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('installed and not installed', () => {
  it('has a tab for each, and the shoulders turn them', async () => {
    await openMissing()
    expect(tabs()).toEqual(['Installed 2', 'Not installed 3 *'])
    // Read in pages until all are here, without the ones on this machine.
    expect(mocks.roms.mock.calls.map(([query]) => query.offset)).toEqual([0, 2, 4])
    expect(page.findAll('.bp-game .n').map((row) => row.text())).toEqual(['Rom 11', 'Rom 12', 'Rom 13'])
    expect(ring()).toBe('Rom 11')
    await pad('lb')
    expect(tabs()[0]).toBe('Installed 2 *')
  })

  it('reaches the tabs from the top of the list, and Exit from the tabs', async () => {
    await open()
    await press()
    await key('ArrowUp')
    expect(ring()).toContain('Installed')
    await key('ArrowRight')
    expect(tabs()[1]).toContain('*')
    expect(document.activeElement?.getAttribute('role')).toBe('tab')
    await key('ArrowUp')
    expect(ring()).toBe('Exit')
    await key('ArrowDown')
    await key('ArrowDown')
    expect(ring()).toBe('Rom 11')
  })

  it('installs with A, shows how far it is, and says when it is done', async () => {
    mocks.install.mockImplementation(async (id: number) => {
      mocks.jobs = [{ id: 'j', rom_id: id, name: 'Rom 11', status: 'downloading', progress: 0.42 }]
      return { download: mocks.jobs[0] }
    })
    await openMissing()
    await hold(60)
    expect(mocks.install).toHaveBeenCalledWith(11)
    expect(mocks.play).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1500)
    expect(page.get('.bp-game .p').text()).toBe('42%')
    // A second press doesn't install twice: it offers to stop.
    await hold(60)
    expect(menu()[0]).toBe('Cancel install')
    await pick('cancel')
    expect(mocks.cancelDownload).toHaveBeenCalledWith('j')
    mocks.jobs = [{ ...mocks.jobs[0], status: 'done' }]
    await vi.advanceTimersByTimeAsync(1500)
    expect(mocks.toast).toHaveBeenCalledWith('Rom 11 is installed.', 'good')
  })

  it('says so when the games cannot be read, and tries again', async () => {
    mocks.roms.mockRejectedValue(new Error('no'))
    await openMissing()
    expect(page.get('.bp-list-empty').text()).toContain('RomM didn\'t send')
    await key('ArrowRight')
    expect(title()).toBe('PlayStation 2')
  })

  it('has the platforms with nothing installed, open on what can be installed', async () => {
    await open()
    await key('ArrowRight')
    expect(title()).toBe('PlayStation 2')
    expect(page.get('.kiosk-sub').text()).toContain('9 games to install')
    await hold()
    expect(menu()).toEqual(['Not installed', 'Emulator', 'Controller layout', 'Themes', 'Screensaver'])
    await key('Escape')
    await press()
    expect(tabs()[1]).toContain('*')
    expect(page.findAll('.bp-game').length).toBeGreaterThan(0)
    // The next one has games here, so it is back on the tab that was picked.
    await key('ArrowRight')
    expect(title()).toBe('Game Boy Advance')
    expect(tabs()[0]).toContain('*')
    // The empty tab can still be looked at.
    await key('ArrowLeft')
    await pad('lb')
    expect(tabs()[0]).toContain('*')
    expect(page.get('.bp-list-empty').text()).toContain('Nothing from this platform')
  })

  it('shows a locked cabinet its installed games only', async () => {
    mocks.lock = { enabled: true, platforms: [], has_pin: true }
    await open()
    expect(page.get('.bp-years').text()).not.toContain('2000')
    await press()
    expect(tabs()).toEqual([])
    await hold()
    expect(menu()).toEqual(['Play', 'Controller layout'])
    expect(mocks.roms).not.toHaveBeenCalled()
  })
})

describe('a held A', () => {
  it('opens the menu of a game, and a short press plays it', async () => {
    await open()
    await press()
    await hold()
    expect(mocks.play).not.toHaveBeenCalled()
    expect(menu()).toEqual(['Play', 'Add to favorites', 'Add to Play Next', 'Emulator', 'Controller layout', 'Uninstall'])
    expect(ring()).toBe('Play')
    await pad('down')
    await pad('a')
    await vi.advanceTimersByTimeAsync(40)
    expect(mocks.setFavorite).toHaveBeenCalledWith(2, true)
    expect(page.find('.bp-menu').exists()).toBe(false)
    expect(ring()).toBe('Contra')
    await hold(100)
    expect(mocks.play).toHaveBeenCalledTimes(1)
  })

  it('works from the keyboard, where the held key repeats', async () => {
    await open()
    await key('Enter')
    for (let at = 0; at < 15; at += 1) await key('Enter', true)
    expect(menu()).toEqual(['Installed games', 'Not installed', 'Play a random game', 'Emulator', 'Controller layout', 'Themes', 'Screensaver'])
    document.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', bubbles: true }))
    expect(page.find('.bp-menu').exists()).toBe(true)
    await key('Escape')
    expect(page.find('.bp-menu').exists()).toBe(false)
    expect(title()).toBe('NES')
  })

  it('works from a TV remote, whose repeats are not marked as such', async () => {
    const held = async (): Promise<void> => {
      await key('Enter')
      for (let at = 0; at < 20; at += 1) {
        await vi.advanceTimersByTimeAsync(at ? 50 : 400)
        await key('Enter')
      }
      document.activeElement?.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', bubbles: true }))
      await vi.advanceTimersByTimeAsync(40)
    }
    await open()
    await held()
    expect(title()).toBe('NES')
    expect(menu()[0]).toBe('Installed games')
    // Let go, a new press is a press again.
    await key('Escape')
    await key('Enter')
    document.activeElement?.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', bubbles: true }))
    await vi.advanceTimersByTimeAsync(40)
    expect(ring()).toBe('Contra')
    await held()
    expect(menu()[0]).toBe('Play')
    expect(mocks.play).not.toHaveBeenCalled()
  })

  it('asks before it uninstalls, with Keep it first', async () => {
    await open()
    await press()
    await hold()
    await pick('uninstall')
    expect(ring()).toBe('Keep it')
    expect(mocks.uninstall).not.toHaveBeenCalled()
    mocks.uninstall.mockImplementation(async (id: number) => { mocks.gone.add(id) })
    await pick('remove')
    await vi.advanceTimersByTimeAsync(100)
    expect(mocks.uninstall).toHaveBeenCalledWith(2, true)
    expect(page.findAll('.bp-game .n').map((row) => row.text())).toEqual(['Metroid'])
    expect(ring()).toBe('Metroid')
  })

  it('gives one game an emulator of its own, and takes it back', async () => {
    let own = ''
    mocks.rom.mockImplementation(async (id: number) => ({ rom: { id, name: 'x', platform_fs_slug: 'nes', mapping: { game_emulator: own } } }))
    await open()
    await press()
    await hold()
    expect(page.get('[data-item=emulator] .h').text()).toBe('RetroArch')
    await pick('emulator')
    expect(menu()).toEqual(['Same as the platform', 'RetroArch', 'ares'])
    own = 'ares'
    await pick('ares')
    expect(mocks.emulationChooseEmulator).toHaveBeenLastCalledWith('nes', 'ares', 2)
    expect(mocks.toast).toHaveBeenCalledWith('Contra uses ares.', 'good', 3500)
    await hold()
    expect(page.get('[data-item=emulator] .h').text()).toBe('ares')
    await pick('emulator')
    expect(page.get('[data-item=ares] .h').text()).toBe('In use')
    await pick('platform')
    expect(mocks.emulationChooseEmulator).toHaveBeenLastCalledWith('nes', '', 2)
  })

  it('opens the menu of a platform, and picks its emulator there', async () => {
    await open()
    await hold()
    await pick('emulator')
    expect(menu()).toEqual(['RetroArch', 'ares'])
    await pick('ares')
    expect(mocks.emulationChooseEmulator).toHaveBeenCalledWith('nes', 'ares')
    await hold()
    await pick('missing')
    expect(tabs()[1]).toContain('*')
  })
})

describe('the screensaver', () => {
  const hints = (): string[] => page.findAll('.bp-menu-item').map((item) => `${item.get('.n').text()}: ${item.find('.h').exists() ? item.get('.h').text() : ''}`)

  it('is picked in the menu of a platform', async () => {
    mocks.save.mockResolvedValue({})
    await open()
    await hold()
    expect(hints()).toContain('Screensaver: Game art')
    await pick('screensaver')
    expect(hints()).toEqual(['Game art and banners: In use', 'Game videos: ', 'Nothing (off): ', 'Start after: 5 minutes'])
    await pick('videos')
    expect(mocks.save).toHaveBeenLastCalledWith({ ui: { big_picture_screensaver: 'videos' } })
    expect(page.find('.bp-menu').exists()).toBe(false)
    expect(mocks.toast.mock.lastCall?.[0]).toBe('The screensaver starts after 5 minutes.')
    await hold()
    await pick('screensaver')
    await pick('wait')
    expect(menu()).toContain('10 minutes')
    await pick('wait-10')
    expect(mocks.save).toHaveBeenLastCalledWith({ ui: { big_picture_screensaver_minutes: 10 } })
  })

  it('has no wait to pick while it is off, and says why a change was refused', async () => {
    mocks.config = { ui: { big_picture_screensaver: 'off' } }
    mocks.save.mockRejectedValue(new Error('Kiosk mode is on.'))
    await open()
    await hold()
    expect(hints()).toContain('Screensaver: Off')
    await pick('screensaver')
    expect(page.get('[data-item=wait]').attributes('disabled')).toBeDefined()
    await pick('art')
    expect(mocks.toast.mock.lastCall?.slice(0, 2)).toEqual(['Kiosk mode is on.', 'bad'])
  })

  it('is not in the menu of a locked cabinet', async () => {
    mocks.lock = { enabled: true, platforms: [], has_pin: true }
    await open()
    await hold()
    expect(menu()).toContain('Controller layout')
    expect(menu()).not.toContain('Screensaver')
  })
})

describe('the controller layout', () => {
  it('fills the screen with the pad, for the games and for Big Picture', async () => {
    await open()
    await hold()
    await pick('controller')
    const words = (): string => page.get('.bp-pad ul').text()
    expect(page.get('.bp-pad').attributes('data-pad')).toBe('xbox')
    expect(page.get('.bp-pad [aria-selected=true]').text()).toBe('NES games')
    // An NES pad has A on the right: B on this one.
    expect(words()).toContain('B: A')
    expect(words()).toContain('Start: Ends the game')
    await pad('rb')
    expect(page.get('.bp-pad [aria-selected=true]').text()).toBe('Big Picture')
    expect(words()).toContain('A: Open or play. Hold: menu')
    await pad('b-press')
    await pad('b-release')
    await vi.advanceTimersByTimeAsync(40)
    expect(page.find('.bp-pad').exists()).toBe(false)
    expect(document.activeElement?.className).toBe('bp-platform')
  })
})

describe('high scores', () => {
  const board = (id: string, names: string[]) => ({ id, columns: ['RANK', 'SCORE', 'NAME'], rows: names.map((name, at) => [String(at + 1), String(9000 - at), name]) })
  const answer = (over: Record<string, unknown> = {}) => ({ state: 'ok', reason: '', tables: [board('', ['ACE', 'BEE'])], fields: [], ...over })
  const scores = () => page.get('[data-item=scores]')
  async function openNes(): Promise<void> {
    await open()
    await press()
    await hold()
  }
  beforeEach(() => {
    mocks.rom.mockImplementation(async (id: number) => ({ rom: { id, name: 'x', highscore_supported: true } }))
    mocks.romHighscores.mockResolvedValue(answer())
  })

  it('are in the menu of a game that has them, and fill the screen', async () => {
    await openNes()
    expect(menu().slice(0, 2)).toEqual(['Play', 'High scores'])
    expect(scores().attributes('disabled')).toBeUndefined()
    await pick('scores')
    expect(page.find('.bp-menu').exists()).toBe(false)
    const view = page.get('.bp-scores')
    expect(view.get('h2').text()).toBe('Contra')
    expect(view.findAll('th').map((cell) => cell.text())).toEqual(['RANK', 'SCORE', 'NAME'])
    expect(view.findAll('tbody tr').map((row) => row.text())).toEqual(['19000ACE', '28999BEE'])
    expect(ring()).toBe('Close')
    await pad('b-press')
    await pad('b-release')
    await vi.advanceTimersByTimeAsync(40)
    expect(page.find('.bp-scores').exists()).toBe(false)
    expect(ring()).toContain('Contra')
  })

  it('go from table to table with the shoulders, both ways', async () => {
    mocks.romHighscores.mockResolvedValue(answer({ tables: [board('MAIN', ['ACE']), board('', ['BEE']), board('BEGINNER', ['CAT'])] }))
    await openNes()
    await pick('scores')
    const tab = (): string => page.get('.bp-scores [role=tab][aria-selected=true]').text()
    expect(page.findAll('.bp-scores [role=tab]').map((one) => one.text())).toEqual(['MAIN', 'Table 2', 'BEGINNER'])
    await pad('lb')
    expect(tab()).toBe('BEGINNER')
    expect(page.get('.bp-scores tbody').text()).toContain('CAT')
    await pad('rb')
    expect(tab()).toBe('MAIN')
    await key('ArrowRight')
    expect(tab()).toBe('Table 2')
    // The ring stays on Close, so A is a way out too.
    await pad('a')
    await vi.advanceTimersByTimeAsync(40)
    expect(page.find('.bp-scores').exists()).toBe(false)
  })

  it('are gray, with the reason, when there are none to show', async () => {
    for (const [state, hint] of [['no-file', 'None yet'], ['no-decoder', 'Needs hi2txt'], ['unreadable', 'Can\'t be read']] as const) {
      mocks.romHighscores.mockResolvedValue(answer({ state, tables: [] }))
      await openNes()
      expect(scores().attributes('disabled')).toBeDefined()
      expect(scores().get('.h').text()).toBe(hint)
      page.unmount()
      window.history.replaceState(null, '', '/kiosk.html?free=1')
    }
    mocks.romHighscores.mockRejectedValue(new Error('no'))
    await openNes()
    expect(scores().get('.h').text()).toBe('Can\'t be read')
  })

  it('are not in the menu of a game hi2txt cannot read, or one that is not installed', async () => {
    mocks.rom.mockImplementation(async (id: number) => ({ rom: { id, name: 'x', highscore_supported: false } }))
    await openNes()
    expect(menu()).not.toContain('High scores')
    page.unmount()
    window.history.replaceState(null, '', '/kiosk.html?free=1')
    mocks.rom.mockImplementation(async (id: number) => ({ rom: { id, name: 'x', highscore_supported: true } }))
    await openMissing()
    await hold()
    expect(menu()).toContain('Install')
    expect(menu()).not.toContain('High scores')
    expect(mocks.romHighscores).not.toHaveBeenCalled()
  })

  it('are there on a locked cabinet too', async () => {
    mocks.lock = { enabled: true, platforms: [], has_pin: true, authorized: false, idle_seconds: 0 }
    await openNes()
    expect(menu()).toEqual(['Play', 'High scores', 'Controller layout'])
  })
})
