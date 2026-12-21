import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import EmulatorFilesDialog from '@/components/game/EmulatorFilesDialog.vue'

const DialogStub = {
  name: 'Dialog',
  props: ['visible', 'header'],
  emits: ['update:visible'],
  template: '<div v-if="visible" class="dialog-stub"><h3>{{ header }}</h3><slot /><slot name="footer" /></div>',
}

describe('EmulatorFilesDialog', () => {
  it('explains the missing files and offers the connect action', async () => {
    const wrapper = mount(EmulatorFilesDialog, {
      props: {
        visible: true,
        title: "Connect Dolphin's files",
        message: "Connect Dolphin's folder so RomMArcade can set Dolphin up and sync saves.",
        primaryLabel: 'Connect Dolphin saves',
        secondaryLabel: 'Not now',
      },
      global: { stubs: { Dialog: DialogStub } },
    })
    expect(wrapper.text()).toContain("Connect Dolphin's files")
    expect(wrapper.text()).toContain("Connect Dolphin's folder")
    const action = wrapper.findAll('button').find((button) => button.text() === 'Connect Dolphin saves')
    expect(action).toBeTruthy()
    await action!.trigger('click')
    expect(wrapper.emitted('primary')).toHaveLength(1)
    const dismiss = wrapper.findAll('button').find((button) => button.text() === 'Not now')
    await dismiss!.trigger('click')
    expect(wrapper.emitted('secondary')).toHaveLength(1)
  })

  it('shows the picker label and disables both buttons while busy', () => {
    const wrapper = mount(EmulatorFilesDialog, {
      props: {
        visible: true,
        title: "Connect Dolphin's files",
        message: '…',
        primaryLabel: 'Connect Dolphin saves',
        busyLabel: 'Waiting for picker…',
        secondaryLabel: 'Not now',
        busy: true,
      },
      global: { stubs: { Dialog: DialogStub } },
    })
    expect(wrapper.findAll('button').every((button) => button.attributes('disabled') !== undefined)).toBe(true)
    expect(wrapper.text()).toContain('Waiting for picker…')
  })
})
