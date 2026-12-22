/**
 * The Overview's screenshots: scraped and the player's own in one grid, opening
 * in the same gallery the Media tab uses, and nothing at all without any.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { mount } from '@vue/test-utils'

const media = ref<unknown>(null)
vi.mock('@/api/client', () => ({ api: { romMedia: vi.fn() } }))
vi.mock('@tanstack/vue-query', () => ({ useQuery: () => ({ data: media }) }))

import GameScreenshots from '@/components/game/GameScreenshots.vue'

function screenshots(scraped: number, user = 0) {
  return {
    media: {
      screenshots: {
        scraped: Array.from({ length: scraped }, (_, n) => ({ path: `s${n}.png`, url: `/s${n}.png` })),
        user: Array.from({ length: user }, (_, n) => ({ id: n + 1, file_name: `u${n}.png`, size: 1, url: `/u${n}.png` })),
        files: [],
      },
    },
  }
}

function mountBlock() {
  return mount(GameScreenshots, {
    props: { rom: { id: 7, name: 'Crazy Taxi' } as never },
    global: {
      stubs: {
        RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' },
        Dialog: { props: ['visible'], template: '<div v-if="visible" class="dialog-stub"><slot /></div>' },
      },
    },
  })
}

describe('GameScreenshots', () => {
  beforeEach(() => { media.value = null })

  it('draws nothing while loading or when the game has no screenshots', () => {
    expect(mountBlock().find('section').exists()).toBe(false)
    media.value = screenshots(0)
    expect(mountBlock().find('section').exists()).toBe(false)
  })

  it('shows scraped and own screenshots and opens the one that was pressed', async () => {
    media.value = screenshots(2, 1)
    const wrapper = mountBlock()
    const tiles = wrapper.findAll('.shots-open')
    expect(tiles.map((tile) => tile.get('img').attributes('src'))).toEqual(['/s0.png', '/s1.png', '/u0.png'])
    expect(wrapper.find('.shots-head a').exists()).toBe(false)
    await tiles[2]!.trigger('click')
    expect(wrapper.get('.shot-gallery-image').attributes('src')).toBe('/u0.png')
    expect(wrapper.get('.shot-gallery-count').text()).toBe('3 / 3')
    // Deleting stays in the Media tab.
    expect(wrapper.find('.shot-gallery-bar .btn.danger').exists()).toBe(false)
  })

  it('stops at eight and links to the rest in the Media tab', () => {
    media.value = screenshots(11)
    const wrapper = mountBlock()
    expect(wrapper.findAll('.shots-open')).toHaveLength(8)
    expect(wrapper.get('.shots-head a').attributes('href')).toBe('/game/7/media/screenshots')
    expect(wrapper.get('.shots-head a').text()).toBe('Show all 11')
  })

  it('leaves out a screenshot that does not load', async () => {
    media.value = screenshots(2)
    const wrapper = mountBlock()
    await wrapper.findAll('img')[0]!.trigger('error')
    expect(wrapper.findAll('img').map((img) => img.attributes('src'))).toEqual(['/s1.png'])
  })
})
