/** The app from a TV remote: which control the ring goes to, and what Back does. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import Select from 'primevue/select'
import { defineComponent, h, ref } from 'vue'

const shell = vi.hoisted(() => ({ tv: true }))
vi.mock('@/lib/tauri', async (original) => ({ ...(await original<object>()), isTv: () => shell.tv }))
vi.mock('@/composables/useStatus', () => ({ useStatusStore: () => ({ status: ref(null) }) }))

const keyboard = vi.hoisted(() => vi.fn(async () => ({})))
vi.mock('@/api/client', () => ({ api: { androidKeyboard: keyboard } }))

import { nearestBox, useTvNavigation, type Box } from '@/composables/useTvNavigation'
import { onTvBack, pressTvBack } from '@/lib/tvBack'

const box = (left: number, top: number, width: number, height: number): Box =>
  ({ left, top, right: left + width, bottom: top + height })

describe('nearestBox', () => {
  const search = box(0, 0, 900, 40)
  const covers = [0, 1, 2, 3].map((column) => box(column * 220, 80, 200, 260))

  it('goes from a wide box to the first cover under it, and back', () => {
    expect(nearestBox(search, covers, 'down')).toBe(0)
    expect(nearestBox(covers[3]!, [search], 'up')).toBe(0)
  })

  it('stays in the row and in the column', () => {
    const below = covers.map((cover) => box(cover.left, 360, 200, 260))
    expect(nearestBox(covers[1]!, [...covers, ...below], 'right')).toBe(2)
    expect(nearestBox(covers[1]!, [...covers, ...below], 'left')).toBe(0)
    expect(nearestBox(covers[2]!, [...covers, ...below], 'down')).toBe(6)
  })

  it('finds nothing where there is nothing', () => {
    expect(nearestBox(covers[0]!, covers, 'left')).toBe(-1)
    expect(nearestBox(covers[0]!, covers, 'up')).toBe(-1)
  })
})

describe('useTvNavigation', () => {
  const onBack = vi.fn(() => true)
  let page: ReturnType<typeof mount> | undefined

  function show(body: string): void {
    const Page = defineComponent({
      setup() {
        useTvNavigation({ enabled: shell.tv, ownPad: () => true, onBack })
        return () => h('main', { innerHTML: body })
      },
    })
    page = mount(Page, { attachTo: document.body })
    // happy-dom lays nothing out: each control says where it is.
    for (const element of document.querySelectorAll<HTMLElement>('[data-at]')) {
      const [x = 0, y = 0] = element.dataset.at!.split(',').map(Number)
      const rect = { left: x, top: y, right: x + 50, bottom: y + 20, width: 50, height: 20 } as DOMRect
      element.getBoundingClientRect = () => rect
      element.getClientRects = () => [rect] as unknown as DOMRectList
    }
  }
  const press = (key: string): KeyboardEvent => {
    const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })
    ;(document.activeElement ?? document.body).dispatchEvent(event)
    return event
  }
  const at = (): string => (document.activeElement as HTMLElement | null)?.id || ''

  beforeEach(() => {
    shell.tv = true
    Element.prototype.scrollIntoView = vi.fn()
  })
  afterEach(() => {
    page?.unmount()
    page = undefined
    onBack.mockClear()
  })

  it('starts on the page, not on its menu, and moves by where things are', () => {
    show('<nav><a id="nav" href="#" data-at="0,0">Library</a></nav><button id="a" data-at="100,0">A</button><button id="b" data-at="100,40">B</button><button id="off" disabled data-at="100,20">Off</button>')
    press('ArrowDown')
    expect(at()).toBe('a')
    expect(press('ArrowDown').defaultPrevented).toBe(true)
    expect(at()).toBe('b')
    press('ArrowUp')
    press('ArrowLeft')
    expect(at()).toBe('nav')
  })

  it('stays inside an open dialog, and Back closes it', () => {
    show('<button id="a" data-at="0,0">A</button><div role="dialog"><button id="yes" data-at="0,40">Yes</button><button id="no" data-at="60,40">No</button></div>')
    const escaped = vi.fn()
    document.querySelector('[role="dialog"]')!.addEventListener('keydown', (event) => escaped((event as KeyboardEvent).key))
    press('ArrowDown')
    expect(at()).toBe('yes')
    press('ArrowUp')
    expect(at()).toBe('yes')
    expect(pressTvBack()).toBe(true)
    expect(escaped).toHaveBeenCalledWith('Escape')
    expect(onBack).not.toHaveBeenCalled()
  })

  it('leaves a list its arrows, a text its cursor, and gives a switch its OK', () => {
    show('<div id="list" role="combobox" aria-expanded="true" tabindex="0" data-at="0,0"></div><input id="text" value="abc" data-at="0,40"><input id="switch" type="checkbox" data-at="0,80">')
    document.getElementById('list')!.focus()
    expect(press('ArrowDown').defaultPrevented).toBe(false)
    document.getElementById('text')!.focus()
    expect(press('ArrowRight').defaultPrevented).toBe(false)
    press('ArrowDown')
    expect(at()).toBe('switch')
    press('Enter')
    expect((document.getElementById('switch') as HTMLInputElement).checked).toBe(true)
  })

  it('scrolls at the end of a page instead of going to the menu beside it', () => {
    show('<aside><a id="menu" href="#" data-at="0,300">Settings</a></aside><button id="last" data-at="100,100">Save</button>')
    document.getElementById('last')!.focus()
    press('ArrowDown')
    expect(at()).toBe('last')
    press('ArrowLeft')
    expect(at()).toBe('menu')
    press('ArrowUp')
    expect(at()).toBe('menu')
  })

  it('finds the button again that was off while it worked', () => {
    show('<button id="a" data-at="0,0">A</button><button id="b" data-at="0,40">Install</button><button id="c" data-at="0,80">C</button>')
    const button = document.getElementById('b') as HTMLButtonElement
    const pressed = vi.fn()
    button.addEventListener('click', pressed)
    button.focus()
    button.blur()
    press('Enter')
    expect(at()).toBe('b')
    expect(pressed).toHaveBeenCalledOnce()
    button.blur()
    press('ArrowDown')
    expect(at()).toBe('c')
  })

  it('opens the keyboard on OK, not on the way past a field', () => {
    show('<button id="a" data-at="0,0">A</button><input id="text" inputmode="url" data-at="0,40">')
    const text = document.getElementById('text') as HTMLInputElement
    press('ArrowDown')
    press('ArrowDown')
    expect(at()).toBe('text')
    expect(text.inputMode).toBe('none')
    expect(keyboard).not.toHaveBeenCalled()
    expect(press('Enter').defaultPrevented).toBe(true)
    expect(text.inputMode).toBe('url')
    expect(at()).toBe('text')
    // The keyboard takes half the page: its Enter is the page's.
    const height = window.innerHeight
    vi.stubGlobal('innerHeight', height / 2)
    expect(press('Enter').defaultPrevented).toBe(false)
    expect(keyboard).toHaveBeenCalledOnce()
    vi.unstubAllGlobals()
  })

  it('opens, walks and picks from a list, which Android gives no keys', async () => {
    show('')
    const agent = vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('Mozilla/5.0 (Linux; Android 11; SmartTV 4K)')
    const picked = ref('a')
    const list = mount(defineComponent({
      setup: () => () => h(Select, {
        modelValue: picked.value, 'onUpdate:modelValue': (value: string) => { picked.value = value },
        options: ['a', 'b', 'c'],
      }),
    }), { attachTo: document.body, global: { plugins: [PrimeVue] } })
    const box = list.find('[role="combobox"]').element as HTMLElement
    const open = () => box.getAttribute('aria-expanded') === 'true'
    box.focus()
    press('Enter')
    await flushPromises()
    expect(open()).toBe(true)
    press('ArrowDown')
    await flushPromises()
    press('ArrowDown')
    await flushPromises()
    press('Enter')
    await vi.waitFor(() => expect(open()).toBe(false))
    expect(picked.value).toBe('c')
    press('Enter')
    await flushPromises()
    press('ArrowUp')
    pressTvBack()
    await vi.waitFor(() => expect(open()).toBe(false))
    expect(picked.value).toBe('c')
    list.unmount()
    agent.mockRestore()
  })

  it('asks the page what Back means when nothing is open', () => {
    show('<button id="a" data-at="0,0">A</button>')
    expect(pressTvBack()).toBe(true)
    expect(onBack).toHaveBeenCalledOnce()
  })

  it('changes no key on a desktop', () => {
    shell.tv = false
    show('<button id="a" data-at="0,0">A</button>')
    expect(press('ArrowDown').defaultPrevented).toBe(false)
    expect(at()).toBe('')
  })
})

describe('Back on a TV', () => {
  it('asks the newest first and stops at the one that takes it', () => {
    const asked: string[] = []
    const stops = [
      onTvBack(() => { asked.push('page'); return true }),
      onTvBack(() => { asked.push('sheet'); return false }),
    ]
    expect(pressTvBack()).toBe(true)
    expect(asked).toEqual(['sheet', 'page'])
    stops.forEach((stop) => stop())
    expect(pressTvBack()).toBe(false)
  })
})
