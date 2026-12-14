/**
 * #368: the shelf tabs were outside the direction ring.
 *
 * `items()` is `[data-kiosk-item]`, and that attribute was on cards, platform
 * tiles and one game-view node - not on the tablist.  So the ring could not
 * reach another shelf, and the only controller route was LB/RB, which an arcade
 * stick, a hitbox or an I-PAC encoder does not have.  On a cabinet the release
 * is named for, the three-shelf layout was one shelf wide.
 *
 * The keyboard had the worse half of the same defect: `onKey` consumed every
 * arrow before asking whether anything moved, so up-from-the-top-row reported
 * `defaultPrevented = true` with the ring unchanged - a key eaten by a control
 * that did nothing.
 *
 * The tabs carry `data-kiosk-tab`, not `data-kiosk-item`: `focusFirst()` is
 * `items()[0]`, so marking them as items would make the cabinet open focused on
 * "Recently played" instead of a game, which is row 5 below and a contract the
 * 0.21.0 rows were measured against.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const PLATFORMS = [
  { id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 9, local: { installed_count: 3 } },
]

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
  platforms: [] as Array<Record<string, unknown>>,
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
  api: {
    platforms: async () => ({ platforms: state.platforms }),
    roms: async () => ({ items: [] }),
    installs: async () => ({ installs: [], history: [] }),
    kioskLock: async () => ({ lock: { authorized: false } }),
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
        data: ref(isInstalls ? { installs: [], history: [] } : { platforms: state.platforms }),
        isPending: ref(false),
        isSuccess: ref(true),
        isError: ref(false),
        refetch: vi.fn(),
      }
    },
  }
})

import KioskApp from '@/kiosk/KioskApp.vue'

let frames: Array<() => void> = []

const PinDialogStub = {
  name: 'PinDialog',
  props: ['visible'],
  template: '<div v-if="visible" class="p-dialog" role="dialog" />',
}

function pump(rounds = 3): void {
  for (let i = 0; i < rounds; i += 1) {
    const pending = frames
    frames = []
    pending.forEach((callback) => callback())
  }
}

function mountCabinet() {
  const queryClient = new QueryClient()
  return mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { PlatformArt: true, CoverImage: true, ToastStack: true, AppIcon: true, PinDialog: PinDialogStub },
    },
  })
}

/** One keyboard arrow, reporting whether the cabinet consumed it. */
function arrow(key: 'ArrowUp' | 'ArrowDown' | 'ArrowLeft' | 'ArrowRight'): boolean {
  const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })
  document.dispatchEvent(event)
  return event.defaultPrevented
}

function selectedTab(): HTMLElement | null {
  return document.querySelector<HTMLElement>('[data-kiosk-tab][aria-selected="true"]')
}

