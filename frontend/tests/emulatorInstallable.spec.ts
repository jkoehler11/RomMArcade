import { describe, expect, it } from 'vitest'
import { installable, notInstallableLine } from '@/lib/emulatorState'

describe('installable', () => {
  it('is true only when an install method applies to this machine', () => {
    // Standalone PCSX2 on Android: every method is for another system.
    expect(installable({ install_methods: [{ applicable: false }, { applicable: false }] })).toBe(false)
    expect(installable({ install_methods: [] })).toBe(false)
    expect(installable({})).toBe(false)
    // RetroArch on Android: the Play Store method applies, even if done by hand.
    expect(installable({ install_methods: [{ applicable: false }, { applicable: true }] })).toBe(true)
  })

  it('names the phone when the phone has no build', () => {
    expect(notInstallableLine(true)).toBe('No Android version')
    expect(notInstallableLine(false)).toBe('Not available for this system')
  })
})
