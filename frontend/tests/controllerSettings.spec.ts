/**
 * Settings -> Controllers: what hardware the machine sees, which profile its
 * buttons use, the Start-to-exit switch and the action-to-input table.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { ref } from 'vue'
import type { ControllerStatus } from '@/api/types'

const state = vi.hoisted(() => ({
  info: null as unknown as { value: ControllerStatus | null },
  saved: [] as unknown[],
  toast: [] as string[],
}))

const XBOX: ControllerStatus = {
  profile: 'xbox',
  profile_label: 'Xbox controller',
  override: 'auto',
  controllers: [
    {
      name: 'Microsoft X-Box 360 pad',
      kind: 'xbox',
      kind_label: 'Xbox controller',
      path: '/dev/input/event11',
      source: 'linux',
      vendor: '045e',
      product: '028e',
      capabilities: ['hat', 'face buttons', 'start'],
    },
  ],
  labels: { move: 'D-pad', accept: 'A', back: 'B', prev: 'LB', next: 'RB', start: 'Start' },
  mappings: [
    { action: 'Move', input: 'D-pad' },
    { action: 'Play or select', input: 'A' },
    { action: 'Back', input: 'B' },
    { action: 'Exit game or leave', input: 'Start' },
  ],
  profiles: [
    { id: 'auto', label: 'Detect automatically' },
    { id: 'xbox', label: 'Xbox controller' },
    { id: 'playstation', label: 'PlayStation controller' },
    { id: 'nintendo', label: 'Nintendo Switch controller' },
    { id: 'arcade', label: 'Arcade joystick' },
    { id: 'keyboard', label: 'Keyboard' },
  ],
  start_exits_game: true,
}

function arcadeInfo(): ControllerStatus {
  return {
    ...XBOX,
    profile: 'arcade',
    profile_label: 'Arcade joystick',
    override: 'arcade',
    controllers: [{ ...XBOX.controllers[0]!, name: 'USB Arcade Joystick', kind: 'arcade', kind_label: 'Arcade joystick' }],
    labels: { move: 'Stick', accept: 'Button 1', back: 'Button 2', start: 'Start' },
    mappings: [
      { action: 'Move', input: 'Stick' },
      { action: 'Play or select', input: 'Button 1' },
      { action: 'Back', input: 'Button 2' },
      { action: 'Exit game or leave', input: 'Start' },
    ],
  }
}

vi.mock('@/api/client', () => ({
  api: {
    controllers: async () => state.info.value,
    saveConfig: async (body: unknown) => {
      state.saved.push(body)
      return { config: body, status: {} }
    },
  },
}))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: ref({ controller: null }),
    config: ref({}),
    refreshConfig: async () => {},
  }),
}))
vi.mock('@/composables/useToasts', () => ({
  useToasts: () => ({ toast: (message: string) => { state.toast.push(message) } }),
}))

import ControllerSettings from '@/components/settings/ControllerSettings.vue'

const SelectStub = {
  name: 'Select',
  props: ['modelValue', 'options', 'disabled'],
  emits: ['update:modelValue'],
  template: '<select class="select-stub"><option v-for="option in options" :key="option.id">{{ option.label }}</option></select>',
}
const ToggleSwitchStub = {
  name: 'ToggleSwitch',
  props: ['modelValue', 'disabled'],
  emits: ['update:modelValue'],
  template: '<button class="toggle-stub" type="button" />',
}
const RouterLink = { props: ['to'], template: '<a :href="to"><slot /></a>' }
const AppIcon = { template: '<span />' }

function mountView() {
  return mount(ControllerSettings, {
    global: {
      stubs: { Select: SelectStub, ToggleSwitch: ToggleSwitchStub, RouterLink, AppIcon },
    },
  })
}

beforeEach(() => {
  state.info = ref<ControllerStatus | null>(structuredClone(XBOX))
  state.saved = []
  state.toast = []
})

describe('Settings -> Controllers', () => {
  it('lists the detected hardware and the input beside every action', async () => {
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('Microsoft X-Box 360 pad')
    expect(wrapper.text()).toContain('/dev/input/event11')
    expect(wrapper.text()).toContain('Xbox controller')
    expect(wrapper.text()).toContain('Connected')
    const rows = wrapper.findAll('.mapping-row').map((row) => ({
      action: row.get('.mapping-action').text(),
      input: row.get('.keycap').text(),
    }))
    expect(rows).toContainEqual({ action: 'Play or select', input: 'A' })
    expect(rows).toContainEqual({ action: 'Exit game or leave', input: 'Start' })
    // The keycap is next to its action, not a bare legend elsewhere.
    expect(wrapper.findAll('.mapping-row .keycap').map((key) => key.text())).toEqual(['D-pad', 'A', 'B', 'Start'])
  })

  it('saves an arcade layout and redraws with its labels', async () => {
    const wrapper = mountView()
    await flushPromises()
    state.info = ref(arcadeInfo())
    await wrapper.findComponent({ name: 'Select' }).vm.$emit('update:modelValue', 'arcade')
    await flushPromises()
    expect(state.saved).toContainEqual({ controller: { profile: 'arcade' } })
    expect(wrapper.text()).toContain('USB Arcade Joystick')
    expect(wrapper.text()).toContain('Arcade joystick')
    expect(wrapper.findAll('.mapping-row .keycap').map((key) => key.text())).toEqual(['Stick', 'Button 1', 'Button 2', 'Start'])
  })

  it('turns Start-to-exit off without touching the profile', async () => {
    const wrapper = mountView()
    await flushPromises()
    await wrapper.findComponent({ name: 'ToggleSwitch' }).vm.$emit('update:modelValue', false)
    await flushPromises()
    expect(state.saved).toContainEqual({ controller: { start_exits_game: false } })
    expect(state.toast).toContain('Start is left to the emulator')
  })

  it('says the keyboard is in use when no controller is attached', async () => {
    state.info = ref({
      ...XBOX,
      profile: 'keyboard',
      profile_label: 'Keyboard',
      controllers: [],
      labels: { move: 'Arrows', accept: 'Enter', back: 'Esc', prev: '[', next: ']', start: '1' },
      mappings: [],
    })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('No controller detected')
    expect(wrapper.text()).toContain('Keyboard')
    expect(wrapper.findAll('.mapping-row .keycap').map((key) => key.text())).toEqual(['Arrows', 'Enter', 'Hold Enter', 'Esc', '[', ']', '1'])
  })
})
