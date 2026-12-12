/**
 * #279: the 72 px keypad rule was true of the stylesheet and false of the
 * product, because it hung on `ui.density` — a field with readers and no
 * writer.  The cabinet *is* the ten-foot screen, so it says so at boot.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: state.status,
    fatal: ref(''),
    config: ref({}),
    load: async () => {},
    refreshStatus: async () => {},
  }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/api/client', () => ({
  api: { platforms: async () => ({ platforms: [] }), roms: async () => ({ items: [] }) },
}))
vi.mock('@tanstack/vue-query', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('@tanstack/vue-query')
  return {
    ...actual,
    useQuery: () => ({
      data: ref({ platforms: [] }),
      isPending: ref(false),
      isSuccess: ref(true),
      isError: ref(false),
      refetch: vi.fn(),
    }),
  }
})

import KioskApp from '@/kiosk/KioskApp.vue'

const pinDialog = readFileSync(resolve(__dirname, '../src/components/settings/PinDialog.vue'), 'utf8')

describe('cabinet density (#279)', () => {
  it('declares itself ten-foot at boot, whatever the config says', async () => {
    delete document.documentElement.dataset.density
    state.status = ref({ configured: true, lock: { enabled: true, platforms: [] } })
    const queryClient = new QueryClient()
    mount(KioskApp, {
      global: {
        plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
        stubs: { PlatformArt: true, CoverImage: true, PinDialog: true, ToastStack: true, AppIcon: true },
      },
    })
    await new Promise((resolve) => setTimeout(resolve, 40))
    // `ui.density` has readers and no writer: hanging the rule on it left the
    // keypad at the desk size on every cabinet.
    expect(document.documentElement.dataset.density).toBe('ten-foot')
  })

  it('sizes the keypad for the density it sets', () => {
    const rule = /\[data-density="ten-foot"\]\s*\.pin-key\s*\{[^}]*height:\s*(\d+)px/
    const match = rule.exec(pinDialog)
    expect(match, 'no ten-foot keypad rule').toBeTruthy()
    expect(Number(match?.[1])).toBeGreaterThanOrEqual(72)
    // The base rule must stay the desk size, or the two stop meaning anything.
    const base = /^\s*\.pin-key\s*\{[^}]*height:\s*(\d+)px/m
    expect(Number(base.exec(pinDialog)?.[1])).toBeLessThan(72)
  })
})
