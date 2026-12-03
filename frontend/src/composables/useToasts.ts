import { createGlobalState } from '@vueuse/core'
import { ref } from 'vue'

export type ToastKind = 'info' | 'good' | 'bad'

export interface ToastEntry {
  id: number
  message: string
  kind: ToastKind
}

let nextId = 1

/**
 * Toasts are a tiny global queue rather than a component event bus: a promise
 * rejection in a background poll has to be visible even when no view is
 * mounted, and the tray and the modal both report into the same corner.
 */
export const useToasts = createGlobalState(() => {
  const entries = ref<ToastEntry[]>([])

  function dismiss(id: number): void {
    entries.value = entries.value.filter((entry) => entry.id !== id)
  }

  function toast(message: string, kind: ToastKind = 'info', timeout = 4200): number {
    const id = nextId++
    entries.value = [...entries.value, { id, message, kind }]
    if (timeout > 0) window.setTimeout(() => dismiss(id), timeout)
    return id
  }

  return { entries, toast, dismiss }
})

/** The imperative form, for modules that are not a Vue setup context. */
export function toast(message: string, kind: ToastKind = 'info', timeout = 4200): number {
  return useToasts().toast(message, kind, timeout)
}
