import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'
import type { UpdateInfo } from '@/api/types'

// The card reads the update store and the status snapshot. Only the snapshot
// the card is handed matters, so both answer with the smallest shape.
const state = vi.hoisted(() => ({ info: null as UpdateInfo | null }))

vi.mock('@/composables/useUpdates', () => ({
  useUpdatesStore: () => ({
    info: ref(state.info),
    jobActive: ref(Boolean(state.info?.job && ['downloading', 'installing', 'restarting'].includes(state.info.job.status))),
    checking: ref(false),
    check: vi.fn(),
    install: vi.fn(),
    dismiss: vi.fn(),
  }),
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ status: ref({ version: '0.17.0' }) }),
}))

import UpdateCard from '@/components/settings/UpdateCard.vue'

function card(overrides: Partial<UpdateInfo> = {}) {
  state.info = {
    current: '0.17.0',
    latest: '0.17.0',
    available: false,
    ahead: false,
    checked_at: '2026-12-07T22:30:00Z',
    ...overrides,
  } as UpdateInfo
  return mount(UpdateCard)
}

describe('the app update card', () => {
  it('names itself after the app when the dialog asks for that', () => {
    state.info = { current: '0.17.0', latest: '0.17.0', available: false } as UpdateInfo
    const wrapper = mount(UpdateCard, { props: { heading: 'RomMArcade' } })
    expect(wrapper.find('h3').text()).toBe('RomMArcade')
    // The name is not then repeated by the version line.
    expect(wrapper.find('.card-head .sub').text()).toBe('Version 0.17.0 on this machine · latest release 0.17.0.')
  })

  it('puts the up-to-date message in a neutral box beside its actions', () => {
    const wrapper = card()
    const box = wrapper.find('.bios-banner')
    expect(box.classes('info')).toBe(true)
    expect(box.text()).toContain('looks at GitHub once every few hours')
    expect(box.findAll('button').map((button) => button.text())).toContain('Check now')
  })

  it('shows a failed check as a red box', () => {
    const wrapper = card({ error: 'GitHub could not be reached.' })
    const box = wrapper.find('.bios-banner')
    expect(box.classes('bad')).toBe(true)
    expect(box.text()).toContain('GitHub could not be reached.')
  })

  it('reports a finished install in a green box with its actions', () => {
    const wrapper = card({ job: { status: 'done', message: 'RomMArcade 0.18.0 is installed.' } as UpdateInfo['job'] })
    const box = wrapper.find('.bios-banner')
    expect(box.classes('ok')).toBe(true)
    expect(box.text()).toContain('RomMArcade 0.18.0 is installed.')
    expect(box.findAll('button').map((button) => button.text())).toContain('Reload')
  })

  it('drops Reload and says how to restart when the app cannot restart itself', () => {
    const message = 'The update is installed. This process is still running the old build. Restart the RomMArcade service to run the new one.'
    const wrapper = card({ job: { status: 'done', message, restart_required: true } as UpdateInfo['job'] })

    const box = wrapper.find('.bios-banner')
    expect(box.classes('ok')).toBe(true)
    expect(box.findAll('button').map((button) => button.text())).not.toContain('Reload')
    expect(wrapper.text()).toContain(
      "RomMArcade can't restart itself here, so this page is still the old build. Start it again the same way you started it.",
    )
  })

  it('reports a failed install in a red box with a retry', () => {
    const wrapper = card({ job: { status: 'error', error: 'The download was cut off.' } as UpdateInfo['job'] })
    const box = wrapper.find('.bios-banner')
    expect(box.classes('bad')).toBe(true)
    expect(box.text()).toContain('The download was cut off.')
    expect(box.findAll('button').map((button) => button.text())).toContain('Try again')
  })

  it('calls an older build of the same version a newer build, not "up to date"', () => {
    // #62: two builds of one version both said 0.19.1, and the card called the
    // older one current.  The provider marks it `rebuild`; the card must not.
    const wrapper = card({
      current: '0.19.1',
      current_build: 'abc1234',
      latest: '0.19.1',
      build: 'def5678',
      available: true,
      rebuild: true,
      install_note: 'Same version, newer build — reinstall to get def5678.',
    })
    expect(wrapper.find('.chip').text()).toBe('Newer build')
    expect(wrapper.text()).toContain('Same version, newer build — reinstall to get def5678.')
    expect(wrapper.text()).not.toContain('Up to date')
  })

  it('stays green when the version and the build both match', () => {
    const wrapper = card({
      current: '0.19.1',
      current_build: 'abc1234',
      latest: '0.19.1',
      build: 'abc1234',
      available: false,
      rebuild: false,
    })
    expect(wrapper.find('.chip').text()).toBe('Up to date')
  })
})
