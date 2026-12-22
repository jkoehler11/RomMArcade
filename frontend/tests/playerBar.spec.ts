/**
 * #526: the Jukebox bar owns a row below the page scroll area and can be
 * minimised to a bottom-right pill that restores with focus, like Activities.
 */
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import type { Track } from '@/api/types'

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ jukeboxReady: ref(true) }),
}))
vi.mock('@/api/client', () => ({
  api: {
    playerState: vi.fn(async () => ({ player: {} })),
    playerCommand: vi.fn(async () => ({ command: null })),
    favoriteTracks: vi.fn(async () => ({})),
  },
  ApiError: class ApiError extends Error {},
}))

import PlayerBar from '@/components/jukebox/PlayerBar.vue'
import { usePlayer } from '@/composables/usePlayer'

const ONE: Track = {
  id: 42,
  rom_id: 7,
  rom_file_id: 42,
  title: 'All I Want',
  artist: 'Crazy Taxi',
  album: 'Crazy Taxi',
  duration: 105,
} as Track
const TWO: Track = { ...ONE, id: 43, rom_file_id: 43, title: 'Second Song' } as Track

function mountBar() {
  return mount(PlayerBar, {
    attachTo: document.body,
    global: { stubs: { AppIcon: true } },
  })
}

beforeEach(() => {
  const player = usePlayer()
  player.queue.value = [ONE, TWO]
  player.index.value = 0
  player.dismissed.value = false
  player.playing.value = false
  document.body.className = ''
})

afterEach(() => {
  const player = usePlayer()
  player.queue.value = []
  player.dismissed.value = false
  document.body.innerHTML = ''
  document.body.className = ''
})

