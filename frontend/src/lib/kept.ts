/**
 * What the app remembers between starts: pinned games, sorts, the music queue.
 *
 * The webview's own storage belongs to the page's address, port included, so a
 * start on another port found it empty.  The app keeps a file instead
 * (`domain/page_settings.rs`) and serves every page with its content inside
 * (`<script id="kept">`).  That is put in `localStorage` before anything reads
 * it, and each change goes to both.
 *
 * Use this for anything that has to last, never `localStorage` itself.
 */
import { useStorage, type RemovableRef, type StorageLike } from '@vueuse/core'
import { api } from '@/api/client'

const PREFIX = 'rommarcade'

/** The app's server sent this page. Any other copy doesn't know what is kept. */
let served = false
/** Not in the file yet; null forgets the key. */
let waiting: Record<string, string | null> = {}
let sending = false

/** One save at a time, so an older value can't land on a newer one. */
async function send(): Promise<void> {
  if (sending) return
  sending = true
  // What changes together is saved together.
  await Promise.resolve()
  while (Object.keys(waiting).length) {
    const batch = waiting
    waiting = {}
    try {
      await api.savePageSettings(batch)
    } catch {
      // A locked cabinet refuses it.  It goes along with the next change.
      waiting = { ...batch, ...waiting }
      break
    }
  }
  sending = false
}

function change(key: string, value: string | null): void {
  if (!served) return
  waiting[key] = value
  void send()
}

export const kept: StorageLike = {
  getItem: (key) => localStorage.getItem(key),
  setItem(key, value) {
    change(key, value)
    localStorage.setItem(key, value)
  },
  removeItem(key) {
    change(key, null)
    localStorage.removeItem(key)
  },
}

/** A value that is still there at the next start. The key starts with `rommarcade`. */
export function useKept<T>(key: string, initial: T): RemovableRef<T> {
  return useStorage<T>(key, initial, kept)
}

/** Take what the page was served with. Runs once, before the first read. */
export function startKept(): void {
  served = false
  waiting = {}
  const text = document.getElementById('kept')?.textContent
  if (!text) return
  try {
    const file = JSON.parse(text) as Record<string, string> | null
    const here = Object.keys(localStorage).filter((key) => key.startsWith(PREFIX))
    served = true
    if (!file) {
      // The first start with a file: it begins with what this address has.
      for (const key of here) change(key, localStorage.getItem(key))
      return
    }
    for (const key of here) if (!(key in file)) localStorage.removeItem(key)
    for (const [key, value] of Object.entries(file)) localStorage.setItem(key, value)
  } catch {
    /* without storage the app starts with its defaults */
  }
}

startKept()
