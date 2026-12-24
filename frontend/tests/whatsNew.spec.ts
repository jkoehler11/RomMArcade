/**
 * #311: one modal, on the first launch after an upgrade, that says the layout
 * changed.  Four rows, and three of them are about not appearing.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ status: state.status, fatal: ref(''), config: ref({}) }),
}))

import WhatsNewModal from '@/components/layout/WhatsNewModal.vue'

const DialogStub = {
  name: 'Dialog',
  inheritAttrs: false,
  props: ['visible', 'header', 'modal'],
  emits: ['update:visible', 'after-hide'],
  template: '<div v-if="visible" class="whats-new"><h2>{{ header }}</h2><slot /><slot name="footer" /></div>',
}

function mountModal(dismissed = false, ready = true) {
  return mount(WhatsNewModal, {
    props: { dismissed, ready },
    global: { stubs: { Dialog: DialogStub } },
  })
}

beforeEach(() => {
  state.status = ref({ version: '0.20.6', previous_version: '0.20.5', lock: { enabled: false } })
})

describe('what’s-new modal', () => {
  it('appears once on the launch that crossed a version', () => {
    const wrapper = mountModal()
    expect(wrapper.text()).toContain("What's new in 0.20.6")
    expect(wrapper.text()).toContain('A new layout')
  })

  it('says nothing on a fresh install', () => {
    // Nothing changed for a machine that never saw the old layout.
    state.status = ref({ version: '0.20.6', previous_version: '', lock: { enabled: false } })
    const wrapper = mountModal()
    expect(wrapper.find('.whats-new').exists()).toBe(false)
  })

  it('says nothing on the second launch of the same version', () => {
    state.status = ref({ version: '0.20.6', previous_version: '0.20.6', lock: { enabled: false } })
    expect(mountModal().find('.whats-new').exists()).toBe(false)
  })

  it('filters its bullets by whether Big Picture is on', () => {
    // Telling someone about a mode they never turned on, with a PIN they do not
    // have, is two-thirds noise on a three-line card.
    const off = mountModal()
    expect(off.text()).not.toContain('Big Picture')
    expect(off.findAll('li')).toHaveLength(1)

    state.status = ref({ version: '0.20.6', previous_version: '0.20.5', lock: { enabled: true } })
    const on = mountModal()
    expect(on.text()).toContain('Kiosk mode is now Big Picture')
    expect(on.text()).toContain('asks for your PIN again')
    expect(on.findAll('li')).toHaveLength(3)
  })

  it('draws nothing when the release has nothing to say', () => {
    // #325: 0.20.7 is a suppressed card, a fixture and a migration fix.  A home
    // already at 0.20.6 must not be told the 0.20.6 story again.
    state.status = ref({ version: '0.20.7', previous_version: '0.20.6', lock: { enabled: false } })
    expect(mountModal().find('.whats-new').exists()).toBe(false)
  })

  it('waits until the shell has a page to show it over', async () => {
    const wrapper = mountModal(false, false)
    expect(wrapper.find('.whats-new').exists()).toBe(false)
    expect(wrapper.emitted('showing')).toEqual([[false]])
    await wrapper.setProps({ ready: true })
    expect(wrapper.find('.whats-new').exists()).toBe(true)
    expect(wrapper.emitted('showing')).toEqual([[false], [true]])
    // Waiting is not reading.
    expect(wrapper.emitted('update:dismissed')).toBeUndefined()
  })

  it('counts the X and Escape as read', async () => {
    const wrapper = mountModal()
    wrapper.getComponent(DialogStub).vm.$emit('update:visible', false)
    expect(wrapper.emitted('update:dismissed')?.[0]).toEqual([true])
  })

  it('dismisses on one action and links the notes it names', async () => {
    const wrapper = mountModal()
    // Read the link before dismissing: the click closes the card, which is
    // what "dismissible in one action" means.
    expect(wrapper.get('a').attributes('href')).toContain('/releases/tag/v0.20.6')
    await wrapper.get('button').trigger('click')
    expect(wrapper.emitted('update:dismissed')?.[0]).toEqual([true])
  })
})