describe('PlayerBar (#526)', () => {
  it('minimises to the pill and restores with focus on the minimise button', async () => {
    const wrapper = mountBar()
    await nextTick()
    expect(wrapper.find('.jukebox-bar').exists()).toBe(true)
    expect(document.body.classList.contains('has-player')).toBe(true)

    await wrapper.get('[aria-label="Minimize the player"]').trigger('click')
    await nextTick()
    expect(wrapper.find('.jukebox-bar').exists()).toBe(false)
    expect(document.body.classList.contains('has-player')).toBe(false)
    expect(document.body.classList.contains('has-player-pill')).toBe(true)
    const pill = wrapper.get('.jukebox-pill')
    expect(pill.attributes('aria-label')).toBe('Show the player')
    expect(document.activeElement).toBe(pill.element)

    await pill.trigger('click')
    await nextTick()
    expect(wrapper.find('.jukebox-bar').exists()).toBe(true)
    expect(document.body.classList.contains('has-player')).toBe(true)
    expect(document.body.classList.contains('has-player-pill')).toBe(false)
    expect(document.activeElement).toBe(wrapper.get('[aria-label="Minimize the player"]').element)
    wrapper.unmount()
  })

  it('stays folded while a track changes but unfolds for a new queue and a new session', async () => {
    const player = usePlayer()
    const wrapper = mountBar()
    await nextTick()
    await wrapper.get('[aria-label="Minimize the player"]').trigger('click')
    await nextTick()
    expect(wrapper.find('.jukebox-pill').exists()).toBe(true)

    player.index.value = 1
    await nextTick()
    expect(wrapper.find('.jukebox-pill').exists()).toBe(true)

    player.queue.value = [TWO]
    await nextTick()
    expect(wrapper.find('.jukebox-bar').exists()).toBe(true)

    await wrapper.get('[aria-label="Minimize the player"]').trigger('click')
    await nextTick()
    wrapper.unmount()
    const next = mountBar()
    await nextTick()
    expect(next.find('.jukebox-bar').exists()).toBe(true)
    next.unmount()
  })

  it('names the loaded track on the minimised pill while paused and shows the dot only while playing', async () => {
    const player = usePlayer()
    const wrapper = mountBar()
    await nextTick()
    await wrapper.get('[aria-label="Minimize the player"]').trigger('click')
    await nextTick()
    const pill = wrapper.get('.jukebox-pill')
    expect(pill.get('.pill-label').text()).toBe('All I Want')
    expect(pill.find('.pill-dot').exists()).toBe(false)

    player.playing.value = true
    await nextTick()
    expect(pill.get('.pill-label').text()).toBe('All I Want')
    expect(pill.find('.pill-dot').exists()).toBe(true)
    wrapper.unmount()
  })

  it('names both close controls for stopping playback and hides bar and pill on close', async () => {
    const wrapper = mountBar()
    await nextTick()
    const close = wrapper.get('[aria-label="Close the player (stops playback; the queue stays)"]')
    expect(close.attributes('title')).toBe('Close the player (stops playback; the queue stays)')
    await close.trigger('click')
    await nextTick()
    expect(wrapper.find('.jukebox-bar').exists()).toBe(false)
    expect(wrapper.find('.jukebox-pill').exists()).toBe(false)
    expect(document.body.classList.contains('has-player')).toBe(false)
    wrapper.unmount()
  })

  it('keeps the bar fixed and sizes every offset from its measured height', () => {
    const css = readFileSync(path.resolve(process.cwd(), 'src/assets/arcade.css'), 'utf8')
    const barRule = css.match(/\.jukebox-bar\s*\{([^}]*)\}/)?.[1] ?? ''
    expect(barRule).toMatch(/position:\s*fixed/)
    expect(barRule).toMatch(/left:\s*0/)
    expect(barRule).toMatch(/right:\s*0/)
    // On the bottom edge, above a phone's gesture bar.
    expect(barRule).toMatch(/bottom:\s*env\(safe-area-inset-bottom\)/)
    expect(barRule).toMatch(/z-index:\s*40/)
    expect(css).not.toMatch(/\+\s*88px/)
    expect(css).not.toMatch(/bottom:\s*96px/)
    expect(css).toMatch(/body\.has-player \.tray\s*\{[^}]*var\(--player-bar-h/)
    expect(css).toMatch(/body\.has-player \.tray-pill\s*\{[^}]*var\(--player-bar-h/)
    // Minimized, it holds the right corner and Activities clears the pill.
    expect(css).toMatch(/body\.has-player-pill :is\(\.tray, \.tray-pill\)\s*\{[^}]*var\(--player-pill-h/)
    expect(css).toMatch(/body\.has-player \.toasts\s*\{[^}]*var\(--player-bar-h/)
    expect(css).toMatch(/body\.has-player \.view\s*\{[^}]*padding-bottom:\s*var\(--player-bar-h/)
    const pillRule = css.match(/\.jukebox-pill\s*\{([^}]*)\}/)?.[1] ?? ''
    expect(pillRule).toMatch(/position:\s*fixed/)
    expect(pillRule).toMatch(/right:\s*clamp\(/)
    expect(pillRule).not.toMatch(/\bleft:/)
    const shell = readFileSync(path.resolve(process.cwd(), 'src/components/layout/AppShell.vue'), 'utf8')
    const shellRule = shell.match(/\.shell\s*\{([^}]*)\}/)?.[1] ?? ''
    // Only the page scrolls: a bar pinned over a scrolling window jumps.
    // The screen's height, less a phone's status and gesture bars.
    expect(shellRule).toMatch(/(^|[;\s])height:\s*var\(--app-height\)/)
    expect(shell).not.toMatch(/position:\s*sticky/)
    const viewRule = shell.match(/\.page-scroll\s*\{([^}]*)\}/)?.[1] ?? ''
    expect(viewRule).toMatch(/overflow:\s*hidden scroll/)
    expect(shell).not.toContain('<slot name="player"')
  })

  it('publishes the measured bar height and clears it when the bar folds or unmounts', async () => {
    const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockReturnValue({ height: 132 } as DOMRect)
    const wrapper = mountBar()
    await nextTick()
    await nextTick()
    expect(document.documentElement.style.getPropertyValue('--player-bar-h')).toBe('132px')
    await wrapper.get('[aria-label="Minimize the player"]').trigger('click')
    await nextTick()
    await nextTick()
    expect(document.documentElement.style.getPropertyValue('--player-bar-h')).toBe('0px')
    expect(document.documentElement.style.getPropertyValue('--player-pill-h')).toBe('132px')
    wrapper.unmount()
    expect(document.documentElement.style.getPropertyValue('--player-bar-h')).toBe('')
    rect.mockRestore()
  })

  it('observes the bar with a ResizeObserver and disconnects it on unmount', async () => {
    const instances: { targets: Element[]; disconnected: boolean; fire: () => void }[] = []
    class FakeResizeObserver {
      targets: Element[] = []
      disconnected = false
      private callback: () => void
      constructor(callback: () => void) {
        this.callback = callback
        instances.push(this)
      }
      observe(target: Element): void { this.targets.push(target) }
      disconnect(): void { this.disconnected = true }
      fire(): void { this.callback() }
    }
    vi.stubGlobal('ResizeObserver', FakeResizeObserver)
    const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockReturnValue({ height: 76 } as DOMRect)
    const wrapper = mountBar()
    await nextTick()
    await nextTick()
    expect(instances).toHaveLength(1)
    expect(instances[0]!.targets).toContain(wrapper.get('.jukebox-bar').element)
    expect(document.documentElement.style.getPropertyValue('--player-bar-h')).toBe('76px')
    // A two-row wrap at <=900 px is taller than one row: the observer republishes it.
    rect.mockReturnValue({ height: 148 } as DOMRect)
    instances[0]!.fire()
    expect(document.documentElement.style.getPropertyValue('--player-bar-h')).toBe('148px')
    wrapper.unmount()
    expect(instances[0]!.disconnected).toBe(true)
    rect.mockRestore()
    vi.unstubAllGlobals()
  })
})
