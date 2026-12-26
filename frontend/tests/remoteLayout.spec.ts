import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ControllerView from '@/kiosk/ControllerView.vue'
import { padLayout, remoteKeys } from '@/lib/padLayouts'

const tv = vi.hoisted(() => ({ on: true }))
vi.mock('@/lib/tauri', async (original) => ({ ...(await original<object>()), isTv: () => tv.on }))
afterEach(() => { tv.on = true })

const open = (profile: string, platform = 'NES', key = 'nes') => mount(ControllerView, {
  props: { profile, platform, layout: padLayout([key]), startEnds: false },
})

describe("a TV remote's layout", () => {
  it('says what it does in the games, and what it lacks', async () => {
    const page = open('keyboard')
    expect(page.get('h2').text()).toBe('TV remote')
    expect(page.findAll('dl div').map((one) => one.text())).toEqual(['ArrowsD-pad', 'OKStart', 'BackA'])
    expect(page.get('.bp-pad-note').text()).toContain('Needs a controller: B, Select.')
    await page.findAll('[role=tab]')[1]!.trigger('click')
    expect(page.get('dl').text()).toContain('Hold: menu')
  })
  it('names no button wrongly where a platform has none for Back, or no layout', () => {
    expect(remoteKeys(padLayout(['atari2600'])).keys[2]!.does).toBe('Nothing')
    expect(remoteKeys(padLayout(['atari2600'])).missing).toContain('Fire')
    expect(remoteKeys(undefined).keys[1]!.does).toBe('Start')
  })
  it('gives way to a controller, and to a keyboard off the TV', () => {
    expect(open('xbox').get('h2').text()).toBe('Xbox controller')
    tv.on = false
    expect(open('keyboard').get('h2').text()).toBe('Keyboard')
  })
})
