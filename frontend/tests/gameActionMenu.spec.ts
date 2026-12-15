/**
 * The window's action menu: opened by right-click on a card or the `...`
 * button, rendered once in the shell, keyboard dismissable and focus-returning.
 * The registry tests pin the list; these rows pin the wiring from the menu
 * surface to the stores and router.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const h = vi.hoisted(() => ({
  actions: null as any,
  writes: null as any,
  confirm: null as any,
  updates: null as any,
  status: null as any,
  pins: null as any,
  toasts: null as any,
  routerPush: null as any,
  romTroubleshoot: null as any,
}))

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: h.routerPush }),
}))
vi.mock('primevue/useconfirm', () => ({
  useConfirm: () => h.confirm,
}))
vi.mock('@/composables/useRomActions', () => ({
  useRomActions: () => h.actions,
}))
vi.mock('@/composables/useRomWrites', () => ({
  useRomWrites: () => h.writes,
}))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => h.status,
}))
vi.mock('@/composables/useUpdates', () => ({
  useUpdatesStore: () => h.updates,
}))
vi.mock('@/composables/usePinnedGames', () => ({
  usePinnedGames: () => h.pins,
}))
vi.mock('@/composables/useToasts', () => ({
  useToasts: () => h.toasts,
}))
vi.mock('@/api/client', () => ({
  api: {
    romTroubleshoot: (...args: unknown[]) => h.romTroubleshoot(...args),
  },
}))

import type { Rom } from '@/api/types'
import { useGameMenu } from '@/composables/useGameMenu'
import GameActionMenu from '@/components/game/GameActionMenu.vue'
import GameCard from '@/components/rom/GameCard.vue'

function rom(over: Record<string, unknown> = {}): Rom {
  return {
    id: 116,
    name: 'ActRaiser',
    platform_name: 'Super Nintendo Entertainment System',
    platform_fs_slug: 'snes',
    mapping: { enabled: true, path: '/roms/snes', launcher: 'retroarch' },
    ...over,
  } as Rom
}

async function settle(): Promise<void> {
  await flushPromises()
  await nextTick()
  await nextTick()
  await nextTick()
}

function panel(): HTMLElement | null {
  return document.body.querySelector<HTMLElement>('.game-menu')
}

function items(): HTMLButtonElement[] {
  return [...document.body.querySelectorAll<HTMLButtonElement>('.game-menu-item')]
}

const wrappers: Array<{ unmount: () => void }> = []

const DialogStub = {
  name: 'Dialog',
  props: ['visible', 'header', 'modal', 'draggable', 'style'],
  emits: ['update:visible'],
  template: '<div v-if="visible" class="dialog-stub"><h2 class="dialog-title">{{ header }}</h2><slot /><slot name="footer" /></div>',
}

function mountMenu() {
  const wrapper = mount(GameActionMenu, {
    attachTo: document.body,
    global: { stubs: { Dialog: DialogStub } },
  })
  wrappers.push(wrapper)
  return wrapper
}

describe('GameActionMenu', () => {
  beforeEach(() => {
    useGameMenu().close()
    h.routerPush = vi.fn(async () => {})
    h.confirm = { require: vi.fn() }
    h.actions = {
      isBusy: vi.fn(() => false),
      playRom: vi.fn(async () => {}),
      installRom: vi.fn(async () => {}),
      uninstall: vi.fn(async () => true),
      resetPlaytime: vi.fn(async () => true),
      updatePrompt: ref(null),
    }
    h.romTroubleshoot = vi.fn(async () => ({
      checks: [{ level: 'ok', title: 'Its game files are there', detail: '/games/ActRaiser' }],
    }))
    h.writes = {
      setFavorite: vi.fn(async () => true),
      setPlayNext: vi.fn(async () => ({ ok: true, queued: true, created: false })),
    }
    h.updates = { startEmulatorUpdate: vi.fn(async () => null) }
    h.status = { server: ref({ url: 'http://romm.local' }) }
    h.pins = { isPinned: vi.fn(() => false), toggle: vi.fn(() => true) }
    h.toasts = { toast: vi.fn() }
  })

  afterEach(() => {
    useGameMenu().close()
    while (wrappers.length) wrappers.pop()!.unmount()
    document.body.innerHTML = ''
  })

  it('renders the registry list in order, focuses the primary verb, and closes after a pick', async () => {
    mountMenu()
    useGameMenu().open(rom(), 40, 40)
    await settle()

    expect(panel()).toBeTruthy()
    expect(items().map((item) => item.textContent?.trim())).toEqual([
      'Install & play',
      'Game page',
      'Add to Favorites',
      'Pin to sidebar',
      'Queue in Play Next',
      'Saves',
      'Achievements',
      'Open in RomM',
    ])
    expect(document.activeElement?.textContent).toContain('Install & play')

    items().find((item) => item.textContent?.includes('Add to Favorites'))!.click()
    await settle()
    expect(h.writes.setFavorite).toHaveBeenCalledWith(expect.objectContaining({ id: 116 }), true)
    expect(panel()).toBeNull()
  })

  it('pins the game to the sidebar, toasts the result and flips the label when already pinned', async () => {
    mountMenu()
    useGameMenu().open(rom(), 40, 40)
    await settle()
    items().find((item) => item.textContent?.trim() === 'Pin to sidebar')!.click()
    await settle()
    expect(h.pins.toggle).toHaveBeenCalledWith(expect.objectContaining({ id: 116 }))
    expect(h.toasts.toast).toHaveBeenCalledWith('ActRaiser pinned to the sidebar', 'good', 3500)

    h.pins.isPinned = vi.fn(() => true)
    h.pins.toggle = vi.fn(() => false)
    useGameMenu().open(rom(), 40, 40)
    await settle()
    const unpin = items().find((item) => item.textContent?.trim() === 'Unpin from sidebar')
    expect(unpin).toBeTruthy()
    unpin!.click()
    await settle()
    expect(h.toasts.toast).toHaveBeenCalledWith('ActRaiser unpinned from the sidebar', 'good', 3500)
  })

  it('sends Saves to the game page tab and Install & play through the shared actions', async () => {
    mountMenu()
    useGameMenu().open(rom(), 40, 40)
    await settle()
    items().find((item) => item.textContent?.trim() === 'Saves')!.click()
    expect(h.routerPush).toHaveBeenCalledWith('/game/116/saves')

    useGameMenu().open(rom(), 40, 40)
    await settle()
    items()[0]!.click()
    expect(h.actions.installRom).toHaveBeenCalledWith(expect.objectContaining({ id: 116 }), { play: true })
  })

  it('asks before uninstalling an installed game and calls the same action on accept', async () => {
    mountMenu()
    useGameMenu().open(rom({ installed: { rom_id: 116, name: 'ActRaiser' } }), 40, 40)
    await settle()
    const uninstall = items().find((item) => item.textContent?.trim() === 'Uninstall')!
    expect(uninstall.classList.contains('danger')).toBe(true)
    uninstall.click()
    expect(h.confirm.require).toHaveBeenCalledTimes(1)
    const options = h.confirm.require.mock.calls[0]![0] as { header: string; accept: () => Promise<void> }
    expect(options.header).toContain('ActRaiser')
    await options.accept()
    expect(h.actions.uninstall).toHaveBeenCalledWith(116, true)
  })

  it('opens Troubleshoot from the menu without a Send to the Developer button, and resets play time after confirming', async () => {
    mountMenu()
    const installed = rom({ installed: { rom_id: 116, name: 'ActRaiser' }, has_playtime: true })
    useGameMenu().open(installed, 40, 40)
    await settle()
    items().find((item) => item.textContent?.trim() === 'Troubleshoot')!.click()
    await settle()
    await flushPromises()

    expect(panel()).toBeNull()
    expect(h.romTroubleshoot).toHaveBeenCalledWith(116)
    const dialog = document.body.querySelector<HTMLElement>('.dialog-stub')!
    expect(dialog.querySelector('.dialog-title')?.textContent).toContain('Troubleshoot ActRaiser')
    expect(dialog.textContent).toContain('Its game files are there')
    expect(dialog.textContent).not.toContain('Send to the Developer')
    const close = [...dialog.querySelectorAll('button')].find((button) => button.textContent?.trim() === 'Close')!
    close.click()
    await settle()
    expect(document.body.querySelector('.dialog-stub')).toBeNull()

    useGameMenu().open(installed, 40, 40)
    await settle()
    items().find((item) => item.textContent?.trim() === 'Reset Play Time')!.click()
    expect(h.confirm.require).toHaveBeenCalledTimes(1)
    const options = h.confirm.require.mock.calls[0]![0] as { header: string; accept: () => Promise<void> }
    expect(options.header).toBe('Reset play time for ActRaiser?')
    await options.accept()
    expect(h.actions.resetPlaytime).toHaveBeenCalledWith(116)
    expect(h.toasts.toast).toHaveBeenCalledWith("ActRaiser's play time is reset.", 'good', 3500)
  })

  it('offers Update when a play attempt left an emulator update pending and replays after it', async () => {
    mountMenu()
    h.actions.updatePrompt.value = {
      romId: 116,
      pending: { emulator: 'retroarch', name: 'RetroArch', current_version: '1.19', latest_version: '1.20' },
    }
    useGameMenu().open(rom(), 40, 40)
    await settle()
    const update = items().find((item) => item.textContent?.includes('Update RetroArch'))!
    expect(update.textContent).toContain('1.19 → 1.20')
    update.click()
    await flushPromises()
    expect(h.updates.startEmulatorUpdate).toHaveBeenCalledWith('retroarch', '')
    expect(h.actions.updatePrompt.value).toBeNull()
    expect(h.actions.playRom).toHaveBeenCalledWith(116)
  })

  it('supports arrow keys, closes on Escape and returns focus to the opener', async () => {
    mountMenu()
    const trigger = document.createElement('button')
    trigger.textContent = 'trigger'
    document.body.appendChild(trigger)
    useGameMenu().openFromButton(rom(), trigger)
    await settle()

    expect(items()[0]!.textContent).toContain('Install & play')
    expect(document.activeElement).toBe(items()[0])

    panel()!.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    expect(document.activeElement).toBe(items()[1])
    panel()!.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true }))
    expect(document.activeElement).toBe(items()[0])

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await settle()
    expect(panel()).toBeNull()
    expect(document.activeElement).toBe(trigger)
  })

  it('closes on an outside press but not on a press inside the menu', async () => {
    mountMenu()
    useGameMenu().open(rom(), 40, 40)
    await settle()
    panel()!.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
    await settle()
    expect(panel()).toBeTruthy()

    document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
    await settle()
    expect(panel()).toBeNull()
  })
})

describe('card menu triggers', () => {
  beforeEach(() => {
    useGameMenu().close()
    h.routerPush = vi.fn(async () => {})
  })

  afterEach(() => {
    useGameMenu().close()
    while (wrappers.length) wrappers.pop()!.unmount()
  })

  it('opens the shared menu on right-click at the pointer and from the ... button', async () => {
    const wrapper = mount(GameCard, {
      props: { rom: rom() },
      global: { stubs: { PlayControl: true } },
    })
    wrappers.push(wrapper)

    await wrapper.trigger('contextmenu', { clientX: 140, clientY: 220 })
    expect(useGameMenu().target.value).toMatchObject({ x: 140, y: 220, restoreFocus: false })
    expect(useGameMenu().target.value?.rom.id).toBe(116)
    useGameMenu().close()

    const more = wrapper.get('.card-more')
    expect(more.attributes('aria-haspopup')).toBe('menu')
    await more.trigger('click')
    expect(useGameMenu().target.value?.rom.id).toBe(116)
    expect(useGameMenu().target.value?.restoreFocus).toBe(true)
    expect(h.routerPush).not.toHaveBeenCalled()
  })
})
