import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'

const state = vi.hoisted(() => ({
  jobs: null as unknown as { value: Record<string, unknown>[] },
  items: null as unknown as { value: Record<string, unknown>[] },
  forgotten: [] as string[],
  pushed: [] as unknown[],
  clearedDownloads: 0,
  clearedUploads: 0,
}))

vi.mock('@/composables/useDownloads', () => ({
  useDownloadsStore: () => ({
    jobs: state.jobs,
    cancel: () => {},
    clearFinished: async () => {
      state.clearedDownloads += 1
      state.jobs.value = state.jobs.value.filter((job: Record<string, unknown>) => !['done', 'canceled'].includes(String(job.status)))
      return 1
    },
  }),
}))
vi.mock('@/composables/useUploads', () => ({
  useUploadsStore: () => ({
    items: state.items,
    dismiss: () => {},
    cancel: () => {},
    clearFinished: () => {
      state.clearedUploads += 1
      state.items.value = state.items.value.filter((item: Record<string, unknown>) => !['done', 'canceled'].includes(String(item.state)))
    },
    forget: (item: { platform: string }) => {
      state.forgotten.push(item.platform)
      return item.platform
    },
  }),
}))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: (target: unknown) => state.pushed.push(target) }),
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
    state.clearedDownloads = 0
    state.clearedUploads = 0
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

  it('keeps an interrupted upload and offers the file again', async () => {
    state.jobs.value = []
    state.items.value = [
      { id: 'up-1', name: 'Sonic.md', size: 40 * MB, sent: 12 * MB, percent: 30,
        state: 'interrupted', platform: 'genesis', platformLabel: 'Sega Genesis',
        message: 'Interrupted when the app closed', speed: 0 },
    ]
    state.forgotten = []
    state.pushed = []
    const wrapper = mountTray()
    await nextTick()
    const row = wrapper.get('.job.interrupted')
    expect(row.text()).toContain('Interrupted')
    expect(row.get('.note').text()).toContain('Add the file again')
    await row.get('button.btn').trigger('click')
    expect(state.forgotten).toEqual(['genesis'])
    // Back to the platform it belonged to, with the upload sheet open.
    expect(state.pushed[0]).toEqual({ path: '/platform/genesis', query: { upload: '1' } })
    wrapper.unmount()
  })

  it('is called the Activities tray', async () => {
    const wrapper = mountTray()
    await nextTick()
    expect(wrapper.get('aside.tray').attributes('aria-label')).toBe('Activities')
    expect(wrapper.get('.tray-head').text()).toContain('Activities')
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

describe('DownloadTray close', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    localStorage.clear()
    state.clearedDownloads = 0
    state.clearedUploads = 0
    state.jobs = ref([])
    state.items = ref([])
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('dismisses an idle tray outright', async () => {
    state.items.value = [
      { id: 'up-1', name: 'ROM', state: 'done', percent: 100, sent: MB, size: MB, speed: 0 },
    ]
    const wrapper = mountTray()
    await nextTick()
    expect(wrapper.find('.tray').exists()).toBe(true)

    await wrapper.get('.tray-head .icon-btn').trigger('click')
    await nextTick()
    expect(wrapper.find('.tray').exists()).toBe(false)
    expect(wrapper.find('.tray-pill').exists()).toBe(false)
    wrapper.unmount()
  })

  it('minimizes to a pill while a transfer runs, and the pill restores it', async () => {
    state.items.value = [
      { id: 'up-1', name: 'ROM', state: 'uploading', percent: 20, sent: MB, size: 5 * MB, speed: MB },
    ]
    const wrapper = mountTray()
    await nextTick()

    await wrapper.get('.tray-head .icon-btn').trigger('click')
    await nextTick()
    expect(wrapper.find('.tray').exists()).toBe(false)
    expect(wrapper.get('.tray-pill').text()).toContain('1 uploading')

    // The transfer is still drawn by the store; only the panel is folded away.
    expect(state.items.value).toHaveLength(1)
    expect(JSON.parse(localStorage.getItem('rommarcade:hidden-transfers') || '[]')).toEqual([])

    await wrapper.get('.tray-pill').trigger('click')
    await nextTick()
    expect(wrapper.find('.tray').exists()).toBe(true)
    expect(wrapper.find('.tray-pill').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps "processing" and "scanning" rows from being dismissed mid-flight', async () => {
    state.items.value = [
      { id: 'up-1', name: 'ROM', state: 'processing', percent: 100, sent: MB, size: MB, speed: 0 },
      { id: 'up-2', name: 'ROM 2', state: 'scanning', percent: 100, sent: MB, size: MB, speed: 0 },
    ]
    const wrapper = mountTray()
    await nextTick()
    await wrapper.get('.tray-head .icon-btn').trigger('click')
    await nextTick()
    expect(wrapper.get('.tray-pill').text()).toContain('1 processing · 1 scanning')
    wrapper.unmount()
  })

  it('spells out what is moving, by state, in pipeline order', async () => {
    state.jobs.value = [
      { id: 'job-1', name: 'Game', status: 'downloading', progress: 0.2, received: MB, total: 5 * MB, speed: MB },
      { id: 'job-2', name: 'Other', status: 'queued', progress: 0, received: 0, total: MB, speed: 0 },
    ]
    state.items.value = [
      { id: 'up-1', name: 'ROM', state: 'queued', percent: 0, sent: 0, size: MB, speed: 0 },
      { id: 'up-2', name: 'ROM 2', state: 'scanning', percent: 100, sent: MB, size: MB, speed: 0 },
    ]
    const wrapper = mountTray()
    await nextTick()

    // One chip per state, running work first and waiting work last; the two
    // queued rows share the last chip.
    const chips = () => wrapper.findAll('.tray-head .count').map((chip) => chip.text())
    expect(chips()).toEqual(['1 downloading', '1 scanning', '2 queued'])

    await wrapper.get('.tray-head .icon-btn').trigger('click')
    await nextTick()
    expect(wrapper.get('.tray-pill').text()).toContain('1 downloading · 1 scanning · 2 queued')
    wrapper.unmount()
  })

  it('names the extracting row once', async () => {
    state.jobs.value = [
      { id: 'job-1', name: 'Game', status: 'extracting', progress: 0.99, received: MB, total: MB, speed: 0 },
    ]
    const wrapper = mountTray()
    await nextTick()
    expect(wrapper.get('.job .note').text()).toBe('Extracting the archive')
    wrapper.unmount()
  })

  it('draws a minus while it would minimize and a cross when it would dismiss', async () => {
    state.jobs.value = [
      { id: 'job-1', name: 'Game', status: 'downloading', progress: 0.2, received: MB, total: 5 * MB, speed: MB },
    ]
    const wrapper = mountTray()
    await nextTick()

    const glyph = () => wrapper.get('.tray-head .icon-btn svg path').attributes('d')
    expect(glyph()).toBe('M4 11h16v2H4z')
    expect(wrapper.get('.tray-head .icon-btn').attributes('title')).toContain('Minimize')

    // With nothing running the same press hides the rows outright, so the
    // control goes back to the cross that says so.
    state.jobs.value = [
      { id: 'job-1', name: 'Game', status: 'done', progress: 1, received: 5 * MB, total: 5 * MB, speed: 0 },
    ]
    await nextTick()
    expect(glyph()).not.toBe('M4 11h16v2H4z')
    expect(wrapper.get('.tray-head .icon-btn').attributes('title')).toContain('Hide')
    wrapper.unmount()
  })

  it('reopens the tray when a new transfer starts while folded away', async () => {
    state.jobs.value = [
      { id: 'job-1', name: 'Game', status: 'downloading', progress: 0.5, received: MB, total: 2 * MB, speed: MB },
    ]
    const wrapper = mountTray()
    await nextTick()
    await wrapper.get('.tray-head .icon-btn').trigger('click')
    await nextTick()
    expect(wrapper.find('.tray-pill').exists()).toBe(true)

    state.jobs.value = [
      ...state.jobs.value,
      { id: 'job-2', name: 'Other', status: 'queued', progress: 0, received: 0, total: MB, speed: 0 },
    ]
    await nextTick()
    await nextTick()
    expect(wrapper.find('.tray').exists()).toBe(true)
    wrapper.unmount()
  })

  it('closes a tray holding far more rows than the dismissal list used to cap at', async () => {
    state.items.value = Array.from({ length: 260 }, (_, index) => ({
      id: `up-${index}`,
      name: `ROM ${index}`,
      state: 'done',
      percent: 100,
      sent: MB,
      size: MB,
      speed: 0,
    }))
    const wrapper = mountTray()
    await nextTick()
    expect(wrapper.findAll('.job')).toHaveLength(260)

    await wrapper.get('.tray-head .icon-btn').trigger('click')
    await nextTick()
    expect(wrapper.find('.tray').exists()).toBe(false)
    expect(wrapper.find('.tray-pill').exists()).toBe(false)
    wrapper.unmount()
  })

  it('offers Clear All that drops done and canceled rows but keeps failures and active work', async () => {
    state.jobs.value = [
      { id: 'job-active', name: 'Active', status: 'downloading', progress: 0.2, received: MB, total: 5 * MB, speed: MB },
      { id: 'job-done', name: 'Done', status: 'done', progress: 1, received: MB, total: MB, speed: 0 },
      { id: 'job-canceled', name: 'Canceled', status: 'canceled', progress: 0, received: 0, total: MB, speed: 0 },
      { id: 'job-failed', name: 'Failed', status: 'error', error: 'Disk full', progress: 0.1, received: 0, total: MB },
    ]
    state.items.value = [
      { id: 'up-done', name: 'Upload done', state: 'done', percent: 100, sent: MB, size: MB, speed: 0 },
      { id: 'up-canceled', name: 'Upload canceled', state: 'canceled', percent: 0, sent: 0, size: MB, speed: 0 },
      { id: 'up-error', name: 'Upload failed', state: 'error', percent: 0, sent: 0, size: MB, speed: 0 },
      { id: 'up-live', name: 'Upload live', state: 'uploading', percent: 10, sent: MB, size: 2 * MB, speed: MB },
    ]
    const wrapper = mountTray()
    await nextTick()
    const clear = () => wrapper.findAll('.tray-head button').find((button: { text: () => string }) => button.text().includes('Clear All'))!
    expect(clear().attributes('disabled')).toBeUndefined()

    await clear().trigger('click')
    await nextTick()
    await nextTick()
    expect(state.clearedDownloads).toBe(1)
    expect(state.clearedUploads).toBe(1)
    expect(state.jobs.value.map((job: Record<string, unknown>) => job.id)).toEqual(['job-active', 'job-failed'])
    expect(state.items.value.map((item: Record<string, unknown>) => item.id)).toEqual(['up-error', 'up-live'])
    expect(clear().attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('disables Clear All while only active or failed rows are present', async () => {
    state.jobs.value = [
      { id: 'job-active', name: 'Active', status: 'downloading', progress: 0.2, received: MB, total: 5 * MB, speed: MB },
      { id: 'job-failed', name: 'Failed', status: 'error', error: 'Disk full', progress: 0, received: 0, total: MB },
    ]
    state.items.value = []
    const wrapper = mountTray()
    await nextTick()
    const clear = wrapper.findAll('.tray-head button').find((button: { text: () => string }) => button.text().includes('Clear All'))!
    expect(clear.attributes('disabled')).toBeDefined()
    await clear.trigger('click')
    expect(state.clearedDownloads).toBe(0)
    expect(state.clearedUploads).toBe(0)
    wrapper.unmount()
  })
})
