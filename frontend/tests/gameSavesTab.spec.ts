import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'

// The Saves tab reads one query. It draws the local sync state when there is
// one, and still lists what RomM holds when the local folder is private to
// another app (Android) so those saves are neither hidden nor offered a
// restore that cannot work.
const DATA = ref<Record<string, unknown>>({})

vi.mock('@tanstack/vue-query', () => ({
  useQuery: () => ({ data: DATA, isPending: ref(false), isError: ref(false), refetch: vi.fn() }),
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}))

vi.mock('@/api/client', () => ({
  api: {
    romSaves: vi.fn(),
    restoreSave: vi.fn(),
    deleteSave: vi.fn(),
    deleteSaves: vi.fn(),
    uploadLocalSave: vi.fn(),
    bindSaves: vi.fn(),
    setSaveSlot: vi.fn(),
    createSaveSlot: vi.fn(),
    renameSave: vi.fn(),
    saveLabels: vi.fn(),
    saveFavorite: vi.fn(),
    saveVisibility: vi.fn(),
    romSaveChannels: vi.fn(),
    snapshotAction: vi.fn(),
  },
}))

vi.mock('@/composables/useRomActions', () => ({
  useRomActions: () => ({ restoreAndPlay: vi.fn() }),
}))

vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: vi.fn() }) }))

vi.mock('primevue/useconfirm', () => ({ useConfirm: () => ({ require: vi.fn() }) }))

vi.mock('@/lib/tauri', () => ({ isAndroidShell: () => false }))

import GameSavesTab from '@/components/game/GameSavesTab.vue'

const ROM = { id: 404, name: 'Crazy Taxi', installed: true } as never

function mountTab(data: Record<string, unknown>) {
  DATA.value = data
  return mount(GameSavesTab, {
    props: { rom: ROM },
    global: {
      stubs: {
        AppIcon: true,
        EmptyState: true,
        Dialog: true,
        InputText: true,
        Select: true,
      },
    },
  })
}

describe('the Saves tab on a private emulator folder', () => {
  it('lists the saves RomM holds without offering to restore them here', () => {
    const wrapper = mountTab({
      supported: false,
      reason: 'Flycast keeps its saves in /sdcard/Android/data/com.flycast.emulator/files/data.',
      root: '/sdcard/Android/data/com.flycast.emulator/files/data',
      emulator: 'Flycast',
      server: [
        {
          id: 87,
          file_name: 'MK-51035_vmu_save_A1.bin',
          slot: 'autosave',
          current: true,
          size: 131072,
          emulator: 'flycast',
          updated_at: '2026-12-01T00:00:00Z',
        },
      ],
      local: [],
      slots: [],
    })
    const text = wrapper.text()
    expect(text).toContain('Save sync is not available for this game')
    expect(text).toContain('/sdcard/Android/data/com.flycast.emulator/files/data')
    expect(text).toContain('In RomM · 1')
    expect(text).toContain('MK-51035_vmu_save_A1.bin')
    expect(text).toContain("These are RomM's copies")
    expect(text).not.toContain('Use & play')
    expect(wrapper.findAll('button').some((button) => button.text().trim() === 'Use')).toBe(false)
  })

  it('keeps the restore actions when the emulator folder is readable', () => {
    const wrapper = mountTab({
      supported: true,
      reason: '',
      root: '/storage/emulated/0/Android/media/com.retroarch/RetroArch/saves/Mupen64Plus-Next',
      emulator: 'RetroArch',
      server: [
        {
          id: 138,
          file_name: '1080 Snowboarding (E) [!].srm',
          slot: 'autosave',
          current: true,
          matches_local: true,
          size: 296960,
          emulator: 'retroarch',
          updated_at: '2026-12-21T00:15:00Z',
        },
      ],
      local: [{ name: '1080 Snowboarding (E) [!].srm', slot: 'autosave', main: true, size: 296960 }],
      slots: [],
    })
    const text = wrapper.text()
    expect(text).toContain('On this machine · 1')
    expect(text).toContain('Use & play')
    expect(text).toContain('In RomM · 1')
    expect(text).not.toContain("These are RomM's copies")
  })
})
