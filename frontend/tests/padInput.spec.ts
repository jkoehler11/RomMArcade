/**
 * The desktop pages' controller source (#623): one press is one event, and
 * the app's reader is exclusive once it can see a pad (#366).
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { mount } from '@vue/test-utils'

const status = ref<Record<string, unknown>>({})
vi.mock('@/composables/useStatus', () => ({ useStatusStore: () => ({ status }) }))

import { focusStep, usePadInput } from '@/composables/usePadInput'

function pad(buttons: number[], axes: number[] = [0, 0]) {
  return { index: 0, id: 'pad', axes, buttons: Array.from({ length: 16 }, (_, index) => ({ pressed: buttons.includes(index) })) } as unknown as Gamepad
}

function host(onEvent: (event: string) => void) {
  let api: ReturnType<typeof usePadInput> | null = null
  const wrapper = mount(defineComponent({
    setup() {
      api = usePadInput(onEvent)
      return () => h('div')
    },
  }))
  return { wrapper, api: api! }
}

describe('usePadInput', () => {
  afterEach(() => {
    status.value = {}
    vi.restoreAllMocks()
  })

  it('reports a held D-pad press once and A on its own edge', () => {
    const events: string[] = []
    const { api, wrapper } = host((event) => events.push(event))
    api.poll([pad([15])])
    api.poll([pad([15])])
    api.poll([pad([])])
    api.poll([pad([0])])
    api.poll([pad([], [-0.9, 0])])
    expect(events).toEqual(['right', 'a', 'left', 'a-release'])
    wrapper.unmount()
  })

  it('a Nintendo profile takes the east button as A', () => {
    const events: string[] = []
    const wrapper = mount(defineComponent({
      setup() {
        const api = usePadInput((event) => events.push(event), { profile: () => 'nintendo' })
        api.poll([pad([1])])
        return () => h('div')
      },
    }))
    expect(events).toEqual(['a'])
    wrapper.unmount()
  })

  it('the engine is not read while the app reader sees a pad', () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(() => new Promise(() => {}))
    status.value = { pad: { bridge: true, pads: 1 } }
    const events: string[] = []
    const { api, wrapper } = host((event) => events.push(event))
    api.poll([pad([15])])
    expect(events).toEqual([])
    wrapper.unmount()
  })

  it('hands on the edges the app reader delivers', async () => {
    status.value = { pad: { bridge: true, pads: 1 } }
    const fetchMock = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response(JSON.stringify({ pads: 1, edges: [{ seq: 1, name: 'down' }, { seq: 2, name: 'a' }] })))
      .mockImplementation(() => new Promise(() => {}))
    const events: string[] = []
    const { wrapper } = host((event) => events.push(event))
    await vi.waitFor(() => expect(events).toEqual(['down', 'a']))
    expect(String(fetchMock.mock.calls[0][0])).toContain('/api/pad/edges?since=0')
    await vi.waitFor(() => expect(String(fetchMock.mock.calls[1]?.[0])).toContain('since=2'))
    wrapper.unmount()
  })
})

describe('focusStep', () => {
  it('walks the controls in order and wraps at both ends', () => {
    document.body.innerHTML = '<div id="r"><button id="a">a</button><button disabled>x</button><button id="b">b</button></div>'
    const root = document.getElementById('r')
    focusStep(root, 1)
    expect(document.activeElement?.id).toBe('a')
    focusStep(root, 1)
    expect(document.activeElement?.id).toBe('b')
    focusStep(root, 1)
    expect(document.activeElement?.id).toBe('a')
    focusStep(root, -1)
    expect(document.activeElement?.id).toBe('b')
    document.body.innerHTML = ''
  })
})
