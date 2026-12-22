import { describe, expect, it, vi, afterEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { computed, ref } from 'vue'

// The dialog is seven queries and three stores. Each tab answers from one of
// them, so the mock hands data to whichever key the component asked for.
const state = vi.hoisted(() => ({
  pending: [] as string[],
  data: {} as Record<string, unknown>,
  invalidated: [] as unknown[],
  android: false,
}))

vi.mock('@/lib/tauri', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/tauri')>()),
  isAndroidShell: () => state.android,
}))

vi.mock('@tanstack/vue-query', () => ({
  useQuery: (options: { queryKey?: unknown }) => {
    const key = Array.isArray(options.queryKey)
      ? options.queryKey
      : ((options.queryKey as { value?: unknown } | undefined)?.value as unknown[] || [])
    const kind = String(key[1] ?? '')
    return {
      data: ref(state.data[kind]),
      isPending: ref(state.pending.includes(kind)),
      isFetching: ref(false),
      refetch: vi.fn(async () => {}),
    }
  },
  useQueryClient: () => ({
    invalidateQueries: async ({ queryKey }: { queryKey: unknown }) => {
      state.invalidated.push(queryKey)
    },
  }),
}))

vi.mock('@/composables/queries', () => ({
  usePlatformsQuery: () => ({ platforms: computed(() => [PLATFORM]), refetch: vi.fn(async () => {}) }),
}))

vi.mock('@/composables/useUpdates', () => ({
  useUpdatesStore: () => ({}),
  watchEmulationJob: vi.fn(async () => null),
}))

vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: vi.fn() }) }))
vi.mock('primevue/useconfirm', () => ({ useConfirm: () => ({ require: vi.fn() }) }))
vi.mock('@/api/client', () => ({
  api: {
    emulationCoreInstall: vi.fn(async () => ({})),
    androidOpenUrl: vi.fn(async (url: string) => ({ opened: url })),
  },
}))

import PlatformEmulatorsDialog from '@/components/platform/PlatformEmulatorsDialog.vue'
import { api } from '@/api/client'

const PLATFORM = { id: 12, name: 'gba', slug: 'gba', fs_slug: 'gba', display_name: 'Game Boy Advance' }

const DialogStub = {
  name: 'Dialog',
  props: ['visible', 'header', 'modal', 'draggable', 'style'],
  emits: ['update:visible'],
  template: '<div v-if="visible" class="dialog-stub"><slot /></div>',
}

function baseData(overrides: Record<string, unknown> = {}) {
  return {
    platform: { emulator: { id: 'retroarch', name: 'RetroArch', installed: true, core: 'mgba' }, bios: undefined },
    emulators: { emulators: [{ id: 'retroarch', name: 'RetroArch', installed: true }] },
    updates: { updates: [], checked_at: '2026-12-07T22:30:00Z' },
    cores: { preferred: ['mgba'], missing: [], installed: [{ name: 'mgba' }] },
    saves: { saves: [] },
    configs: { configs: [] },
    input: { pads: [], reason: '', supported: true },
    ...overrides,
  } as Record<string, unknown>
}

function mountDialog(data = baseData(), pending: string[] = []) {
  state.data = data
  state.pending = pending
  return mount(PlatformEmulatorsDialog, {
    props: { visible: true, platform: PLATFORM },
    global: {
      stubs: {
        Dialog: DialogStub,
        BiosManagerDialog: true,
        // PrimeVue's tab strip wants an installed PrimeVue config; the boxes
        // live in the panels, so render all of them and read the text.
        Tabs: { template: '<div><slot /></div>' },
        TabList: { template: '<div><slot /></div>' },
        Tab: { props: ['value'], template: '<span class="tab"><slot /></span>' },
        TabPanels: { template: '<div><slot /></div>' },
        TabPanel: { props: ['value'], template: '<div class="panel"><slot /></div>' },
      },
    },
  })
}

