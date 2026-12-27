/** The highlighted game's video in Big Picture, and its settings. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const mocks = vi.hoisted(() => ({
  config: {} as Record<string, unknown>,
  jukebox: { ready: true, video: true } as Record<string, unknown> | undefined,
  saveConfig: vi.fn(async () => {}), play: vi.fn(), screenscraper: vi.fn(async () => ({ state: 'ok' })),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: ref({ configured: true, server: {}, controller_info: { profile: 'xbox' }, pad: { bridge: true, pads: 1 }, lock: {}, jukebox: mocks.jukebox }),
    jukebox: ref(mocks.jukebox || { ready: true }),
    fatal: ref(''), config: ref(mocks.config), load: async () => {}, refreshStatus: async () => {}, saveConfig: mocks.saveConfig,
  }),
}))
vi.mock('@/api/client', () => ({
  api: {
    platforms: async () => ({ platforms: [{ id: 2, slug: 'nes', fs_slug: 'nes', display_name: 'NES', game_count: 3, local: { installed_count: 3 } }] }),
    installs: async () => ({ installs: [1, 2, 3].map((id) => ({ rom_id: id, name: `Game ${id}`, platform: 'nes', platform_slug: 'nes' })), history: [] }),
    roms: async () => ({ items: [], total: 0 }), downloads: async () => ({ downloads: [] }),
    // The third has none.
    rom: async (id: number) => ({ rom: { id, name: `Game ${id}`, hero: `/api/hero/${id}`, video: Number(id) < 3 ? `/api/video/${id}` : '' } }),
    romPlaytime: async () => ({ playtime: {} }), windowFullscreen: async () => ({ supported: true }), play: mocks.play,
    screenscraper: mocks.screenscraper,
  },
}))

import KioskApp from '@/kiosk/KioskApp.vue'
import BigPictureVideo from '@/components/settings/BigPictureVideo.vue'
import { resolveTheme } from '@/kiosk/theme'

let page: VueWrapper | undefined
const starts: boolean[] = []
let refuseSound = false
/** The size the engine learns; 0 where it can't decode the picture. */
let width = 640

