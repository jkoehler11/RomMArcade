/**
 * The game page's hero carries the one primary action (#266) beside the `…`
 * overflow button.  These rows pin the state machine that used to live on the
 * rail's primary button — install vs play, blocked mappings, in-flight jobs,
 * emulation off — plus the menu hook.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import type { RomDetail } from '@/api/types'

const menuOpen = vi.fn()
const actions = vi.hoisted(() => ({
  isBusy: vi.fn(() => false),
  playRom: vi.fn(async () => {}),
  installRom: vi.fn(async () => {}),
  cancelInstall: vi.fn(async () => {}),
}))

vi.mock('vue-router', () => ({
  useRoute: () => ({ params: {} }),
  useRouter: () => ({ push: vi.fn(async () => {}) }),
}))
vi.mock('@/composables/useRomActions', () => ({ useRomActions: () => actions }))
vi.mock('@/composables/useGameMenu', () => ({
  useGameMenu: () => ({ openFromButton: menuOpen }),
}))

import GameHero from '@/components/game/GameHero.vue'

function detail(over: Record<string, unknown> = {}): RomDetail {
  return {
    id: 116,
    name: 'ActRaiser',
    platform_name: 'Super Nintendo Entertainment System',
    platform_fs_slug: 'snes',
    mapping: {
      enabled: true,
      path: '/roms/snes',
      launcher: 'retroarch',
      launcher_name: 'RetroArch',
      core: 'snes9x',
    },
    ...over,
  } as RomDetail
}

function mountHero(rom: RomDetail) {
  return mount(GameHero, {
    props: { rom, platformSlug: 'snes' },
    global: {
      stubs: {
        GameHeroStats: true,
        RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' },
        Select: { props: ['modelValue', 'options'], template: '<div class="select-stub" />' },
      },
    },
  })
}

describe('GameHero primary action', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    actions.isBusy.mockReturnValue(false)
  })

  it('offers Install & play on the hero, with no menu to repeat it', async () => {
    const wrapper = mountHero(detail())
    const primary = wrapper.get('.game-hero-actions .btn.primary')
    expect(primary.text()).toContain('Install & play')
    await primary.trigger('click')
    expect(actions.installRom).toHaveBeenCalledWith(expect.objectContaining({ id: 116 }), { play: true })

    // What the menu would hold is about an installed game: no empty menu here.
    expect(wrapper.find('.hero-more').exists()).toBe(false)
  })

  it('opens the game page\'s own action menu from ... once the game is installed', async () => {
    const wrapper = mountHero(detail({ installed: { rom_id: 116 } }))
    const more = wrapper.get('.hero-more')
    expect(more.attributes('aria-haspopup')).toBe('menu')
    await more.trigger('click')
    expect(menuOpen).toHaveBeenCalledWith(expect.objectContaining({ id: 116 }), more.element, { onGamePage: true })
  })

  it('offers Install game when the platform has no emulator or core yet', async () => {
    const wrapper = mountHero(detail({ mapping: { enabled: true, path: '/roms/snes', launcher: 'retroarch', core_ready: false, core_missing: ['snes9x'] } }))
    const primary = wrapper.get('.game-hero-actions .btn.primary')
    expect(primary.text()).toContain('Install game')
    await primary.trigger('click')
    expect(actions.installRom).toHaveBeenCalledWith(expect.objectContaining({ id: 116 }), { play: false })
  })

  it('offers Play for an installed game, a spinner while syncing, and disables a blocked launch', async () => {
    const installed = detail({ installed: { rom_id: 116, name: 'ActRaiser', platform: 'snes' } })
    const wrapper = mountHero(installed)
    const primary = wrapper.get('.game-hero-actions .btn.primary')
    expect(primary.text()).toContain('Play')
    await primary.trigger('click')
    expect(actions.playRom).toHaveBeenCalledWith(116)

    actions.isBusy.mockReturnValue(true)
    const syncing = mountHero(installed)
    await nextTick()
    expect(syncing.get('.game-hero-actions .btn.primary').attributes('disabled')).toBeDefined()
    expect(syncing.get('.game-hero-actions .btn.primary').text()).toContain('Syncing saves…')

    actions.isBusy.mockReturnValue(false)
    const blocked = mountHero(detail({ installed: { rom_id: 116 }, mapping: { enabled: true, path: '/roms/snes', launcher: 'retroarch', core_ready: false, core_missing: ['snes9x'] } }))
    expect(blocked.get('.game-hero-actions .btn.primary').attributes('disabled')).toBeDefined()
    expect(blocked.get('.game-hero-actions .btn.primary').attributes('title')).toContain('snes9x')
  })

  it('shows the job progress on a disabled primary button while installing', () => {
    const wrapper = mountHero(detail({ install_job: { rom_id: 116, id: 'j-cancel-1', status: 'downloading', progress: 0.42 } }))
    const primary = wrapper.get('.game-hero-actions .btn.primary')
    expect(primary.attributes('disabled')).toBeDefined()
    expect(primary.text()).toContain('Installing 42%')
    const cancel = wrapper.get('.game-hero-actions .install-cancel')
    expect(cancel.text()).toBe('Cancel')
    cancel.trigger('click')
    expect(actions.cancelInstall).toHaveBeenCalledWith('j-cancel-1')
  })

  it('links to emulation settings when emulation is off or no emulator is mapped', () => {
    const off = mountHero(detail({ mapping: { enabled: false } }))
    expect(off.get('.game-hero-actions .btn.primary').text()).toContain('Turn on emulation')

    const unmapped = mountHero(detail({ mapping: { enabled: true } }))
    expect(unmapped.get('.game-hero-actions .btn.primary').text()).toContain('Manage emulator')
  })

  it('shows the emulator that would launch beside Play, naming Automatic when the mapping is auto', () => {
    const automatic = mountHero(detail({
      installed: { rom_id: 116 },
      mapping: {
        enabled: true,
        path: '/roms/snes',
        launcher: 'retroarch',
        launcher_name: 'RetroArch',
        emulator_choice: '',
        emulators: [{ id: 'snes9x', name: 'Snes9x', installed: true }],
      },
    }))
    const badge = automatic.get('.game-hero-actions .hero-emulator')
    expect(badge.attributes('aria-label')).toBe('Plays with RetroArch')
    expect(badge.attributes('title')).toBe('Plays with RetroArch (Automatic)')
    expect(badge.find('img').exists()).toBe(true)
    const actions = [...automatic.get('.game-hero-actions').element.children].map((el) => el.className)
    expect(actions.indexOf('btn primary')).toBe(actions.indexOf('hero-emulator') + 1)

    const chosen = mountHero(detail({
      installed: { rom_id: 116 },
      mapping: {
        enabled: true,
        path: '/roms/snes',
        launcher: 'retroarch',
        launcher_name: 'RetroArch',
        emulator_choice: 'retroarch',
      },
    }))
    expect(chosen.get('.hero-emulator').attributes('title')).toBe('Plays with RetroArch')

    const custom = mountHero(detail({
      installed: { rom_id: 116 },
      mapping: {
        enabled: true,
        path: '/roms/snes',
        launcher: 'custom-emu',
        launcher_name: 'My Custom Emu',
        emulator_choice: '',
      },
    }))
    const chip = custom.get('.hero-emulator')
    expect(chip.find('img').exists()).toBe(false)
    expect(chip.get('.hero-emulator-name').text()).toBe('My Custom Emu')

    const notInstalled = mountHero(detail({
      mapping: { enabled: true, path: '/roms/snes', launcher: 'retroarch', launcher_name: 'RetroArch' },
    }))
    expect(notInstalled.find('.hero-emulator').exists()).toBe(false)
  })
})
