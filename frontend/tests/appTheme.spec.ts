/** The main app's themes: what a theme comes to, and Settings, Appearance. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { nextTick, ref } from 'vue'

const mocks = vi.hoisted(() => ({
  config: null as unknown as { value: { ui: Record<string, unknown> } | null },
  mine: [] as Array<Record<string, unknown>>, toast: vi.fn(),
  themes: vi.fn(), themeStore: vi.fn(), themeInstall: vi.fn(), themeRemove: vi.fn(),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: mocks.toast }) }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    config: mocks.config,
    saveConfig: async (next: { ui: Record<string, unknown> }) => { mocks.config.value = { ui: { ...mocks.config.value?.ui, ...next.ui } } },
  }),
}))
vi.mock('@/api/client', () => ({ api: { themes: mocks.themes, themeStore: mocks.themeStore, themeInstall: mocks.themeInstall, themeRemove: mocks.themeRemove } }))

import AppearanceSettings from '@/components/settings/AppearanceSettings.vue'
import { useAppTheme } from '@/composables/useAppTheme'
import { applyAppTheme, luminance, resolveAppTheme, restoreAppTheme } from '@/lib/appTheme'

const theme = (id: string, manifest: Record<string, unknown> = {}, more: Record<string, unknown> = {}) => ({
  id, manifest: { name: id.toUpperCase(), ...manifest }, files: ['app.css', 'a.woff2'], error: '', ...more,
})
const on = (): string | undefined => document.documentElement.dataset.appTheme
const style = (): string => document.getElementById('app-theme')?.textContent || ''

beforeEach(() => {
  mocks.config = ref({ ui: { app_theme: '' } })
  mocks.mine = [theme('night'), theme('dusk', {}, { store: true })]
  mocks.themes.mockImplementation(async () => ({ folder: '/t', themes: mocks.mine }))
  mocks.themeStore.mockImplementation(async () => ({
    themes: ['dawn', 'dusk', 'night'].map((id) => ({
      id, name: id.toUpperCase(), author: 'Ann', description: `About ${id}`, colors: {}, preview: false, size: 2048,
      state: id === 'night' ? 'taken' : !mocks.mine.some((one) => one.id === id) ? '' : id === 'dusk' ? 'update' : 'installed',
    })),
  }))
  mocks.themeInstall.mockImplementation(async (id: string) => { mocks.mine = [...mocks.mine.filter((one) => one.id !== id), theme(id, {}, { store: true })] })
  mocks.themeRemove.mockImplementation(async (id: string) => { mocks.mine = mocks.mine.filter((one) => one.id !== id) })
})
afterEach(() => {
  applyAppTheme(resolveAppTheme())
  localStorage.clear()
  vi.clearAllMocks()
})

describe('what a theme comes to', () => {
  it('is light or dark by its background, with text that can be read on its accent', () => {
    const paper = resolveAppTheme(theme('paper', { colors: { background: '#f5f0e6', accent: '#b3361e' } }))
    expect(paper.scheme).toBe('light')
    expect(paper.tokens['--on-accent']).toBe('#ffffff')
    expect(paper.tokens['--green']).not.toBe('#55f2a4')
    const night = resolveAppTheme(theme('night', { colors: { background: 'rgb(10, 10, 20)', accent: '#ffb000' } }))
    expect(night.scheme).toBe('dark')
    expect(night.tokens['--on-accent']).toBe('#0a0a0a')
    expect(luminance('#fff')).toBeCloseTo(1)
    expect(luminance('hsl(0 0% 0%)')).toBeNull()
  })
  it('takes the app section over the shared colors, and nothing that is not a color', () => {
    const got = resolveAppTheme(theme('x', { colors: { accent: '#111111', text: '#eee' }, app: { scheme: 'light', css: 'app.css', colors: { accent: '#222222', bad: 'red;} body{display:none', text: 'url(x)' } } }))
    expect(got.scheme).toBe('light')
    expect(got.tokens['--cyan']).toBe('#222222')
    expect(got.tokens['--text']).toBe('#eee')
    expect(got.tokens['--red']).toBe('#b8292f')
    expect(got.css).toBe('/api/themes/x/app.css')
  })
  it('is on before the settings are read, until the built-in look is picked', () => {
    applyAppTheme(resolveAppTheme(theme('night', { colors: { background: '#010203' }, fonts: { text: 'a.woff2' } })))
    document.getElementById('app-theme')!.remove()
    const light = vi.fn()
    vi.stubGlobal('rommarcadeBars', { light })
    restoreAppTheme()
    expect(light).toHaveBeenLastCalledWith(false)
    applyAppTheme(resolveAppTheme(theme('paper', { colors: { background: '#ffffff' } })))
    expect(light).toHaveBeenLastCalledWith(true)
    applyAppTheme(resolveAppTheme(theme('night', { colors: { background: '#010203' }, fonts: { text: 'a.woff2' } })))
    vi.unstubAllGlobals()
    expect(on()).toBe('night')
    expect(style()).toContain('--bg: #010203;')
    expect(style()).toContain('/api/themes/night/a.woff2')
    applyAppTheme(resolveAppTheme())
    restoreAppTheme()
    expect(on()).toBeUndefined()
    expect(style()).toBe('')
  })
})

describe('the app', () => {
  it('follows the settings, and a theme that is gone is the built-in look', async () => {
    mocks.config.value = null
    applyAppTheme(resolveAppTheme(theme('dusk') as never))
    const app = mount({ setup: useAppTheme, template: '<i />' })
    await flushPromises()
    expect(on()).toBe('dusk')
    mocks.config.value = { ui: { app_theme: 'night' } }
    await flushPromises()
    expect(on()).toBe('night')
    mocks.themes.mockRejectedValueOnce(new Error('no answer'))
    mocks.config.value = { ui: { app_theme: 'dusk' } }
    await flushPromises()
    expect(on()).toBe('night')
    mocks.config.value = { ui: { app_theme: 'lost' } }
    await flushPromises()
    expect(on()).toBeUndefined()
    app.unmount()
  })
})

describe('Settings, Appearance', () => {
  async function open() {
    const page = mount(AppearanceSettings, {
      global: { plugins: [[VueQueryPlugin, { queryClient: new QueryClient({ defaultOptions: { queries: { retry: false } } }) }]], stubs: { AppIcon: true } },
    })
    await flushPromises()
    await nextTick()
    const list = (name: string) => page.findAll(`[aria-label="${name}"] > li`).map((row) => row.attributes('data-theme-id'))
    const press = async (id: string, act: string) => { await page.get(`[data-theme-id="${id}"] [data-act=${act}]`).trigger('click'); await flushPromises() }
    return { page, list, press }
  }
  it('puts a theme on at once and keeps it', async () => {
    const { page, list, press } = await open()
    expect(list('Your themes')).toEqual(['', 'night', 'dusk'])
    expect(list('Themes in the store')).toEqual(['dawn', 'night'])
    expect(page.get('[aria-label="Themes in the store"] [data-theme-id=night] button').attributes('disabled')).toBeDefined()
    await press('night', 'use')
    expect(on()).toBe('night')
    expect(mocks.config.value!.ui.app_theme).toBe('night')
    await press('', 'use')
    expect(on()).toBeUndefined()
  })
  it('gets a theme and puts it on, updates one without putting it on, and takes one away', async () => {
    const { list, press } = await open()
    await press('dusk', 'update')
    expect(mocks.themeInstall).toHaveBeenLastCalledWith('dusk')
    expect(on()).toBeUndefined()
    await press('dawn', 'get')
    expect(on()).toBe('dawn')
    expect(list('Themes in the store')).toEqual(['night'])
    mocks.config.value!.ui.big_picture_theme = 'dawn'
    await press('dawn', 'remove')
    expect(on()).toBeUndefined()
    expect(mocks.config.value!.ui).toEqual({ app_theme: '', big_picture_theme: '' })
    expect(list('Your themes')).not.toContain('dawn')
  })
  it('says why the store or a theme can not be used', async () => {
    mocks.themeStore.mockRejectedValue(new Error('The theme store didn\'t answer.'))
    mocks.mine = [theme('torn', {}, { error: 'theme.json isn\'t valid JSON' })]
    mocks.config.value = { ui: { app_theme: 'torn' } }
    const { page } = await open()
    expect(page.text()).toContain('The theme store didn\'t answer.')
    expect(page.text()).toContain('theme.json isn\'t valid JSON')
    expect(page.text()).toContain('The theme torn can\'t be used any more')
    expect(page.get('[data-theme-id=torn] [data-act=use]').attributes('disabled')).toBeDefined()
  })
})
