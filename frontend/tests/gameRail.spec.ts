/**
 * The game page's right rail is the page's action and metadata panel: one
 * primary action that matches the game's state, the secondary verbs beside it,
 * and the file's facts underneath.  These rows pin that state machine and the
 * three-state facts the rail replaced the Overview grid with.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { mount } from '@vue/test-utils'
import type { RomDetail } from '@/api/types'

const routerPush = vi.fn(async () => {})
const confirmRequire = vi.fn()
const apiMock = vi.hoisted(() => ({
  setFavorite: vi.fn(async () => ({ favorite: true })),
  setPlayNext: vi.fn(async () => ({ queued: true, created: false })),
  emulationChooseEmulator: vi.fn(async () => ({})),
}))
const actions = vi.hoisted(() => ({
  isBusy: vi.fn(() => false),
  installRom: vi.fn(async () => {}),
  playRom: vi.fn(async () => {}),
  uninstall: vi.fn(async () => true),
}))

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => ({ params: { tab: 'overview' } }),
    useRouter: () => ({ push: routerPush }),
  }
})
vi.mock('@tanstack/vue-query', () => ({
  useQueryClient: () => ({ invalidateQueries: vi.fn(async () => {}) }),
}))
vi.mock('primevue/useconfirm', () => ({
  useConfirm: () => ({ require: confirmRequire }),
}))
vi.mock('@/api/client', () => ({ api: apiMock }))
vi.mock('@/composables/useRomActions', () => ({ useRomActions: () => actions }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ server: ref({ url: 'http://romm.local' }) }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: vi.fn() }) }))

import GameRail from '@/components/game/GameRail.vue'

function rom(over: Partial<RomDetail> = {}): RomDetail {
  return {
    id: 116,
    name: 'ActRaiser',
    platform_name: 'Super Nintendo Entertainment System',
    platform_fs_slug: 'snes',
    size: 271581184,
    release_year: '1990',
    genres: ['Action', 'Platform'],
    files: [{ name: 'ActRaiser.sfc', size: 271581184 }],
    target_name: 'ActRaiser.sfc',
    installed: false,
    mapping: {
      enabled: true,
      path: '/roms/snes',
      launcher: 'retroarch',
      launcher_name: 'RetroArch',
      core: 'snes9x',
      dir: '/roms/snes',
      exists: true,
    },
    ...over,
  } as RomDetail
}

function mountRail(entry: RomDetail, saveNote: { text: string; synced?: boolean; title?: string } | null = null) {
  return mount(GameRail, {
    props: { rom: entry, platformSlug: 'snes', saveNote },
    global: {
      stubs: {
        RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' },
        Select: { props: ['modelValue', 'options'], template: '<div class="select-stub" />' },
      },
    },
  })
}

describe('GameRail', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    actions.isBusy.mockReturnValue(false)
    actions.uninstall.mockResolvedValue(true)
  })

  it('offers Install & play as the primary action when the game is not installed', async () => {
    const wrapper = mountRail(rom())
    const primary = wrapper.get('.btn.primary')
    expect(primary.text()).toContain('Install & play')
    await primary.trigger('click')
    expect(actions.installRom).toHaveBeenCalledWith(expect.objectContaining({ id: 116 }), { play: true })

    const only = wrapper.findAll('button').find((button) => button.text().trim() === 'Install only')
    expect(only).toBeTruthy()
    await only!.trigger('click')
    expect(actions.installRom).toHaveBeenLastCalledWith(expect.objectContaining({ id: 116 }), { play: false })
  })

  it('offers Play and Uninstall once the game is installed', async () => {
    const wrapper = mountRail(rom({ installed: { rom_id: 116, name: 'ActRaiser', platform: 'snes' } as never }))
    const primary = wrapper.get('.btn.primary')
    expect(primary.text()).toContain('Play')
    await primary.trigger('click')
    expect(actions.playRom).toHaveBeenCalledWith(116)

    const uninstall = wrapper.get('.btn.danger')
    expect(uninstall.text()).toContain('Uninstall')
    await uninstall.trigger('click')
    expect(confirmRequire).toHaveBeenCalledTimes(1)
    const options = confirmRequire.mock.calls[0]![0] as { accept: () => Promise<void> }
    await options.accept()
    expect(actions.uninstall).toHaveBeenCalledWith(116, true)
  })

  it('shows the running job on the disabled primary control instead of a second install', () => {
    const wrapper = mountRail(rom({ install_job: { rom_id: 116, status: 'downloading', progress: 0.42 } as never }))
    const primary = wrapper.get('button.btn.primary')
    expect(primary.attributes('disabled')).toBeDefined()
    expect(primary.text()).toContain('Installing 42%')
    expect(wrapper.findAll('.btn.primary')).toHaveLength(1)
  })

  it('does not offer a launch when emulation is off', () => {
    const wrapper = mountRail(rom({ mapping: { enabled: false } }))
    expect(wrapper.text()).toContain('Turn on emulation')
    expect(wrapper.text()).toContain('Emulator management is off')
    expect(wrapper.find('.btn.primary').exists()).toBe(false)
  })

  it('prints the facts that describe the file beside the actions', () => {
    const wrapper = mountRail(rom(), { text: 'Current save last used 2 days ago.', synced: true })
    const cards = wrapper.findAll('.rail-card')
    expect(cards).toHaveLength(2)
    expect(cards[0]!.classes()).toContain('rail-action-card')
    expect(cards[0]!.find('.rail-actions').exists()).toBe(true)
    expect(cards[1]!.classes()).toContain('rail-info-card')
    expect(cards[1]!.find('.rail-facts').exists()).toBe(true)
    const facts = wrapper.get('.rail-facts').text()
    expect(facts).toContain('Platform')
    expect(facts).toContain('Super Nintendo Entertainment System')
    expect(facts).toContain('Genre')
    expect(facts).toContain('Action, Platform')
    expect(facts).toContain('259 MB')
    expect(facts).toContain('ActRaiser.sfc')
    expect(wrapper.get('.rail-save').text()).toContain('Current save last used 2 days ago.')
    expect(wrapper.get('.rail-save').text()).toContain('Synced')
  })
})
