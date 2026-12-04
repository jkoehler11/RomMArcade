import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'

const state = vi.hoisted(() => ({
  jobs: null as unknown as { value: Record<string, unknown>[] },
  items: null as unknown as { value: Record<string, unknown>[] },
}))

vi.mock('@/composables/useDownloads', () => ({
  useDownloadsStore: () => ({ jobs: state.jobs, cancel: () => {} }),
}))
vi.mock('@/composables/useUploads', () => ({
  useUploadsStore: () => ({ items: state.items, dismiss: () => {}, cancel: () => {} }),
}))

import DownloadTray from '@/components/layout/DownloadTray.vue'

const MB = 1024 * 1024

function mountTray() {
  return mount(DownloadTray, {
    global: { stubs: { RouterLink: true } },
  })
}

describe('DownloadTray speed label', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    localStorage.clear()
    state.jobs = ref([
      { id: 'job-1', name: 'Game', status: 'downloading', progress: 0.1, received: 10 * MB, total: 100 * MB, speed: 10 * MB },
    ])
    state.items = ref([])
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('keeps the rate label still until the window closes', async () => {
    const wrapper = mountTray()
    await nextTick()
    const note = () => wrapper.get('.job .note').text()
    expect(note()).toContain('10 MB/s')

    // A burst of new rates arrives, but the label holds the published value.
    state.jobs.value[0].speed = 99 * MB
    await nextTick()
    expect(note()).toContain('10 MB/s')

    vi.advanceTimersByTime(1000)
    await nextTick()
    expect(note()).toContain('10 MB/s')

    vi.advanceTimersByTime(1000)
    await nextTick()
    expect(note()).toContain('10 MB/s')

    // Third sample closes the window: the label becomes the mean of what it saw.
    vi.advanceTimersByTime(1000)
    await nextTick()
    expect(note()).not.toContain('10 MB/s')
    expect(note()).toContain('77 MB/s')
    wrapper.unmount()
  })

  it('shows an upload rate the same way', async () => {
    state.jobs.value = []
    state.items.value = [
      { id: 'up-1', name: 'ROM', state: 'uploading', percent: 12, sent: 5 * MB, size: 40 * MB, speed: 4 * MB },
    ]
    const wrapper = mountTray()
    await nextTick()
    expect(wrapper.get('.job .note').text()).toContain('4 MB/s')

    state.items.value[0].speed = 8 * MB
    vi.advanceTimersByTime(3000)
    await nextTick()
    expect(wrapper.get('.job .note').text()).toContain('7 MB/s')
    wrapper.unmount()
  })
})
