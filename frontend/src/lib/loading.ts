import { readonly, ref } from 'vue'

/**
 * The full-screen "reading the library" curtain is opt-in and rare.  A view
 * that knows its own shape uses a skeleton instead; a save, a note or a
 * starred track shows nothing at all.  Requests that do use it increment a
 * shared counter so overlapping loads are one curtain, not one each.
 */
const loadingCount = ref(0)
const loadingVisible = ref(false)
let showTimer: ReturnType<typeof setTimeout> | undefined
let hideTimer: ReturnType<typeof setTimeout> | undefined
let shownAt = 0

const LOADING_DELAY_MS = 220
const LOADING_MIN_MS = 500

export const loading = readonly(loadingVisible)

export function beginLoading(): void {
  loadingCount.value += 1
  if (loadingCount.value > 1) return
  clearTimeout(hideTimer)
  showTimer = setTimeout(() => {
    loadingVisible.value = true
    shownAt = Date.now()
  }, LOADING_DELAY_MS)
}

export function endLoading(): void {
  loadingCount.value = Math.max(0, loadingCount.value - 1)
  if (loadingCount.value > 0) return
  clearTimeout(showTimer)
  if (!loadingVisible.value) return
  const wait = Math.max(0, LOADING_MIN_MS - (Date.now() - shownAt))
  clearTimeout(hideTimer)
  hideTimer = setTimeout(() => {
    loadingVisible.value = false
  }, wait)
}

/** Run a whole-screen load with the retro bar over it. */
export async function withLoadingBar<T>(task: () => Promise<T>): Promise<T> {
  beginLoading()
  try {
    return await task()
  } finally {
    endLoading()
  }
}
