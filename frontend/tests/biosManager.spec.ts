import { describe, expect, it, vi } from 'vitest'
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
