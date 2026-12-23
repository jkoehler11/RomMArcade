import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { computed, reactive, ref } from 'vue'

// The dialog is three queries, a confirm service and a store lookup. Only the
// answers matter here, so each one answers with its smallest shape.
const { PLATFORM, DATA } = vi.hoisted(() => ({
  PLATFORM: {
    id: 12,
    name: 'gba',
    slug: 'gba',
    fs_slug: 'gba',
    display_name: 'Game Boy Advance',
    local: {
      bios_status: [{ name: 'gba_bios.bin', status: 'present', region: 'EU' }],
      bios_folder: '/home/james/Emulation/bios/gba',
    },
  },
  DATA: {
    // The one required file is already in RomM, which is the state both empty
    // sections describe.
    firmware: { firmware: [{ id: 5, file_name: 'gba_bios.bin', file_size_bytes: 16384, region: 'EU' }] },
    'bios-local': { files: [], folder: '/home/james/Emulation/bios/gba' },
  } as Record<string, unknown>,
}))

vi.mock('@tanstack/vue-query', () => ({
  useQuery: (options: { queryKey: { value: unknown[] } }) => ({
    data: ref(DATA[String(options.queryKey.value[0])]),
    isPending: ref(false),
    isError: ref(false),
    refetch: vi.fn(),
  }),
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}))

vi.mock('@/api/client', () => ({
  api: {
    bios: vi.fn(),
    biosSet: vi.fn(),
    deleteFirmware: vi.fn(),
    deleteLocalBios: vi.fn(),
    firmware: vi.fn(),
    localBios: vi.fn(),
    repairBios: vi.fn(),
    uploadFirmwareFile: vi.fn(),
    uploadLocalFirmware: vi.fn(),
  },
}))

const { refetchPlatforms, refreshJobs, toast } = vi.hoisted(() => ({
  refetchPlatforms: vi.fn(),
  refreshJobs: vi.fn(),
  toast: vi.fn(),
}))
const jobs = ref<Array<{ id: string; status: string }>>([])
const platformRow = reactive(PLATFORM)

vi.mock('@/composables/queries', () => ({
  usePlatformsQuery: () => ({ platforms: computed(() => [platformRow]), refetch: refetchPlatforms }),
}))

vi.mock('@/composables/useDownloads', () => ({
  useDownloadsStore: () => ({ jobs, refresh: refreshJobs }),
}))

vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast }) }))

vi.mock('primevue/useconfirm', () => ({
  useConfirm: () => ({ require: vi.fn() }),
}))

import { api } from '@/api/client'
import BiosManagerDialog from '@/components/platform/BiosManagerDialog.vue'

const DialogStub = {
  name: 'Dialog',
  props: ['visible', 'header', 'modal', 'draggable', 'style'],
  emits: ['update:visible'],
  template: '<div v-if="visible" class="dialog-stub"><h2>{{ header }}</h2><slot /></div>',
}

function mountDialog() {
  return mount(BiosManagerDialog, {
    props: { visible: true, platform: PLATFORM },
    global: {
      stubs: { Dialog: DialogStub, InputText: true },
      directives: { tooltip: {} },
    },
  })
}

