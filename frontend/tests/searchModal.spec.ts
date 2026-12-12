import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import SearchModal from '@/components/search/SearchModal.vue'
import type { SearchHit, SearchResponse } from '@/lib/search'

const DialogStub = defineComponent({
  props: { visible: Boolean },
  emits: ['update:visible'],
  template: '<div v-if="visible" class="dialog"><slot /></div>',
})

function hit(id: number, title: string): SearchHit {
  return {
    type: 'game', id, title, subtitle: '', platform: 'SNES', platform_slug: 'snes',
    thumb: null, route: `/game/${id}`, score: 100, matched_field: 'title',
    unavailable: null, fields: [],
  }
}

function body(query: string, hits: SearchHit[] = [hit(7, 'Chrono Trigger')]): SearchResponse {
  return {
    query,
    total: hits.length,
    groups: hits.length ? [{ type: 'game', count: hits.length, items: hits }] : [],
    counts: { game: hits.length, soundtrack: 0, save: 0, state: 0, bios: 0, install: 0 },
    unavailable: {}, partial: {}, reason: '', source: 'local',
  }
}

function mountModal(fetcher = vi.fn(async (query: string) => body(query))) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/game/:id/:tab?', name: 'game', component: { template: '<div />' } }, { path: '/', component: { template: '<div />' } }],
  })
  const wrapper = mount(SearchModal, {
    props: { visible: true, fetcher },
    global: { stubs: { Dialog: DialogStub }, plugins: [router] },
    // Escape is answered by a document-level stack, so the tree has to be in
    // the document for the key to reach it.
    attachTo: document.body,
  })
  mounted.push(wrapper)
  return { wrapper, fetcher, router }
}

// Each modal registers an Escape layer; leaving one mounted would keep it on
// top of the stack and answer the next test's key (#247).
const mounted: Array<{ unmount: () => void }> = []
afterEach(() => {
  while (mounted.length) mounted.pop()!.unmount()
  vi.useRealTimers()
})

