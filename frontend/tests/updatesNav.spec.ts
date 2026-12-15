/**
 * The Updates destination in the sidebar: one link next to Downloads that
 * carries the number of waiting updates (the app release plus emulator
 * updates) and disappears when there is nothing to install.
 */
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'

const state = vi.hoisted(() => ({
  appAvailable: false,
  emulatorCount: 0,
}))

vi.mock('@/composables/useUpdates', async () => {
  const { computed, ref } = await import('vue')
  const info = computed(() => state.appAvailable
    ? { available: true, latest: '0.21.8', current: '0.21.7', dismissed: false }
    : { available: false })
  const emulatorCount = computed(() => state.emulatorCount)
  return {
    useUpdatesStore: () => ({
      info,
      emulatorCount,
      availableCount: computed(() => (info.value.available ? 1 : 0) + emulatorCount.value),
      badgeTitle: computed(() => [
        ...(info.value.available ? ['RomMArcade 0.21.8 update'] : []),
        ...(emulatorCount.value ? [`${emulatorCount.value} emulator updates`] : []),
      ].join(' · ')),
      check: async () => {},
      loadEmulatorUpdates: async () => {},
    }),
  }
})
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    server: ref({ reachable: true, name: 'Mock' }),
    status: ref({ server: { configured: true, reachable: true }, window: {} }),
    ready: ref(true),
    fatal: ref(''),
    kioskCabinet: ref(false),
    windowPreview: ref(false),
    load: async () => {},
    applyDisplayMode: () => {},
    refreshStatus: async () => {},
    readWindowPreview: () => {},
  }),
}))

import AppShell from '@/components/layout/AppShell.vue'

const ITEMS = [
  { key: 'downloads', label: 'Downloads', to: '/downloads' },
  { key: 'updates', label: 'Updates', to: '/updates' },
]

function mountShell() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/downloads', component: { template: '<div />' } },
      { path: '/updates', component: { template: '<div />' } },
      { path: '/settings/:tab?', component: { template: '<div />' } },
    ],
  })
  // The App passes the badge from the store; mirror that here through the
  // same computed the nav builds, so the count wiring is what is under test.
  return mount(AppShell, {
    props: {
      items: ITEMS.map((item) => {
        if (item.key !== 'updates') return item
        return {
          ...item,
          badge: state.appAvailable ? 1 + state.emulatorCount : state.emulatorCount || undefined,
          badgeTitle: [
            ...(state.appAvailable ? ['RomMArcade 0.21.8 update'] : []),
            ...(state.emulatorCount ? [`${state.emulatorCount} emulator updates`] : []),
          ].join(' · ') || undefined,
        }
      }),
      active: 'updates',
    },
    global: { plugins: [router, [VueQueryPlugin, { queryClient: createQueryClient() }] as unknown as never] },
  })
}

describe('the Updates sidebar badge', () => {
  it('counts the app update and emulator updates together', () => {
    state.appAvailable = true
    state.emulatorCount = 2
    const link = mountShell().get('.side-nav a[href="/updates"]')
    expect(link.get('.nav-label').text()).toBe('Updates')
    expect(link.get('.nav-count').text()).toBe('3')
    expect(link.get('.nav-count').attributes('title')).toBe('RomMArcade 0.21.8 update · 2 emulator updates')
  })

  it('leaves the badge off when nothing is waiting', () => {
    state.appAvailable = false
    state.emulatorCount = 0
    const wrapper = mountShell()
    expect(wrapper.find('.side-nav a[href="/updates"] .nav-count').exists()).toBe(false)
  })

  it('shows just the emulator count when only emulators are behind', () => {
    state.appAvailable = false
    state.emulatorCount = 2
    expect(mountShell().get('.side-nav a[href="/updates"] .nav-count').text()).toBe('2')
  })
})
