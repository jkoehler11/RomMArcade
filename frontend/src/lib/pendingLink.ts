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
