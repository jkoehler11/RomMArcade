import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'

const addToQueue = vi.fn()
const remove = vi.fn()
const cancel = vi.fn()
const uploadAll = vi.fn()

vi.mock('@/composables/useUploads', () => ({
  useUploadsStore: () => ({ addToQueue, remove, cancel, uploadAll }),
}))
vi.mock('@tanstack/vue-query', () => ({
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}))

import UploadGamesDialog from '@/components/platform/UploadGamesDialog.vue'

const platform = {
  id: 1,
  name: 'Sega Genesis',
  slug: 'genesis',
  fs_slug: 'genesis',
  display_name: 'Sega Genesis',
} as never

function mountDialog() {
  return mount(UploadGamesDialog, {
    props: { visible: true, platform },
    global: {
      stubs: {
        Dialog: {
          props: ['visible'],
          template: '<div class="dialog-stub"><slot /></div>',
        },
      },
    },
  })
}

function dropEvent(files: File[]) {
  return { dataTransfer: { types: ['Files'], files } }
}

describe('UploadGamesDialog drag and drop', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('highlights the drop box and queues files dropped anywhere in the sheet', async () => {
    const wrapper = mountDialog()
    const sheet = wrapper.get('.upload-sheet')
    const file = new File(['rom'], 'Sonic.md')

    await sheet.trigger('dragenter', dropEvent([]))
    expect(wrapper.get('.upload-drop').classes()).toContain('over')

    // Dropping on a child (the drop box) bubbles to the sheet's drop handler.
    await wrapper.get('.upload-drop').trigger('drop', dropEvent([file]))
    expect(wrapper.get('.upload-drop').classes()).not.toContain('over')
    expect(addToQueue).toHaveBeenCalledTimes(1)
    expect(addToQueue.mock.calls[0]![1]).toEqual([file])
    expect(addToQueue.mock.calls[0]![2]).toBe(platform)
  })

  it('drops onto the sheet background too, not only the dashed box', async () => {
    const wrapper = mountDialog()
    const file = new File(['rom'], 'Comix Zone.bin')
    await wrapper.get('.upload-sheet').trigger('drop', dropEvent([file]))
    expect(addToQueue).toHaveBeenCalledTimes(1)
    expect(addToQueue.mock.calls[0]![1]).toEqual([file])
    expect(wrapper.text()).toContain('drop them anywhere in this sheet')
  })

  it('ignores a drag that carries no files', async () => {
    const wrapper = mountDialog()
    const sheet = wrapper.get('.upload-sheet')
    await sheet.trigger('dragenter', { dataTransfer: { types: ['text/plain'], files: [] } })
    expect(wrapper.get('.upload-drop').classes()).not.toContain('over')
  })
})
