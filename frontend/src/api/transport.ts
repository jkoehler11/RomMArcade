/**
 * Tauri transport for the Rust core (Phase 5 of #264).
 *
 * `request()` asks this module first.  A mapped route is answered by a Rust
 * command with the same payload the Python route returned; an unmapped route
 * returns `{ handled: false }` and `request()` falls through to HTTP, so a
 * browser tab and the Vitest suite keep working unchanged.
 *
 * Only routes whose Rust payload and side effects match the Python route are
 * flipped.  Config/servers reads and the connection test are safe because the
 * Python ConfigStore reads its file at start and Rust reads it fresh per call.
 * Config writes, pairing, downloads, updates, library, status and media stay on
 * HTTP until the sidecar cache can be told about a Rust write; see
 * `docs/rewrite-parity.md` for each row's reason.
 */
import { isTauri } from '@/lib/tauri'

export class TransportError extends Error {
  readonly status: number
  readonly payload: Record<string, unknown>

  constructor(message: string, status = 0, payload: Record<string, unknown> = {}) {
    super(message)
    this.name = 'TransportError'
    this.status = status
    this.payload = payload
  }
}

export interface CommandRoute {
  command: string
  args: Record<string, unknown>
}

function invocation(command: string, args: Record<string, unknown>): CommandRoute {
  return { command, args }
}

/**
 * Map a request to its Rust command, or `null` to leave it on HTTP.
 * Exported for the transport contract test.
 */
export function routeToCommand(
  method: string,
  pathWithQuery: string,
  body?: unknown,
): CommandRoute | null {
  const url = new URL(pathWithQuery, 'http://rommarcade.local')
  const path = url.pathname
  const upper = method.toUpperCase()
  if (upper === 'GET' && path === '/api/config') {
    const fresh = url.searchParams.get('fresh')
    return invocation('core_config_get', {
      ...(fresh === '1' || fresh === 'true' ? { fresh: true } : {}),
    })
  }
  if (upper === 'POST' && path === '/api/config/test') {
    return invocation('core_config_test', { body: body ?? {} })
  }
  if (upper === 'GET' && path === '/api/servers') {
    return invocation('core_servers_list', {})
  }
  return null
}

export interface RoutedResult {
  handled: boolean
  payload?: unknown
}

/** Invoke a mapped command, or report that HTTP should serve the request. */
export async function invokeRoute(
  method: string,
  pathWithQuery: string,
  body?: unknown,
): Promise<RoutedResult> {
  if (!isTauri()) return { handled: false }
  const route = routeToCommand(method, pathWithQuery, body)
  if (!route) return { handled: false }
  const { invoke } = await import('@tauri-apps/api/core')
  try {
    const payload = await invoke<unknown>(route.command, route.args)
    return { handled: true, payload }
  } catch (error) {
    if (error && typeof error === 'object' && 'error' in error) {
      const raw = error as Record<string, unknown>
      const status = typeof raw.status === 'number' ? raw.status : 0
      throw new TransportError(String(raw.error || 'Request failed'), status, raw)
    }
    throw new TransportError(
      typeof error === 'string' ? error : 'The RomMArcade service did not answer.',
      0,
    )
  }
}
