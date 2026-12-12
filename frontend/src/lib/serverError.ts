import type { ServerStatus } from '@/api/types'
import { plainFor } from '@/lib/searchCopy'

export type ServerNote = { text: string; tone: '' | 'good' | 'bad' }

/**
 * One description of a server for every place the app shows one: the Settings
 * line, the server pill and anything else that needs the same truth.
 *
 * The sentence comes from `CAUSE_COPY` — the same row the search panel and the
 * library card render — keyed on the `cause` the server computed with
 * `cause_of`.  It used to keep its own switch on `error_code`, which is how one
 * refused connection came to be described three ways (#251), and it printed a
 * host and a port in user-facing prose, which #183 forbids.
 */
/** The same map the server's `cause_of` applies, for a server too old to send `cause`. */
function causeFromCode(code?: number): string {
  const status = Number(code || 0)
  if (status === 401 || status === 403) return 'auth'
  if (status === 404 || status === 409) return 'unavailable'
  if (status >= 500) return 'server_error'
  return status === 0 ? 'offline' : 'server_error'
}

export function describeServer(entry: ServerStatus): ServerNote {
  if (!entry.configured) return { text: '', tone: '' }
  if (entry.reachable) {
    const user = entry.user?.username ? ` · ${entry.user.username}` : ''
    return { text: `Reachable · RomM ${entry.version || ''}${user}`, tone: 'good' }
  }
  const plain = plainFor(entry.cause || causeFromCode(entry.error_code))
  if (plain) return { text: plain, tone: 'bad' }
  // A server older than the `cause` field: say the one thing that is true of
  // every failure without guessing which it was.
  return { text: 'The RomM server could not be read. Open Server settings to check it.', tone: 'bad' }
}
