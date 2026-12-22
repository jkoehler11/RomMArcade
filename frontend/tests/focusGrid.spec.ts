/**
 * #267: the focus grid Big Picture is driven by.
 *
 * A ten-foot screen is played with four directions and two buttons, so the
 * ring is nearest-neighbour on measured tiles, not tab order.  The geometry is
 * a pure function the spec hands rects to; the DOM rows prove the wiring
 * consumes a key only when the ring moved (#368) and that Enter activates a
 * tile once rather than twice.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'

const status = ref<Record<string, unknown>>({})
vi.mock('@/composables/useStatus', () => ({ useStatusStore: () => ({ status }) }))

import { CROSS_WEIGHT, MIN_PRIMARY_PX, nearestInDirection, useFocusGrid } from '@/composables/useFocusGrid'
import type { GridRect } from '@/composables/useFocusGrid'

const box = (left: number, top: number, width = 100, height = 140): GridRect => ({ left, top, width, height })

/** Six tiles in a 3 x 2 wall, each 100 x 140 with a 20 px gutter. */
const WALL: GridRect[] = [0, 1, 2, 3, 4, 5].map((index) => box((index % 3) * 120, Math.floor(index / 3) * 160))

describe('nearestInDirection', () => {
  it('moves one tile along the row or column', () => {
    expect(nearestInDirection(WALL[0], WALL, 'right')).toBe(1)
    expect(nearestInDirection(WALL[4], WALL, 'right')).toBe(5)
    expect(nearestInDirection(WALL[1], WALL, 'down')).toBe(4)
    expect(nearestInDirection(WALL[4], WALL, 'left')).toBe(3)
    expect(nearestInDirection(WALL[4], WALL, 'up')).toBe(1)
  })

  it('answers -1 when nothing lies that way', () => {
    expect(nearestInDirection(WALL[0], WALL, 'left')).toBe(-1)
    expect(nearestInDirection(WALL[0], WALL, 'up')).toBe(-1)
    expect(nearestInDirection(WALL[5], WALL, 'right')).toBe(-1)
    expect(nearestInDirection(WALL[5], WALL, 'down')).toBe(-1)
  })

  it('prefers the tile in line over a nearer one off to the side', () => {
    // 90 px right and 90 px down vs 110 px straight right: the straight one is
    // 110; the diagonal is 90 + 90 * CROSS_WEIGHT.
    const from = box(0, 0)
    const diagonal = box(90, 90)
    const inline = box(110, 0)
    expect(90 + 90 * CROSS_WEIGHT).toBeGreaterThan(110)
    expect(nearestInDirection(from, [from, diagonal, inline], 'right')).toBe(2)
  })

  it('ignores a tile that only overlaps the current one', () => {
    const from = box(0, 0)
    const overlapping = box(MIN_PRIMARY_PX - 1, 0)
    expect(nearestInDirection(from, [from, overlapping], 'right')).toBe(-1)
  })
})

function arrow(key: string): boolean {
  const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })
  document.dispatchEvent(event)
  return event.defaultPrevented
}

let frames: Array<() => void> = []
function pump(): void {
  const run = frames
  frames = []
  for (const callback of run) callback()
}

const pads = ref<Array<Gamepad | null>>([])
function pad(buttons: number[]): Gamepad {
  return {
    index: 0,
    id: 'pad',
    axes: [0, 0],
    buttons: Array.from({ length: 16 }, (_, index) => ({ pressed: buttons.includes(index) })),
  } as unknown as Gamepad
}

function host(options: Parameters<typeof useFocusGrid>[0] = {}) {
  const clicks: string[] = []
  let grid: ReturnType<typeof useFocusGrid> | null = null
  const wrapper = mount(defineComponent({
    setup() {
      grid = useFocusGrid(options)
      return () => h('div', { class: 'wall' }, [0, 1, 2, 3, 4, 5].map((index) =>
        h('button', {
          type: 'button',
          'data-focus-item': '',
          'data-id': String(index),
          onClick: () => clicks.push(String(index)),
        }, `Tile ${index}`)))
    },
  }), { attachTo: document.body })
  for (const node of Array.from(document.querySelectorAll<HTMLElement>('[data-focus-item]'))) {
    const index = Number(node.dataset.id)
    const rect = WALL[index]!
    node.getBoundingClientRect = () => ({
      left: rect.left, top: rect.top, width: rect.width, height: rect.height,
      right: rect.left + rect.width, bottom: rect.top + rect.height, x: rect.left, y: rect.top, toJSON: () => ({}),
    }) as DOMRect
  }
  return { wrapper, clicks, grid: grid as unknown as ReturnType<typeof useFocusGrid> }
}

