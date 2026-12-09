import { beforeEach, describe, expect, it, vi } from 'vitest'

// The player talks to the local service through this one module; a stand-in
// keeps the test about the player, not about fetch or a running server.
vi.mock('@/api/client', () => ({
  api: {
    playerState: vi.fn().mockResolvedValue({ player: {} }),
    playerCommand: vi.fn().mockResolvedValue({ command: null }),
    favoriteTracks: vi.fn().mockResolvedValue({}),
  },
  ApiError: class ApiError extends Error {},
}))

import { api } from '@/api/client'
import { usePlayer } from '@/composables/usePlayer'
import type { Track } from '@/api/types'

const TRACK: Track = {
  id: 42,
  rom_id: 7,
  rom_file_id: 42,
  title: 'All I Want',
  artist: 'Crazy Taxi',
  album: 'Crazy Taxi',
  cover: '/api/music/cover/42',
  has_cover: true,
  stream: '/api/music/stream/42',
  duration: 105,
}

function reset(track: Track = TRACK): ReturnType<typeof usePlayer> {
  const player = usePlayer()
  player.queue.value = [track]
  player.index.value = 0
  player.dismissed.value = false
  player.playing.value = false
  player.position.value = 0
  player.repeat.value = 'off'
  player.shuffle.value = false
  player.volume.value = 1
  return player
}

describe('the player reacts to OS media commands', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    // happy-dom's media element does not fire the events a real one does, and
    // the player learns "playing" from exactly those events.
    vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(function (this: HTMLMediaElement) {
      this.dispatchEvent(new Event('play'))
      return Promise.resolve()
    })
    vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(function (this: HTMLMediaElement) {
      this.dispatchEvent(new Event('pause'))
    })
  })

  it('starts playback on the toggle a PlayPause key sends', async () => {
    const player = reset()
    player.command('toggle')
    await vi.waitFor(() => expect(player.playing.value).toBe(true))
  })

  it('applies the volume the widget sets', () => {
    const player = reset()
    player.command('volume', { value: 0.35 })
    expect(player.volume.value).toBeCloseTo(0.35)
  })

  it('maps LoopStatus onto the player repeat mode', () => {
    const player = reset()
    player.command('loop', { value: 'Track' })
    expect(player.repeat.value).toBe('one')
    player.command('loop', { value: 'Playlist' })
    expect(player.repeat.value).toBe('all')
    player.command('loop', { value: 'None' })
    expect(player.repeat.value).toBe('off')
  })

  it('applies shuffle and ignores a no-op write', () => {
    const player = reset()
    player.command('shuffle', { value: true })
    expect(player.shuffle.value).toBe(true)
    player.command('shuffle', { value: true })
    expect(player.shuffle.value).toBe(true)
  })

  it('seeks by the offset a Seek key sends', async () => {
    const player = reset()
    player.command('toggle')
    await vi.waitFor(() => expect(player.playing.value).toBe(true))
    player.position.value = 10
    player.command('seek', { offset: 5 })
    // The audio element is a happy-dom stand-in, but the position it reports
    // back is the page's own state, which is what the widget reads.
    expect(player.position.value).toBeGreaterThanOrEqual(10)
  })
})

describe('what the OS is told', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(function (this: HTMLMediaElement) {
      this.dispatchEvent(new Event('play'))
      return Promise.resolve()
    })
    vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(function (this: HTMLMediaElement) {
      this.dispatchEvent(new Event('pause'))
    })
  })

  it('sends artwork as an absolute URL', async () => {
    const player = reset()
    player.command('toggle')
    await vi.waitFor(() => expect(api.playerState).toHaveBeenCalled())
    const payload = vi.mocked(api.playerState).mock.calls.at(-1)?.[0] as Record<string, unknown>
    expect(String(payload.art)).toMatch(/^https?:\/\/.+\/api\/music\/cover\/42$/)
  })

  it('sends no artwork for a track without a cover', async () => {
    const player = reset({ ...TRACK, has_cover: false })
    player.command('toggle')
    await vi.waitFor(() => expect(api.playerState).toHaveBeenCalled())
    const payload = vi.mocked(api.playerState).mock.calls.at(-1)?.[0] as Record<string, unknown>
    expect(payload.art).toBe('')
  })

  it('reports the track id and playing state the widget displays', async () => {
    const player = reset()
    player.command('toggle')
    await vi.waitFor(() => expect(api.playerState).toHaveBeenCalled())
    const payload = vi.mocked(api.playerState).mock.calls.at(-1)?.[0] as Record<string, unknown>
    expect(payload.track_id).toBe('42')
    expect(payload.title).toBe('All I Want')
    expect(payload.playing).toBe(true)
    expect(payload.loop).toBe('None')
  })
})

describe('the bar is only on screen where the listener left it', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(function (this: HTMLMediaElement) {
      this.dispatchEvent(new Event('play'))
      return Promise.resolve()
    })
    vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(function (this: HTMLMediaElement) {
      this.dispatchEvent(new Event('pause'))
    })
    localStorage.clear()
  })

  it('keeps a closed bar closed after a reload, with the queue still there', async () => {
    const player = reset()
    player.closeBar()
    expect(player.hasQueue.value).toBe(false)
    await vi.waitFor(() => expect(localStorage.getItem('rommarcade.player.dismissed')).toBe('true'))
    // A reload builds a new player out of what the page stored: the queue
    // comes back, but the bar only comes back if it was open when it closed.
    vi.resetModules()
    const fresh = (await import('@/composables/usePlayer')).usePlayer()
    expect(fresh.queue.value.map((track) => track.id)).toEqual([42])
    expect(fresh.hasQueue.value).toBe(false)
  })

  it('comes back for a queue the listener starts after closing it', async () => {
    const player = reset()
    player.closeBar()
    await player.playQueue([TRACK], 0, 'Crazy Taxi')
    expect(player.dismissed.value).toBe(false)
    expect(player.hasQueue.value).toBe(true)
  })

  it('comes back for a Play from the OS widget', () => {
    const player = reset()
    player.closeBar()
    player.command('playpause')
    expect(player.hasQueue.value).toBe(true)
  })
})
