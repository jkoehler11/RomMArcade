import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useInstallSetup } from '@/composables/useInstallSetup'
import { installable, jobError, notInstallableLine, setupText } from '@/lib/emulatorState'

const asked = vi.hoisted(() => ({ require: vi.fn() }))
vi.mock('primevue/useconfirm', () => ({ useConfirm: () => asked }))

const setup = { id: 'flatpak', type: 'flatpak', applicable: true, available: true, setup: 'flatpak', needs_admin: true }

describe('a system that lacks what an install needs', () => {
  beforeEach(() => asked.require.mockReset())

  it('can still install, and says first that a password is asked for', async () => {
    expect(installable({ install_methods: [setup] })).toBe(true)
    const ready = useInstallSetup()
    const answer = ready('RetroArch', setup)
    const question = asked.require.mock.calls[0]![0]
    expect(question.message).toContain('your system asks for your password')
    question.accept()
    question.onHide()
    await expect(answer).resolves.toBe(true)
  })

  it.each(['reject', 'onHide'])('installs nothing after %s', async (way) => {
    const answer = useInstallSetup()('RetroArch', setup)
    asked.require.mock.calls[0]![0][way]()
    await expect(answer).resolves.toBe(false)
  })

  it('asks nothing when Flatpak is there', async () => {
    await expect(useInstallSetup()('RetroArch', { ...setup, setup: undefined })).resolves.toBe(true)
    expect(asked.require).not.toHaveBeenCalled()
    expect(setupText('RetroArch', { ...setup, needs_admin: false })).not.toContain('password')
  })

  it('says so for a library an AppImage needs', () => {
    expect(setupText('RPCS3', { ...setup, type: 'appimage', setup: 'libraries' })).toContain('needs a system library')
  })

  it('names what is missing instead of calling the emulator unavailable', () => {
    const missing = { ...setup, available: false, setup: undefined, reason: 'FLATPAK_NOT_AVAILABLE' }
    expect(notInstallableLine(false, { install_methods: [missing] })).toContain('Needs Flatpak')
    expect(notInstallableLine(false, { install_state: 'manual_required', homepage: 'https://www.shadps5.com/' }))
      .toBe('Install it yourself from shadps5.com')
    expect(notInstallableLine(false, { install_state: 'unsupported_os' })).toBe('Not available for this system')
  })

  it('shows what to do about a failed install', () => {
    const job = { id: 'job', state: 'failed', error: { message: 'the system refused', remediation: 'Retry.' } }
    expect(jobError(job, 'x')).toBe('The system refused. Retry.')
    expect(jobError({ ...job, error: 'offline' }, 'x')).toBe('offline')
    expect(jobError({ ...job, error: undefined }, 'The install failed.')).toBe('The install failed.')
  })
})