beforeEach(() => {
  window.location.hash = ''
  state.status = ref({ configured: true, lock: { enabled: true, platforms: [], has_pin: true } })
  state.platforms = PLATFORMS
  frames = []
  vi.stubGlobal('requestAnimationFrame', (callback: () => void) => {
    frames.push(callback)
    return frames.length
  })
  Object.defineProperty(navigator, 'getGamepads', { configurable: true, value: () => [] })
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('the shelf tabs are in the ring (#368)', () => {
  it('up from the grid lands on the selected tab, and the key is consumed', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    const first = document.querySelector<HTMLElement>('[data-kiosk-item]')
    first?.focus()

    // jsdom gives every box a 0x0 rect, so `move()` finds no candidate above and
    // takes the fallback - which is the same fallback a real screen takes from
    // its top row.  The desktop row is the one that proves the geometry.
    expect(arrow('ArrowUp')).toBe(true)
    expect(document.activeElement?.hasAttribute('data-kiosk-tab')).toBe(true)
    expect(document.activeElement).toBe(selectedTab())
  })

  it('up from the strip lands on Exit and consumes; up from Exit moves nothing', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    selectedTab()?.focus()

    // Re-specified by #369: Exit is the band above the strip, so the keyboard
    // reaches the way out from the games without a modifier chord.
    expect(arrow('ArrowUp')).toBe(true)
    expect(document.activeElement?.hasAttribute('data-kiosk-exit')).toBe(true)
    expect(document.activeElement?.textContent?.trim()).toBe('Exit')

    // Exit is the top band: up here moves nothing and is not consumed.
    expect(arrow('ArrowUp')).toBe(false)
    expect(document.activeElement?.hasAttribute('data-kiosk-exit')).toBe(true)

    // Down from Exit is the first card, like down from the strip.
    expect(arrow('ArrowDown')).toBe(true)
    expect(document.activeElement?.hasAttribute('data-kiosk-item')).toBe(true)
  })

  it('reaches Exit from cards with arrows only, and Enter opens the PIN sheet', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    const card = document.querySelector<HTMLElement>('[data-kiosk-item]')
    card?.focus()
    expect(arrow('ArrowUp')).toBe(true)
    expect(document.activeElement?.hasAttribute('data-kiosk-tab')).toBe(true)
    expect(arrow('ArrowUp')).toBe(true)
    const exit = document.activeElement as HTMLElement
    expect(exit.hasAttribute('data-kiosk-exit')).toBe(true)
    // Enter on a focused button is a native click; the key map leaves it alone.
    const event = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
    exit.dispatchEvent(event)
    exit.click()
    await wrapper.vm.$nextTick()
    expect(document.querySelector('.p-dialog')).not.toBeNull()
  })

  it('still reaches the strip on up when a fixed container makes offsetParent null', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    // A fullscreen cabinet eventually lands on position: fixed or a transform,
    // where offsetParent is null for everything inside it (#369).
    const root = wrapper.element as HTMLElement
    root.style.position = 'fixed'
    Object.defineProperty(root, 'offsetParent', { configurable: true, get: () => null })
    for (const tab of Array.from(document.querySelectorAll<HTMLElement>('[data-kiosk-tab]'))) {
      Object.defineProperty(tab, 'offsetParent', { configurable: true, get: () => null })
    }
    const card = document.querySelector<HTMLElement>('[data-kiosk-item]')
    card?.focus()
    expect(arrow('ArrowUp')).toBe(true)
    expect(document.activeElement?.hasAttribute('data-kiosk-tab')).toBe(true)
  })

  it('the legend names only wired controls and drops the cog glyph', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    await new Promise((resolve) => setTimeout(resolve, 150))
    pump()
    const hint = wrapper.get('.kiosk-hint')
    expect(hint.text()).toBe('Arrows to move · Enter to play · Esc to go back')
    expect(hint.text()).not.toContain('Ctrl+Alt+Shift+Q')
    expect(hint.find('span').exists()).toBe(true)
    // Exit is a band, not an item: focusFirst must never land on it.
    const exit = document.querySelector<HTMLElement>('.kiosk-exit')
    expect(exit?.hasAttribute('data-kiosk-item')).toBe(false)
    expect(document.activeElement?.hasAttribute('data-kiosk-item')).toBe(true)
  })

  it('left and right walk the tab row, wrapping at both ends', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    // Nothing installed, so the landing shelf is Platforms, the last tab.
    const landing = selectedTab()
    expect(landing?.textContent?.trim()).toBe('Platforms')
    landing?.focus()

    // Focus walks the row; selection stays on the shelf that is showing until
    // `A` (or a click) switches it.
    expect(arrow('ArrowRight')).toBe(true)
    await wrapper.vm.$nextTick()
    expect(document.activeElement?.textContent?.trim()).toBe('Recently played')
    expect(selectedTab()?.textContent?.trim()).toBe('Platforms')

    expect(arrow('ArrowLeft')).toBe(true)
    await wrapper.vm.$nextTick()
    expect(document.activeElement?.textContent?.trim()).toBe('Platforms')
  })

  it('A on a focused tab switches the shelf', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    selectedTab()?.focus()
    arrow('ArrowRight')   // focus "Recently played", selected is "Platforms"
    await wrapper.vm.$nextTick()
    ;(document.activeElement as HTMLElement | null)?.click()
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.kiosk-title').text()).toBe('Recently played')
  })

  it('down from the tab row returns to the first card', async () => {
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    selectedTab()?.focus()

    expect(arrow('ArrowDown')).toBe(true)
    const first = document.querySelector<HTMLElement>('[data-kiosk-item]')
    expect(document.activeElement).toBe(first)
  })

  it('still opens on a card, not on a tab', async () => {
    // Row 5, and the one the naive fix breaks: `data-kiosk-item` on the tabs
    // would make `focusFirst()` land on "Recently played".
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    await new Promise((resolve) => setTimeout(resolve, 40))
    await wrapper.vm.$nextTick()

    expect(document.activeElement?.hasAttribute('data-kiosk-tab')).toBe(false)
    expect(document.activeElement?.hasAttribute('data-kiosk-item')).toBe(true)
  })

  it('does nothing and throws nothing on a cabinet with no shelves', async () => {
    state.platforms = []
    const wrapper = mountCabinet()
    await wrapper.vm.$nextTick()
    pump()
    await new Promise((resolve) => setTimeout(resolve, 40))

    expect(document.querySelector('[data-kiosk-tab]')).toBeNull()
    // Nothing in the ring, so three ups must change nothing and must not be
    // consumed - an implementation that assumes the strip exists fails here.
    for (const _ of [1, 2, 3]) expect(arrow('ArrowUp')).toBe(false)
    expect(wrapper.get('.kiosk-title').text()).toBe('Choose a platform')
  })
})
