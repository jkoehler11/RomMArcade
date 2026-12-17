/**
 * The Tauri 2 shell bridge (Phase 0 of #264).
 *
 * The packaged desktop window is Tauri's webview rather than pywebview:
 * `@tauri-apps/api/window` drives the native window directly and
 * `app_status` reports the build stamp.  Every helper is only reached when
 * `__TAURI_INTERNALS__` is present, so a browser tab and the Vitest suite
 * keep using the HTTP `/api/window/*` routes unchanged.
 */
export function isTauri(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
}

export type ResizeDirection =
  | 'East'
  | 'North'
  | 'NorthEast'
  | 'NorthWest'
  | 'South'
  | 'SouthEast'
  | 'SouthWest'
  | 'West'

export interface TauriAppStatus {
  version: string
  build: string
  runtime: string
  /** Trusted window maximised state; null until the shell has one. */
  maximized?: boolean | null
  /** `"bundled"` when this build carries the sidecar payload, `"absent"` otherwise. */
  backend: string
  /** Cause-shaped failure reason while the supervisor is failed; null otherwise. */
  backend_error: string | null
  /** Sidecar log file named by its ready file, when one was written. */
  log_path: string | null
  /** Whether this shell is the registered `rommarcade://` handler (#467). */
  deeplink?: { registered: boolean; error?: string | null }
}

export async function tauriAppStatus(): Promise<TauriAppStatus> {
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke<TauriAppStatus>('app_status')
}

/**
 * Respawn the bundled service and wait for the supervisor to settle.  Resolves
 * with the status the shell now reports; rejects only when the command itself
 * could not complete (the join failing), never with a supervisor failure,
 * which arrives as a fresh `backend_error` on the resolved status.
 */
export async function tauriBackendRetry(): Promise<TauriAppStatus> {
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke<TauriAppStatus>('backend_retry')
}

/**
 * Whether this page is the bundle embedded in the shell binary rather than a
 * page served by the sidecar: `tauri://localhost/` on Linux/macOS and
 * `http://tauri.localhost/` on Windows.  There is no API behind that origin.
 */
export function isEmbeddedOrigin(): boolean {
  if (typeof window === 'undefined' || !window.location) return false
  return window.location.protocol === 'tauri:' || window.location.hostname === 'tauri.localhost'
}

export async function tauriWindowAction(
  action: 'minimize' | 'maximize' | 'close' | 'drag',
): Promise<{ supported: boolean }> {
  const { getCurrentWindow } = await import('@tauri-apps/api/window')
  const current = getCurrentWindow()
  if (action === 'minimize') await current.minimize()
  else if (action === 'maximize') await current.toggleMaximize()
  else if (action === 'close') await current.close()
  else await current.startDragging()
  return { supported: true }
}

/**
 * Subscribe to the shell's trusted maximised-state changes.  On Linux this is
 * GTK's window-state-event relayed by Rust, so boot and the unmaximize edge
 * share one source instead of racing an invoke round-trip.
 */
export async function tauriOnMaximized(handler: (maximized: boolean) => void): Promise<() => void> {
  const { listen } = await import('@tauri-apps/api/event')
  return listen<boolean>('window-maximized', (event) => {
    if (typeof event.payload === 'boolean') handler(event.payload)
  })
}

/**
 * Tray menu destinations: the shell shows the window and emits the hash path
 * the menu item names.  Only local routes it built itself are accepted.
 */
export async function tauriOnTrayNavigate(handler: (path: string) => void): Promise<() => void> {
  const { listen } = await import('@tauri-apps/api/event')
  return listen<string>('tray-navigate', (event) => {
    if (typeof event.payload === 'string' && event.payload.startsWith('/')) handler(event.payload)
  })
}

/** The shell hid the window to the tray instead of closing it. */
export async function tauriOnTrayHidden(handler: () => void): Promise<() => void> {
  const { listen } = await import('@tauri-apps/api/event')
  return listen('tray-hidden', () => handler())
}

/** Whether the native window is maximised, for the Maximize/Restore label. */
export async function tauriIsMaximized(): Promise<boolean> {
  const { getCurrentWindow } = await import('@tauri-apps/api/window')
  return getCurrentWindow().isMaximized()
}

export async function tauriWindowFullscreen(
  next: boolean | null = null,
): Promise<{ supported: boolean; fullscreen: boolean }> {
  const { getCurrentWindow } = await import('@tauri-apps/api/window')
  const current = getCurrentWindow()
  const wanted = next === null ? !(await current.isFullscreen()) : next
  await current.setFullscreen(wanted)
  return { supported: true, fullscreen: wanted }
}

/** Let a Big Picture game have the screen while it runs. */
export async function tauriWindowMinimize(): Promise<void> {
  const { getCurrentWindow } = await import('@tauri-apps/api/window')
  await getCurrentWindow().minimize()
}

/** Bring the cabinet back when the game exits. */
export async function tauriWindowRestore(): Promise<void> {
  const { getCurrentWindow } = await import('@tauri-apps/api/window')
  const current = getCurrentWindow()
  const maybe = current as unknown as {
    unminimize?: () => Promise<void>
    show?: () => Promise<void>
    setFocus?: () => Promise<void>
  }
  if (typeof maybe.unminimize === 'function') await maybe.unminimize()
  if (typeof maybe.show === 'function') await maybe.show()
  if (typeof maybe.setFocus === 'function') await maybe.setFocus()
}

export async function tauriResize(direction: ResizeDirection): Promise<void> {
  const { getCurrentWindow } = await import('@tauri-apps/api/window')
  await getCurrentWindow().startResizeDragging(direction)
}
