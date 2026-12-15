/**
 * The Jukebox on Linux: a host without GStreamer's good plugins would lock
 * up when a track starts, so the page names the missing package in a message
 * box and every Play control stays disabled until the check passes.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { nextTick } from 'vue'

const apiMock = vi.hoisted(() => ({
  status: vi.fn(),
  musicHome: vi.fn(async () => ({ tracks: 0, duration: 0, games: [], games_total: 0, playlists: [] })),
  musicFacet: vi.fn(async () => ({ items: [], total: 0 })),
  musicTracks: vi.fn(async () => ({ items: [], total: 0 })),
  musicFavorites: vi.fn(async () => ({ items: [], total: 0 })),
  musicPlaylistTracks: vi.fn(async () => ({ items: [], total: 0 })),
  deleteSoundtrack: vi.fn(),
}))

vi.mock('@/api/client', () => ({ api: apiMock, ApiError: class ApiError extends Error {} }))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }), toast: () => {} }))

import JukeboxView from '@/views/JukeboxView.vue'
import TrackList from '@/components/jukebox/TrackList.vue'
import { useStatusStore } from '@/composables/useStatus'
import { usePlayer } from '@/composables/usePlayer'
import type { Track } from '@/api/types'

const DialogStub = {
  name: 'Dialog',
  props: ['visible', 'header', 'modal', 'draggable', 'style'],
  emits: ['update:visible'],
  template: '<div v-if="visible" class="dialog-stub"><h2 class="dialog-title">{{ header }}</h2><slot /><slot name="footer" /></div>',
}

const BLOCKED = {
  ready: false,
  missing_elements: ['autoaudiosink', 'flacparse'],
  missing_packages: ['gst-plugins-good'],
  install_command: 'sudo pacman -S --needed gst-plugins-good',
  manager: 'pacman',
}

const TRACK: Track = {
  id: 42,
  rom_id: 7,
  rom_file_id: 42,
  title: 'All I Want',
  artist: 'Crazy Taxi',
  album: 'Crazy Taxi',
  stream: '/api/music/stream/42',
  duration: 105,
}

function blockedJukebox() {
  const status = useStatusStore()
  status.status.value = { jukebox: BLOCKED } as never
  return status
}

function mountJukebox() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 0 } } })
  return mount(JukeboxView, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { TrackList: true, Dialog: DialogStub },
    },
  })
}

describe('the Jukebox audio requirement', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    useStatusStore().status.value = null
    usePlayer().queue.value = []
  })

  it('names the missing package and install command in a message box on the Jukebox page', async () => {
    blockedJukebox()
    const wrapper = mountJukebox()
    await flushPromises()

    const dialog = wrapper.get('.dialog-stub')
    expect(dialog.get('.dialog-title').text()).toBe('Jukebox needs GStreamer plugins')
    expect(dialog.text()).toContain('gst-plugins-good')
    expect(dialog.text()).toContain('sudo pacman -S --needed gst-plugins-good')
    expect(dialog.text()).toContain('autoaudiosink')
    expect(wrapper.text()).toContain('Install gst-plugins-good to play soundtracks on this computer.')

    await dialog.findAll('button').find((button: { text: () => string }) => button.text() === 'Close')!.trigger('click')
    await nextTick()
    expect(wrapper.find('.dialog-stub').exists()).toBe(false)
    expect(wrapper.find('[data-testid="jukebox-audio-details"]').exists()).toBe(true)

    await wrapper.get('[data-testid="jukebox-audio-details"]').trigger('click')
    await nextTick()
    expect(wrapper.find('.dialog-stub').exists()).toBe(true)
  })

  it('closes the box and re-enables the requirement once Check again finds the plugin', async () => {
    const status = blockedJukebox()
    apiMock.status.mockResolvedValue({ jukebox: { ready: true } })
    const wrapper = mountJukebox()
    await flushPromises()

    const again = wrapper.findAll('.dialog-stub button').find((button: { text: () => string }) => button.text().includes('Check again'))!
    await again.trigger('click')
    await flushPromises()

    expect(apiMock.status).toHaveBeenCalledWith(undefined, true)
    expect(status.jukeboxReady.value).toBe(true)
    expect(wrapper.find('.dialog-stub').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Jukebox needs GStreamer plugins')
  })

  it('keeps Play all, Shuffle, row Play and the player queue disabled while blocked', async () => {
    const status = blockedJukebox()
    const player = usePlayer()
    const wrapper = mount(TrackList, {
      props: { tracks: [TRACK], label: 'Crazy Taxi' },
    })
    await nextTick()

    const playAll = wrapper.findAll('button').find((button: { text: () => string }) => button.text().includes('Play all'))!
    const shuffle = wrapper.findAll('button').find((button: { text: () => string }) => button.text().includes('Shuffle'))!
    expect(playAll.attributes('disabled')).toBeDefined()
    expect(shuffle.attributes('disabled')).toBeDefined()
    expect(wrapper.get('.jukebox-row-play').attributes('disabled')).toBeDefined()

    await wrapper.get('.jukebox-track').trigger('click')
    await player.playQueue([TRACK])
    await flushPromises()
    expect(player.queue.value).toEqual([])

    status.status.value = { jukebox: { ready: true } } as never
    await nextTick()
    expect(playAll.attributes('disabled')).toBeUndefined()
    expect(shuffle.attributes('disabled')).toBeUndefined()
    expect(wrapper.get('.jukebox-row-play').attributes('disabled')).toBeUndefined()
  })
})