function tile(id: number): HTMLElement {
  return document.querySelector<HTMLElement>(`[data-id="${id}"]`)!
}

describe('useFocusGrid', () => {
  beforeEach(() => {
    frames = []
    pads.value = []
    vi.stubGlobal('requestAnimationFrame', (callback: () => void) => {
      frames.push(callback)
      return frames.length
    })
    Object.defineProperty(navigator, 'getGamepads', { configurable: true, value: () => pads.value })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    document.body.innerHTML = ''
  })

  it('moves the ring with the arrows, consumes the key, and leaves a dead direction alone', () => {
    const { wrapper } = host()
    tile(0).focus()
    expect(arrow('ArrowRight')).toBe(true)
    expect(document.activeElement).toBe(tile(1))
    // Down keeps the column: tile 1 to tile 4, then left to tile 3.
    expect(arrow('ArrowDown')).toBe(true)
    expect(document.activeElement).toBe(tile(4))
    expect(arrow('ArrowLeft')).toBe(true)
    expect(document.activeElement).toBe(tile(3))
    // Top-left has nothing above it: the key is not eaten.
    tile(0).focus()
    expect(arrow('ArrowUp')).toBe(false)
    expect(document.activeElement).toBe(tile(0))
    wrapper.unmount()
  })

  it('exposes the focused tile as a ref that follows moves and focus changes, and survives blur (#267)', () => {
    const { wrapper, grid } = host()
    expect(grid.focused.value).toBeNull()
    expect(grid.focusFirst()).toBe(true)
    expect(grid.focused.value).toBe(tile(0))
    expect(arrow('ArrowRight')).toBe(true)
    expect(grid.focused.value).toBe(tile(1))
    // A click or script focus (focusin) moves the ref as well.
    tile(3).focus()
    expect(grid.focused.value).toBe(tile(3))
    // Losing focus keeps the last tile so a readout does not blank.
    tile(3).blur()
    expect(document.activeElement).toBe(document.body)
    expect(grid.focused.value).toBe(tile(3))
    wrapper.unmount()
  })

  it('activates the focused tile once on Enter and calls onBack on Escape', () => {
    const back = vi.fn()
    const { wrapper, clicks } = host({ onBack: back })
    tile(2).focus()
    const enter = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
    document.dispatchEvent(enter)
    expect(clicks).toEqual(['2'])
    expect(enter.defaultPrevented).toBe(true)
    expect(arrow('Escape')).toBe(true)
    expect(back).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('routes rushes from the pad: a direction moves, A activates, B release goes back', () => {
    const back = vi.fn()
    const { wrapper, clicks } = host({ onBack: back })
    tile(0).focus()
    // Right (button 15): a held press fires one edge.
    pads.value = [pad([15])]
    pump()
    pump()
    expect(document.activeElement).toBe(tile(1))
    pads.value = [pad([])]
    pump()
    // A (button 0).
    pads.value = [pad([0])]
    pump()
    expect(clicks).toEqual(['1'])
    pads.value = [pad([])]
    pump()
    // B press then release is a tap.
    pads.value = [pad([1])]
    pump()
    pads.value = [pad([])]
    pump()
    expect(back).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('leaves typing in an input to the input', () => {
    const { wrapper, clicks } = host()
    const input = document.createElement('input')
    document.body.appendChild(input)
    input.focus()
    const event = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
    input.dispatchEvent(event)
    expect(clicks).toEqual([])
    expect(event.defaultPrevented).toBe(false)
    wrapper.unmount()
  })
})
