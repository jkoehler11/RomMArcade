/**
 * Settings navigation is one horizontal tab strip above the page body, the same
 * shape the game page uses, instead of a second sidebar beside the app's own.
 */
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'

vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { tab: 'emulators' } }),
}))

import SettingsView from '@/views/SettingsView.vue'

const RouterLink = {
  props: ['to'],
  template: '<a :href="to" :aria-current="$attrs[\'aria-current\']"><slot /></a>',
}

function mountView() {
  return mount(SettingsView, {
    global: {
      stubs: {
        RouterLink,
        AppIcon: true,
        PageHeader: { template: '<div class="header-stub"><slot name="actions" /></div>' },
        ServerSettings: true,
        AppearanceSettings: true,
        EmulatorSettings: { template: '<div class="emulator-body" />' },
        HighscoreSettings: true,
        ControllerSettings: { template: '<div class="controller-body" />' },
        KioskSettings: true,
        PlatformSettings: true,
        AboutSettings: true,
      },
    },
  })
}

describe('SettingsView tab strip', () => {
  it('renders the nine destinations as one horizontal tablist with the current one marked', () => {
    const wrapper = mountView()
    const nav = wrapper.get('nav.tabs[aria-label="Settings"]')
    expect(wrapper.find('nav.tabs[aria-label="Settings"]').exists()).toBe(true)
    expect(wrapper.find('.settings-layout').exists()).toBe(true)
    expect(wrapper.find('.settings-grid').exists()).toBe(false)

    const links = nav.findAll('a.tab')
    expect(links.map((link) => link.text())).toEqual([
      'Server', 'Appearance', 'Emulators', 'Controllers', 'Highscores', 'Kiosk', 'Platforms', 'Phone', 'About',
    ])
    expect(links.map((link) => link.attributes('href'))).toEqual([
      '/settings/server', '/settings/appearance', '/settings/emulators', '/settings/controllers',
      '/settings/highscores', '/settings/kiosk', '/settings/platforms', '/settings/phone', '/settings/about',
    ])
    const active = links.filter((link) => link.classes().includes('active'))
    expect(active).toHaveLength(1)
    expect(active[0]!.attributes('href')).toBe('/settings/emulators')
    expect(active[0]!.attributes('aria-current')).toBe('page')
    expect(wrapper.find('.emulator-body').exists()).toBe(true)
  })
})
