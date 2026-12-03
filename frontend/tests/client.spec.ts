import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/api/client'

const ENVELOPE = {
  updates: {
    checked_at: '2026-12-03T05:37:17Z',
    updates: [{ emulator: 'dolphin', name: 'Dolphin', latest_version: '2506' }],
    manual: [{ emulator: 'ryujinx', name: 'Ryujinx', can_update: false }],
    system: [],
    count: 1,
    supported: true,
    error: '',
  },
}

function stubFetch(payload: unknown): ReturnType<typeof vi.fn> {
  const mock = vi.fn(async () => new Response(JSON.stringify(payload), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  }))
  vi.stubGlobal('fetch', mock)
  return mock
}

afterEach(() => vi.unstubAllGlobals())

describe('emulator update client', () => {
  it('unwraps the service envelope for GET /api/emulation/updates', async () => {
    const fetchMock = stubFetch(ENVELOPE)
    const result = await api.emulatorUpdates(true)
    expect(result.updates).toHaveLength(1)
    expect(result.updates[0].emulator).toBe('dolphin')
    expect(result.manual).toHaveLength(1)
    expect(fetchMock.mock.calls[0][0]).toBe('/api/emulation/updates?force=1')
  })

  it('unwraps the same envelope for the POST check', async () => {
    const fetchMock = stubFetch(ENVELOPE)
    const result = await api.checkEmulatorUpdates()
    expect(result.count).toBe(1)
    expect(fetchMock.mock.calls[0][0]).toBe('/api/emulation/updates/check')
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ method: 'POST' })
  })
})
