/**
 * The game page's right rail holds the secondary verbs and the file's facts;
 * the hero now carries the one primary action (#266).  These rows pin what is
 * left in the rail — Install only, the collection buttons, Uninstall, Manage
 * emulator, the external links and the facts — and that the primary verb was
 * moved out rather than duplicated.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { mount } from '@vue/test-utils'
import type { RomDetail } from '@/api/types'

const routerPush = vi.fn(async () => {})
const confirmRequire = vi.fn()
const toastMock = vi.hoisted(() => vi.fn())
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
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: toastMock }) }))

import GameRail from '@/components/game/GameRail.vue'
import { usePinnedGames } from '@/composables/usePinnedGames'

const pins = usePinnedGames()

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
    for (const game of [...pins.pinned.value]) pins.unpin(game.id)
  })

  it('keeps Install only in the rail while the hero carries the primary verb', async () => {
    const wrapper = mountRail(rom())
    expect(wrapper.find('.btn.primary').exists()).toBe(false)
    const only = wrapper.findAll('button').find((button) => button.text().trim() === 'Install only')
    expect(only).toBeTruthy()
    await only!.trigger('click')
    expect(actions.installRom).toHaveBeenCalledWith(expect.objectContaining({ id: 116 }), { play: false })
    expect(wrapper.find('.btn.star').exists()).toBe(true)
    expect(wrapper.find('.btn.queue').exists()).toBe(true)
  })

  it('pins the game to the sidebar and flips its label', async () => {
    const wrapper = mountRail(rom())
    const pin = wrapper.get('.btn.pin')
    expect(pin.text()).toContain('Pin to sidebar')
    expect(pin.attributes('aria-pressed')).toBe('false')
    await pin.trigger('click')
    expect(pins.isPinned(116)).toBe(true)
    expect(pins.pinned.value[0]).toMatchObject({ id: 116, name: 'ActRaiser' })
    expect(wrapper.get('.btn.pin').text()).toContain('Pinned to sidebar')
    expect(wrapper.get('.btn.pin').attributes('aria-pressed')).toBe('true')
    await wrapper.get('.btn.pin').trigger('click')
    expect(pins.isPinned(116)).toBe(false)
  })

  it('keeps Uninstall and the collection buttons once the game is installed', async () => {
    const wrapper = mountRail(rom({ installed: { rom_id: 116, name: 'ActRaiser', platform: 'snes' } as never }))
    expect(wrapper.find('.btn.primary').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Install only')

    const uninstall = wrapper.get('.btn.danger')
    expect(uninstall.text()).toContain('Uninstall')
    await uninstall.trigger('click')
    expect(confirmRequire).toHaveBeenCalledTimes(1)
    const options = confirmRequire.mock.calls[0]![0] as { accept: () => Promise<void> }
    await options.accept()
    expect(actions.uninstall).toHaveBeenCalledWith(116, true)

    const star = wrapper.get('.btn.star')
    await star.trigger('click')
    await Promise.resolve()
    expect(apiMock.setFavorite).toHaveBeenCalledWith(116, true)
  })

  it('drops Install only when the hero button already installs without playing', () => {
    const wrapper = mountRail(rom({ mapping: { enabled: true, path: '/roms/snes', launcher: 'retroarch', core_ready: false } as never }))
    expect(wrapper.text()).not.toContain('Install only')
  })

  it('drops Install only while the install job is in flight', () => {
    const wrapper = mountRail(rom({ install_job: { rom_id: 116, status: 'downloading', progress: 0.42 } as never }))
    expect(wrapper.find('.btn.primary').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Install only')
    expect(wrapper.find('.btn.star').exists()).toBe(true)
  })

  it('reads emulation as off without offering a launch in the rail', () => {
    const wrapper = mountRail(rom({ mapping: { enabled: false } }))
    expect(wrapper.text()).toContain('Emulator management is off')
    expect(wrapper.text()).not.toContain('Turn on emulation')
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
    // Platform and genre are the hero's and the Overview's to say.
    expect(facts).not.toContain('Super Nintendo Entertainment System')
    expect(facts).not.toContain('Action')
    expect(facts).toContain('259 MB')
    expect(facts).toContain('ActRaiser.sfc')
    expect(wrapper.get('.rail-save').text()).toContain('Current save last used 2 days ago.')
    expect(wrapper.get('.rail-save').text()).toContain('Synced')
  })

  it('names the resolved emulator on Automatic and says EmuLibrary picks it when reset', async () => {
    const mapping = {
      enabled: true,
      path: '/roms/snes',
      launcher: 'retroarch',
      launcher_name: 'RetroArch',
      core: 'snes9x',
      emulator_choice: '',
      emulators: [
        { id: 'retroarch', name: 'RetroArch', installed: true },
        { id: 'bsnes', name: 'bsnes', installed: false },
      ],
    }
    const wrapper = mount(GameRail, {
      props: { rom: rom({ installed: undefined, mapping }), platformSlug: 'snes', saveNote: null },
      global: {
        stubs: {
          RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' },
          Select: {
            props: ['modelValue', 'options'],
            emits: ['update:modelValue'],
            template: '<div class="select-stub"><slot name="value" :value="modelValue" /><button class="choose-auto" @click="$emit(\'update:modelValue\', \'auto\')">auto</button></div>',
          },
        },
      },
    })
    const select = wrapper.get('.select-stub')
    expect(select.text()).toContain('Automatic · RetroArch')
    expect(select.find('img').exists()).toBe(true)
    await wrapper.get('.choose-auto').trigger('click')
    await Promise.resolve()
    expect(apiMock.emulationChooseEmulator).toHaveBeenCalledWith('snes', '')
    expect(toastMock).toHaveBeenCalledWith('EmuLibrary picks the emulator again', 'good', 3500)

    // A game with an emulator of its own: the picker shows and changes that one.
    await wrapper.setProps({ rom: rom({ installed: undefined, mapping: { ...mapping, launcher: 'bsnes', game_emulator: 'bsnes' } }) })
    expect(wrapper.get('.select-stub').text()).toContain('bsnes')
    await wrapper.get('.choose-auto').trigger('click')
    await Promise.resolve()
    expect(apiMock.emulationChooseEmulator).toHaveBeenLastCalledWith('snes', '', 116)
  })
})
