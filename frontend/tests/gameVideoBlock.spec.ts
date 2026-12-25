/** The game page's video: there when RomM has one, and quiet when it should be. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'

const music = { playing: ref(false), toggle: vi.fn() }
const jukebox = ref<Record<string, unknown>>({ ready: true, video: true })
const busy = ref(false)
vi.mock('@/composables/usePlayer', () => ({ usePlayer: () => music }))
vi.mock('@/composables/useStatus', () => ({ useStatusStore: () => ({ jukebox }) }))
vi.mock('@/composables/useRomActions', () => ({ useRomActions: () => ({ isBusy: () => busy.value }) }))

import GameVideoBlock from '@/components/game/GameVideoBlock.vue'

const pause = vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {})
const block = (rom: Record<string, unknown> = {}) => mount(GameVideoBlock, {
  props: { rom: { id: 7, name: 'Crazy Taxi', video: '/api/video/7', hero: '/api/hero/7', ...rom } as never },
})

describe('GameVideoBlock', () => {
  beforeEach(() => {
    music.playing.value = false
    busy.value = false
    jukebox.value = { ready: true, video: true }
    vi.clearAllMocks()
  })

  it('draws nothing for a game without a video', () => {
    expect(block({ video: '' }).find('section').exists()).toBe(false)
  })

  it('waits to be played, with the banner as its picture', () => {
    const video = block().get('video')
    expect(video.attributes()).toMatchObject({ src: '/api/video/7', poster: '/api/hero/7', preload: 'none' })
    expect(video.attributes('controls')).toBeDefined()
    expect(video.attributes('autoplay')).toBeUndefined()
  })

  it('pauses the music, and is paused by music and by the game starting', async () => {
    const wrapper = block()
    await wrapper.get('video').trigger('play')
    expect(music.toggle).not.toHaveBeenCalled()
    music.playing.value = true
    await nextTick()
    expect(pause).toHaveBeenCalledTimes(1)
    await wrapper.get('video').trigger('play')
    expect(music.toggle).toHaveBeenCalledTimes(1)
    busy.value = true
    await nextTick()
    expect(pause).toHaveBeenCalledTimes(2)
  })

  it('says why it cannot play, and tries again for the next game', async () => {
    const wrapper = block()
    await wrapper.get('video').trigger('error')
    expect(wrapper.find('video').exists()).toBe(false)
    expect(wrapper.text()).toContain('didn\'t play')
    await wrapper.setProps({ rom: { id: 8, name: 'B', video: '/api/video/8' } as never })
    expect(wrapper.get('video').attributes('src')).toBe('/api/video/8')
    jukebox.value = { ready: true, video: false, missing_packages: ['gst-libav'] }
    await nextTick()
    expect(wrapper.find('video').exists()).toBe(false)
    expect(wrapper.text()).toContain('gst-libav')
  })

  it('lets go of the file when the page is left', () => {
    const wrapper = block()
    const video = wrapper.get('video').element
    wrapper.unmount()
    expect(pause).toHaveBeenCalled()
    expect(video.hasAttribute('src')).toBe(false)
  })
})
