/** Big Picture left alone: the screensaver, what it shows, and what ends it. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { nextTick, ref } from 'vue'

const mocks = vi.hoisted(() => ({
  ui: {} as Record<string, unknown>, rom: vi.fn(), play: vi.fn(), session: vi.fn(), save: vi.fn(), video: true,
  hasVideo: new Set<number>(), noArt: new Set<number>(),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: vi.fn() }) }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: ref({ configured: true, server: {}, controller_info: { profile: 'xbox' }, pad: { bridge: true, pads: 1 }, jukebox: { video: mocks.video }, lock: { enabled: false, platforms: [] } }),
    fatal: ref(''), config: ref({ ui: mocks.ui }), jukebox: ref({ video: mocks.video }), saveConfig: mocks.save, load: async () => {}, refreshStatus: async () => {},
  }),
}))
vi.mock('@/api/client', () => ({
  api: {
    platforms: async () => ({ platforms: [{ id: 2, slug: 'nes', fs_slug: 'nes', display_name: 'NES', game_count: 9, local: { installed_count: 3 } }] }),
    installs: async () => ({
      installs: [1, 2, 3].map((id) => ({ rom_id: id, name: `Game ${id}`, platform: 'nes', platform_slug: 'nes', platform_name: 'NES', cover: true })),
      history: [],
    }),
    downloads: async () => ({ downloads: [] }),
    rom: mocks.rom, play: mocks.play, gameSession: mocks.session,
    emulationPlatform: async () => ({ emulators: [] }),
    romPlaytime: async () => ({ playtime: {} }),
    windowFullscreen: async () => ({ supported: true }),
  },
}))

import KioskApp from '@/kiosk/KioskApp.vue'
import BigPictureScreensaver from '@/components/settings/BigPictureScreensaver.vue'

const MINUTE = 60_000
let page: VueWrapper
const tick = async (ms: number): Promise<void> => { await vi.advanceTimersByTimeAsync(ms) }
async function open(): Promise<void> {
  page = mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient: new QueryClient({ defaultOptions: { queries: { retry: false } } }) }]],
      stubs: { CoverImage: true, PlatformArt: true, PinDialog: true, ToastStack: true, AppIcon: true, StockBanner: true, Transition: false },
    },
  })
  await flushPromises()
  await tick(200)
}
const saver = (): HTMLElement | null => document.querySelector('.bp-saver:not(.bp-saver-leave-active)')
const name = (): string => saver()?.querySelector('.bp-saver-slide:not(.bp-saver-leave-active) strong')?.textContent ?? ''
const art = (): string => saver()?.querySelector('.bp-saver-slide:not(.bp-saver-leave-active) .bp-saver-art')?.getAttribute('src') ?? ''
const clip = (): HTMLVideoElement | null => saver()?.querySelector<HTMLVideoElement>('.bp-saver-slide:not(.bp-saver-leave-active) video') ?? null
async function pad(edge: string): Promise<void> {
  ;(window as unknown as { __rommarcadePad: (name: string) => void }).__rommarcadePad(edge)
  await flushPromises()
}
async function key(type: 'keydown' | 'keyup', name: string, repeat = false): Promise<void> {
  document.dispatchEvent(new KeyboardEvent(type, { key: name, code: name, repeat, bubbles: true, cancelable: true }))
  await flushPromises()
}
async function pointer(type: string, x: number, y: number): Promise<void> {
  const event = new MouseEvent(type, { clientX: x, clientY: y, bubbles: true })
  ;(document.querySelector('.bp-saver') ?? document.body).dispatchEvent(event)
  await flushPromises()
}
const list = (): boolean => page.find('.bp-games').exists()

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'performance'] })
  window.history.replaceState(null, '', '/kiosk.html?free=1')
  vi.stubGlobal('fetch', () => new Promise(() => {}))
  vi.stubGlobal('Image', class {
    onload = (): void => {}
    onerror = (): void => {}
    set src(url: string) {
      const id = Number(/\d+/.exec(url)?.[0])
      queueMicrotask(() => (url.includes('/hero/') && mocks.noArt.has(id) ? this.onerror() : this.onload()))
    }
  })
  Object.defineProperties(HTMLVideoElement.prototype, {
    videoWidth: { configurable: true, get: () => 640 }, videoHeight: { configurable: true, get: () => 480 },
  })
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue()
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockReturnValue()
  vi.spyOn(HTMLMediaElement.prototype, 'load').mockReturnValue()
  mocks.ui = {}
  mocks.video = true
  mocks.hasVideo.clear()
  mocks.noArt.clear()
  mocks.play.mockImplementation(() => new Promise(() => {}))
  mocks.session.mockResolvedValue({ active: false })
  mocks.save.mockResolvedValue({})
  mocks.rom.mockImplementation(async (id: number) => ({ rom: {
    id, name: `Game ${id}`, hero: `/api/hero/${id}`, hero_source: 'fanart', video: mocks.hasVideo.has(id) ? `/api/video/${id}` : '',
  } }))
})
afterEach(() => {
  page?.unmount()
  document.body.innerHTML = ''
  window.history.replaceState(null, '', '/')
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.clearAllMocks()
})

describe('when it starts', () => {
  it('waits five minutes by default, from the last input', async () => {
    await open()
    await tick(4 * MINUTE)
    await pad('down')
    await pad('release')
    await tick(4.9 * MINUTE)
    expect(saver()).toBeNull()
    await tick(0.2 * MINUTE)
    expect(saver()).not.toBeNull()
  })

  it('waits as long as the settings say, and never when it is off', async () => {
    mocks.ui = { big_picture_screensaver_minutes: 1 }
    await open()
    await tick(MINUTE)
    expect(saver()).not.toBeNull()
    page.unmount()
    mocks.ui = { big_picture_screensaver: 'off', big_picture_screensaver_minutes: 1 }
    await open()
    await tick(10 * MINUTE)
    expect(saver()).toBeNull()
  })

  it('counts a button Big Picture has no use for, and a mouse that moves but not one that lies still', async () => {
    await open()
    await tick(3 * MINUTE)
    await pad('other')
    await tick(3 * MINUTE)
    expect(saver()).toBeNull()
    await pointer('pointermove', 100, 100)
    await pointer('pointermove', 300, 100)
    await tick(3 * MINUTE)
    expect(saver()).toBeNull()
    await pointer('pointermove', 300, 100)
    await tick(2.1 * MINUTE)
    expect(saver()).not.toBeNull()
  })

  it('stays away while a game runs, and waits again after it', async () => {
    await open()
    mocks.session.mockResolvedValue({ active: true, name: 'Game 1' })
    await tick(8 * MINUTE)
    expect(saver()).toBeNull()
    mocks.session.mockResolvedValue({ active: false })
    await tick(4 * MINUTE)
    expect(saver()).toBeNull()
    await tick(1.2 * MINUTE)
    expect(saver()).not.toBeNull()
  })
})

describe('what ends it', () => {
  beforeEach(async () => {
    mocks.ui = { big_picture_screensaver_minutes: 1 }
    await open()
    await tick(MINUTE + 100)
    expect(saver()).not.toBeNull()
  })

  it('is a button, which does nothing else', async () => {
    await pad('a')
    expect(saver()).toBeNull()
    await tick(700)
    await pad('a-release')
    expect(list()).toBe(false)
    expect(page.find('.bp-menu').exists()).toBe(false)
    await pad('a')
    await pad('a-release')
    await tick(40)
    expect(list()).toBe(true)
  })

  it('is Start or B, and neither leaves Big Picture', async () => {
    const left = vi.spyOn(window.location, 'replace').mockReturnValue()
    await pad('start')
    expect(saver()).toBeNull()
    await tick(MINUTE + 100)
    await pad('b-press')
    await tick(1000)
    await pad('b-release')
    expect(saver()).toBeNull()
    expect(left).not.toHaveBeenCalled()
  })

  it('is a key, which does nothing else until it is let go', async () => {
    await key('keydown', 'Enter')
    expect(saver()).toBeNull()
    await key('keydown', 'Enter', true)
    // Android's way of repeating a key.
    await key('keydown', 'Enter')
    await tick(600)
    await key('keyup', 'Enter')
    await tick(40)
    expect(list()).toBe(false)
    expect(page.find('.bp-menu').exists()).toBe(false)
    await key('keydown', 'Enter')
    await key('keyup', 'Enter')
    await tick(40)
    expect(list()).toBe(true)
  })

  it('is the mouse moving, its wheel, or a click on it', async () => {
    await pointer('pointermove', 100, 100)
    await pointer('pointermove', 104, 100)
    await pointer('pointerdown', 104, 100)
    expect(saver()).not.toBeNull()
    await pointer('click', 104, 100)
    expect(saver()).toBeNull()
    await tick(MINUTE + 100)
    expect(saver()).not.toBeNull()
    await pointer('pointermove', 160, 100)
    expect(saver()).toBeNull()
    await tick(MINUTE + 100)
    await pointer('wheel', 160, 100)
    expect(saver()).toBeNull()
  })
})

describe('what it shows', () => {
  it('goes through every game before one comes again, a cover where there is no banner', async () => {
    mocks.noArt.add(2)
    await open()
    await tick(5 * MINUTE + 100)
    const seen: string[] = []
    for (let at = 0; at < 6; at += 1) {
      seen.push(name())
      expect(art()).toBe(name() === 'Game 2' ? '/api/cover/2?size=large' : `/api/hero/${name().slice(5)}`)
      await tick(12_000)
      await flushPromises()
    }
    expect([...seen.slice(0, 3)].sort()).toEqual(['Game 1', 'Game 2', 'Game 3'])
    expect([...seen.slice(3)].sort()).toEqual(['Game 1', 'Game 2', 'Game 3'])
    expect(seen[3]).not.toBe(seen[2])
  })

  it('plays the videos of the games that have one, each to its end', async () => {
    mocks.ui = { big_picture_screensaver: 'videos', big_picture_video_sound: true }
    mocks.hasVideo.add(1).add(3)
    await open()
    await tick(5 * MINUTE + 100)
    const seen: string[] = []
    for (let at = 0; at < 4; at += 1) {
      const video = clip()!
      expect(video.getAttribute('src')).toBe(`/api/video/${name().slice(5)}`)
      expect(video.loop).toBe(false)
      expect(video.muted).toBe(false)
      seen.push(name())
      video.dispatchEvent(new Event('playing'))
      await tick(30_000)
      expect(name()).toBe(seen.at(-1))
      video.dispatchEvent(new Event('ended'))
      await tick(10)
    }
    expect([...new Set(seen)].sort()).toEqual(['Game 1', 'Game 3'])
  })

  it('moves on from a video that never starts', async () => {
    mocks.ui = { big_picture_screensaver: 'videos' }
    mocks.hasVideo.add(1).add(3)
    await open()
    await tick(5 * MINUTE + 100)
    const first = name()
    await tick(8_100)
    expect(name()).not.toBe(first)
    expect(clip()).not.toBeNull()
  })

  it('shows art when no game has a video, or this computer plays none', async () => {
    mocks.ui = { big_picture_screensaver: 'videos' }
    await open()
    await tick(5 * MINUTE + 100)
    expect(art()).toContain('/api/hero/')
    expect(clip()).toBeNull()
    page.unmount()
    mocks.video = false
    mocks.hasVideo.add(1).add(2).add(3)
    await open()
    await tick(5 * MINUTE + 100)
    expect(art()).toContain('/api/hero/')
    expect(clip()).toBeNull()
  })

  it('has the covers when RomM is away', async () => {
    mocks.rom.mockRejectedValue(new Error('offline'))
    await open()
    await tick(5 * MINUTE + 100)
    expect(art()).toContain('/api/cover/')
  })
})

describe('the settings', () => {
  it('save what is shown and the wait', async () => {
    mocks.ui = { big_picture_screensaver_minutes: 7 }
    page = mount(BigPictureScreensaver, { global: { stubs: { Select: { name: 'Select', props: ['modelValue', 'options', 'disabled'], emits: ['update:modelValue'], template: '<i />' } } } })
    const [shows, after] = page.findAllComponents({ name: 'Select' })
    expect(shows!.props('modelValue')).toBe('art')
    expect(after!.props('options')).toContainEqual({ value: 7, label: '7 minutes' })
    shows!.vm.$emit('update:modelValue', 'videos')
    await nextTick()
    after!.vm.$emit('update:modelValue', 10)
    await flushPromises()
    expect(mocks.save.mock.calls).toEqual([[{ ui: { big_picture_screensaver: 'videos' } }], [{ ui: { big_picture_screensaver_minutes: 10 } }]])
  })
})
