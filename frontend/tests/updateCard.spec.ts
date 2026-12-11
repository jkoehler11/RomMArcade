import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'
import type { UpdateInfo } from '@/api/types'

// The card reads the update store and the status snapshot. Only the snapshot
// the card is handed matters, so both answer with the smallest shape.
const state = vi.hoisted(() => ({ info: null as UpdateInfo | null, status: null as unknown as { value: Record<string, unknown> } }))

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
  useStatusStore: () => ({ status: state.status }),
}))

import UpdateCard from '@/components/settings/UpdateCard.vue'

function card(overrides: Partial<UpdateInfo> = {}, status: Record<string, unknown> = { version: '0.17.0' }) {
  state.status = ref(status)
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
    state.status = ref({ version: '0.17.0' })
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
      state_note: 'The 0.19.1 release was built again after this copy.',
    })
    expect(wrapper.find('.chip').text()).toBe('Newer build')
    expect(wrapper.text()).toContain('The 0.19.1 release was built again after this copy.')
    expect(wrapper.text()).not.toContain('Up to date')
  })

  it('names the build being offered, not only the version both sides share', () => {
    // The rebuild state's version line is the only place the target build
    // appears once the hint stops printing a hash (#105).
    const wrapper = card({
      current: '0.20.0',
      current_build: 'aaae71d',
      latest: '0.20.0',
      build: '047cc79',
      available: true,
      rebuild: true,
      state_note: 'The 0.20.0 release was built again after this copy.',
    })
    expect(wrapper.find('.card-head .sub').text()).toBe(
      'Version 0.20.0 on this machine · latest release 0.20.0 (047cc79).',
    )
    // And with the running stamp present, the same line names both builds — the
    // shape the rc1 cohort sees, where the duplicate is visible.
    const stamped = card({
      current: '0.20.0',
      current_build: 'aaae71d',
      latest: '0.20.0',
      build: '047cc79',
      available: true,
      rebuild: true,
    }, { version: '0.20.0', build: 'aaae71d' })
    expect(stamped.find('.card-head .sub').text()).toBe(
      'Version 0.20.0 (aaae71d) on this machine · latest release 0.20.0 (047cc79).',
    )
  })

  it('offers the newer build rather than a fresh install or a platform runner', () => {
    const asset = { name: 'RomMArcade-0.20.0-linux-x86_64.AppImage', size: 1 }
    const mac = card({ current: '0.20.0', latest: '0.20.0', available: true, rebuild: true, install_kind: 'macos', asset })
    expect(mac.findAll('button').map((button) => button.text())).toContain('Install the newer build')
    const win = card({ current: '0.20.0', latest: '0.20.0', available: true, rebuild: true, install_kind: 'windows', asset })
    const labels = win.findAll('button').map((button) => button.text())
    expect(labels).toContain('Install the newer build')
    expect(labels).not.toContain('Run installer')
  })

  it('draws no primary button when the release has nothing for this platform', () => {
    // The state note says there is no build; a greyed "Install update" beside it
    // would be the card contradicting itself, and docs/updating.md promises this
    // button is absent (#114).
    const wrapper = card({
      current: '0.20.0',
      latest: '0.20.1',
      available: true,
      can_install: false,
      asset: null,
      install_note: '',
      state_note: 'The RomMArcade 0.20.1 release has no build for this platform yet.',
    })
    expect(wrapper.findAll('button').map((button) => button.text())).not.toContain('Install update')
    expect(wrapper.text()).toContain('no build for this platform yet')
    expect(wrapper.text()).not.toContain('Replaces this AppImage')
  })

  it('keeps the disabled button where the note names something fixable', () => {
    // A source checkout is not a missing release: the note says what to do, and
    // the greyed button is the thing being explained.
    const wrapper = card({
      current: '0.20.0',
      latest: '0.20.1',
      available: true,
      can_install: false,
      asset: { name: 'RomMArcade-0.20.1-linux-x86_64.AppImage', size: 1 },
      install_note: 'This copy does not run from an AppImage, so it has no file to replace.',
    })
    const install = wrapper.findAll('button').find((button) => button.text() === 'Install update')
    expect(install).toBeDefined()
    expect(install?.attributes('disabled')).toBeDefined()
  })

  it('draws no notes block at all when the body cleaned to nothing', () => {
    // An empty body can mean the release notes held only the identity line,
    // which the formatter drops — so there is nothing to say, and a
    // "no notes" placeholder would be a guess about which case this is.
    const wrapper = card({ current: '0.19.1', latest: '0.20.0', available: true, notes: '' })
    expect(wrapper.find('.update-notes').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('no notes')
  })

  it('puts the chip\'s explanation under the version line, not under the button', () => {
    const wrapper = card({
      current: '0.20.0',
      current_build: 'aaae71d',
      latest: '0.20.0',
      build: '047cc79',
      available: true,
      rebuild: true,
      state_note: 'The 0.20.0 release was built again after this copy.',
      install_note: 'Replaces this AppImage and reopens RomMArcade.',
    })
    const note = wrapper.find('.card-head .state-note')
    expect(note.exists()).toBe(true)
    expect(note.text()).toBe('The 0.20.0 release was built again after this copy.')
    // The button's sentence is a different one, and it stays by the button.
    expect(wrapper.find('.card-head').text()).not.toContain('Replaces this AppImage')
    expect(wrapper.text()).toContain('Replaces this AppImage and reopens RomMArcade.')
  })

  it('shows no state note when the chip raises no question', () => {
    const wrapper = card({ current: '0.20.0', latest: '0.20.0', available: false })
    expect(wrapper.find('.state-note').exists()).toBe(false)
  })

  it('draws no button hint in the states that have no button', () => {
    // `install_note` is populated in every state, so rendering it
    // unconditionally put "Replaces this AppImage and reopens RomMArcade." under
    // an `Up to date` chip with no primary action (qa's sweep).
    for (const state of [
      { current: '0.20.0', latest: '0.20.0', available: false },
      { current: '0.20.0', latest: '0.19.1', available: false, ahead: true },
      { current: '0.20.0', latest: '', available: false, error: "GitHub couldn't be reached." },
    ]) {
      const wrapper = card({ ...state, install_note: 'Replaces this AppImage and reopens RomMArcade.' } as Partial<UpdateInfo>)
      expect(wrapper.text()).not.toContain('Replaces this AppImage')
    }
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