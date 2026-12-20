import { readFileSync } from 'node:fs'
import path from 'node:path'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import AppShell from '@/components/layout/AppShell.vue'
import { useStatusStore } from '@/composables/useStatus'
import { pageScroll, scrollPageTo } from '@/lib/pageScroll'
import { registerEscape } from '@/composables/useEscapeStack'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'

const NAV = [
  { key: 'home', label: 'Home', to: '/' },
  { key: 'library', label: 'Library', to: '/library' },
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
      { path: '/', name: 'home', component: { template: '<div />' } },
      { path: '/library', name: 'library', component: { template: '<div />' } },
      { path: '/platforms', name: 'platforms', component: { template: '<div />' } },
      { path: '/installed', name: 'installed', component: { template: '<div />' } },
      { path: '/collections', name: 'collections', component: { template: '<div />' } },
      { path: '/jukebox', name: 'jukebox', component: { template: '<div />' } },
      { path: '/emulators', name: 'emulators', component: { template: '<div />' } },
      { path: '/settings/:tab?', name: 'settings', component: { template: '<div />' } },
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
    global: { plugins: [router, [VueQueryPlugin, { queryClient: createQueryClient() }] as unknown as never] },
    attachTo: document.body,
  })
  return { wrapper, router }
}

describe('AppShell', () => {
  beforeEach(() => {
    // Each row states its own width: a `setWide()` spy from the previous test
    // otherwise leaks into the next one and a row asserting wide behaviour
    // reads the narrow branch under --sequence.shuffle (#365).
    vi.restoreAllMocks()
    document.body.className = ''
    // The preview query string is window state too: a row that loaded
    // `?window=preview` must not hand the next row a frameless window (#365).
    window.history.replaceState({}, '', '/')
    localStorage.removeItem('rommarcade.sidebar.collapsed')
    const status = useStatusStore()
    status.status.value = { server: { configured: true, reachable: true, name: 'Mock RomM' } } as never
    status.readWindowPreview()
  })

  it('carries the seven destinations that exist, and only those', () => {
    const { wrapper, router } = mountShell()
    const links = wrapper.findAll('.side-nav a')
    expect(links).toHaveLength(7)
    const paths = links.map((link) => link.attributes('href'))
    expect(paths).toEqual(NAV.map((item) => item.to))
    // Home is the shelf page and Library is the catalog grid (#266); every
    // destination is a route this app has, never a dead link.
    for (const item of NAV) {
      expect(router.resolve(item.to).matched.length, item.to).toBeGreaterThan(0)
    }
  })

  it('pins Settings to the foot of the sidebar and marks it on settings routes', async () => {
    const { wrapper, router } = mountShell()
    const settings = wrapper.get('.side-util a[href="/settings"]')
    expect(settings.text()).toContain('Settings')
    expect(settings.attributes('href')).toBe('/settings')
    expect(settings.classes()).not.toContain('active')

    await router.push('/settings/server')
    await nextTick()
    expect(wrapper.get('.side-util a[href="/settings"]').classes()).toContain('active')
    expect(wrapper.get('.side-util a[href="/settings"]').attributes('aria-current')).toBe('page')
  })

  it('offers Big Picture in the lower left as a plain view, not the locked kiosk', () => {
    const { wrapper } = mountShell()
    const link = wrapper.get('.side-util a.side-bigpicture')
    expect(link.text()).toBe('Big Picture')
    expect(link.attributes('href')).toBe('/bigpicture?free=1')
  })

  it('folds the desktop sidebar to an icon rail and remembers the choice', async () => {
    setWide(true)
    const { wrapper } = mountShell()
    const toggle = () => wrapper.get('.side-util button.side-collapse')
    expect(wrapper.get('.sidebar').classes()).not.toContain('collapsed')
    expect(toggle().attributes('aria-expanded')).toBe('true')
    expect(toggle().attributes('aria-label')).toBe('Collapse navigation')

    await toggle().trigger('click')
    expect(wrapper.get('.sidebar').classes()).toContain('collapsed')
    expect(toggle().attributes('aria-expanded')).toBe('false')
    expect(toggle().attributes('aria-label')).toBe('Expand navigation')
    expect(wrapper.get('.side-nav a[href="/library"]').attributes('title')).toBe('Library')
    expect(localStorage.getItem('rommarcade.sidebar.collapsed')).toBe('true')

    await toggle().trigger('click')
    expect(wrapper.get('.sidebar').classes()).not.toContain('collapsed')
  })

  it('keeps the mobile drawer labelled even when the desktop rail was folded', () => {
    localStorage.setItem('rommarcade.sidebar.collapsed', 'true')
    setWide(false)
    const { wrapper } = mountShell()
    expect(wrapper.get('.sidebar').classes()).not.toContain('collapsed')
    expect(wrapper.get('.side-nav a[href="/library"] .nav-label').text()).toBe('Library')
  })

  it('keeps the rail brand in a frameless window and hosts the controls in the topbar', async () => {
    setWide(true)
    const status = useStatusStore()
    const { wrapper } = mountShell()
    expect(wrapper.find('.brand').exists()).toBe(true)
    status.status.value = {
      server: { configured: true, reachable: true },
      window: { frameless: true },
    } as never
    await wrapper.vm.$nextTick()
    // No standalone strip: the rail owns the brand, the topbar hosts the controls.
    expect(wrapper.find('.titlebar').exists()).toBe(false)
    expect(wrapper.find('.sidebar .brand').exists()).toBe(true)
    expect(wrapper.get('.topbar').classes()).toContain('frameless')
    expect(wrapper.find('.topbar .window-controls').exists()).toBe(true)
  })

  it('hides the window controls while the desktop window is fullscreen', async () => {
    const status = useStatusStore()
    status.status.value = {
      server: { configured: true, reachable: true },
      window: { frameless: true },
    } as never
    const { wrapper } = mountShell()
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.topbar .window-controls').exists()).toBe(true)

    status.setFullscreen(true)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.topbar .window-controls').exists()).toBe(false)
    expect(wrapper.get('.topbar').classes()).toContain('frameless')

    status.setFullscreen(false)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.topbar .window-controls').exists()).toBe(true)
  })

  it('makes the frameless topbar the drag band and double-click maximize', async () => {
    const { api } = await import('@/api/client')
    const call = vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: true })
    const status = useStatusStore()
    status.status.value = {
      server: { configured: true, reachable: true },
      window: { frameless: true, movable: true, controls: true },
    } as never
    const { wrapper } = mountShell()
    await wrapper.get('.topbar').trigger('pointerdown', { button: 0, screenX: 12, screenY: 9 })
    expect(call).toHaveBeenLastCalledWith('drag', { x: 12, y: 9 })
    await wrapper.get('.topbar').trigger('dblclick')
    expect(call).toHaveBeenLastCalledWith('maximize')
  })

  it('draws the topbar chrome for a preview page load, and only then', async () => {
    const status = useStatusStore()
    window.history.replaceState({}, '', '/?window=preview')
    status.readWindowPreview()
    const { wrapper } = mountShell()
    // The shell said frameless:false (a browser), and the preview is the only
    // reason the controls are shown here.
    expect(status.status.value?.window?.frameless ?? false).toBe(false)
    expect(wrapper.find('.titlebar').exists()).toBe(false)
    expect(wrapper.get('.topbar').classes()).toContain('frameless')
    expect(wrapper.find('.topbar .window-controls').exists()).toBe(true)
  })

  it('lets a cabinet outrank the preview', async () => {
    const status = useStatusStore()
    status.status.value = {
      server: { configured: true, reachable: true },
      kiosk: { enabled: true, authorized: false },
    } as never
    window.history.replaceState({}, '', '/?window=preview')
    status.readWindowPreview()
    const { wrapper } = mountShell({ kiosk: true })
    expect(status.windowPreview.value).toBe(false)
    expect(wrapper.find('.topbar').exists()).toBe(false)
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

  it('keeps a shut drawer out of the tab order, not just off-screen', () => {
    setWide(false)
    const { wrapper } = mountShell()
    // `aria-hidden` with focusable children is the markup lying: Shift+Tab
    // from the hamburger reaches the aside, which precedes it in DOM order.
    expect(wrapper.get('.sidebar').attributes('inert')).toBeDefined()
    expect(wrapper.findAll('[aria-hidden="true"] [href]')).toHaveLength(0)
  })

  it('makes the page behind an open drawer inert', async () => {
    setWide(false)
    const { wrapper } = mountShell()
    expect(wrapper.get('.page-scroll').attributes('inert')).toBeUndefined()
    await wrapper.get('.menu-btn').trigger('click')
    expect(wrapper.get('.page-scroll').attributes('inert')).toBeDefined()
    expect(wrapper.get('.sidebar').attributes('inert')).toBeUndefined()
  })

  it('scrolls only the page, and locks it while the drawer is open', async () => {
    setWide(false)
    const { wrapper } = mountShell()
    const view = wrapper.get('.page-scroll').element as HTMLElement
    scrollPageTo(120)
    expect(view.scrollTop).toBe(120)
    expect(pageScroll()).toBe(120)
    await wrapper.get('.menu-btn').trigger('click')
    expect(wrapper.get('.page-scroll').classes()).toContain('locked')
    await wrapper.get('.drawer-close').trigger('click')
    expect(wrapper.get('.page-scroll').classes()).not.toContain('locked')
    expect(pageScroll()).toBe(120)
  })

  it('passes scroll keys from the sidebar and the bar to the page, but not from a field', () => {
    const { wrapper } = mountShell()
    const key = (target: Element, name: string) =>
      target.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true }))
    document.body.append(wrapper.element)
    scrollPageTo(0)
    key(wrapper.get('.side-nav a').element, 'ArrowDown')
    expect(pageScroll()).toBe(40)
    key(document.body, 'ArrowDown')
    expect(pageScroll()).toBe(80)
    const field = document.createElement('input')
    wrapper.get('.topbar').element.append(field)
    key(field, 'ArrowDown')
    expect(pageScroll()).toBe(80)
    key(wrapper.get('.side-nav a').element, 'Home')
    expect(pageScroll()).toBe(0)
    wrapper.unmount()
  })

  it('reads the footer from the table, not from a boolean', async () => {
    const status = useStatusStore()
    const rows: Array<[string, string]> = [
      ['offline', 'Not connected'],
      ['auth', 'Signed out'],
      ['server_error', 'Connected, with errors'],
      ['unavailable', 'Connected'],
      ['not_configured', 'Not set up'],
    ]
    const { wrapper } = mountShell()
    for (const [cause, label] of rows) {
      status.status.value = {
        server: { configured: true, reachable: false, cause, error: 'x' },
      } as never
      await wrapper.vm.$nextTick()
      expect(wrapper.get('.side-status').text(), cause).toContain(label)
    }
    // A 500 answered, so "Not connected" would be false; two facts, both said.
    status.status.value = {
      server: { configured: true, reachable: true, cause: 'server_error', name: 'box' },
    } as never
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.side-status').text()).toContain('Connected, with errors')
  })

  it('replaces the header field with a search trigger at 360', async () => {
    setWide(false)
    const { wrapper } = mountShell()
    // A 148 px field at 360 is a caret with nowhere to show a result; the
    // trigger opens the same modal the chord does.
    const trigger = wrapper.get('.search-trigger')
    expect(trigger.attributes('aria-label')).toBe('Search')
    await trigger.trigger('click')
    expect(wrapper.emitted('search')).toHaveLength(1)
  })

  it('opens as a drawer below 700 px and closes on its own control', async () => {
    setWide(false)
    const { wrapper } = mountShell()
    await wrapper.get('.menu-btn').trigger('click')
    expect(wrapper.get('.sidebar').classes()).toContain('open')
    await wrapper.get('.drawer-close').trigger('click')
    expect(wrapper.get('.sidebar').classes()).not.toContain('open')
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

  it('lets the topmost layer take Escape, so a modal cannot close the drawer under it', async () => {
    setWide(false)
    const { wrapper } = mountShell()
    await wrapper.get('.menu-btn').trigger('click')
    let modalClosed = 0
    const dropModal = registerEscape(() => { modalClosed++ })
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await wrapper.vm.$nextTick()
    expect(modalClosed).toBe(1)
    expect(wrapper.get('.sidebar').classes()).toContain('open')

    // With the layer above gone, the drawer answers again.
    dropModal()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await wrapper.vm.$nextTick()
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
  })
})
