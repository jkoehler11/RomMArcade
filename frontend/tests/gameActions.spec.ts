/**
 * The action registry is the list a card's right-click menu renders (#266),
 * and the game page's `...` menu renders the part its page does not show.  These rows pin the order, the
 * state-dependent labels and that each item calls the surface its button
 * already calls.
 */
import { describe, expect, it, vi } from 'vitest'
import type { Rom } from '@/api/types'
import { gameActions, gamePageActions, type GameActionEnv } from '@/lib/gameActions'

function rom(over: Partial<Rom> & Record<string, unknown> = {}): Rom {
  return {
    id: 116,
    name: 'ActRaiser',
    platform_fs_slug: 'snes',
    mapping: { enabled: true, path: '/roms/snes', launcher: 'retroarch' },
    ...over,
  } as Rom
}

function env(over: Partial<GameActionEnv> = {}): GameActionEnv {
  return {
    busy: false,
    serverUrl: 'http://romm.local',
    update: null,
    play: vi.fn(),
    install: vi.fn(),
    uninstall: vi.fn(),
    toggleFavorite: vi.fn(),
    pinned: false,
    togglePin: vi.fn(),
    togglePlayNext: vi.fn(),
    go: vi.fn(),
    openInRomM: vi.fn(),
    updateEmulator: vi.fn(),
    troubleshoot: vi.fn(),
    resetPlaytime: vi.fn(),
    hasPlaytime: false,
    ...over,
  }
}

