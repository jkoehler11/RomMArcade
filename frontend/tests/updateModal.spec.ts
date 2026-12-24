/**
 * The launch announcement: one modal when a RomMArcade release is waiting,
 * with its notes, actions and live install progress, dismissible in one press.
 */
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'
import type { UpdateInfo } from '@/api/types'

const state = vi.hoisted(() => ({
  info: null as UpdateInfo | null,
  emulators: 0,
  install: null as unknown as () => void,
  dismiss: null as unknown as (value: boolean) => void,
}))

vi.mock('@/composables/useUpdates', () => ({
  useUpdatesStore: () => ({
    info: ref(state.info),
    jobActive: ref(Boolean(state.info?.job && ['downloading', 'installing', 'restarting'].includes(state.info.job.status))),
    checking: ref(false),
    check: vi.fn(),
    install: () => state.install(),
    dismiss: (value: boolean) => state.dismiss(value),
    failedHidden: ref(false),
    hideFailed: vi.fn(),
    emulatorCount: ref(state.emulators),
  }),
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: ref({ version: '0.21.7' }),
    kioskCabinet: ref(false),
    fatal: ref(''),
  }),
}))

import UpdateAnnouncementModal from '@/components/layout/UpdateAnnouncementModal.vue'

const DialogStub = {
  name: 'Dialog',
  props: ['visible', 'header', 'modal', 'draggable', 'style'],
  emits: ['update:visible'],
  template: '<div v-if="visible" class="dialog-stub"><h2 class="dialog-title">{{ header }}</h2><slot /><slot name="footer" /></div>',
}

function info(overrides: Partial<UpdateInfo> = {}): UpdateInfo {
  return {
    current: '0.21.7',
    latest: '0.21.8',
    available: true,
    dismissed: false,
    notes: '• Faster installs\n• Clearer download progress',
    can_install: true,
    install_kind: 'appimage',
    asset: {
      name: 'RomMArcade-0.21.8-linux-x86_64.AppImage',
      size: 99_200_000,
      url: 'https://example.test/RomMArcade-0.21.8.AppImage',
    },
    checked_at: '2026-12-15T12:00:00Z',
    ...overrides,
  } as UpdateInfo
}

function mountModal(snapshot: UpdateInfo | null) {
  state.info = snapshot
  state.emulators = 0
  state.install = vi.fn()
  state.dismiss = vi.fn()
  return mount(UpdateAnnouncementModal, {
    global: { stubs: { Dialog: DialogStub } },
  })
}

describe('the update announcement modal', () => {
  it('opens on an available release with its version route and notes', () => {
    const wrapper = mountModal(info())
    const dialog = wrapper.get('.dialog-stub')
    expect(dialog.get('.dialog-title').text()).toBe('RomMArcade 0.21.8')
    expect(dialog.text()).toContain('0.21.7 → 0.21.8')
    expect(dialog.text()).toContain('Faster installs')
    expect(dialog.text()).toContain('Install update')
  })

  it('stays closed without an update or after Remind me later', () => {
    expect(mountModal(null).find('.dialog-stub').exists()).toBe(false)
    expect(mountModal(info({ available: false })).find('.dialog-stub').exists()).toBe(false)
    expect(mountModal(info({ dismissed: true })).find('.dialog-stub').exists()).toBe(false)
  })

  it("opens after What's new has gone, and is not dismissed by waiting", async () => {
    const wrapper = mountModal(info())
    await wrapper.setProps({ hold: true })
    expect(wrapper.find('.dialog-stub').exists()).toBe(false)
    await wrapper.setProps({ hold: false })
    expect(wrapper.find('.dialog-stub').exists()).toBe(true)
    expect(state.dismiss).not.toHaveBeenCalled()
  })

  it('dismisses in one press and records the dismissal', async () => {
    const wrapper = mountModal(info())
    const dismiss = wrapper.findAll('button').find((button) => button.text() === 'Dismiss')
    expect(dismiss).toBeTruthy()
    await dismiss!.trigger('click')
    expect(wrapper.find('.dialog-stub').exists()).toBe(false)
    expect(state.dismiss).toHaveBeenCalledWith(true)
  })

  it('shows download progress while the update is being installed', () => {
    const wrapper = mountModal(info({
      job: {
        status: 'downloading',
        progress: 0.35,
        received: 34_720_000,
        total: 99_200_000,
        message: 'Downloading RomMArcade-0.21.8-linux-x86_64.AppImage',
      } as UpdateInfo['job'],
    }))
    const text = wrapper.get('.dialog-stub').text()
    expect(text).toContain('Downloading RomMArcade-0.21.8-linux-x86_64.AppImage')
    expect(text).toContain('35%')
    expect(wrapper.get('.update-progress i').attributes('style')).toContain('width: 35%')
  })

  it('starts the install from the modal', async () => {
    const wrapper = mountModal(info())
    const install = wrapper.findAll('button').find((button) => button.text().includes('Install update'))
    await install!.trigger('click')
    expect(state.install).toHaveBeenCalled()
  })

  it('notes any emulator updates waiting under the Updates tab', () => {
    state.info = info()
    state.emulators = 2
    state.install = vi.fn()
    state.dismiss = vi.fn()
    const wrapper = mount(UpdateAnnouncementModal, {
      global: {
        stubs: {
          Dialog: DialogStub,
          UpdateCard: { template: '<div class="card-stub" />' },
        },
      },
    })
    expect(wrapper.get('.dialog-stub').text()).toContain('Also waiting under Updates: 2 emulator updates.')
  })
})
