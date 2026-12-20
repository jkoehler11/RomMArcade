import { afterEach, describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import PinDialog from '@/components/settings/PinDialog.vue'

afterEach(() => { document.body.innerHTML = '' })

describe('PIN sheet with a keyboard', () => {
  it('takes digits and Enter as soon as it opens', async () => {
    const wrapper = mount(PinDialog, {
      attachTo: document.body,
      props: { visible: false, title: 'Leave Big Picture' },
      global: { plugins: [PrimeVue], stubs: { transition: false } },
    })
    await wrapper.setProps({ visible: true })
    await flushPromises()
    await new Promise((done) => setTimeout(done, 50))
    const type = (key: string) => document.activeElement!
      .dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }))
    expect(document.activeElement?.className).toBe('pin-sheet')
    for (const key of ['4', '8', '2', '1']) type(key)
    await flushPromises()
    expect(document.querySelectorAll('.pin-dot.on')).toHaveLength(4)
    type('Enter')
    expect(wrapper.emitted('submit')).toEqual([['4821']])
    wrapper.unmount()
  })
})