async function openList(): Promise<void> {
  page = mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient: new QueryClient({ defaultOptions: { queries: { retry: false } } }) }]],
      stubs: { CoverImage: true, PlatformArt: true, PinDialog: true, ToastStack: true, AppIcon: true, StockBanner: true },
    },
  })
  await flushPromises()
  await vi.advanceTimersByTimeAsync(200)
  ;(document.activeElement as HTMLElement).click()
  await vi.advanceTimersByTimeAsync(400)
}
async function pad(name: string, wait = 40): Promise<void> {
  ;(window as unknown as { __rommarcadePad: (name: string) => void }).__rommarcadePad(name)
  await vi.advanceTimersByTimeAsync(wait)
}
async function arrow(name: string, wait: number): Promise<void> {
  document.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true }))
  await vi.advanceTimersByTimeAsync(wait)
}
const src = (): string => page!.find('.bp-video').exists() ? page!.get('.bp-video').attributes('src') || '' : ''

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'performance'] })
  window.history.replaceState(null, '', '/kiosk.html?free=1')
  vi.stubGlobal('fetch', () => new Promise(() => {}))
  mocks.config = {}
  mocks.jukebox = { ready: true, video: true }
  mocks.saveConfig.mockClear()
  sessionStorage.clear()
  starts.length = 0
  refuseSound = false
  width = 640
  Object.defineProperties(HTMLVideoElement.prototype, {
    videoWidth: { configurable: true, get: () => width }, videoHeight: { configurable: true, get: () => width * 0.75 },
  })
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(async function (this: HTMLMediaElement) {
    starts.push(this.muted)
    if (refuseSound && !this.muted) throw new DOMException('no', 'NotAllowedError')
  })
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {})
})
afterEach(() => {
  page?.unmount()
  page = undefined
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('in a list of games', () => {
  it('plays, muted, once the ring has stayed on a game, and is seen when frames arrive', async () => {
    await openList()
    expect(src()).toBe('')
    await vi.advanceTimersByTimeAsync(1500)
    expect(src()).toBe('/api/video/1')
    expect(starts).toEqual([true])
    expect(page!.find('.bp-banner.playing').exists()).toBe(false)
    await page!.get('.bp-video').trigger('playing')
    expect(page!.find('.bp-banner.playing .bp-video.playing').exists()).toBe(true)
    await page!.get('.bp-video').trigger('error')
    expect(page!.find('.playing').exists()).toBe(false)
  })

  it('takes the shape of a video whose size comes late', async () => {
    await openList()
    await vi.advanceTimersByTimeAsync(1500)
    const video = page!.get('.bp-video')
    width = 0
    await video.trigger('loadedmetadata')
    expect(video.attributes('style')).toContain('--shape: 2')
    await video.trigger('playing')
    expect(page!.find('.bp-banner.playing').exists()).toBe(false)
    width = 640
    await video.trigger('resize')
    expect(video.attributes('style')).toContain('--shape: 1.333')
    expect(page!.find('.bp-banner.playing').exists()).toBe(true)
    await vi.advanceTimersByTimeAsync(3000)
    expect(HTMLMediaElement.prototype.pause).not.toHaveBeenCalled()
  })

  it('leaves the banner up and goes quiet when only the sound can be decoded', async () => {
    width = 0
    await openList()
    await vi.advanceTimersByTimeAsync(1500)
    await page!.get('.bp-video').trigger('playing')
    await vi.advanceTimersByTimeAsync(1600)
    expect(page!.find('.playing').exists()).toBe(false)
    expect(HTMLMediaElement.prototype.pause).toHaveBeenCalledTimes(1)
  })

  it('stops at the next game, asks nothing for the ones passed, and leaves a game without one alone', async () => {
    await openList()
    await vi.advanceTimersByTimeAsync(1500)
    await page!.get('.bp-video').trigger('playing')
    await arrow('ArrowDown', 300)
    expect(src()).toBe('')
    expect(page!.find('.bp-banner.playing').exists()).toBe(false)
    expect(HTMLMediaElement.prototype.pause).toHaveBeenCalled()
    await arrow('ArrowDown', 3000)
    expect(src()).toBe('')
    expect(starts).toHaveLength(1)
    await arrow('ArrowUp', 2500)
    expect(src()).toBe('/api/video/2')
  })

  it('stops under a menu, while a game starts and runs, and in a hidden window', async () => {
    await openList()
    await vi.advanceTimersByTimeAsync(1500)
    await pad('a', 700)
    expect(page!.find('.bp-menu').exists()).toBe(true)
    expect(src()).toBe('')
    await pad('a-release')
    await pad('b')
    expect(src()).toBe('/api/video/1')
    const hidden = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(src()).toBe('')
    hidden.mockReturnValue('visible')
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(src()).toBe('/api/video/1')
    mocks.play.mockReturnValue(new Promise(() => {}))
    ;(document.activeElement as HTMLElement).click()
    await vi.advanceTimersByTimeAsync(40)
    expect(mocks.play).toHaveBeenCalled()
    expect(src()).toBe('')
  })

  it('never plays when turned off, or before the app says this computer can', async () => {
    for (const [config, jukebox] of [
      [{ ui: { big_picture_videos: false } }, { ready: true, video: true }],
      [{}, { ready: true, video: false }],
      [{}, undefined],
    ] as const) {
      mocks.config = config
      mocks.jukebox = jukebox
      await openList()
      await vi.advanceTimersByTimeAsync(3000)
      expect(src()).toBe('')
      page!.unmount()
    }
    expect(starts).toEqual([])
  })

  it('plays with sound when asked to, and without where the engine refuses it', async () => {
    mocks.config = { ui: { big_picture_video_sound: true } }
    await openList()
    await vi.advanceTimersByTimeAsync(1500)
    expect(starts).toEqual([false])
    refuseSound = true
    await arrow('ArrowDown', 2500)
    expect(starts).toEqual([false, false, true])
    // The engine's refusal is not the person's choice.
    await page!.get('.bp-video').trigger('volumechange')
    refuseSound = false
    await arrow('ArrowUp', 2500)
    expect(starts).toEqual([false, false, true, false])
  })

  it.each([false, true])('keeps what was chosen in the desktop for the next game, with the sound setting %s', async (sound) => {
    mocks.config = { ui: { big_picture_video_sound: sound } }
    await openList()
    await vi.advanceTimersByTimeAsync(1500)
    const video = page!.get('.bp-video')
    // The page's own change is announced as well.
    await video.trigger('volumechange')
    await arrow('ArrowDown', 2500)
    expect(starts).toEqual([!sound, !sound])
    // WebKitGTK passes the desktop's mute on to the element.
    ;(page!.get('.bp-video').element as HTMLVideoElement).muted = sound
    await page!.get('.bp-video').trigger('volumechange')
    await arrow('ArrowUp', 2500)
    expect(starts).toEqual([!sound, !sound, sound])
    // Back in Big Picture later, still so.  Changing the setting ends it, and
    // changing it back does not bring it back.
    for (const [setting, muted] of [[sound, sound], [!sound, sound], [sound, !sound]] as const) {
      page!.unmount()
      window.history.replaceState(null, '', '/kiosk.html?free=1')
      mocks.play.mockClear()
      mocks.config = { ui: { big_picture_video_sound: setting } }
      starts.length = 0
      await openList()
      await vi.advanceTimersByTimeAsync(1500)
      expect(starts).toEqual([muted])
    }
  })
})

it('a theme sets the delay and the fit, within reason', () => {
  const video = (own: unknown) => resolveTheme({ id: 'x', manifest: { video: own }, files: [], error: '' }).video
  expect(video(undefined)).toEqual({ delay: 1.5, fit: 'contain' })
  expect(video({ delay: 4, fit: 'cover' })).toEqual({ delay: 4, fit: 'cover' })
  expect(video({ delay: 0, fit: 'zoom' })).toEqual({ delay: 0.5, fit: 'contain' })
  expect(video({ delay: 'soon' })).toEqual({ delay: 1.5, fit: 'contain' })
})

it('Settings saves both choices and names what Linux lacks', async () => {
  mocks.jukebox = { ready: false, video: false, missing_packages: ['gst-libav'] }
  const card = mount(BigPictureVideo, { global: { stubs: { ToggleSwitch: { props: ['modelValue', 'disabled'], emits: ['update:modelValue'], template: '<button :disabled="disabled" @click="$emit(\'update:modelValue\', !modelValue)" />' } } } })
  expect(card.get('.note').text()).toContain('Install gst-libav')
  await card.get('[data-test=big-picture-videos]').trigger('click')
  expect(mocks.saveConfig).toHaveBeenLastCalledWith({ ui: { big_picture_videos: false } })
  await flushPromises()
  await card.get('[data-test=big-picture-video-sound]').trigger('click')
  expect(mocks.saveConfig).toHaveBeenLastCalledWith({ ui: { big_picture_video_sound: true } })
})

it('Settings says why RomM gets no videos from ScreenScraper, and nothing when it can', async () => {
  mocks.jukebox = { ready: true, video: true }
  const note = async (state: string): Promise<string> => {
    mocks.screenscraper.mockResolvedValueOnce({ state })
    const card = mount(BigPictureVideo, { global: { stubs: { ToggleSwitch: true } } })
    await flushPromises()
    const found = card.find('[data-test=screenscraper-note]')
    return found.exists() ? found.text() : ''
  }
  expect(await note('credentials')).toContain('SCREENSCRAPER_DEV_ID')
  expect(await note('off')).toContain('no ScreenScraper account')
  expect(await note('unreachable')).toContain('Check the ScreenScraper account')
  expect(await note('ok')).toBe('')
  expect(await note('')).toBe('')
})
