import { computed, onBeforeUnmount, ref } from 'vue'
import { ApiError } from '@/api/client'

/**
 * The wait between PIN attempts, owned as a clock rather than as words.
 *
 * The service composes the refusal sentence from the same numbers it sends
 * (`refusal_sentence(left, retry_after)`), so this composable never writes a
 * sentence: it answers one question the sentence cannot - how long the field
 * stays dead - and the sheet renders the server's line verbatim beside it.
 *
 * Three wire facts decide the behaviour, and each has a way to be wrong:
 *
 * - `retry_after` is a number, not an absence.  `BACKOFF_SECONDS` starts
 *   `(0, 0, 0, 30, ...)`, so the first three misses carry `0` and must leave
 *   the keypad live; only a positive value disables it.  A falsy check that
 *   treats zero as "waiting" locks the sheet on the very first typo.
 * - the lockout body (429) carries no `attempts_left`, so "should I wait?" is a
 *   presence check on `retry_after`, never on "we are in an error state" - a
 *   wrong PIN with tries left is also an error state, and it is not a wait.
 * - a second refusal replaces the running clock instead of racing it, so two
 *   misfires cannot leave the field disabled for the sum of both waits.
 *
 * The deadline is wall-clock (`Date.now`) and re-read on every tick: an
 * interval that the browser throttles in a background tab then shortens the
 * wait instead of stretching it.
 */
export function usePinWait() {
  // Wall-clock milliseconds the field may be tried again; 0 means "now".
  const until = ref(0)
  const now = ref(Date.now())
  // True once a wait has run out: the refusal that caused it is no longer true
  // of the field, and the sheet says so instead of leaving a stale alarm on a
  // live keypad (#352).
  const expired = ref(false)
  let timer: ReturnType<typeof setInterval> | undefined

  const seconds = computed(() => {
    const left = until.value - now.value
    return left > 0 ? Math.ceil(left / 1000) : 0
  })
  const waiting = computed(() => seconds.value > 0)

  function stop(): void {
    if (timer !== undefined) {
      clearInterval(timer)
      timer = undefined
    }
  }

  function clear(): void {
    stop()
    until.value = 0
    now.value = Date.now()
    expired.value = false
  }

  function engage(secondsLeft: number | undefined): void {
    // Zero is a number: "two tries left" arrives as `retry_after: 0`.
    if (secondsLeft === undefined || !Number.isFinite(secondsLeft) || secondsLeft <= 0) return
    stop()
    now.value = Date.now()
    expired.value = false
    until.value = now.value + Math.ceil(secondsLeft) * 1000
    timer = setInterval(() => {
      now.value = Date.now()
      if (until.value <= now.value) {
        // Run out rather than cleared: the wait happened, so the sheet owes a
        // word about the field being live again.
        stop()
        until.value = 0
        expired.value = true
      }
    }, 1000)
  }

  /** Engage from the refusal itself, so every caller reads the same field. */
  function engageFrom(error: unknown): void {
    if (error instanceof ApiError) engage(error.retryAfter)
  }

  onBeforeUnmount(stop)
  return { seconds, waiting, expired, engage, engageFrom, clear }
}
