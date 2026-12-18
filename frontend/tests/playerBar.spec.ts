/**
 * #526: the Jukebox bar owns a row below the page scroll area and can be
 * minimised to a bottom-left pill that restores with focus, like Activities.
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
    const pill = wrapper.get('.jukebox-pill')
    expect(pill.attributes('aria-label')).toBe('Show the player')
    expect(document.activeElement).toBe(pill.element)

    await pill.trigger('click')
    await nextTick()
    expect(wrapper.find('.jukebox-bar').exists()).toBe(true)
    expect(document.body.classList.contains('has-player')).toBe(true)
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

  it('keeps the bar fixed at the bottom and leaves the page scrolling on the window', () => {
    const css = readFileSync(path.resolve(process.cwd(), 'src/assets/arcade.css'), 'utf8')
    const barRule = css.match(/\.jukebox-bar\s*\{([^}]*)\}/)?.[1] ?? ''
    expect(barRule).toMatch(/position:\s*fixed/)
    expect(barRule).toMatch(/left:\s*0/)
    expect(barRule).toMatch(/right:\s*0/)
    expect(barRule).toMatch(/bottom:\s*0/)
    expect(barRule).toMatch(/z-index:\s*40/)
    expect(css).not.toContain('--player-bar-h')
    expect(css).toMatch(/body\.has-player \.tray\s*\{[^}]*\+\s*88px/)
    expect(css).toMatch(/body\.has-player \.tray-pill\s*\{[^}]*\+\s*88px/)
    expect(css).toMatch(/body\.has-player \.toasts\s*\{[^}]*bottom:\s*96px/)
    const pillRule = css.match(/\.jukebox-pill\s*\{([^}]*)\}/)?.[1] ?? ''
    expect(pillRule).toMatch(/position:\s*fixed/)
    expect(pillRule).toMatch(/left:\s*clamp\(/)
    expect(pillRule).not.toMatch(/\bright:/)
    const shell = readFileSync(path.resolve(process.cwd(), 'src/components/layout/AppShell.vue'), 'utf8')
    const shellRule = shell.match(/\.shell\s*\{([^}]*)\}/)?.[1] ?? ''
    expect(shellRule).toMatch(/min-height:\s*100vh/)
    expect(shellRule).not.toMatch(/(^|[;\s])height:\s*100vh/)
    const viewRule = shell.match(/\.view\s*\{([^}]*)\}/)?.[1] ?? ''
    expect(viewRule).not.toMatch(/overflow-y:\s*auto/)
    expect(shell).not.toContain('<slot name="player"')
  })
})
