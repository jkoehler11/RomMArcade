import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import AppShell from '@/components/layout/AppShell.vue'
import { useStatusStore } from '@/composables/useStatus'

const NAV = [
  { key: 'library', label: 'Library', to: '/' },
  { key: 'platforms', label: 'Platforms', to: '/platforms' },
  { key: 'installed', label: 'Installed', to: '/installed' },
  { key: 'collections', label: 'Collections', to: '/collections' },
  { key: 'jukebox', label: 'Jukebox', to: '/jukebox' },
  { key: 'emulators', label: 'Emulators', to: '/emulators' },
]

function makeRouter() {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', name: 'library', component: { template: '<div />' } },
      { path: '/platforms', name: 'platforms', component: { template: '<div />' } },
      { path: '/installed', name: 'installed', component: { template: '<div />' } },
      { path: '/collections', name: 'collections', component: { template: '<div />' } },
      { path: '/jukebox', name: 'jukebox', component: { template: '<div />' } },
      { path: '/emulators', name: 'emulators', component: { template: '<div />' } },
    ],
  })
}

function setWide(wide: boolean) {
  vi.spyOn(window, 'matchMedia').mockImplementation((query: string) => ({
    matches: wide,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }) as unknown as MediaQueryList)
}

function mountShell(props: Record<string, unknown> = {}) {
  const router = makeRouter()
  const wrapper = mount(AppShell, {
    props: { items: NAV, active: 'library', ...props },
    global: { plugins: [router] },
    attachTo: document.body,
  })
  return { wrapper, router }
}

describe('AppShell', () => {
  beforeEach(() => {
    document.body.className = ''
    const status = useStatusStore()
    status.status.value = { server: { configured: true, reachable: true, name: 'Mock RomM' } } as never
  })

  it('carries the six destinations that already exist, and only those', () => {
    const { wrapper, router } = mountShell()
    const links = wrapper.findAll('.side-nav a')
    expect(links).toHaveLength(6)
    const paths = links.map((link) => link.attributes('href'))
    expect(paths).toEqual(NAV.map((item) => item.to))
    // Every destination is a route this app already had: a redesign cannot add
    // a seventh page or a second router by editing this list.
    for (const item of NAV) {
      expect(router.resolve(item.to).matched.length, item.to).toBeGreaterThan(0)
    }
  })

  it('renders nothing at all on a cabinet', () => {
    const { wrapper } = mountShell({ kiosk: true })
    expect(wrapper.find('.shell').exists()).toBe(false)
    expect(wrapper.find('.side-nav').exists()).toBe(false)
    expect(wrapper.find('.topbar').exists()).toBe(false)
  })

  it('reports the connection the page is rendering, not a second opinion', async () => {
    const status = useStatusStore()
    const { wrapper } = mountShell()
    expect(wrapper.get('.side-status').text()).toContain('Connected')
    status.status.value = {
      server: { configured: true, reachable: false, error: 'The RomM server did not answer.' },
    } as never
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.side-status').text()).toContain('Not connected')
    expect(wrapper.get('.side-status').attributes('title')).toContain('did not answer')
  })

  it('opens as a drawer below 700 px and closes on its own control', async () => {
    setWide(false)
    const { wrapper } = mountShell()
    await wrapper.get('.menu-btn').trigger('click')
    expect(wrapper.get('.sidebar').classes()).toContain('open')
    expect(document.body.classList.contains('drawer-open')).toBe(true)
    await wrapper.get('.drawer-close').trigger('click')
    expect(wrapper.get('.sidebar').classes()).not.toContain('open')
    expect(document.body.classList.contains('drawer-open')).toBe(false)
  })

  it('closes on Escape and on a scrim click', async () => {
    setWide(false)
    const { wrapper } = mountShell()
    await wrapper.get('.menu-btn').trigger('click')
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.sidebar').classes()).not.toContain('open')

    await wrapper.get('.menu-btn').trigger('click')
    await wrapper.get('.scrim').trigger('click')
    expect(wrapper.get('.sidebar').classes()).not.toContain('open')
  })

  it('closes when the route changes, so it cannot outlive its own navigation', async () => {
    setWide(false)
    const { wrapper, router } = mountShell()
    await wrapper.get('.menu-btn').trigger('click')
    expect(wrapper.get('.sidebar').classes()).toContain('open')
    await router.push('/jukebox')
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.sidebar').classes()).not.toContain('open')
    expect(document.body.classList.contains('drawer-open')).toBe(false)
  })
})
