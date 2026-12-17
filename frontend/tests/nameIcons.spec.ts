import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { emulatorIcon } from '@/lib/emulatorIcons'
import EmulatorNameIcon from '@/components/ui/EmulatorNameIcon.vue'
import PlatformNameIcon from '@/components/ui/PlatformNameIcon.vue'

describe('emulator icons', () => {
  it('resolves ids, display names and launcher aliases', () => {
    expect(emulatorIcon('retroarch')).toBeTruthy()
    expect(emulatorIcon('RetroArch')).toBe(emulatorIcon('retroarch'))
    expect(emulatorIcon('mGBA')).toBe(emulatorIcon('mgba'))
    expect(emulatorIcon('shadps4')).toBe(emulatorIcon('shadps5'))
    expect(emulatorIcon('lime3ds')).toBe(emulatorIcon('azahar'))
  })

  it('has no icon for an unknown emulator instead of a placeholder', () => {
    expect(emulatorIcon('not-an-emulator')).toBe('')
    expect(emulatorIcon('')).toBe('')
  })
})

describe('PlatformNameIcon', () => {
  it('asks for the platform icon and passes the folder slug as alternate', () => {
    const wrapper = mount(PlatformNameIcon, {
      props: { platform: { slug: 'GBA', fs_slug: 'gba' } },
    })
    const img = wrapper.get('img')
    expect(img.attributes('src')).toBe('/api/platform-icon/gba')
    expect(img.attributes('alt')).toBe('')

    const withAlt = mount(PlatformNameIcon, {
      props: { platform: { slug: 'ps1', fs_slug: 'psx' } },
    })
    expect(withAlt.get('img').attributes('src')).toBe('/api/platform-icon/ps1?alt=psx')
  })

  it('removes itself when the endpoint has no icon', async () => {
    const wrapper = mount(PlatformNameIcon, { props: { slug: 'homebrew' } })
    await wrapper.get('img').trigger('error')
    expect(wrapper.find('img').exists()).toBe(false)
  })
})

describe('EmulatorNameIcon', () => {
  it('renders the bundled icon for a known emulator', () => {
    const wrapper = mount(EmulatorNameIcon, { props: { id: 'dolphin', name: 'Dolphin' } })
    expect(wrapper.get('img').attributes('src')).toBeTruthy()
  })

  it('renders nothing for an unknown emulator', () => {
    const wrapper = mount(EmulatorNameIcon, { props: { id: 'unknown', name: 'Unknown' } })
    expect(wrapper.find('img').exists()).toBe(false)
  })

  it('puts the contrast chip on the mid-tone icons and not on the bright ones', () => {
    for (const id of ['xenia', 'xenia-emu', 'mgba', 'flycast', 'xemu', 'retroarch', 'snes9x', 'desmume', 'rpcs3', 'shadps4', 'shadps5']) {
      const wrapper = mount(EmulatorNameIcon, { props: { id } })
      expect(wrapper.get('img').classes(), id).toContain('on-plate')
    }
    for (const id of ['pcsx2', 'pcsx2-qt', 'cemu', 'dolphin', 'mame', 'ppsspp', 'duckstation', 'azahar']) {
      const wrapper = mount(EmulatorNameIcon, { props: { id } })
      expect(wrapper.get('img').classes(), id).not.toContain('on-plate')
    }
  })
})
