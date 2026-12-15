/** The game page's Troubleshoot modal: checks, fixes, Check again, no Send to Developer. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const apiMock = vi.hoisted(() => ({
  romTroubleshoot: vi.fn(),
}))
const routerPush = vi.fn(async () => {})

vi.mock('@/api/client', () => ({ api: apiMock }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: routerPush }) }))

import TroubleshootDialog from '@/components/game/TroubleshootDialog.vue'

const DialogStub = {
  name: 'Dialog',
  props: ['visible', 'header', 'modal', 'draggable', 'style'],
  emits: ['update:visible'],
  template: '<div v-if="visible" class="dialog-stub"><h2 class="dialog-title">{{ header }}</h2><slot /><slot name="footer" /></div>',
}

function mountDialog(visible = true) {
  return mount(TroubleshootDialog, {
    props: { visible, rom: { id: 116, name: 'BlueWake' } },
    global: { stubs: { Dialog: DialogStub } },
  })
}

describe('TroubleshootDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    apiMock.romTroubleshoot.mockResolvedValue({
      checks: [
        { level: 'ok', title: 'Its game files are there', detail: '/games/BlueWake' },
        {
          level: 'bad',
          title: 'RetroArch has no GameCube core installed',
          detail: 'Missing dolphin_libretro. Install the core from the platform page.',
          fix: { label: 'Open platform', to: '/platform/gc' },
        },
        { level: 'info', title: 'What it printed last time', detail: '[gx-core] shutdown', log: true },
      ],
    })
  })

  it('runs the checks when opened and puts problems before successes and the log last', async () => {
    const wrapper = mountDialog()
    await flushPromises()
    expect(apiMock.romTroubleshoot).toHaveBeenCalledWith(116)
    expect(wrapper.get('.dialog-title').text()).toBe('Troubleshoot BlueWake')

    const rows = wrapper.findAll('.ts-row')
    expect(rows.map((row) => row.classes())).toEqual([
      expect.arrayContaining(['bad']),
      expect.arrayContaining(['ok']),
      expect.arrayContaining(['info']),
    ])
    expect(rows[0]!.text()).toContain('RetroArch has no GameCube core installed')
    expect(rows[0]!.text()).toContain('Open platform')
    expect(rows[2]!.find('.ts-out').text()).toBe('[gx-core] shutdown')
    expect(wrapper.text()).not.toContain('Send to the Developer')
    expect(wrapper.text()).toContain('Check again')
    expect(wrapper.text()).toContain('Close')
  })

  it('takes a fix button to the page that holds the fix and closes the box', async () => {
    const wrapper = mountDialog()
    await flushPromises()
    const fix = wrapper.findAll('.ts-row button').find((button) => button.text() === 'Open platform')!
    await fix.trigger('click')
    expect(routerPush).toHaveBeenCalledWith('/platform/gc')
    expect(wrapper.emitted('update:visible')?.at(-1)).toEqual([false])
  })

  it('runs the checks again on Check again', async () => {
    const wrapper = mountDialog()
    await flushPromises()
    const again = wrapper.findAll('.ts-foot button').find((button) => button.text().includes('Check again'))!
    await again.trigger('click')
    await flushPromises()
    expect(apiMock.romTroubleshoot).toHaveBeenCalledTimes(2)
  })

  it('shows a failed check as a sentence instead of an empty list', async () => {
    apiMock.romTroubleshoot.mockRejectedValue(new Error('The service did not answer.'))
    const wrapper = mountDialog()
    await flushPromises()
    const row = wrapper.get('.ts-row.bad')
    expect(row.text()).toContain("Troubleshoot couldn't check this game")
    expect(row.text()).toContain('The service did not answer.')
  })
})