describe('the platform emulator dialog', () => {
  it('answers every empty tab with its own box', () => {
    const wrapper = mountDialog()
    const boxes = wrapper.findAll('.bios-banner')
    // Cores has an installed core, so five tabs answer with a box: updates,
    // BIOS, saves, controller and configs.
    expect(boxes).toHaveLength(5)
    expect(boxes.every((box) => box.classes('compact'))).toBe(true)
    expect(wrapper.text()).toContain('No BIOS is required for this platform.')
    expect(wrapper.text()).toContain('No save files were found for this platform.')
    expect(wrapper.text()).toContain('No named config applies here.')
    expect(wrapper.text()).toContain('Nothing pending; checked')
  })

  it('turns a missing BIOS into an amber box', () => {
    const wrapper = mountDialog(baseData({ platform: { bios: { required_missing: 2 } } }))
    const box = wrapper.findAll('.bios-banner').find((entry) => entry.text().includes('required BIOS'))
    expect(box).toBeTruthy()
    expect(box!.classes('warn')).toBe(true)
    expect(box!.text()).toBe('2 required BIOS files missing.')
  })

  it('says every required BIOS file is present when none is missing', () => {
    const wrapper = mountDialog(baseData({ platform: { bios: { required_missing: 0 } } }))
    const box = wrapper.findAll('.bios-banner').find((entry) => entry.text().includes('BIOS'))
    expect(box!.classes('ok')).toBe(true)
    expect(box!.text()).toContain('Every required BIOS file is on this machine.')
  })

  it('boxes a reading state instead of leaving the tab blank', () => {
    const wrapper = mountDialog(baseData(), ['cores', 'updates'])
    const texts = wrapper.findAll('.bios-banner.info').map((box) => box.text())
    expect(texts).toContain('Reading the core directory…')
    expect(texts).toContain('Checking…')
  })

  it('warns when a platform has no emulator at all, once', () => {
    const wrapper = mountDialog(baseData({ emulators: { emulators: [] } }))
    const warnings = wrapper.findAll('.bios-banner.warn').map((box) => box.text())
    expect(warnings).toContain('No emulator is registered for this platform.')
    expect(warnings).not.toContain('Install one below to make this platform playable.')
  })

  it('says an emulator with no way to install here has no build, without an Install button', () => {
    const wrapper = mountDialog(baseData({
      emulators: {
        emulators: [
          { id: 'pcsx2', name: 'PCSX2', installed: false, install_methods: [{ id: 'flatpak', type: 'flatpak', applicable: false, available: false }] },
          { id: 'mgba', name: 'mGBA', installed: false, install_methods: [{ id: 'flatpak', type: 'flatpak', applicable: true, available: true }] },
          { id: 'retroarch', name: 'RetroArch', installed: true },
        ],
      },
    }))
    const text = wrapper.text()
    expect(wrapper.findAll('[data-test="no-install"]')).toHaveLength(1)
    expect(wrapper.get('[data-test="no-install"]').text()).toBe('Not available for this system')
    // mGBA can be installed, PCSX2 cannot: one Install button.
    expect(wrapper.findAll('button').filter((button) => button.text().includes('Install') && !button.text().includes('core'))).toHaveLength(1)
    expect(text).toContain('PCSX2')
  })

  it('shows the pad count in a green box and the reason in an amber one', () => {
    const connected = mountDialog(baseData({ input: { pads: [{ name: '8BitDo', connected: true }], supported: true } }))
    const okBox = connected.findAll('.bios-banner.ok').find((box) => box.text().includes('pad'))
    expect(okBox!.text()).toBe('1 pad detected.')

    const none = mountDialog(baseData({ input: { pads: [], reason: 'No pad is connected.', supported: false } }))
    const infoBox = none.findAll('.bios-banner.info').find((box) => box.text().includes('No pad'))
    expect(infoBox!.text()).toBe('No pad is connected.')
  })

  it('drops the cached game pages when a core is installed from here', async () => {
    state.invalidated = []
    const wrapper = mountDialog(baseData({
      cores: { preferred: ['kronos'], missing: ['kronos'], installed: [], platform_core: '' },
    }))
    const install = wrapper.findAll('button').find((button) => button.text() === 'Install')
    expect(install).toBeTruthy()
    await install!.trigger('click')
    await flushPromises()
    // The game page answers "no core installed" from its own ['rom', id] entry,
    // so installing the core here has to mark that entry stale too.
    expect(state.invalidated).toContainEqual(['rom'])
    expect(state.invalidated).toContainEqual(['platforms'])
  })

  it('opens the Play Store for an emulator Android has to install by hand', async () => {
    state.android = true
    const source = 'https://play.google.com/store/apps/details?id=com.retroarch'
    const wrapper = mountDialog(baseData({
      emulators: {
        emulators: [{
          id: 'retroarch',
          name: 'RetroArch',
          installed: false,
          install_methods: [{
            id: 'android',
            type: 'manual',
            applicable: true,
            available: false,
            source,
          }],
        }],
      },
    }))
    expect(wrapper.find('[data-test="no-install"]').exists()).toBe(false)
    const store = wrapper.findAll('button').find((button) => button.text().includes('Play Store'))
    expect(store).toBeTruthy()
    await store!.trigger('click')
    await flushPromises()
    expect(api.androidOpenUrl).toHaveBeenCalledWith(source)
  })

  it('leaves cores to RetroArch on Android, and says where they are', () => {
    state.android = true
    const wrapper = mountDialog(baseData({
      cores: {
        preferred: ['fceumm', 'nestopia'], missing: ['nestopia'], installed: [{ name: 'fceumm' }], platform_core: 'fceumm',
        can_install: false, install_note: 'In RetroArch, open Online Updater, then Core Downloader, to add a core.',
      },
    }))
    expect(wrapper.text()).toContain('open Online Updater, then Core Downloader')
    expect(wrapper.text()).not.toContain('Libretro buildbot')
    expect(wrapper.findAll('button').some((button) => ['Install', 'Remove'].includes(button.text()))).toBe(false)
  })

  it('says what is left to do in an installed emulator, and when the build is the wrong one', () => {
    state.android = true
    const wrapper = mountDialog(baseData({
      emulators: {
        emulators: [
          { id: 'eden', name: 'Eden', installed: true, setup: ['Pick prod.keys.'] },
          { id: 'mame4droid', name: 'MAME4droid', installed: false, setup: ['Choose the ROMs folder.'] },
          { id: 'retroarch', name: 'RetroArch', installed: false, other_build: true, setup: [] },
        ],
      },
    }))
    expect(wrapper.findAll('[data-test="setup-step"]').map((row) => row.text())).toEqual(['Pick prod.keys.'])
    expect(wrapper.get('[data-test="other-build"]').text()).toContain('Play Store version has no core')
  })

  afterEach(() => {
    state.android = false
  })
})
