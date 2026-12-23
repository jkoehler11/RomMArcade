/** With a linked machine picked, what the app does happens on that machine. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { machineRoute, setMachine } from '@/api/machine'
import type { LinkedArcade } from '@/api/types'

const den = { id: 'arc-1', name: 'Den', server: 's', host: 'h', linked_at: '', can_manage: true } as LinkedArcade
const phoneRom = {
  id: 7, name: 'Zelda', platform_fs_slug: 'nes', favorite: true,
  installed: { rom_id: 7 }, mapping: { path: '/phone/nes', launcher: 'phone-emulator', launcher_ready: false }, target: '/phone/Zelda.nes',
}
const state = { name: 'den', installs: [{ rom_id: 8, name: 'Metroid', platform: 'nes' }], downloads: [{ id: 'j1', rom_id: 9, status: 'downloading' }] }
const platforms = { platforms: [{ id: 1, slug: 'nes', local: { path: '/den/nes', launcher: 'mesen', launcher_ready: true } }] }

let there: (request: Record<string, unknown>) => unknown
const invoke = vi.fn(async (command: string, args: Record<string, unknown>): Promise<unknown> => {
  if (command === 'core_arcade_manage') return there((args.body as { request: Record<string, unknown> }).request)
  if (command === 'core_roms') return { items: [phoneRom, { ...phoneRom, id: 8, installed: null }], total: 2 }
  if (command === 'core_rom') return { rom: phoneRom }
  if (command === 'core_platforms') return { platforms: [{ id: 1, slug: 'nes', local: { path: '/phone/nes', installed_count: 5 } }] }
  if (command === 'core_pulse') return { downloads: [{ id: 'phone' }], deeplink: { rom: 1 } }
  return { ran: command }
})
const run = (command: string, args: Record<string, unknown> = {}) => machineRoute(invoke, { command, args })
const sent = () => invoke.mock.calls.filter(([command]) => command === 'core_arcade_manage').map(([, args]) => args.body)
const offline = () => { throw { status: 504, error: 'Den is offline.', code: 'offline' } }

beforeEach(() => {
  invoke.mockClear()
  setMachine(null)
  setMachine(den)
  there = (request) => {
    if (request.action === 'state') return state
    if (request.command === 'core_platforms_all') return platforms
    return { ok: true }
  }
})

describe('machineRoute', () => {
  it('leaves everything here while this phone is picked', async () => {
    setMachine(null)
    for (const command of ['core_play', 'core_install', 'core_uninstall', 'core_roms', 'core_emulation_install']) {
      await run(command, { body: { rom_id: 7 } })
    }
    expect(sent()).toEqual([])
  })

  it('installs, plays and removes there, and never here', async () => {
    await run('core_install', { body: { rom_id: 7 } })
    await run('core_play', { body: { rom_id: 7 } })
    await run('core_uninstall', { rom: 7 })
    await run('core_downloads_cancel', { jobId: 'j1' })
    await run('core_emulation_install', { body: { emulator: 'mesen' } })
    expect(sent()).toEqual([
      { id: 'arc-1', named: true, request: { action: 'install', rom_id: 7 } },
      { id: 'arc-1', request: { action: 'call', command: 'core_play', args: { body: { rom_id: 7 } } } },
      { id: 'arc-1', named: true, request: { action: 'uninstall', rom_id: 7 } },
      { id: 'arc-1', request: { action: 'cancel', id: 'j1' } },
      { id: 'arc-1', request: { action: 'call', command: 'core_emulation_install', args: { body: { emulator: 'mesen' } } } },
    ])
    expect(invoke.mock.calls.every(([command]) => command === 'core_arcade_manage')).toBe(true)
  })

  it('does not fall back to this phone when the machine is offline', async () => {
    there = offline
    await expect(run('core_play', { body: { rom_id: 7 } })).rejects.toMatchObject({ error: 'Den is offline.' })
    expect(invoke).toHaveBeenCalledOnce()
  })

  it('keeps settings and RomM data on the phone', async () => {
    for (const command of ['core_config_save', 'core_set_favorite', 'core_status']) {
      expect(await run(command)).toEqual({ ran: command })
    }
    expect(sent()).toEqual([])
  })

  it('shows what is installed there and what plays it', async () => {
    const list = await run('core_roms') as { items: Array<Record<string, unknown>> }
    expect(list.items.map((rom) => Boolean(rom.installed))).toEqual([false, true])
    expect(list.items[0]).toMatchObject({ favorite: true, mapping: { launcher: 'mesen', launcher_ready: true } })
    const rows = await run('core_platforms') as { platforms: Array<{ local: Record<string, unknown> }> }
    expect(rows.platforms[0]!.local).toMatchObject({ path: '/den/nes', installed_count: 1 })
  })

  it('takes a game page from both: RomM facts here, install state there', async () => {
    there = (request) => (request.action === 'state' ? state
      : request.command === 'core_rom' ? { rom: { id: 7, favorite: false, installed: { rom_id: 7, path: '/den/Zelda' }, mapping: { launcher: 'mesen' } } }
        : platforms)
    const { rom } = await run('core_rom', { rom: 7 }) as { rom: Record<string, unknown> }
    expect(rom).toMatchObject({ favorite: true, installed: { path: '/den/Zelda' }, mapping: { launcher: 'mesen' } })
  })

  it('still opens the library when the machine is offline, with nothing installed', async () => {
    there = offline
    const list = await run('core_roms') as { items: Array<Record<string, unknown>> }
    expect(list.items).toHaveLength(2)
    expect(list.items[0]!.installed).toBeNull()
  })

  it('reads the install state again after a change', async () => {
    await run('core_roms')
    await run('core_uninstall', { rom: 8 })
    there = (request) => (request.action === 'state' ? { ...state, installs: [] } : platforms)
    const list = await run('core_roms') as { items: Array<Record<string, unknown>> }
    expect(list.items[1]!.installed).toBeNull()
  })

  it("pairs the phone's links with the machine's downloads", async () => {
    expect(await run('core_pulse')).toEqual({ downloads: state.downloads, deeplink: { rom: 1 } })
  })

  it('sends no password, and drops fixes that would open something on this phone', async () => {
    await expect(run('core_emulation_cheevos_login', { body: { password: 'x' } })).rejects.toMatchObject({ status: 409 })
    expect(sent()).toEqual([])
    there = () => { throw { status: 409, error: 'No core.', open_app: 'com.retroarch', needs_storage_access: true } }
    await expect(run('core_play', { body: { rom_id: 7 } })).rejects.toEqual({ status: 409, error: 'No core.' })
  })
})
