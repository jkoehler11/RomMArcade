/**
 * #82/#83-adjacent: one table for every place the app describes a server.
 * The old Settings line said "check the address" for a 401, because
 * `server_status()` threw the HTTP status away; `error_code` now carries it.
 */
import { describe, expect, it } from 'vitest'
import { describeServer } from '@/lib/serverError'
import type { ServerStatus } from '@/api/types'

function server(overrides: Partial<ServerStatus> = {}): ServerStatus {
  return {
    configured: true,
    id: 's1',
    name: 'nas',
    url: 'http://nas.example:7676',
    reachable: false,
    version: '',
    user: null,
    error: 'The RomM server refused those credentials.',
    error_code: 0,
    ...overrides,
  }
}

describe('describeServer', () => {
  it('names credentials for a 401, not the address', () => {
    const note = describeServer(server({ error_code: 401 }))
    expect(note.text).toContain('refused the credentials')
    expect(note.text).not.toContain("Check the address")
    expect(note.tone).toBe('bad')
  })

  it('names permission for a 403', () => {
    expect(describeServer(server({ error_code: 403 })).text).toContain("isn't allowed to read the library")
  })

  it('names the path for a 404', () => {
    const text = describeServer(server({ error_code: 404 })).text
    expect(text).toContain('404')
    expect(text).toContain("Check the address's path")
  })

  it('names the status for a 5xx', () => {
    expect(describeServer(server({ error_code: 502 })).text).toContain('answered with an error (502)')
  })

  it('gives address advice only when nothing answered', () => {
    const text = describeServer(server({ error_code: 0 })).text
    expect(text).toBe(
      "RomM didn't answer at http://nas.example:7676. Check the address and that RomM is running.",
    )
  })

  it('still describes a reachable server', () => {
    const note = describeServer(server({
      reachable: true, version: '0.19.1', user: { id: 1, username: 'james' },
    }))
    expect(note.text).toBe('Reachable · RomM 0.19.1 · james')
    expect(note.tone).toBe('good')
  })

  it('says nothing when no server is configured', () => {
    expect(describeServer({ configured: false })).toEqual({ text: '', tone: '' })
  })
})
