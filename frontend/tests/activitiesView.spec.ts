/**
 * The Activities page: both transfer queues — installs/firmware downloads and
 * uploads from a platform — with counts, progress, cancel and the links back
 * into the library and platform pages.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import type { InstallJob } from '@/api/types'
import type { UploadItem } from '@/composables/useUploads'

const push = vi.fn()

vi.mock('vue-router', () => ({
  useRouter: () => ({ push }),
}))

const state = vi.hoisted(() => ({
  jobs: { value: [] as InstallJob[] },
  items: { value: [] as UploadItem[] },
  refresh: null as unknown as ReturnType<typeof vi.fn>,
  cancel: null as unknown as ReturnType<typeof vi.fn>,
  clearFinished: null as unknown as ReturnType<typeof vi.fn>,
  uploadCancel: null as unknown as ReturnType<typeof vi.fn>,
  uploadClear: null as unknown as ReturnType<typeof vi.fn>,
  forget: null as unknown as ReturnType<typeof vi.fn>,
}))
vi.mock('@/composables/useDownloads', () => ({
  useDownloadsStore: () => state,
}))
vi.mock('@/composables/useUploads', () => ({
  useUploadsStore: () => ({
    items: state.items,
    cancel: (item: UploadItem) => state.uploadCancel!(item),
    clearFinished: () => state.uploadClear!(),
    forget: (item: UploadItem) => state.forget!(item),
  }),
}))

import ActivitiesView from '@/views/ActivitiesView.vue'

function job(over: Partial<InstallJob> = {}): InstallJob {
  return {
    id: 'j-1',
    rom_id: 116,
    name: 'ActRaiser',
    kind: 'rom',
    platform: 'snes',
    status: 'downloading',
    progress: 0.42,
    received: 420,
    total: 1000,
    speed: 100,
    started_at: 1765810000,
    ...over,
  }
}

function upload(over: Partial<UploadItem> = {}): UploadItem {
  return {
    id: 'u-1',
    file: null,
    name: 'Sonic.md',
    size: 1000,
    percent: 0.5,
    sent: 500,
    speed: 100,
    state: 'uploading',
    platform: 'genesis',
    platformLabel: 'Sega Genesis',
    message: '',
    startedAt: 1765810000000,
    finishedAt: 0,
    ...over,
  } as UploadItem
}

function mountView() {
  return mount(ActivitiesView, {
    global: { stubs: { RouterLink: RouterLinkStub } },
  })
}

describe('ActivitiesView', () => {
  beforeEach(() => {
    push.mockReset()
    state.jobs = { value: [] }
    state.items = { value: [] }
    state.refresh = vi.fn(async () => {})
    state.cancel = vi.fn(async () => {})
    state.clearFinished = vi.fn(async () => 0)
    state.uploadCancel = vi.fn()
    state.uploadClear = vi.fn()
    state.forget = vi.fn((item: UploadItem) => item.platform)
  })

  it('shows the empty state with a way into the library and refreshes on mount', async () => {
    const wrapper = mountView()
    await flushPromises()

    expect(wrapper.get('.page-head').text()).toContain('Activities')
    expect(state.refresh).toHaveBeenCalledTimes(1)
    expect(wrapper.get('.empty h3').text()).toBe('No activity yet')
    expect(wrapper.text()).toContain('upload games from a platform page')
    const targets = wrapper.findAllComponents(RouterLinkStub).map((link) => link.props('to'))
    expect(targets).toContain('/library')
    expect(targets).toContain('/installed')
  })

  it('lists uploads with no downloads and offers the same row actions', async () => {
    state.items = {
      value: [
        upload(),
        upload({
          id: 'u-2', name: 'Chrono Trigger.sfc', state: 'done', percent: 1,
          sent: 1000, finishedAt: 1765810300000, platform: 'snes',
          platformLabel: 'SNES', message: 'Uploaded to SNES',
        }),
        upload({
          id: 'u-3', name: 'Stopped.zip', state: 'interrupted', percent: 0.25,
          sent: 250, platform: 'gba', platformLabel: 'GBA',
          message: 'Interrupted when the app closed',
        }),
      ],
    }
    const wrapper = mountView()
    await flushPromises()

    expect(wrapper.findAll('.dl-row')).toHaveLength(3)
    expect(wrapper.findAll('.dl-summary .info-card .v').map((cell) => cell.text())).toEqual(['1', '1', '0'])
    expect(wrapper.findAll('.dl-heading').map((head) => head.text())).toEqual(['In progress', 'Recent'])

    const active = wrapper.findAll('.dl-section')[0]!.findAll('.dl-row')[0]!
    expect(active.text()).toContain('Sonic.md')
    expect(active.text()).toContain('50%')
    expect(active.text()).toContain('Upload · Sega Genesis')
    expect(active.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('50')
    expect(active.findComponent(RouterLinkStub).props('to')).toBe('/platform/genesis')
    await active.findAll('button').find((button) => button.text().includes('Cancel'))!.trigger('click')
    expect(state.uploadCancel).toHaveBeenCalledTimes(1)

    const recent = wrapper.findAll('.dl-section')[1]!.findAll('.dl-row')
    expect(recent[0]!.classes()).toContain('done')
    expect(recent[0]!.text()).toContain('Uploaded to SNES')
    expect(recent[1]!.classes()).toContain('interrupted')
    expect(recent[1]!.text()).toContain('Add the file again')
    await recent[1]!.findAll('button').find((button) => button.text().includes('Add again'))!.trigger('click')
    await flushPromises()
    expect(state.forget).toHaveBeenCalledTimes(1)
    expect(push).toHaveBeenCalledWith({ path: '/platform/gba', query: { upload: '1' } })
  })

  it('separates active work from recent rows, counts them and cancels an active job', async () => {
    state.jobs = {
      value: [
        job(),
        job({
          id: 'j-2', rom_id: 118, name: 'Super Metroid', status: 'done',
          progress: 1, received: 1000, speed: 0, finished_at: 1765810300,
          message: 'Installed to the SNES folder',
        }),
        job({
          id: 'j-3', rom_id: 120, name: 'Contra', status: 'error', progress: 0.2,
          received: 200, error: 'Disk full while writing the file',
        }),
        job({
          id: 'j-4', rom_id: 0, name: 'SCPH-70012_BIOS.BIN', kind: 'bios',
          platform: 'ps2', status: 'queued', progress: 0, total: 4 * 1024 * 1024,
        }),
      ],
    }
    const wrapper = mountView()
    await flushPromises()

    expect(wrapper.findAll('.dl-row')).toHaveLength(4)
    expect(wrapper.findAll('.dl-summary .info-card .v').map((cell) => cell.text())).toEqual(['2', '1', '1'])
    expect(wrapper.findAll('.dl-heading').map((head) => head.text())).toEqual(['In progress', 'Recent'])

    const active = wrapper.findAll('.dl-section')[0]!.findAll('.dl-row')
    expect(active).toHaveLength(2)
    expect(active[0]!.text()).toContain('ActRaiser')
    expect(active[0]!.text()).toContain('42%')
    expect(active[0]!.text()).toContain('Game · snes')
    expect(active[0]!.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('42')
    expect(active[0]!.get('[role="progressbar"] i').attributes('style')).toContain('width: 42%')
    expect(active[0]!.text()).toContain('of')

    const recent = wrapper.findAll('.dl-section')[1]!.findAll('.dl-row')
    expect(recent[0]!.classes()).toContain('done')
    expect(recent[0]!.text()).toContain('Installed to the SNES folder')
    expect(recent[0]!.text()).toContain('Done')
    expect(recent[1]!.classes()).toContain('error')
    expect(recent[1]!.text()).toContain('Disk full while writing the file')
    expect(recent[1]!.text()).toContain('Failed')

    // The BIOS row names its kind, has no game page, and the active ROM links to its game.
    expect(active[1]!.text()).toContain('BIOS')
    expect(active[1]!.findAllComponents(RouterLinkStub)).toHaveLength(0)
    expect(active[0]!.findComponent(RouterLinkStub).props('to')).toBe('/game/116')
    // The failed ROM keeps a way back to its page too.
    expect(recent[1]!.findComponent(RouterLinkStub).props('to')).toBe('/game/120')

    const cancel = active[0]!.findAll('button').find((button) => button.text().includes('Cancel'))!
    await cancel.trigger('click')
    await flushPromises()
    expect(state.cancel).toHaveBeenCalledWith('j-1')
  })

  it('marks extracting and queued work without inventing a percentage', async () => {
    state.jobs = {
      value: [
        job({ id: 'j-a', status: 'extracting', progress: 1 }),
        job({ id: 'j-b', status: 'queued', progress: 0 }),
      ],
    }
    const wrapper = mountView()
    await flushPromises()
    const rows = wrapper.findAll('.dl-row')
    expect(rows[0]!.text()).toContain('Extracting')
    expect(rows[0]!.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('100')
    expect(rows[1]!.text()).toContain('Queued')
    expect(rows[1]!.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('0')
  })

  it('offers Clear All only when done or canceled rows exist, and clears both queues', async () => {
    state.jobs = {
      value: [
        job({ id: 'j-a', status: 'downloading' }),
        job({ id: 'j-b', name: 'Contra', status: 'error', error: 'Disk full' }),
      ],
    }
    const wrapper = mountView()
    await flushPromises()
    const clear = () => wrapper.findAll('button').find((button: { text: () => string }) => button.text().includes('Clear All'))!
    expect(clear().attributes('disabled')).toBeDefined()

    state.jobs = {
      value: [
        job({ id: 'j-a', status: 'downloading' }),
        job({ id: 'j-b', name: 'Contra', status: 'error', error: 'Disk full' }),
        job({ id: 'j-c', name: 'Done', status: 'done', progress: 1 }),
        job({ id: 'j-d', name: 'Canceled', status: 'canceled', progress: 0 }),
      ],
    }
    state.items = { value: [upload({ state: 'canceled' })] }
    const second = mountView()
    await flushPromises()
    const filled = second.findAll('button').find((button: { text: () => string }) => button.text().includes('Clear All'))!
    expect(filled.attributes('disabled')).toBeUndefined()
    await filled.trigger('click')
    await flushPromises()
    expect(state.uploadClear).toHaveBeenCalledTimes(1)
    expect(state.clearFinished).toHaveBeenCalledTimes(1)
  })
})
