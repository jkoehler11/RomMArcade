/**
 * #44 follow-up: a stranger's screenshot of About must name the build.
 *
 * `/api/status.version` stays the bare number (the updater and `USER_AGENT`
 * depend on it); the CI stamp is a separate `build` key rendered in the same
 * fact, so nothing about the four-fact grid moves.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type DOMWrapper } from '@vue/test-utils'
import { ref } from 'vue'

const state = vi.hoisted(() => ({ status: null as unknown as { value: Record<string, unknown> } }))

vi.mock('@/composables/useStatus', () => ({ useStatusStore: () => ({ status: state.status }) }))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/api/client', () => ({ api: { log: async () => ({ lines: [] }) } }))

import AboutSettings from '@/components/settings/AboutSettings.vue'

function mountView() {
  return mount(AboutSettings, {
    global: { stubs: { UpdateCard: true, Dialog: true } },
  })
}

describe('AboutSettings version line', () => {
  beforeEach(() => {
    state.status = ref({ product: 'RomMArcade', version: '0.19.1', tagline: '' })
  })

  it('shows the build stamp beside the version when the build carries one', () => {
    state.status = ref({ product: 'RomMArcade', version: '0.19.1', build: 'abc1234', tagline: '' })

    const wrapper = mountView()

    expect(wrapper.text()).toContain('0.19.1 (abc1234)')
  })

  it('shows the bare version in a checkout, with no empty parentheses', () => {
    const wrapper = mountView()

    expect(wrapper.text()).toContain('0.19.1')
    expect(wrapper.text()).not.toContain('(')
  })

  it('renders the Data fact from the status payload rather than a fixed path (#472)', () => {
    const windows = 'C:\\Users\\james\\AppData\\Local\\RomMArcade'
    state.status = ref({ product: 'RomMArcade', version: '0.21.13', tagline: '', data_dir: windows })
    const win = mountView()
    expect(win.text()).toContain(windows)
    expect(win.text()).not.toContain('~/.local/share/rommarcade')

    const linux = '/home/james/custom-xdg-data/rommarcade'
    state.status = ref({ product: 'RomMArcade', version: '0.21.13', tagline: '', data_dir: linux })
    const lin = mountView()
    expect(lin.text()).toContain(linux)
    expect(lin.text()).not.toContain(windows)
  })

  it('shows the no-value glyph when the payload carries no data_dir', () => {
    const wrapper = mountView()

    const data = wrapper.findAll('.fact').find((node: DOMWrapper<Element>) => node.find('.k').text() === 'Data')
    expect(data?.find('.v').text()).toBe('—')
  })
})
