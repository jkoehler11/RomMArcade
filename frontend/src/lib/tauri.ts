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
}

export async function tauriAppStatus(): Promise<TauriAppStatus> {
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke<TauriAppStatus>('app_status')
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

/** Whether the native window is maximised, for the Maximize/Restore label. */
export async function tauriIsMaximized(): Promise<boolean> {
  const { getCurrentWindow } = await import('@tauri-apps/api/window')
  return getCurrentWindow().isMaximized()
}

export async function tauriWindowFullscreen(): Promise<{ supported: boolean; fullscreen: boolean }> {
  const { getCurrentWindow } = await import('@tauri-apps/api/window')
  const current = getCurrentWindow()
  const next = !(await current.isFullscreen())
  await current.setFullscreen(next)
  return { supported: true, fullscreen: next }
}

export async function tauriResize(direction: ResizeDirection): Promise<void> {
  const { getCurrentWindow } = await import('@tauri-apps/api/window')
  await getCurrentWindow().startResizeDragging(direction)
}
