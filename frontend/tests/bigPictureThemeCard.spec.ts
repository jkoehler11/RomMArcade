/** Settings, Kiosk: picking Big Picture's theme. */
import { expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const mocks = vi.hoisted(() => ({ saveConfig: vi.fn(async () => {}), picked: '' }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ config: ref({ ui: { big_picture_theme: mocks.picked } }), saveConfig: mocks.saveConfig }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/api/client', () => ({ api: { themes: async () => ({ folder: '/data/themes', themes: [
  { id: 'night', manifest: { name: 'Night', author: 'Ann' }, files: [], error: '' },
  { id: 'torn', manifest: {}, files: [], error: "theme.json isn't valid JSON" },
] }) } }))

import BigPictureTheme from '@/components/settings/BigPictureTheme.vue'

async function card(picked: string) {
  mocks.picked = picked
  const wrapper = mount(BigPictureTheme, { global: { plugins: [[VueQueryPlugin, { queryClient: new QueryClient() }]] } })
  await flushPromises()
  return wrapper
}

it('offers the built-in theme and the folders, and saves the one pressed', async () => {
  const wrapper = await card('')
  const choices = wrapper.findAll('[role=radio]')
  expect(choices.map((choice) => choice.get('strong').text())).toEqual(['RomMArcade', 'Night', 'torn'])
  expect(choices.map((choice) => choice.attributes('aria-checked'))).toEqual(['true', 'false', 'false'])
  expect(choices[1]!.text()).toContain('By Ann')
  expect(choices[2]!.text()).toContain("isn't valid JSON")
  expect(choices[2]!.attributes('disabled')).toBeDefined()
  expect(wrapper.text()).toContain('/data/themes')
  await choices[1]!.trigger('click')
  expect(mocks.saveConfig).toHaveBeenCalledWith({ ui: { big_picture_theme: 'night' } })
})

it('says when the picked theme is no longer there', async () => {
  expect((await card('lost')).text()).toContain("The theme lost isn't in the folder any more")
  expect((await card('night')).find('.note').exists()).toBe(false)
})