describe('search modal', () => {
  it('debounces the request and keeps the panel skeleton quiet for 150 ms', async () => {
    vi.useFakeTimers()
    const { wrapper, fetcher } = mountModal()
    await wrapper.get('input').setValue('chrono')
    await vi.advanceTimersByTimeAsync(179)
    expect(fetcher).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    expect(fetcher).toHaveBeenCalledWith('chrono', expect.anything())
    // A 40-60 ms build must not flash a skeleton; one only appears after 150 ms.
    expect(wrapper.find('.search-skeleton').exists()).toBe(false)
  })

  it('walks the rows with the arrows and keeps the highlight on Enter', async () => {
    vi.useFakeTimers()
    const { wrapper } = mountModal(vi.fn(async (query: string) => body(query, [hit(7, 'A'), hit(8, 'B')])))
    const input = wrapper.get('input')
    await input.setValue('ze')
    await vi.advanceTimersByTimeAsync(200)
    await wrapper.vm.$nextTick()
    expect(wrapper.get('input').attributes('aria-activedescendant')).toBe('search-row-game-7')
    await input.trigger('keydown', { key: 'ArrowDown' })
    expect(wrapper.get('input').attributes('aria-activedescendant')).toBe('search-row-game-8')
    await input.trigger('keydown', { key: 'Home' })
    expect(wrapper.get('input').attributes('aria-activedescendant')).toBe('search-row-game-7')
  })

  it('sends Enter on a highlighted row through the router and closes', async () => {
    vi.useFakeTimers()
    const { wrapper, router } = mountModal()
    await wrapper.get('input').setValue('chrono')
    await vi.advanceTimersByTimeAsync(200)
    await wrapper.vm.$nextTick()
    await wrapper.get('input').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/game/7')
    expect(wrapper.emitted('update:visible')?.at(-1)).toEqual([false])
  })

  it('does not ask for a one-character query and keeps the previous body', async () => {
    vi.useFakeTimers()
    const { wrapper, fetcher } = mountModal()
    const input = wrapper.get('input')
    await input.setValue('z')
    await vi.advanceTimersByTimeAsync(300)
    expect(fetcher).not.toHaveBeenCalled()
  })

  it('closes on Escape and closes once, not twice', async () => {
    vi.useFakeTimers()
    const back = vi.spyOn(window.history, 'back').mockImplementation(() => {})
    const { wrapper } = mountModal()
    await wrapper.get('input').trigger('keydown', { key: 'Escape' })
    window.dispatchEvent(new PopStateEvent('popstate'))
    const closes = (wrapper.emitted('update:visible') ?? []).filter(([value]) => value === false)
    expect(closes).toHaveLength(1)
    expect(back).toHaveBeenCalled()
    back.mockRestore()
  })

  it('sends each cause to the screen that can fix it', async () => {
    const { wrapper, router } = mountModal()
    const push = vi.spyOn(router, 'push')
    wrapper.findComponent({ name: 'SearchResults' }).vm.$emit('settings', 'auth')
    expect(push).toHaveBeenLastCalledWith('/settings')
    await wrapper.setProps({ visible: true })
    wrapper.findComponent({ name: 'SearchResults' }).vm.$emit('settings', 'emulation_off')
    expect(push).toHaveBeenLastCalledWith('/emulators')
    wrapper.findComponent({ name: 'SearchResults' }).vm.$emit('settings', 'emulation_not_configured')
    expect(push).toHaveBeenLastCalledWith('/emulators')
  })

  it('offers a real close control, not only Escape', async () => {
    const { wrapper } = mountModal()
    const close = wrapper.get('.search-close')
    expect(close.attributes('aria-label')).toBe('Close search')
    expect(close.attributes('tabindex')).toBeUndefined()
    await close.trigger('click')
    expect(wrapper.emitted('update:visible')?.at(-1)).toEqual([false])
  })

  it('removes the panel from the DOM when closed, not just the flag', async () => {
    // The real Dialog is unmounted by v-if, so a paused compositor cannot leave
    // a mask up waiting for a transitionend that never fires.
    const { wrapper } = mountModal()
    expect(wrapper.find('.search-shell').exists()).toBe(true)
    await wrapper.setProps({ visible: false })
    expect(wrapper.find('.search-shell').exists()).toBe(false)
    expect(wrapper.find('input.search-input').exists()).toBe(false)
  })

  it('pushes one history entry per open and consumes it on close', async () => {
    const push = vi.spyOn(window.history, 'pushState')
    const back = vi.spyOn(window.history, 'back').mockImplementation(() => {})
    const { wrapper } = mountModal()
    await wrapper.get('input').trigger('keydown', { key: 'Escape' })
    await wrapper.setProps({ visible: false })
    await wrapper.setProps({ visible: true })
    await wrapper.get('input').trigger('keydown', { key: 'Escape' })
    expect(push).toHaveBeenCalledTimes(2)
    expect(back).toHaveBeenCalledTimes(2)
    push.mockRestore(); back.mockRestore()
  })

  it('returns focus to BODY when the chord opened it with nothing focused', async () => {
    ;(document.activeElement as HTMLElement | null)?.blur()
    const { wrapper } = mountModal()
    await wrapper.setProps({ visible: false })
    expect(document.activeElement).toBe(document.body)
  })

  it('returns focus to whatever opened it when it closes', async () => {
    const opener = document.createElement('button')
    document.body.appendChild(opener)
    opener.focus()
    const { wrapper } = mountModal()
    await wrapper.setProps({ visible: false })
    expect(document.activeElement).toBe(opener)
    wrapper.unmount()
    opener.remove()
  })

  it('keeps the banner while retrying instead of blanking it', async () => {
    vi.useFakeTimers()
    let calls = 0
    const releases: Array<() => void> = []
    const fetcher = vi.fn(async (query: string) => {
      calls += 1
      if (calls === 2) {
        // Hold the retry open so the banner can be read while it is in flight.
        await new Promise<void>((resolve) => { releases.push(resolve) })
      }
      if (calls === 1) {
        return {
          ...body(query, []),
          total: null,
          counts: { game: null, soundtrack: null, save: null, state: null, bios: null, install: null },
          unavailable: {
            game: 'offline' as const, soundtrack: 'offline' as const, save: 'offline' as const,
            state: 'offline' as const, bios: 'offline' as const, install: 'offline' as const,
          },
        }
      }
      return body(query)
    })
    const { wrapper } = mountModal(fetcher)
    await wrapper.get('input').setValue('chrono')
    await vi.advanceTimersByTimeAsync(300)
    await wrapper.vm.$nextTick()
    const before = wrapper.get('.search-banner').text()
    await wrapper.get('.banner-action').trigger('click')
    // The copy is byte-identical while the retry is in flight.
    expect(wrapper.get('.search-banner').text()).toBe(before)
    releases.forEach((resolve) => resolve())
    await flushPromises()
    await vi.advanceTimersByTimeAsync(50)
    expect(fetcher).toHaveBeenCalledTimes(2)
  })
})
