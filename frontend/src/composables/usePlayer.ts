import { createGlobalState, useLocalStorage } from '@vueuse/core'
import { computed, ref } from 'vue'
import { api } from '@/api/client'
import type { Track } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { toast } from '@/composables/useToasts'

export type RepeatMode = 'off' | 'all' | 'one'

/**
 * One audio element owns playback for the whole app.  The queue and the
 * position survive route changes (and a reload) because the bar lives above the
 * router, and the OS media widget gets the same state through the service.
 */
export const usePlayer = createGlobalState(() => {
  const status = useStatusStore()
  const blocked = computed(() => !status.jukeboxReady.value)
  const queue = useLocalStorage<Track[]>('rommarcade.player.queue', [])
  const index = useLocalStorage<number>('rommarcade.player.index', 0)
  const volume = useLocalStorage<number>('rommarcade.player.volume', 0.85)
  const shuffle = useLocalStorage<boolean>('rommarcade.player.shuffle', false)
  const repeat = useLocalStorage<RepeatMode>('rommarcade.player.repeat', 'off')
  // The queue outlives a reload, so "the listener closed the bar" has to as
  // well: kept in memory it reset to false on every start and put the bar back
  // for a queue nobody had on screen when they quit.
  const label = useLocalStorage<string>('rommarcade.player.label', '')
  const dismissed = useLocalStorage<boolean>('rommarcade.player.dismissed', false)
  const playing = ref(false)
  const position = ref(0)
  const duration = ref(0)
  const ready = ref(false)

  let audio: HTMLAudioElement | null = null
  let publishTimer: ReturnType<typeof setTimeout> | undefined
  let commandTimer: ReturnType<typeof setInterval> | undefined
  let lastPublish = 0

  const current = computed<Track | null>(() => queue.value[index.value] || null)
  const hasQueue = computed(() => queue.value.length > 0 && !dismissed.value)
  const canNext = computed(() => queue.value.length > 1 || repeat.value === 'all')
  const canPrev = computed(() => queue.value.length > 1 || position.value > 3)

  function init(): HTMLAudioElement {
    if (audio) return audio
    const element = new Audio()
    element.preload = 'metadata'
    element.crossOrigin = 'anonymous'
    element.id = 'jukebox-audio'
    element.hidden = true
    document.body.append(element)
    audio = element
    element.volume = volume.value
    element.addEventListener('timeupdate', () => {
      position.value = element.currentTime
      publish(false)
      if ('mediaSession' in navigator) {
        try {
          navigator.mediaSession.setPositionState({
            duration: Number.isFinite(element.duration) ? element.duration : 0,
            playbackRate: 1,
            position: element.currentTime,
          })
        } catch {
          /* a state without a duration cannot be published */
        }
      }
    })
    element.addEventListener('durationchange', () => {
      duration.value = Number.isFinite(element.duration) ? element.duration : 0
    })
    element.addEventListener('loadedmetadata', () => {
      duration.value = Number.isFinite(element.duration) ? element.duration : 0
      syncSession()
      publish(true)
    })
    element.addEventListener('play', () => {
      playing.value = true
      syncSession()
      publish(true)
      startCommands()
    })
    element.addEventListener('pause', () => {
      playing.value = false
      publish(true)
    })
    element.addEventListener('ended', () => advance(1, true))
    element.addEventListener('error', () => {
      if (current.value) toast(`Couldn't play "${current.value.title}". The file may be gone from RomM.`, 'bad')
      playing.value = false
      publish(true)
    })
    return element
  }

  function syncSession(): void {
    if (!('mediaSession' in navigator) || !current.value) return
    const track = current.value
    navigator.mediaSession.metadata = new MediaMetadata({
      title: track.title || '',
      artist: track.artist || '',
      album: track.album || '',
      // Chrome and Safari drop a relative artwork src; the OS overlay needs a
      // full URL, and so does MPRIS on Linux.
      artwork: track.cover ? [{ src: absoluteUrl(track.cover) }] : [],
    })
    navigator.mediaSession.playbackState = playing.value ? 'playing' : 'paused'
    navigator.mediaSession.setActionHandler('play', () => toggle())
    navigator.mediaSession.setActionHandler('pause', () => toggle())
    navigator.mediaSession.setActionHandler('previoustrack', () => previous())
    navigator.mediaSession.setActionHandler('nexttrack', () => advance(1, false))
    navigator.mediaSession.setActionHandler('seekto', (details) => {
      if (details.seekTime != null) seek(details.seekTime)
    })
    navigator.mediaSession.setActionHandler('seekbackward', (details) => seek(position.value - (details.seekOffset || 10)))
    navigator.mediaSession.setActionHandler('seekforward', (details) => seek(position.value + (details.seekOffset || 10)))
    navigator.mediaSession.setActionHandler('stop', () => stop())
  }

  /** A route from this page as the absolute URL an OS media widget can load. */
  function absoluteUrl(route: string): string {
    if (!route) return ''
    if (/^[a-z][a-z0-9+.-]*:/i.test(route)) return route
    try {
      return new URL(route, window.location.origin).href
    } catch {
      return ''
    }
  }

  function buildState(track: Track) {
    return {
      title: track.title || '',
      artist: track.artist || '',
      album: track.album || '',
      // The service hands this to MPRIS (`xesam:artUrl`) and the browser hands
      // it to the OS overlay: both need a URL, not the page's `/api/...` route.
      art: track.has_cover === false || !track.cover ? '' : absoluteUrl(String(track.cover)),
      playing: playing.value,
      position: position.value,
      duration: duration.value,
      shuffle: shuffle.value,
      loop: repeat.value === 'one' ? 'Track' : repeat.value === 'all' ? 'Playlist' : 'None',
      volume: volume.value,
      track_id: String(track.id),
      can_next: canNext.value,
      can_prev: canPrev.value,
    }
  }

  function publish(immediate: boolean): void {
    if (!current.value) return
    const send = () => {
      publishTimer = undefined
      lastPublish = Date.now()
      const track = current.value
      // Built here, not when the timer was scheduled: a snapshot from the call
      // that armed the timer reports the previous track for as long as it plays.
      if (track) void api.playerState(buildState(track)).catch(() => {})
    }
    if (immediate) {
      clearTimeout(publishTimer)
      publishTimer = undefined
      send()
      return
    }
    // One timer per window: resetting it on every `timeupdate` (four a second)
    // meant it never fired, so the widget's position and art stopped moving.
    if (publishTimer) return
    publishTimer = setTimeout(send, Math.max(0, 900 - (Date.now() - lastPublish)))
  }

  function command(action: string, value?: Record<string, unknown>): void {
    switch (action) {
      case 'play':
        if (!current.value) return
        // An explicit Play from the OS widget reopens a bar the listener closed;
        // resuming audio with no visible control is worse than doing nothing.
        if (dismissed.value) openBar()
        if (!playing.value) void toggle()
        break
      case 'pause':
        if (playing.value) void toggle()
        break
      case 'playpause':
      case 'toggle':
        if (!current.value) return
        if (dismissed.value) openBar()
        void toggle()
        break
      case 'next':
        advance(1, false)
        break
      case 'prev':
      case 'previous':
        previous()
        break
      case 'stop':
        stop()
        break
      case 'seek': {
        const explicit = value?.position != null ? Number(value.position) : null
        const offset = value?.offset != null ? Number(value.offset) : null
        if (explicit != null && Number.isFinite(explicit)) seek(explicit)
        else if (offset != null && Number.isFinite(offset)) seek(position.value + offset)
        break
      }
      case 'volume':
        if (value?.value != null) setVolume(Number(value.value))
        break
      case 'shuffle':
        if (value?.value != null && Boolean(value.value) !== shuffle.value) toggleShuffle()
        break
      case 'loop': {
        const wanted = String(value?.value || 'None')
        const next: RepeatMode = wanted === 'Track' ? 'one' : wanted === 'Playlist' ? 'all' : 'off'
        if (next !== repeat.value) {
          repeat.value = next
          publish(true)
        }
        break
      }
      default:
        break
    }
  }

  function startCommands(): void {
    if (commandTimer) return
    commandTimer = setInterval(async () => {
      try {
        const result = await api.playerCommand()
        if (result.command) command(result.command, result as Record<string, unknown>)
      } catch {
        /* the service is restarting; the next tile owns it */
      }
    }, 1000)
  }

  /** Tell the service what is loaded, and start listening for OS media keys.
   *
   * Called by the always-mounted player bar, not from a play event: a widget
   * that only works while a track is already playing cannot start one.
   */
  function startBridge(): void {
    startCommands()
    if (current.value) publish(true)
  }

  function setSource(track: Track): void {
    const element = init()
    if (element.dataset.track === String(track.id) && element.src) return
    element.dataset.track = String(track.id)
    element.src = track.stream || ''
    position.value = 0
    duration.value = Number(track.duration) || 0
  }

  async function playQueue(tracks: Track[], start = 0, name = ''): Promise<void> {
    if (blocked.value) return
    const playable = tracks.filter((track) => track && track.stream)
    if (!playable.length) {
      toast('Nothing to play: this album has no tracks RomM can stream.', 'bad')
      return
    }
    queue.value = playable
    index.value = Math.min(Math.max(0, start), playable.length - 1)
    label.value = name
    dismissed.value = false
    await playCurrent()
  }

  async function playCurrent(): Promise<void> {
    if (blocked.value) return
    const track = current.value
    if (!track) return
    const element = init()
    setSource(track)
    ready.value = true
    try {
      await element.play()
      playing.value = true
      syncSession()
      publish(true)
      startCommands()
    } catch {
      playing.value = false
    }
  }

  async function toggle(): Promise<void> {
    if (blocked.value) return
    if (!current.value) return
    const element = init()
    if (!element.src) setSource(current.value)
    if (element.paused) {
      try {
        await element.play()
      } catch {
        toast('The browser would not start playback.', 'bad')
      }
    } else {
      element.pause()
    }
  }

  function advance(delta: number, auto: boolean): void {
    if (!queue.value.length) return
    const element = init()
    if (auto && repeat.value === 'one') {
      element.currentTime = 0
      void element.play()
      return
    }
    if (auto && repeat.value === 'off' && index.value >= queue.value.length - 1) {
      element.pause()
      element.currentTime = 0
      playing.value = false
      publish(true)
      return
    }
    let next: number
    if (shuffle.value && queue.value.length > 1) {
      do {
        next = Math.floor(Math.random() * queue.value.length)
      } while (next === index.value)
    } else {
      next = index.value + delta
      if (next < 0) next = queue.value.length - 1
      if (next >= queue.value.length) next = 0
    }
    index.value = next
    void playCurrent()
  }

  function previous(): void {
    if (position.value > 3) {
      seek(0)
      return
    }
    advance(-1, false)
  }

  function next(): void {
    advance(1, false)
  }

  function seek(seconds: number): void {
    if (!audio) return
    const durationValue = Number.isFinite(audio.duration) ? audio.duration : duration.value
    audio.currentTime = Math.max(0, Math.min(seconds, durationValue || seconds))
    position.value = audio.currentTime
    publish(false)
  }

  function setVolume(value: number): void {
    volume.value = Math.max(0, Math.min(1, value))
    if (audio) audio.volume = volume.value
    publish(false)
  }

  function toggleShuffle(): void {
    shuffle.value = !shuffle.value
    publish(true)
  }

  function cycleRepeat(): void {
    repeat.value = repeat.value === 'off' ? 'all' : repeat.value === 'all' ? 'one' : 'off'
    publish(true)
  }

  function stop(): void {
    const element = init()
    element.pause()
    element.currentTime = 0
    playing.value = false
    position.value = 0
    publish(true)
  }

  // Closing the bar stops playback but keeps the queue, so opening the Jukebox
  // again can pick up where the listener left off.
  function closeBar(): void {
    dismissed.value = true
    if (audio && !audio.paused) {
      try {
        audio.pause()
      } catch {
        /* a refused pause must not keep the bar on screen */
      }
    }
    playing.value = false
    publish(true)
  }

  function openBar(): void {
    dismissed.value = false
  }

  async function star(track: Track | null = current.value): Promise<void> {
    if (!track) return
    const next = !track.favorite
    const updated = { ...track, favorite: next }
    queue.value = queue.value.map((entry) => (entry.id === track.id ? updated : entry))
    try {
      await api.favoriteTracks([Number(track.rom_file_id || track.id)], next)
      toast(next ? 'Added to favourites' : 'Removed from favourites', 'good', 2500)
    } catch (error) {
      queue.value = queue.value.map((entry) => (entry.id === track.id ? track : entry))
      toast(error instanceof Error ? error.message : String(error), 'bad')
    }
  }

  return {
    queue,
    index,
    volume,
    shuffle,
    repeat,
    label,
    playing,
    position,
    duration,
    dismissed,
    ready,
    current,
    hasQueue,
    canNext,
    canPrev,
    playQueue,
    playCurrent,
    toggle,
    next,
    previous,
    seek,
    setVolume,
    toggleShuffle,
    cycleRepeat,
    stop,
    closeBar,
    openBar,
    star,
    command,
    startCommands,
    startBridge,
  }
})