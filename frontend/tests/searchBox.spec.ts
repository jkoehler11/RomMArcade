import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import SearchBox from '@/components/layout/SearchBox.vue'

function mountBox() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', name: 'library', component: { template: '<div />' } },
      { path: '/search/:query(.*)', name: 'search', component: { template: '<div />' } },
    ],
  })
  return mount(SearchBox, { global: { plugins: [router] } })
}

describe('SearchBox', () => {
  it('opens the modal on click but not on focus', async () => {
    const wrapper = mountBox()
    await wrapper.get('input').trigger('focus')
    expect(wrapper.emitted('open')).toBeUndefined()
    await wrapper.get('input').trigger('click')
    expect(wrapper.emitted('open')).toHaveLength(1)
  })
})
