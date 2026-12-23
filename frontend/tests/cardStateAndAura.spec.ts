/**
 * Card status on the cover (installed / installing with progress) and the
 * blurred cover aura behind the home and game heroes.  Both are visual state
 * that has to read from data, not from hover or focus.
 */
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import type { Rom, RomDetail } from '@/api/types'

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn(async () => {}) }),
  useRoute: () => ({ params: {} }),
}))
vi.mock('@/composables/useRomActions', () => ({
  useRomActions: () => ({ isBusy: () => false, playRom: vi.fn(), installRom: vi.fn() }),
}))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ emulationReady: { value: true }, server: { value: { url: 'http://romm.local' } } }),
}))

import GameCard from '@/components/rom/GameCard.vue'
import GameHero from '@/components/game/GameHero.vue'
import HeroBanner from '@/components/rom/HeroBanner.vue'

function rom(over: Record<string, unknown> = {}): Rom {
  return {
    id: 116,
    name: 'ActRaiser',
    platform_name: 'Super Nintendo Entertainment System',
    platform_fs_slug: 'snes',
    cover: true,
    mapping: { enabled: true, path: '/roms/snes', launcher: 'retroarch' },
    ...over,
  } as Rom
}

describe('GameCard status badges', () => {
  it('marks an installed game on the cover', () => {
    const wrapper = mount(GameCard, {
      props: { rom: rom({ installed: { rom_id: 116, name: 'ActRaiser' } }) },
      global: { stubs: { PlayControl: true } },
    })
    expect(wrapper.get('.card-badge').text()).toContain('Installed')
    expect(wrapper.find('.card-progress').exists()).toBe(false)
  })

  it('shows the install label and a progress bar while a download is in flight', () => {
    const wrapper = mount(GameCard, {
      props: { rom: rom({ install_job: { rom_id: 116, status: 'downloading', progress: 0.42 } }) },
      global: { stubs: { PlayControl: true } },
    })
    expect(wrapper.get('.card-badge.installing').text()).toContain('Installing 42%')
    expect(wrapper.get('.card-progress i').attributes('style')).toContain('width: 42%')
  })

  it('draws neither badge nor bar on a plain library card', () => {
    const wrapper = mount(GameCard, {
      props: { rom: rom() },
      global: { stubs: { PlayControl: true } },
    })
    expect(wrapper.find('.card-badge').exists()).toBe(false)
    expect(wrapper.find('.card-progress').exists()).toBe(false)
  })
})

describe('hero cover aura', () => {
  it('lays the cover art behind the home hero only when the game has a cover', () => {
    const withCover = mount(HeroBanner, {
      props: { rom: rom() },
      global: { stubs: { RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' } } },
    })
    expect(withCover.get('.hero-aura img').attributes('src')).toBe('/api/cover/116?size=large')

    const noCover = mount(HeroBanner, {
      props: { rom: rom({ cover: false }) },
      global: { stubs: { RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' } } },
    })
    expect(noCover.find('.hero-aura').exists()).toBe(false)
  })

  it('lays a game banner over the hero when RomM or a screenshot supplies one', () => {
    const detail = { ...(rom() as RomDetail), hero: '/api/hero/116', hero_source: 'screenshot' }
    const wrapper = mount(GameHero, {
      props: { rom: detail, platformSlug: 'snes' },
      global: { stubs: { GameHeroStats: true, RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' } } },
    })
    expect(wrapper.get('.game-hero').classes()).toContain('has-banner')
    expect(wrapper.get('.hero-aura.hero-banner img').attributes('src')).toBe('/api/hero/116')
  })

  it('falls back to the stock banner when the banner fails to load', async () => {
    const detail = { ...(rom() as RomDetail), hero: '/api/hero/116', hero_source: 'fanart' }
    const wrapper = mount(GameHero, {
      props: { rom: detail, platformSlug: 'snes' },
      global: { stubs: { GameHeroStats: true, RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' } } },
    })
    await wrapper.get('.hero-banner img').trigger('error')
    expect(wrapper.find('.hero-banner').exists()).toBe(false)
    expect(wrapper.get('.game-hero').classes()).not.toContain('has-banner')
    expect(wrapper.get('.stock-light').attributes('src')).toBe('/api/cover/116?size=small')
  })

  it('draws the console in the cover\'s light when a game has no banner', async () => {
    const detail = rom({ platform_slug: 'snes', platform_fs_slug: 'super-nintendo' }) as RomDetail
    const hero = (over: Partial<RomDetail> = {}) => mount(GameHero, {
      props: { rom: { ...detail, ...over } as RomDetail, platformSlug: 'snes' },
      global: { stubs: { GameHeroStats: true, RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' } } },
    })
    const icon = '/api/platform-icon/snes?alt=super-nintendo'

    const withCover = hero()
    expect(withCover.get('.game-hero').classes()).not.toContain('has-banner')
    expect(withCover.get('.stock-light').attributes('src')).toBe('/api/cover/116?size=small')
    expect(withCover.get('.stock-console').attributes('src')).toBe(icon)

    const noCover = hero({ cover: false })
    expect(noCover.get('.stock-light').attributes('src')).toBe(icon)
    expect(noCover.find('.cover-fallback').exists()).toBe(true)
    await noCover.get('.stock-console').trigger('error')
    expect(noCover.find('.stock-console').exists()).toBe(false)

    expect(hero({ hero: '/api/hero/116' }).find('.stock-banner').exists()).toBe(false)
  })
})
