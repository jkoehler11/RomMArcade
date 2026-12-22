import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'
import type { EmulatorUpdates } from '@/api/types'

// The dialog reads one store, one status snapshot and a toast handle. Only the
// list it is handed matters here, so the rest answer with the smallest shape.
const state = vi.hoisted(() => ({
  loading: false,
  updates: null as EmulatorUpdates | null,
}))

vi.mock('@/composables/useUpdates', () => ({
  useUpdatesStore: () => ({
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

import UpdatesPanel from '@/components/layout/UpdatesPanel.vue'

function list(overrides: Partial<EmulatorUpdates> = {}): EmulatorUpdates {
  return { updates: [], manual: [], system: [], ...overrides }
}

function mountDialog(updates: EmulatorUpdates | null, loading = false) {
  state.updates = updates
  state.loading = loading
  return mount(UpdatesPanel, {
    global: { stubs: { UpdateCard: true } },
  })
}

describe('the updates panel', () => {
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

  it('shows a failed check as a red box with the raw error only under Details', () => {
    const raw = 'error: Unable to load summary from remote flathub: Could not connect to server'
    const wrapper = mountDialog(list({ error: raw }))
    const box = wrapper.find('.bios-banner.compact')
    expect(box.classes('bad')).toBe(true)
    expect(box.find('.txt > div').text()).toBe(
      "Couldn't check the installed emulators for updates. Check the connection, then press Check now.",
    )
    expect(box.find('.txt > div').text()).not.toContain('flathub')
    expect(box.find('details .raw').text()).toBe(raw)
  })

  it('keeps the rows under a stale list and says the check failed', () => {
    const wrapper = mountDialog(list({
      error: 'GitHub could not be reached.',
      updates: [{ emulator: 'dolphin', name: 'Dolphin', latest_version: '2506' }],
    }))
    const boxes = wrapper.findAll('.bios-banner.compact')
    expect(boxes).toHaveLength(1)
    expect(boxes[0]!.classes('bad')).toBe(true)
    expect(boxes[0]!.find('.txt > div').text()).toBe(
      "Couldn't check the installed emulators for updates. The list below is what was found before it.",
    )
    expect(boxes[0]!.find('details .raw').text()).toContain('GitHub could not be reached.')
    expect(wrapper.findAll('.update-row')).toHaveLength(1)
  })

  it('keeps a top-level Flatpak summary error out of the text above the grouped sentence', () => {
    const raw = 'error: Unable to load summary from remote flathub: While fetching https://dl.flathub.org/repo/summary.idx: [7] Could not connect to server'
    const wrapper = mountDialog(list({
      error: raw,
      failed: [
        { emulator: 'pcsx2', name: 'PCSX2', kind: 'appimage', reason_code: 'feed_unreadable', detail: 'HTTP 502: Bad Gateway' },
      ],
    }))
    const boxes = wrapper.findAll('.bios-banner.compact.bad')
    expect(boxes).toHaveLength(2)
    const sentences = boxes.map((box) => box.find('.txt > div').text())
    expect(sentences[0]).toBe(
      "Couldn't check the installed emulators for updates. Check the connection, then press Check now.",
    )
    expect(sentences[1]).toBe(
      "Couldn't read the update feed for PCSX2. GitHub didn't answer. Check the connection, then press Check now.",
    )
    expect(sentences.join(' ')).not.toContain('Unable to load summary')
    expect(boxes[0]!.find('details .raw').text()).toBe(raw)
    expect(wrapper.text()).not.toContain('Updated outside RomMArcade')
  })

  it('draws a failed feed read as a bad banner under Emulators, not as an owner', () => {
    const wrapper = mountDialog(list({
      failed: [
        { emulator: 'pcsx2', name: 'PCSX2', kind: 'appimage', reason_code: 'feed_unreadable',
          detail: 'URLError: <urlopen error [SSL: CERTIFICATE_VERIFY_FAILED]>' },
        { emulator: 'duckstation', name: 'DuckStation', kind: 'appimage', reason_code: 'feed_unreadable',
          detail: 'URLError: <urlopen error [SSL: CERTIFICATE_VERIFY_FAILED]>' },
      ],
    }))
    const boxes = wrapper.findAll('.bios-banner.compact')
    expect(boxes).toHaveLength(1)
    const box = boxes[0]!
    expect(box.classes('bad')).toBe(true)
    expect(box.find('.txt > div').text()).toBe(
      "Couldn't read the update feed for PCSX2, DuckStation. GitHub didn't answer. Check the connection, then press Check now.",
    )
    expect(box.find('b').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Updated outside RomMArcade')
    expect(box.find('details .raw').text()).toContain('CERTIFICATE_VERIFY_FAILED')
  })

  it('groups each failure code once and maps its own sentence', () => {
    const wrapper = mountDialog(list({
      failed: [
        { emulator: 'a', name: 'Azahar', reason_code: 'rate_limited', detail: 'HTTP 429: Too Many Requests' },
        { emulator: 'b', name: 'Cemu', reason_code: 'no_release', detail: '' },
        { emulator: 'c', name: 'xemu', reason_code: 'rate_limited', detail: 'HTTP 403: rate limit exceeded' },
      ],
    }))
    const boxes = wrapper.findAll('.bios-banner.compact.bad')
    expect(boxes).toHaveLength(2)
    expect(boxes[0]!.find('.txt > div').text()).toBe(
      'GitHub rate-limited the check for Azahar, xemu. Try again in a few minutes.',
    )
    expect(boxes[1]!.find('.txt > div').text()).toBe('Cemu has no published release on GitHub.')
    expect(boxes[0]!.find('details .raw').text()).toBe(
      'Azahar: HTTP 429: Too Many Requests\nxemu: HTTP 403: rate limit exceeded',
    )
    expect(boxes[1]!.find('details').exists()).toBe(false)
  })

  it('keeps ownership banners for builds that really belong to another updater', () => {
    const wrapper = mountDialog(list({
      manual: [{ emulator: 'ryujinx', name: 'Ryujinx', reason: 'The latest release (1.1) publishes no Linux AppImage.' }],
      failed: [{ emulator: 'pcsx2', name: 'PCSX2', reason_code: 'feed_unreadable', detail: 'HTTP 502: Bad Gateway' }],
    }))
    const text = wrapper.text()
    expect(text).toContain("Couldn't read the update feed for PCSX2.")
    expect(text).toContain('Updated outside RomMArcade')
    expect(text).toContain('Ryujinx: The latest release (1.1) publishes no Linux AppImage.')
    expect(text).toContain('Nothing here can be updated from RomMArcade. Update the builds named below the way you installed them.')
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
    // Someone else's update to make, not a fault: it reads as information.
    expect(box.classes('warn')).toBe(false)
    expect(box.find('b').text()).toBe('System installs')
    const lines = box.findAll('.s').map((line) => line.text())
    expect(lines).toEqual([
      `RetroArch, Dolphin: ${reason}`,
      'PCSX2: the distribution owns the update',
    ])
  })
})
