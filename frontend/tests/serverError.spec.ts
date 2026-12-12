/**
 * One table for every place the app describes a server (#82/#83), now the same
 * table the search panel and the library card render (#251).  The sentence is
 * keyed on the server's `cause`; `error_code` is only the fallback for a build
 * too old to send it.  No host, port or path in user-facing prose.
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
  it('reads the role from the cause the server sends', () => {
    expect(describeServer(server({ cause: 'auth', error_code: 401 })).text)
      .toBe('The RomM server rejected the saved token.')
    expect(describeServer(server({ cause: 'server_error', error_code: 502 })).text)
      .toBe('The RomM server answered with an error.')
    expect(describeServer(server({ cause: 'offline', error_code: 0 })).text)
      .toBe('The RomM server did not answer.')
  })

  it('falls back to the status code for a server that sends no cause', () => {
    expect(describeServer(server({ error_code: 403 })).text).toBe('The RomM server rejected the saved token.')
    expect(describeServer(server({ error_code: 404 })).text).toBe('This RomM server does not offer that.')
    expect(describeServer(server({ error_code: 502 })).text).toBe('The RomM server answered with an error.')
    expect(describeServer(server({ error_code: 0 })).text).toBe('The RomM server did not answer.')
  })

  it('never prints a host, a port or a path', () => {
    for (const code of [0, 401, 403, 404, 409, 500, 502]) {
      const text = describeServer(server({ error_code: code })).text
      expect(text, String(code)).not.toMatch(/https?:\/\/|:\d{2,5}\b|\/api\//)
    }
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
