import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'
import type { EmulatorUpdates } from '@/api/types'

// The dialog reads one store, one status snapshot and a toast handle. Only the
// list it is handed matters here, so the rest answer with the smallest shape.
const state = vi.hoisted(() => ({
  open: true,
  loading: false,
  updates: null as EmulatorUpdates | null,
}))

vi.mock('@/composables/useUpdates', () => ({
  useUpdatesStore: () => ({
    open: ref(state.open),
    emulatorUpdates: ref(state.updates),
    emulatorUpdatesLoading: ref(state.loading),
    loadEmulatorUpdates: vi.fn(async () => {}),
    startEmulatorUpdate: vi.fn(async () => null),
  }),
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ status: ref(null), refreshStatus: vi.fn(async () => {}) }),
}))

vi.mock('@/composables/useToasts', () => ({
  useToasts: () => ({ toast: vi.fn() }),
}))

vi.mock('@/api/client', () => ({
  ApiError: class ApiError extends Error {
    status = 0
    payload: Record<string, unknown> = {}
  },
  api: {},
}))

import UpdatesDialog from '@/components/layout/UpdatesDialog.vue'

const DialogStub = {
  name: 'Dialog',
  props: ['visible', 'header', 'modal', 'draggable', 'style'],
  emits: ['update:visible'],
  template: '<div v-if="visible" class="dialog-stub"><slot /></div>',
}

function list(overrides: Partial<EmulatorUpdates> = {}): EmulatorUpdates {
  return { updates: [], manual: [], system: [], ...overrides }
}

function mountDialog(updates: EmulatorUpdates | null, loading = false) {
  state.updates = updates
  state.loading = loading
  return mount(UpdatesDialog, {
    global: { stubs: { Dialog: DialogStub, UpdateCard: true } },
  })
}

describe('the updates dialog', () => {
  it('boxes the not-checked answer instead of printing a grey line', () => {
    const wrapper = mountDialog(null)
    const box = wrapper.find('.bios-banner.compact')
    expect(box.exists()).toBe(true)
    expect(box.classes('info')).toBe(true)
    expect(box.text()).toContain('Not checked yet')
  })

  it('boxes a list still being read', () => {
    const wrapper = mountDialog(null, true)
    const box = wrapper.find('.bios-banner.compact')
    expect(box.classes('info')).toBe(true)
    expect(box.text()).toContain('Checking the installed emulators')
  })

  it('says every emulator is current in a green box', () => {
    const wrapper = mountDialog(list())
    const box = wrapper.find('.bios-banner.compact')
    expect(box.classes('ok')).toBe(true)
    expect(box.text()).toContain('Every emulator EmuLibrary installed is on its latest release.')
  })

  it('shows a failed check as a red box', () => {
    const wrapper = mountDialog(list({ error: 'GitHub could not be reached.' }))
    const box = wrapper.find('.bios-banner.compact')
    expect(box.classes('bad')).toBe(true)
    expect(box.text()).toContain('GitHub could not be reached.')
  })

  it('keeps the rows under a stale list and says the check failed', () => {
    const wrapper = mountDialog(list({
      error: 'GitHub could not be reached.',
      updates: [{ emulator: 'dolphin', name: 'Dolphin', latest_version: '2506' }],
    }))
    const boxes = wrapper.findAll('.bios-banner.compact')
    expect(boxes).toHaveLength(1)
    expect(boxes[0]!.classes('bad')).toBe(true)
    expect(boxes[0]!.text()).toContain('the list below is what was found before it')
    expect(wrapper.findAll('.update-row')).toHaveLength(1)
  })

  it('collects builds that share a reason into one line per reason', () => {
    const reason = 'Installed by the system package manager or built here — those files are not RomMArcade\'s to replace.'
    const wrapper = mountDialog(list({
      system: [
        { emulator: 'retroarch', name: 'RetroArch', reason },
        { emulator: 'dolphin', name: 'Dolphin', reason },
        { emulator: 'pcsx2', name: 'PCSX2', reason: 'the distribution owns the update' },
      ],
    }))
    const box = wrapper.findAll('.bios-banner.compact').at(-1)!
    expect(box.classes('warn')).toBe(true)
    expect(box.find('b').text()).toBe('System installs')
    const lines = box.findAll('.s').map((line) => line.text())
    expect(lines).toEqual([
      `RetroArch, Dolphin — ${reason}`,
      'PCSX2 — the distribution owns the update',
    ])
  })
})
