/**
 * A code scanned before the phone was signed in: kept through signing in, so
 * nobody has to scan it twice.  This window only, and no longer than the code
 * itself works.
 */
const KEY = 'rommarcade.pendingLink'
const LIFE_MS = 10 * 60_000

export function keepPendingLink(url: string): void {
  sessionStorage.setItem(KEY, JSON.stringify({ url, at: Date.now() }))
}

export function takePendingLink(): string {
  const kept = sessionStorage.getItem(KEY)
  sessionStorage.removeItem(KEY)
  try {
    const { url, at } = JSON.parse(kept || '{}') as { url?: string; at?: number }
    return url && Date.now() - Number(at) < LIFE_MS ? url : ''
  } catch {
    return ''
  }
}

/** The last code that linked a machine, kept across restarts of the app. */
const LINKED = 'rommarcade.lastLinked'

export function rememberLinked(url: string): void {
  // The host and key name the code; the secret in it is not stored here.
  localStorage.setItem(LINKED, codeName(url))
}

export function linkedAlready(url: string): boolean {
  return localStorage.getItem(LINKED) === codeName(url)
}

function codeName(url: string): string {
  const query = new URLSearchParams(url.split('?')[1] || '')
  return `${query.get('host')} ${query.get('key')}`
}
