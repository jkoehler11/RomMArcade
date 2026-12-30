import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { apkMethod, finishSetup, installLabel, installSource, installable, notInstallableLine, pendingSetup, uninstallQuestion, uninstallable } from '@/lib/emulatorState'

describe('installable', () => {
  it('is true only when an install method applies to this machine', () => {
    // Standalone PCSX2 on Android: every method is for another system.
    expect(installable({ install_methods: [{ applicable: false }, { applicable: false }] })).toBe(false)
    expect(installable({ install_methods: [] })).toBe(false)
    expect(installable({})).toBe(false)
    // RetroArch on Android: the Play Store method applies, even though it is
    // done by hand and the app only opens the store page.
    expect(installable({
      install_methods: [{ applicable: true, available: true, type: 'flatpak' }],
    })).toBe(true)
  })

  it('offers the Play Store for a manual Android method instead of an install job', () => {
    const retroarch = {
      install_methods: [{
        id: 'android',
        type: 'manual',
        applicable: true,
        available: false,
        source: 'https://play.google.com/store/apps/details?id=com.retroarch',
      }],
    }
    expect(installable(retroarch)).toBe(false)
    expect(installable(retroarch, true)).toBe(true)
    expect(installSource(retroarch, true)).toBe('https://play.google.com/store/apps/details?id=com.retroarch')
    expect(installSource(retroarch, false)).toBeNull()
    expect(installLabel(retroarch, true)).toBe('Play Store')
  })

  it('names a non-Play download page as an open page', () => {
    const armsx2 = {
      install_methods: [{
        type: 'manual',
        applicable: true,
        available: false,
        source: 'https://github.com/ARMSX2/ARMSX2/releases',
      }],
    }
    expect(installLabel(armsx2, true)).toBe('Open page')
    expect(installSource(armsx2, true)).toBe('https://github.com/ARMSX2/ARMSX2/releases')
  })

  it('keeps a download job ahead of the manual page on Android', () => {
    const row = {
      install_methods: [
        { type: 'manual', applicable: true, available: false, source: 'https://example.test/app' },
        { type: 'flatpak', applicable: true, available: true },
      ],
    }
    expect(installSource(row, true)).toBeNull()
    expect(installLabel(row, true)).toBe('Install')
  })

  it('names the phone when the phone has no build', () => {
    expect(notInstallableLine(true)).toBe('No Android version')
    expect(notInstallableLine(false)).toBe('Not available for this system')
  })
})

describe('uninstallable', () => {
  const row = (install: { kind?: string; removable?: boolean }) => ({ installed: true, installs: [install] })

  it('covers what EmuLibrary can remove', () => {
    expect(uninstallable(row({ kind: 'flatpak' }))).toBe(true)
    expect(uninstallable(row({ kind: 'appimage' }))).toBe(true)
    expect(uninstallable(row({ kind: 'native', removable: true }))).toBe(true)
  })

  it('leaves system installs alone', () => {
    expect(uninstallable(row({ kind: 'native', removable: false }))).toBe(false)
    expect(uninstallable(row({ kind: 'native' }))).toBe(false)
    expect(uninstallable({ installed: false, installs: [] })).toBe(false)
  })
})

describe('uninstallQuestion', () => {
  it('says that Windows may ask, for what winget removes', () => {
    expect(uninstallQuestion({ name: 'Ruffle', installs: [{ manager: 'winget' }] }, 'this PC')).toContain('Windows may ask for permission.')
    expect(uninstallQuestion({ name: 'Dolphin', installs: [{}] }, 'this PC')).toBe('Remove Dolphin from this PC? Its saves and settings stay where they are.')
  })
})

describe('the steps done once inside an Android emulator', () => {
  beforeEach(() => localStorage.clear())

  it('are asked for until they are ticked off, once for every platform sharing them', () => {
    expect(pendingSetup(undefined)).toEqual([])
    expect(pendingSetup(['Choose the ROMs folder.', 'Put apple2.zip in bios/appleii.'])).toHaveLength(2)
    finishSetup(['Choose the ROMs folder.', 'Put apple2.zip in bios/appleii.'])
    expect(pendingSetup(['Choose the ROMs folder.', 'Put coco.zip in bios/coco.'])).toEqual(['Put coco.zip in bios/coco.'])
  })

  it('show again when what was kept cannot be read', () => {
    localStorage.setItem('rommarcade.emulatorSetupDone', '{broken')
    expect(pendingSetup(['A step.'])).toEqual(['A step.'])
  })
})

describe('on a TV', () => {
  const store = { id: 'android', type: 'manual', applicable: true, available: false, source: 'https://play.google.com/store/apps/details?id=org.x' }
  const own = { id: 'android-website', type: 'manual', applicable: true, available: false, source: 'https://x.test/download', apk: { package: 'org.x' } }

  beforeEach(() => {
    vi.stubGlobal('navigator', { userAgent: 'Mozilla/5.0 (Linux; Android 14; SmartTV 4K)' })
    vi.stubGlobal('__TAURI_INTERNALS__', {})
    document.documentElement.setAttribute('data-tv', '')
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    document.documentElement.removeAttribute('data-tv')
  })

  it('offers the store and the emulator\'s own build, never a web page', () => {
    expect(installSource({ install_methods: [store, own] }, true)).toBe(store.source)
    expect(apkMethod({ install_methods: [store, own] })?.id).toBe('android-website')
    expect(installSource({ install_methods: [own] }, true)).toBeNull()
    expect(installable({ install_methods: [own] }, true)).toBe(true)
    expect(installable({ install_methods: [{ ...own, apk: null, needs_browser: true }] }, true)).toBe(false)
  })

  it('says why nothing installs', () => {
    expect(notInstallableLine(true, { install_state: 'unsupported_cpu' })).toBe('Not made for this TV\'s processor')
    expect(notInstallableLine(true)).toBe('No version for TVs')
  })

  it('leaves a phone the page and the store', () => {
    document.documentElement.removeAttribute('data-tv')
    expect(apkMethod({ install_methods: [own] })).toBeNull()
    expect(installSource({ install_methods: [own] }, true)).toBe(own.source)
  })
})
