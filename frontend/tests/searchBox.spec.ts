import { describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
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
  return Object.assign(mount(SearchBox, { global: { plugins: [router] } }), { router })
}

describe('SearchBox', () => {
  it('opens the modal on click but not on focus', async () => {
    const wrapper = mountBox()
    await wrapper.get('input').trigger('focus')
    expect(wrapper.emitted('open')).toBeUndefined()
    await wrapper.get('input').trigger('click')
    expect(wrapper.emitted('open')).toHaveLength(1)
  })

  it('keeps the filters when the term changes, and starts without any (#192)', async () => {
    const wrapper = mountBox()
    await wrapper.router.push('/?genre=rpg')
    await wrapper.get('input').setValue('zelda')
    await wrapper.get('input').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(wrapper.router.currentRoute.value.fullPath).toBe('/search/zelda')
    await wrapper.router.push('/search/zelda?platform=snes')
    await wrapper.get('input').setValue('mario')
    await wrapper.get('input').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(wrapper.router.currentRoute.value.fullPath).toBe('/search/mario?platform=snes')
  })
})
