/**
 * Managing a linked machine from the phone (#627): its games, its downloads,
 * installing from a game page, and nothing to press while it is offline.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub, type VueWrapper } from '@vue/test-utils'

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return { ...actual, useRoute: () => ({ params: { id: 'arc-1' } }), useRouter: () => ({ push: vi.fn() }) }
})
const api = vi.hoisted(() => ({ arcades: vi.fn(), machine: vi.fn(), arcadeForget: vi.fn(), arcadeSelect: vi.fn() }))
vi.mock('@/api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/client')>()
  return { ...actual, api }
})
vi.mock('primevue/useconfirm', () => ({ useConfirm: () => ({ require: ({ accept }: { accept: () => void }) => accept() }) }))
const toast = vi.fn()
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast }) }))

import { ApiError } from '@/api/client'
import type { RomDetail } from '@/api/types'
import GameMachines from '@/components/game/GameMachines.vue'
import { useArcades } from '@/composables/useArcades'
import ArcadeView from '@/views/ArcadeView.vue'

const arcade = { id: 'arc-1', name: 'Den', server: 'https://romm.home', host: 'h', linked_at: '2026-01-01T00:00:00Z', can_manage: true }
const state = {
  name: 'den',
  version: '0.27.0',
  server: 'https://romm.home',
  installs: [{ rom_id: 7, name: 'Zelda', platform: 'nes', size: 1024 }],
  downloads: [{ id: 'j1', rom_id: 8, name: 'Metroid', status: 'downloading', progress: 0.4 }],
}
const rom = { id: 9, name: 'Mario', fs_name: 'Mario.nes' } as RomDetail
const global = { stubs: { AppIcon: true, RouterLink: RouterLinkStub } }
const offline = () => new ApiError('Den is offline. Open RomMArcade on it.', 504, { code: 'offline' })
let wrapper: VueWrapper | undefined

async function link(list = [arcade]): Promise<void> {
  api.arcades.mockResolvedValue({ arcades: list, selected: '' })
  await useArcades().load()
}

describe('a linked machine', () => {
  beforeEach(async () => {
    vi.useFakeTimers()
    await link()
  })
  afterEach(() => {
    wrapper?.unmount()
    vi.useRealTimers()
    vi.resetAllMocks()
  })

  it('lists its games and downloads, and uninstalls one', async () => {
    api.machine.mockResolvedValue(state)
    wrapper = mount(ArcadeView, { global })
    await flushPromises()
    expect(wrapper.get('[data-test="online"]').text()).toBe('Online')
    expect(wrapper.text()).toContain('1 game installed')
    expect(wrapper.text()).toContain('Metroid')
    expect(wrapper.text()).toContain('40%')
    await wrapper.get('[aria-label="Uninstall Zelda"]').trigger('click')
    await flushPromises()
    expect(api.machine).toHaveBeenCalledWith('arc-1', { action: 'uninstall', rom_id: 7 })
  })

  it('goes offline when it stops answering, and nothing can be pressed until it is back', async () => {
    api.machine.mockResolvedValueOnce(state).mockRejectedValueOnce(offline()).mockResolvedValue(state)
    wrapper = mount(ArcadeView, { global })
    await flushPromises()
    await vi.advanceTimersByTimeAsync(1500)
    expect(wrapper.get('[data-test="online"]').text()).toBe('Offline')
    expect(wrapper.text()).toContain('Open RomMArcade on it')
    expect(wrapper.get('[aria-label="Uninstall Zelda"]').attributes('disabled')).toBeDefined()
    await vi.advanceTimersByTimeAsync(6000)
    expect(wrapper.get('[data-test="online"]').text()).toBe('Online')
    expect(wrapper.get('[aria-label="Uninstall Zelda"]').attributes('disabled')).toBeUndefined()
  })

  it('asks for the code again when the machine no longer knows the phone, and stops asking it', async () => {
    api.machine.mockRejectedValue(new ApiError('Scan its code again.', 403, { code: 'unknown_phone' }))
    wrapper = mount(ArcadeView, { global })
    await flushPromises()
    expect(wrapper.text()).toContain('Link this machine again')
    await vi.advanceTimersByTimeAsync(20_000)
    expect(api.machine).toHaveBeenCalledOnce()
  })

  it('waits for a machine that has only just been approved', async () => {
    await link([{ ...arcade, linked_at: new Date().toISOString() }])
    api.machine
      .mockRejectedValueOnce(new ApiError('no', 403, { code: 'unknown_phone' }))
      .mockResolvedValue(state)
    wrapper = mount(ArcadeView, { global })
    await flushPromises()
    expect(wrapper.get('[data-test="online"]').text()).toBe('Checking…')
    await vi.advanceTimersByTimeAsync(6000)
    expect(wrapper.get('[data-test="online"]').text()).toBe('Online')
  })

  it('a game page installs on it, naming the file so another server cannot be mistaken', async () => {
    api.machine.mockResolvedValue(state)
    wrapper = mount(GameMachines, { props: { rom }, global })
    await flushPromises()
    expect(wrapper.text()).toContain('Not installed')
    await wrapper.get('[data-test="install-there"]').trigger('click')
    await flushPromises()
    expect(api.machine).toHaveBeenCalledWith('arc-1', { action: 'install', rom_id: 9, fs_name: 'Mario.nes' })
  })

  it('a game page cannot install on a machine that is offline', async () => {
    api.machine.mockRejectedValue(offline())
    wrapper = mount(GameMachines, { props: { rom }, global })
    await flushPromises()
    expect(wrapper.text()).toContain('Offline')
    expect(wrapper.get('[data-test="install-there"]').attributes('disabled')).toBeDefined()
  })

  it('a machine linked before this is not offered on game pages', async () => {
    await link([{ ...arcade, can_manage: false }])
    wrapper = mount(GameMachines, { props: { rom }, global })
    expect(wrapper.find('section').exists()).toBe(false)
  })
})
