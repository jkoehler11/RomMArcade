import type { ServerStatus } from '@/api/types'

export type ServerNote = { text: string; tone: '' | 'good' | 'bad' }

/**
 * One description of a server for every place the app shows one: the Settings
 * line, the server pill and anything else that needs the same truth.  The
 * wording comes from `error_code` — the HTTP status RomM answered with — not
 * from the free-text `error`, so a refused token stops reading as a bad
 * address in all of them at once.
 */
export function describeServer(entry: ServerStatus): ServerNote {
  if (!entry.configured) return { text: '', tone: '' }
  if (entry.reachable) {
    const user = entry.user?.username ? ` · ${entry.user.username}` : ''
    return { text: `Reachable · RomM ${entry.version || ''}${user}`, tone: 'good' }
  }
  const url = entry.url || 'the server URL'
  const code = Number(entry.error_code || 0)
  if (code === 401) {
    return {
      text: 'RomM answered, but it refused the credentials for this server. Check the username and password in Settings.',
      tone: 'bad',
    }
  }
  if (code === 403) {
    return {
      text: "RomM answered, but this account isn't allowed to read the library. Ask a RomM admin for access.",
      tone: 'bad',
    }
  }
  if (code === 404) {
    return { text: `RomM answered 404 at ${url}/api/heartbeat. Check the address's path.`, tone: 'bad' }
  }
  if (code >= 500) {
    return {
      text: `RomM answered with an error (${code}). The library can't load until RomM recovers.`,
      tone: 'bad',
    }
  }
  // No HTTP answer: refused, timed out, DNS, or a stored URL the client cannot
  // even send.  This is the only branch that should advise checking the address.
  return { text: `RomM didn't answer at ${url}. Check the address and that RomM is running.`, tone: 'bad' }
}
