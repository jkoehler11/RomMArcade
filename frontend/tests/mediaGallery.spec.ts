import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'

// A media page is data plus a dialog; the query and the confirm service are the
// only outside things it needs, and both are replaced by their smallest shape.
// `vi.hoisted` because the module mocks below run before this file's imports.
const { MEDIA } = vi.hoisted(() => ({
  MEDIA: {
    supported: true,
    manual: { items: [] },
    walkthroughs: [],
    screenshots: {
      scraped: [
        { path: 'scrape-a.png', url: '/api/media/7/asset?path=a.png' },
        { path: 'scrape-b.png', url: '/api/media/7/asset?path=b.png' },
      ],
      files: [],
      user: [{ id: 9, file_name: 'mine.png', size: 12, url: '/api/screenshot/9' }],
    },
  },
}))

vi.mock('@/api/client', () => ({
  api: {
    romMedia: vi.fn().mockResolvedValue({ media: MEDIA }),
    deleteRomScreenshot: vi.fn().mockResolvedValue({}),
    uploadRomScreenshot: vi.fn().mockResolvedValue({}),
  },
  ApiError: class ApiError extends Error {},
}))

vi.mock('@tanstack/vue-query', () => ({
  useQuery: () => ({
    data: ref({ media: MEDIA }),
    isPending: ref(false),
    isError: ref(false),
    isFetching: ref(false),
  }),
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}))

vi.mock('primevue/useconfirm', () => ({
  useConfirm: () => ({ require: vi.fn() }),
}))

import GameMediaTab from '@/components/game/GameMediaTab.vue'

const DialogStub = {
  name: 'Dialog',
  props: ['visible', 'header', 'modal', 'draggable', 'style'],
  emits: ['update:visible'],
  template: '<div v-if="visible" class="dialog-stub"><h2>{{ header }}</h2><slot /></div>',
}

function mountTab() {
  return mount(GameMediaTab, {
    props: {
      rom: { id: 7, name: 'Crazy Taxi', platform_name: 'Dreamcast' },
      initialPane: 'screenshots',
    },
    global: {
      stubs: {
        Dialog: DialogStub,
        InputText: true,
        PdfViewer: true,
        TextViewer: true,
      },
    },
  })
}

async function openFirst(wrapper: ReturnType<typeof mountTab>) {
  await wrapper.findAll('.shot-open')[0]!.trigger('click')
}

describe('the screenshot gallery', () => {
  it('never hands a screenshot to the system browser', () => {
    const wrapper = mountTab()
    // `<a target="_blank">` is what made the desktop shell open the OS browser.
    expect(wrapper.findAll('.shot-grid a')).toHaveLength(0)
    expect(wrapper.findAll('.shot-grid .shot-open')).toHaveLength(3)
  })

  it('opens a screenshot in the page instead of leaving the app', async () => {
    const wrapper = mountTab()
    expect(wrapper.find('.dialog-stub').exists()).toBe(false)
    await openFirst(wrapper)
    expect(wrapper.find('.dialog-stub').exists()).toBe(true)
    expect(wrapper.get('.shot-gallery-image').attributes('src')).toBe('/api/media/7/asset?path=a.png')
    expect(wrapper.get('.shot-gallery-count').text()).toBe('1 / 3')
  })

  it('walks the gallery with the arrows and loops at the ends', async () => {
    const wrapper = mountTab()
    await openFirst(wrapper)
    await wrapper.get('.shot-nav.next').trigger('click')
    expect(wrapper.get('.shot-gallery-count').text()).toBe('2 / 3')
    await wrapper.get('.shot-nav.prev').trigger('click')
    await wrapper.get('.shot-nav.prev').trigger('click')
    expect(wrapper.get('.shot-gallery-count').text()).toBe('3 / 3')
    expect(wrapper.get('.shot-gallery-image').attributes('src')).toBe('/api/screenshot/9')
  })

  it('steps with the keyboard while it is open', async () => {
    const wrapper = mountTab()
    await openFirst(wrapper)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }))
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.shot-gallery-count').text()).toBe('2 / 3')
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.dialog-stub').exists()).toBe(false)
  })

  it('offers delete only for the player’s own screenshots', async () => {
    const wrapper = mountTab()
    await openFirst(wrapper)
    expect(wrapper.find('.shot-gallery-bar .btn.danger').exists()).toBe(false)
    await wrapper.findAll('.shot-open')[2]!.trigger('click')
    expect(wrapper.get('.shot-gallery-bar .btn.danger').text()).toContain('Delete')
  })
})
