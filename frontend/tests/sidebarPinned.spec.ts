/**
 * Pinned games: a local sidebar shortcut (the RecompLauncher shape).  These
 * rows pin the store's snapshot shape and that the sidebar section renders
 * the list, marks the current game and unpins from the row.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import type { Rom } from '@/api/types'

const route = vi.hoisted(() => ({ name: 'game', params: { id: '116' } as Record<string, string> }))
vi.mock('vue-router', () => ({
  useRoute: () => route,
  RouterLink: { props: ['to'], template: '<a :href="to" v-bind="$attrs"><slot /></a>' },
}))

import { usePinnedGames } from '@/composables/usePinnedGames'
import SidebarPinned from '@/components/layout/SidebarPinned.vue'

function rom(over: Record<string, unknown> = {}): Rom {
  return {
    id: 116,
    name: 'ActRaiser',
    platform_fs_slug: 'snes',
    platform_name: 'Super Nintendo Entertainment System',
    cover: true,
    ...over,
  } as Rom
}

const pins = usePinnedGames()

beforeEach(() => {
  for (const game of [...pins.pinned.value]) pins.unpin(game.id)
  route.name = 'game'
  route.params.id = '116'
})

describe('pinned games store', () => {
  it('pins a snapshot once, keeps order and unpins by id', async () => {
    expect(pins.toggle(rom())).toBe(true)
    pins.pin(rom())
    expect(pins.pinned.value).toHaveLength(1)
    expect(pins.pinned.value[0]).toMatchObject({
      id: 116,
      name: 'ActRaiser',
      platform_fs_slug: 'snes',
      cover: true,
    })

    pins.pin(rom({ id: 134, name: 'Super Metroid' }))
    expect(pins.pinned.value.map((game) => game.id)).toEqual([116, 134])
    await nextTick()
    expect(JSON.parse(localStorage.getItem('rommarcade.pinned') || '[]')).toHaveLength(2)

    expect(pins.toggle(rom())).toBe(false)
    expect(pins.isPinned(116)).toBe(false)
    expect(pins.pinned.value.map((game) => game.id)).toEqual([134])
  })
})

describe('SidebarPinned', () => {
  it('renders nothing until a game is pinned', () => {
    const wrapper = mount(SidebarPinned)
    expect(wrapper.find('.side-pinned').exists()).toBe(false)
  })

  it('renders the Pinned section with covers, fallbacks and the active game marked', () => {
    pins.pin(rom())
    pins.pin(rom({ id: 134, name: 'Super Metroid', cover: false }))
    const wrapper = mount(SidebarPinned)

    expect(wrapper.get('.side-pinned').attributes('aria-label')).toBe('Pinned games')
    expect(wrapper.get('.side-pinned-title').text().trim()).toBe('Pinned')
    const rows = wrapper.findAll('.side-pin')
    expect(rows).toHaveLength(2)
    expect(wrapper.get('.side-pinned-list').findAll('.side-pin')).toHaveLength(2)
    expect(rows[0]!.text()).toContain('ActRaiser')
    expect(rows[0]!.find('img').attributes('src')).toBe('/api/cover/116?size=small')
    expect(rows[1]!.text()).toContain('Super Metroid')
    expect(rows[1]!.find('img').exists()).toBe(false)
    expect(rows[0]!.classes()).toContain('active')
    expect(rows[0]!.get('a').attributes('aria-current')).toBe('page')
    expect(rows[1]!.classes()).not.toContain('active')
  })

  it('unpins a game from the row button and removes its link', async () => {
    pins.pin(rom())
    pins.pin(rom({ id: 134, name: 'Super Metroid' }))
    const wrapper = mount(SidebarPinned)

    await wrapper.get('button[aria-label="Unpin ActRaiser"]').trigger('click')
    expect(pins.isPinned(116)).toBe(false)
    expect(wrapper.findAll('.side-pin')).toHaveLength(1)
    expect(wrapper.text()).not.toContain('ActRaiser')

    await wrapper.get('button[aria-label="Unpin Super Metroid"]').trigger('click')
    expect(wrapper.find('.side-pinned').exists()).toBe(false)
  })
})
