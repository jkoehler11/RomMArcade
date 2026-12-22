/**
 * The remote's Back key on a TV.
 *
 * Android's own Back would walk the web page's history, which knows nothing of
 * an open menu or a step of the setup.  Whatever is on screen adds what Back
 * means there; the last one added is asked first, and when nobody wants the
 * press the app goes away and the TV shows its home screen.
 */
import { onBeforeUnmount, onMounted } from 'vue'
import { isTv } from '@/lib/tauri'

/** True when it took the press. */
export type BackHandler = () => boolean

const handlers: BackHandler[] = []

export function onTvBack(handler: BackHandler): () => void {
  handlers.push(handler)
  return () => {
    const at = handlers.lastIndexOf(handler)
    if (at >= 0) handlers.splice(at, 1)
  }
}

/** Ask everything on screen, newest first. */
export function pressTvBack(): boolean {
  return [...handlers].reverse().some((handler) => handler())
}

/** For a component: Back means `handler` while it is on screen, on a TV. */
export function useTvBack(handler: BackHandler): void {
  let stop: (() => void) | undefined
  onMounted(() => { if (isTv()) stop = onTvBack(handler) })
  onBeforeUnmount(() => stop?.())
}

/** Take the Back key over from Android; each page of the app does so once. */
export async function startTvBack(): Promise<void> {
  if (!isTv()) return
  const [{ onBackButtonPress }, { invoke }] = await Promise.all([
    import('@tauri-apps/api/app'),
    import('@tauri-apps/api/core'),
  ])
  await onBackButtonPress(() => {
    if (!pressTvBack()) void invoke('core_android_leave').catch(() => {})
  })
}
