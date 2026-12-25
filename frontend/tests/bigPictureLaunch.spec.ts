/**
 * #525: a Big Picture launch shows a centred starting overlay, locks the
 * cabinet under it, and clears on success, error, the poll seeing the game
 * live, the 60 s deadline, or unmount.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'
import type { GameSession } from '@/api/types'

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
  fatal: null as unknown as { value: string },
  session: { active: false } as GameSession,
  installs: null as unknown as { value: unknown },
  toasts: [] as Array<{ text: string; tone?: string }>,
  playCalls: [] as Array<unknown[]>,
  resolvePlay: null as null | ((value: unknown) => void),
  rejectPlay: null as null | ((error: unknown) => void),
  fullscreenCalls: [] as Array<boolean | null>,
  lockCalls: 0,
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: state.status,
    fatal: state.fatal,
    config: ref({}),
    load: async () => {},
    refreshStatus: async () => {},
  }),
}))
vi.mock('@/composables/useToasts', () => ({
  useToasts: () => ({
    toast: (text: string, tone?: string) => {
      state.toasts.push({ text, tone })
    },
  }),
}))
vi.mock('@/api/client', () => ({
  api: {
    platforms: async () => ({
      platforms: [{ id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 4, local: { installed_count: 1 } }],
    }),
    roms: async () => ({ items: [] }),
    installs: async () => state.installs?.value,
    kioskLock: async () => {
      state.lockCalls += 1
      return { lock: { authorized: false } }
    },
    controllers: async () => null,
    gameSession: async () => state.session,
    windowFullscreen: async (on: boolean | null) => {
      state.fullscreenCalls.push(on)
      return { supported: true, fullscreen: Boolean(on) }
    },
    play: (...args: unknown[]) => {
      state.playCalls.push(args)
      return new Promise((resolve, reject) => {
        state.resolvePlay = resolve
        state.rejectPlay = reject
      })
    },
    kioskUnlock: async () => ({}),
    kioskDisable: async () => ({}),
  },
}))
vi.mock('@tanstack/vue-query', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('@tanstack/vue-query')
  return {
    ...actual,
    useQuery: (options: { queryKey?: unknown }) => {
      const key = options?.queryKey
      const isInstalls = Array.isArray(key) && key.includes('installs')
      return {
        data: ref(isInstalls
          ? { installs: [{ rom_id: 11, name: 'Chrono Trigger', platform: 'snes', size: 4096 }], history: [] }
          : { platforms: [{ id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 4, local: { installed_count: 1 } }] }),
        isPending: ref(false),
        isSuccess: ref(true),
        isError: ref(false),
        refetch: vi.fn(),
      }
    },
  }
})

import KioskApp from '@/kiosk/KioskApp.vue'

function mountApp() {
  return mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient: new QueryClient() }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { PlatformArt: true, CoverImage: true, PinDialog: true, ToastStack: true, AppIcon: true },
    },
  })
}

async function settle(): Promise<void> {
  await vi.advanceTimersByTimeAsync(60)
  await flushPromises()
}

async function clickCard(wrapper: ReturnType<typeof mountApp>): Promise<void> {
  await settle()
  document.querySelector<HTMLElement>('.bp-platform')?.click()
  await settle()
  const card = document.querySelector<HTMLElement>('.bp-game')
  expect(card).toBeTruthy()
  card!.click()
  await wrapper.vm.$nextTick()
}

beforeEach(() => {
  window.location.hash = ''
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  state.status = ref({ configured: true, lock: { enabled: true, platforms: [] } })
  state.fatal = ref('')
  state.session = { active: false }
  state.installs = ref({ installs: [], history: [] })
  state.toasts = []
  state.playCalls = []
  state.resolvePlay = null
  state.rejectPlay = null
  state.fullscreenCalls = []
  state.lockCalls = 0
})

afterEach(() => {
  vi.useRealTimers()
  document.body.innerHTML = ''
})

describe('Big Picture launch feedback (#525)', () => {
  it('centres the starting overlay, makes the shelf inert, consumes every key, and clears on success', async () => {
    const wrapper = mountApp()
    await clickCard(wrapper)
    const overlay = wrapper.get('.kiosk-launch')
    expect(overlay.attributes('role')).toBe('status')
    expect(overlay.text()).toContain('Starting Chrono Trigger')
    expect(overlay.find('.kiosk-launch-note').exists()).toBe(false)
    expect(state.playCalls[0]?.slice(0, 4)).toEqual([11, false, true, true])
    expect(wrapper.get('.kiosk-head').attributes('inert')).toBeDefined()
    for (const shell of wrapper.findAll('.kiosk-shell')) expect(shell.attributes('inert')).toBeDefined()
    expect(wrapper.get('[data-kiosk-exit]').attributes('inert')).toBeDefined()

    const fullscreenBefore = state.fullscreenCalls.length
    for (const key of ['ArrowRight', 'a', 'z', 'b', 'x', 'Escape', 'Backspace', '1', 'F11']) {
      const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })
      document.dispatchEvent(event)
      expect(event.defaultPrevented, key).toBe(true)
    }
    expect(state.fullscreenCalls.length).toBe(fullscreenBefore)

    state.session = { active: true, rom_id: 11, name: 'Chrono Trigger', game_mode: true }
    state.resolvePlay!({ launcher: 'retroarch', core: 'snes9x' })
    await flushPromises()
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.kiosk-launch').exists()).toBe(false)
    expect(wrapper.get('.kiosk-playing').text()).toContain('Playing Chrono Trigger')
    expect(wrapper.get('.kiosk-head').attributes('inert')).toBeUndefined()
    expect(state.toasts.map((toast) => toast.text)).toContain('Launching retroarch (snes9x)')
    wrapper.unmount()
  })

  it('adds the slow note at 8 s, times out at 60 s, aborts, ignores the late settle, and frees busy', async () => {
    const wrapper = mountApp()
    await clickCard(wrapper)
    const signal = state.playCalls[0]?.[4] as AbortSignal
    await vi.advanceTimersByTimeAsync(7999)
    expect(wrapper.find('.kiosk-launch-note').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(1)
    expect(wrapper.get('.kiosk-launch-note').text()).toBe('Still starting. The first launch of an emulator can take a little while.')
    expect(wrapper.get('.kiosk-launch').text()).toContain('Starting Chrono Trigger')

    await vi.advanceTimersByTimeAsync(52000)
    await flushPromises()
    expect(wrapper.find('.kiosk-launch').exists()).toBe(false)
    expect(signal.aborted).toBe(true)
    expect(state.toasts.map((toast) => toast.text)).toContain('Chrono Trigger did not start within a minute. Try again.')
    expect(wrapper.find('.kiosk-playing').exists()).toBe(false)
    expect(wrapper.get('.kiosk-head').attributes('inert')).toBeUndefined()

    state.resolvePlay!({ launcher: 'retroarch' })
    await flushPromises()
    expect(wrapper.find('.kiosk-playing').exists()).toBe(false)
    expect(state.toasts.filter((toast) => toast.text.startsWith('Launching')).length).toBe(0)

    document.querySelector<HTMLElement>('[data-kiosk-item]')!.click()
    await wrapper.vm.$nextTick()
    expect(state.playCalls.length).toBe(2)
    wrapper.unmount()
  })

  it('clears on a play rejection and shows its message', async () => {
    const wrapper = mountApp()
    await clickCard(wrapper)
    state.rejectPlay!(new Error('Play failed: boom'))
    await flushPromises()
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.kiosk-launch').exists()).toBe(false)
    expect(wrapper.get('.kiosk-head').attributes('inert')).toBeUndefined()
    expect(state.toasts.map((toast) => toast.text)).toContain('Play failed: boom')
    expect(wrapper.find('.kiosk-playing').exists()).toBe(false)
    wrapper.unmount()
  })

  it('clears the overlay when the game poll sees the session live before the POST answers', async () => {
    const wrapper = mountApp()
    await clickCard(wrapper)
    expect(wrapper.find('.kiosk-launch').exists()).toBe(true)
    state.session = { active: true, rom_id: 11, name: 'Chrono Trigger', game_mode: true }
    await vi.advanceTimersByTimeAsync(800)
    await flushPromises()
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.kiosk-launch').exists()).toBe(false)
    expect(wrapper.get('.kiosk-playing').text()).toContain('Playing Chrono Trigger')

    state.resolvePlay!({ launcher: 'retroarch', core: 'snes9x' })
    await flushPromises()
    expect(state.toasts.filter((toast) => toast.text.startsWith('Launching')).length).toBe(0)
    wrapper.unmount()
  })

  it('does not let an idle relock armed before the click fire mid-launch', async () => {
    state.status = ref({ configured: true, lock: { enabled: true, idle_seconds: 1, platforms: [] } })
    const wrapper = mountApp()
    await settle()
    document.querySelector<HTMLElement>('.bp-platform')!.click()
    await vi.advanceTimersByTimeAsync(60)
    // A key on the shelf arms the idle timer; the launch must clear it.
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true }))
    const card = document.querySelector<HTMLElement>('.bp-game')!
    card.click()
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.kiosk-launch').exists()).toBe(true)
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(state.lockCalls).toBe(0)
    wrapper.unmount()
  })
})
