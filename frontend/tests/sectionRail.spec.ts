import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import SectionRail from '@/components/ui/SectionRail.vue'

function mountRail(count: number, allHref = '/all/recent') {
  return mount(SectionRail, {
    props: { title: 'Recently added', count, allHref },
    slots: {
      default: Array.from({ length: count }, (_, index) => `<div class="card">${index}</div>`).join(''),
    },
    global: {
      stubs: {
        RouterLink: { props: ['to'], template: '<a class="see-all" :data-to="to"><slot /></a>' },
      },
    },
  })
}

describe('SectionRail', () => {
  it('clips the track to two rows at the measured column count', () => {
    // Happy DOM does not compute a grid template, so the measured value is one
    // column and the rail keeps exactly two cards. A real browser computes the
    // window's column count and keeps columns × 2.
    const wrapper = mountRail(5)
    const cards = wrapper.findAll('.rail-track > div')
    expect(cards).toHaveLength(5)
    expect(cards.map((card) => Boolean((card.element as HTMLElement).hidden)))
      .toEqual([false, false, true, true, true])
  })

  it('renders See all with the grid icon when it has a destination', () => {
    const wrapper = mountRail(5)
    const link = wrapper.get('.rail-head .see-all')
    expect(link.attributes('data-to')).toBe('/all/recent')
    expect(link.text()).toContain('See all')
    expect(link.find('svg.icon').exists()).toBe(true)
  })

  it('omits See all when there is nowhere to go', () => {
    const wrapper = mountRail(5, '')
    expect(wrapper.find('.rail-head .see-all').exists()).toBe(false)
  })
})
