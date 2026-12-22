import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { vScrollFade } from '@/lib/scrollFade'

function strip(scrollWidth: number, clientWidth: number) {
  const wrapper = mount({ directives: { scrollFade: vScrollFade }, template: '<div v-scroll-fade><b /></div>' })
  const el = wrapper.element as HTMLElement
  Object.defineProperty(el, 'scrollWidth', { value: scrollWidth })
  Object.defineProperty(el, 'clientWidth', { value: clientWidth })
  el.dispatchEvent(new Event('scroll'))
  return { wrapper, el }
}

function wheel(el: HTMLElement, deltaY: number): boolean {
  const event = new WheelEvent('wheel', { deltaY, cancelable: true })
  el.dispatchEvent(event)
  return event.defaultPrevented
}

describe('scroll fade', () => {
  it('leaves a strip that fits alone', () => {
    const { el } = strip(200, 200)
    expect(el.className).toBe('')
    expect(wheel(el, 40)).toBe(false)
  })

  it('fades only the edge with more behind it', () => {
    const { el } = strip(500, 200)
    expect([...el.classList]).toEqual(['fade-end'])
    el.scrollLeft = 100
    el.dispatchEvent(new Event('scroll'))
    expect([...el.classList].sort()).toEqual(['fade-end', 'fade-start'])
    el.scrollLeft = 300
    el.dispatchEvent(new Event('scroll'))
    expect([...el.classList]).toEqual(['fade-start'])
  })

  it('brings the chosen tab into view, clear of the fade', async () => {
    const wrapper = mount({
      directives: { scrollFade: vScrollFade },
      props: ['on'],
      template: '<div v-scroll-fade><b :class="{ active: on === 1 }" /><b :class="{ active: on === 2 }" /></div>',
    }, { props: { on: 1 } })
    const el = wrapper.element as HTMLElement
    el.getBoundingClientRect = () => ({ left: 0, right: 200 }) as DOMRect
    // Long enough that the browser does not clamp the scroll short of it.
    Object.defineProperty(el, 'scrollWidth', { value: 600 })
    Object.defineProperty(el, 'clientWidth', { value: 200 })
    const second = el.children[1] as HTMLElement
    second.getBoundingClientRect = () => ({ left: 260, right: 320 }) as DOMRect
    await wrapper.setProps({ on: 2 })
    expect(el.scrollLeft).toBe(164)
  })

  it('turns the wheel sideways, and gives it back to the page at the end', () => {
    const { el } = strip(500, 200)
    expect(wheel(el, 120)).toBe(true)
    expect(el.scrollLeft).toBe(120)
    el.scrollLeft = 300
    expect(wheel(el, 120)).toBe(false)
  })
})