describe('the BIOS manager dialog', () => {
  it('answers each empty section with one compact info box', () => {
    const wrapper = mountDialog()
    const boxes = wrapper.findAll('.bios-banner.compact')
    expect(boxes).toHaveLength(2)
    expect(boxes.every((box) => box.classes('ok'))).toBe(true)
    expect(boxes[0]!.text()).toContain('Every required BIOS file is in RomM.')
    // The folder is named once, in the box it belongs to.
    expect(boxes[1]!.text()).toContain('also in RomM in /home/james/Emulation/bios/gba')
    expect(wrapper.text().match(/\/home\/james\/Emulation\/bios\/gba/g)).toHaveLength(1)
  })

  it('keeps the counts on the section headings', () => {
    const wrapper = mountDialog()
    const headings = wrapper.findAll('h3').map((heading) => heading.text())
    expect(headings).toContain('Required but not in RomM · 0')
    expect(headings).toContain('On this machine only · 0')
  })

  it('moves the action legend off the page and onto an info control', () => {
    const wrapper = mountDialog()
    expect(wrapper.find('.bios-legend').exists()).toBe(true)
    // The legend is a hover now; nothing left of it is printed under the list.
    expect(wrapper.text()).not.toContain('firmware.write')
  })

  it('shows each BIOS file region beside its name', () => {
    const wrapper = mountDialog()
    const names: string[] = []
    for (const node of wrapper.findAll('.bios-name')) names.push(node.text())
    expect(names).toEqual(['gba_bios.bin EU', 'gba_bios.bin EU'])
  })

  it('replaces Missing with a download when RomM holds the file', async () => {
    const previousStatus = PLATFORM.local.bios_status
    const previousFirmware = DATA.firmware
    try {
      PLATFORM.local.bios_status = [{ name: 'gba_bios.bin', status: 'missing', region: 'EU' }] as typeof PLATFORM.local.bios_status
      DATA.firmware = { firmware: [{ id: 5, file_name: 'gba_bios.bin', file_size_bytes: 16384, region: 'EU' }] }
      const wrapper = mountDialog()
      const required = wrapper.find('.bios-required')
      expect(required.text()).not.toContain('Missing')
      expect(required.find('.chip').exists()).toBe(false)
      const button = required.find('button')
      expect(button.text()).toContain('Download')
      await button.trigger('click')
      expect(api.bios).toHaveBeenCalledWith(12, 5)
    } finally {
      PLATFORM.local.bios_status = previousStatus
      DATA.firmware = previousFirmware
    }
  })

  describe('firmware that is many files', () => {
    const KEYS = [
      { name: 'prod.keys', status: 'present' },
      { name: 'title.keys', status: 'missing' },
    ]
    const NCAS = Array.from({ length: 120 }, (_, index) => (
      { id: 100 + index, file_name: `${index}.CNMT.nca`, file_size_bytes: 1024 * 1024 }
    ))
    const local = PLATFORM.local as Record<string, unknown>
    const before = { ...local }
    const previousFirmware = DATA.firmware

    function mountWith(status: string, installed = false) {
      local.bios_status = [...KEYS, { name: 'Switch firmware', status, pattern: '*.nca', min_files: 100 }]
      local.bios_missing = status === 'present' ? [] : ['Switch firmware']
      DATA.firmware = { firmware: [
        { id: 1, file_name: 'prod.keys', file_size_bytes: 100, installed: true },
        ...NCAS.map((file) => ({ ...file, installed })),
      ] }
      return mountDialog()
    }

    afterEach(() => {
      for (const key of Object.keys(local)) delete local[key]
      Object.assign(local, before)
      DATA.firmware = previousFirmware
    })

    it('says the firmware is missing and fetches it as one download', async () => {
      vi.mocked(api.biosSet).mockResolvedValue({ downloads: [] })
      const wrapper = mountWith('missing')
      const row = wrapper.findAll('.bios-required .bios-row')[2]!
      expect(row.text()).toContain('Switch firmware')
      expect(row.text()).toContain('120 files')
      expect(row.find('.chip').exists()).toBe(false)
      await row.find('button').trigger('click')
      expect(api.biosSet).toHaveBeenCalledWith(12, 'Switch firmware')
    })

    it('believes this machine over the platform list, which can be minutes old', () => {
      const previous = DATA['bios-local']
      try {
        const bios_status = [{ name: 'Switch firmware', status: 'missing', pattern: '*.nca', min_files: 100 }]
        DATA['bios-local'] = { files: [], folder: '', bios_status, bios_missing: ['Switch firmware'] }
        const rows = mountWith('present').findAll('.bios-required .bios-row')
        expect(rows).toHaveLength(1)
        expect(rows[0]!.find('button').text()).toContain('Download')
      } finally {
        DATA['bios-local'] = previous
      }
    })

    it('offers the rest when only part of it is here', () => {
      const row = mountWith('incomplete').findAll('.bios-required .bios-row')[2]!
      expect(row.find('button').text()).toContain('Download')
    })

    it('calls a file the emulator runs without optional, not missing', () => {
      const wrapper = mountWith('present', true)
      const row = wrapper.findAll('.bios-required .bios-row')[1]!
      expect(row.text()).toContain('title.keys')
      expect(row.find('.chip').text()).toBe('Optional')
      expect(wrapper.text()).toContain('Required but not in RomM · 0')
      expect(wrapper.find('.bios-required').text()).not.toContain('Missing')
    })

    it('lists the set once, and its files when a filter asks for them', () => {
      const names = mountWith('present', true).findAll('.bios-name').map((node) => node.text())
      expect(names.filter((name) => name === 'Switch firmware')).toHaveLength(2)
      expect(names.some((name) => name.endsWith('.nca'))).toBe(false)
    })
  })

  it('says how many files a long list leaves out', () => {
    const previous = DATA.firmware
    try {
      DATA.firmware = { firmware: Array.from({ length: 9 }, (_, id) => ({ id, file_name: `${id}.bin` })) }
      expect(mountDialog().text()).toContain('3 more. Type a name in the filter to find one.')
    } finally {
      DATA.firmware = previous
    }
  })

  describe('while a required file downloads', () => {
    const status = (value: string) =>
      [{ name: 'gba_bios.bin', status: value, region: 'EU' }] as typeof PLATFORM.local.bios_status

    /** Press Download; the job is queued and ends as `ended` on the second look. */
    async function press(ended: string) {
      vi.useFakeTimers()
      platformRow.local.bios_status = status('missing')
      refetchPlatforms.mockReset()
      toast.mockReset()
      jobs.value = []
      const looks = ['downloading', ended]
      refreshJobs.mockReset().mockImplementation(async () => {
        jobs.value = [{ id: 'j1', status: looks.shift() || ended }]
        if (jobs.value[0]!.status === 'done') {
          refetchPlatforms.mockImplementation(async () => { platformRow.local.bios_status = status('present') })
        }
      })
      vi.mocked(api.bios).mockResolvedValue({ downloads: [{ id: 'j1', status: 'queued' }] })
      const wrapper = mountDialog()
      await wrapper.find('.bios-required button').trigger('click')
      await flushPromises()
      return wrapper
    }

    it('reads again once the file has landed, not when it was queued', async () => {
      try {
        const wrapper = await press('done')
        const required = wrapper.find('.bios-required')
        expect(required.find('button').text()).toContain('Downloading')
        expect(refetchPlatforms).not.toHaveBeenCalled()
        expect(toast).not.toHaveBeenCalled()
        await vi.advanceTimersByTimeAsync(500)
        await flushPromises()
        expect(required.find('button').exists()).toBe(false)
        expect(required.find('.chip').text()).toBe('Present')
      } finally {
        vi.useRealTimers()
        platformRow.local.bios_status = status('present')
      }
    })

    it('leaves the row as it was when the download fails', async () => {
      try {
        const wrapper = await press('error')
        await vi.advanceTimersByTimeAsync(500)
        await flushPromises()
        const button = wrapper.find('.bios-required button')
        expect(button.text()).toBe('Download')
        expect(button.attributes('disabled')).toBeUndefined()
        // The downloads store says why; the dialog must not claim success.
        expect(toast).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
        platformRow.local.bios_status = status('present')
      }
    })
  })
})
