/**
 * #311: one card, on the first launch after an upgrade, that says the layout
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

import WhatsNewCard from '@/components/layout/WhatsNewCard.vue'

function mountCard(dismissed = false) {
  return mount(WhatsNewCard, {
    props: { dismissed },
    global: { stubs: { AppIcon: true } },
  })
}

beforeEach(() => {
  state.status = ref({ version: '0.20.6', previous_version: '0.20.5', lock: { enabled: false } })
})

describe('what’s-new card', () => {
  it('appears once on the launch that crossed a version', () => {
    const wrapper = mountCard()
    expect(wrapper.text()).toContain("What's new in 0.20.6")
    expect(wrapper.text()).toContain('A new layout')
  })

  it('says nothing on a fresh install', () => {
    // Nothing changed for a machine that never saw the old layout.
    state.status = ref({ version: '0.20.6', previous_version: '', lock: { enabled: false } })
    const wrapper = mountCard()
    expect(wrapper.find('.whats-new').exists()).toBe(false)
  })

  it('says nothing on the second launch of the same version', () => {
    state.status = ref({ version: '0.20.6', previous_version: '0.20.6', lock: { enabled: false } })
    expect(mountCard().find('.whats-new').exists()).toBe(false)
  })

  it('filters its bullets by whether Big Picture is on', () => {
    // Telling someone about a mode they never turned on, with a PIN they do not
    // have, is two-thirds noise on a three-line card.
    const off = mountCard()
    expect(off.text()).not.toContain('Big Picture')
    expect(off.findAll('li')).toHaveLength(1)

    state.status = ref({ version: '0.20.6', previous_version: '0.20.5', lock: { enabled: true } })
    const on = mountCard()
    expect(on.text()).toContain('Kiosk mode is now Big Picture')
    expect(on.text()).toContain('asks for your PIN again')
    expect(on.findAll('li')).toHaveLength(3)
  })

  it('draws nothing when the release has nothing to say', () => {
    // #325: 0.20.7 is a suppressed card, a fixture and a migration fix.  A home
    // already at 0.20.6 must not be told the 0.20.6 story again.
    state.status = ref({ version: '0.20.7', previous_version: '0.20.6', lock: { enabled: false } })
    expect(mountCard().find('.whats-new').exists()).toBe(false)
  })

  it('keeps the quiet tier: no accent, no primary button', () => {
    // ux: on a not-connected home this card shares the page with the zero
    // state's `Server settings`, and a changelog must not out-shout it.
    const wrapper = mountCard()
    expect(wrapper.find('button.primary').exists()).toBe(false)
    expect(wrapper.get('button').classes()).not.toContain('primary')
  })

  it('dismisses on one action and links the notes it names', async () => {
    const wrapper = mountCard()
    // Read the link before dismissing: the click closes the card, which is
    // what "dismissible in one action" means.
    expect(wrapper.get('a').attributes('href')).toContain('/releases/tag/v0.20.6')
    await wrapper.get('button').trigger('click')
    expect(wrapper.emitted('update:dismissed')?.[0]).toEqual([true])
  })
})