describe('gameActions registry', () => {
  it('starts with Install & play when the emulator can launch, and Install game when it cannot', () => {
    const ready = env()
    const installed = gameActions(rom(), ready)
    expect(installed[0]).toMatchObject({ id: 'install', label: 'Install & play' })
    installed[0]!.run()
    expect(ready.install).toHaveBeenCalledWith(true)

    const blocked = env()
    const blockedItems = gameActions(rom({ mapping: { enabled: true, path: '' } } as never), blocked)
    expect(blockedItems[0]).toMatchObject({ id: 'install', label: 'Install game' })
    blockedItems[0]!.run()
    expect(blocked.install).toHaveBeenCalledWith(false)
  })

  it('keeps one list order for cards, with the installed-only tail', () => {
    const notInstalled = gameActions(rom(), env())
    expect(notInstalled.map((item) => item.id)).toEqual([
      'install', 'page', 'favorite', 'pin', 'queue', 'saves', 'achievements', 'romm',
    ])

    const installed = gameActions(rom({ installed: { rom_id: 116, name: 'ActRaiser' } as never }), env())
    expect(installed.map((item) => item.id)).toEqual([
      'play', 'page', 'favorite', 'pin', 'queue', 'saves', 'achievements', 'romm',
      'troubleshoot', 'uninstall',
    ])
    const last = installed[installed.length - 1]!
    expect(last).toMatchObject({ label: 'Uninstall', tone: 'danger', divider: true })
  })

  it('offers Troubleshoot only once installed, and Reset Play Time when this machine has play time', () => {
    expect(gameActions(rom(), env()).some((item) => item.id === 'troubleshoot')).toBe(false)
    const e = env({ hasPlaytime: true })
    const installed = gameActions(
      rom({ installed: { rom_id: 116, name: 'ActRaiser' }, has_playtime: true } as never),
      e,
    )
    const ids = installed.map((item) => item.id)
    expect(ids.indexOf('troubleshoot')).toBeGreaterThan(ids.indexOf('romm'))
    expect(ids.indexOf('reset-playtime')).toBe(ids.indexOf('troubleshoot') + 1)
    expect(ids[ids.length - 1]).toBe('uninstall')
    installed.find((item) => item.id === 'troubleshoot')!.run()
    installed.find((item) => item.id === 'reset-playtime')!.run()
    expect(e.troubleshoot).toHaveBeenCalledTimes(1)
    expect(e.resetPlaytime).toHaveBeenCalledTimes(1)
    expect(installed.find((item) => item.id === 'troubleshoot')).toMatchObject({ icon: 'wrench', divider: true })
    expect(installed.find((item) => item.id === 'reset-playtime')!.label).toBe('Reset Play Time')
  })

  it('switches the labels when a game is already a favourite, pinned or queued', () => {
    const items = gameActions(rom({ favorite: true, play_next: true } as never), env({ pinned: true }))
    expect(items.find((item) => item.id === 'favorite')?.label).toBe('Remove from Favorites')
    expect(items.find((item) => item.id === 'pin')?.label).toBe('Unpin from sidebar')
    expect(items.find((item) => item.id === 'queue')?.label).toBe('Remove from Play Next')
  })

  it('runs Pin to sidebar through the toggle and labels it Unpin once pinned', () => {
    const e = env()
    const items = gameActions(rom(), e)
    const pin = items.find((item) => item.id === 'pin')!
    expect(pin).toMatchObject({ label: 'Pin to sidebar', icon: 'pin' })
    pin.run()
    expect(e.togglePin).toHaveBeenCalledTimes(1)
  })

  it('disables the primary verb while installing or syncing, and reads Play once installed', () => {
    const installing = gameActions(rom({ install_job: { rom_id: 116, status: 'downloading', progress: 0.42 } } as never), env())
    expect(installing[0]).toMatchObject({ id: 'install', disabled: true })
    expect(installing[0]!.label).toContain('42%')

    const playing = env({ busy: true })
    const ok = vi.fn()
    const installed = gameActions(rom({ installed: { rom_id: 116 } as never }), { ...playing, play: ok })
    expect(installed[0]).toMatchObject({ id: 'play', label: 'Syncing saves…', disabled: true })
    installed[0]!.run()
    expect(ok).toHaveBeenCalled()
  })

  it('sends each navigation item to the route it names and opens RomM externally', () => {
    const e = env()
    const items = gameActions(rom(), e)
    items.find((item) => item.id === 'page')!.run()
    items.find((item) => item.id === 'saves')!.run()
    items.find((item) => item.id === 'achievements')!.run()
    items.find((item) => item.id === 'romm')!.run()
    expect(e.go).toHaveBeenNthCalledWith(1, '/game/116')
    expect(e.go).toHaveBeenNthCalledWith(2, '/game/116/saves')
    expect(e.go).toHaveBeenNthCalledWith(3, '/game/116/achievements')
    expect(e.openInRomM).toHaveBeenCalledWith('http://romm.local/rom/116')
  })

  it('hides Open in RomM without a server URL and Achievements only when the count is a known zero', () => {
    expect(gameActions(rom(), env({ serverUrl: '' })).some((item) => item.id === 'romm')).toBe(false)
    expect(gameActions(rom({ achievement_count: 0 } as never), env()).some((item) => item.id === 'achievements')).toBe(false)
    expect(gameActions(rom({ achievement_count: 12 } as never), env()).some((item) => item.id === 'achievements')).toBe(true)
  })

  it('adds Update only when an emulator update is pending for this game', () => {
    const e = env()
    expect(gameActions(rom(), e).some((item) => item.id === 'update')).toBe(false)
    const items = gameActions(rom(), {
      ...e,
      update: { emulator: 'retroarch', name: 'RetroArch', current_version: '1.19', latest_version: '1.20' },
    })
    const update = items.find((item) => item.id === 'update')!
    expect(update.label).toBe('Update RetroArch')
    expect(update.hint).toBe('1.19 → 1.20')
    update.run()
    expect(e.updateEmulator).toHaveBeenCalledWith(expect.objectContaining({ emulator: 'retroarch' }))
  })
})

describe('the game page menu', () => {
  const installed = { installed: { rom_id: 116, name: 'ActRaiser' }, has_playtime: true, achievement_count: 12 } as never

  it('leaves out every action the page already has a button, link or tab for', () => {
    expect(gamePageActions(rom(installed), env({ hasPlaytime: true })).map((item) => item.id))
      .toEqual(['troubleshoot', 'reset-playtime'])
    expect(gamePageActions(rom(), env())).toEqual([])
  })

  it('keeps a pending emulator update first and draws no line above the first item', () => {
    const items = gamePageActions(rom(installed), env({ update: { emulator: 'retroarch', name: 'RetroArch' } }))
    expect(items.map((item) => item.id)).toEqual(['update', 'troubleshoot'])
    expect(items[0]!.divider).toBeFalsy()
    expect(items[1]!.divider).toBe(true)
    expect(gamePageActions(rom(installed), env())[0]!.divider).toBe(false)
  })
})
