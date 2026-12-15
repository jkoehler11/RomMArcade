/**
 * The Downloads page: the live install queue with counts, progress, cancel and
 * the links back into the library.  These rows pin the empty state and the
 * three job flavours (active, done, failed) the page has to draw.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import type { InstallJob } from '@/api/types'

const state = vi.hoisted(() => ({
  jobs: { value: [] as InstallJob[] },
  refresh: null as unknown as ReturnType<typeof vi.fn>,
  cancel: null as unknown as ReturnType<typeof vi.fn>,
  clearFinished: null as unknown as ReturnType<typeof vi.fn>,
}))
vi.mock('@/composables/useDownloads', () => ({
  useDownloadsStore: () => state,
}))

import DownloadsView from '@/views/DownloadsView.vue'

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

function mountView() {
  return mount(DownloadsView, {
    global: { stubs: { RouterLink: RouterLinkStub } },
  })
}

describe('DownloadsView', () => {
  beforeEach(() => {
    state.jobs = { value: [] }
    state.refresh = vi.fn(async () => {})
    state.cancel = vi.fn(async () => {})
    state.clearFinished = vi.fn(async () => 0)
  })

  it('shows the empty state with a way into the library and refreshes on mount', async () => {
    const wrapper = mountView()
    await flushPromises()

    expect(state.refresh).toHaveBeenCalledTimes(1)
    expect(wrapper.get('.empty h3').text()).toBe('Nothing is downloading')
    expect(wrapper.text()).toContain('Install a game from its page or the Library')
    const targets = wrapper.findAllComponents(RouterLinkStub).map((link) => link.props('to'))
    expect(targets).toContain('/library')
    expect(targets).toContain('/installed')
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

  it('offers Clear All only when done or canceled rows exist, and clears them', async () => {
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
    const second = mountView()
    await flushPromises()
    const filled = second.findAll('button').find((button: { text: () => string }) => button.text().includes('Clear All'))!
    expect(filled.attributes('disabled')).toBeUndefined()
    await filled.trigger('click')
    await flushPromises()
    expect(state.clearFinished).toHaveBeenCalledTimes(1)
  })
})
