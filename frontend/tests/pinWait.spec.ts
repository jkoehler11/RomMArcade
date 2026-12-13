/**
 * #298: the PIN sheet spends `retry_after`.
 *
 * The copy half shipped with #298: `refusal_sentence()` composes one line from
 * the numbers. The field half did not: `ApiError.retryAfter` had no caller, so
 * a lockout left a live keypad and the wait travelled to nobody.
 *
 * The wire decides the rows here, and both edges are easy to get wrong:
 * `BACKOFF_SECONDS` starts `(0, 0, 0, 30, ...)`, so a wrong PIN with tries left
 * carries `retry_after: 0` and must NOT lock the sheet; and the 429 lockout body
 * carries no `attempts_left` at all, so waiting is a presence check on
 * `retry_after`, never on "we are in an error state".
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { ApiError } from '@/api/client'
import { usePinWait } from '@/composables/usePinWait'
import PinDialog from '@/components/settings/PinDialog.vue'

/** The sheet's own dialog, without PrimeVue's portal: the pad is the subject. */
const DialogStub = {
  name: 'Dialog',
  props: ['visible', 'header', 'modal', 'draggable', 'style', 'closable'],
  emits: ['update:visible'],
  template: '<div v-if="visible" class="dialog-stub"><slot /></div>',
}

function mountSheet(props: Record<string, unknown> = {}) {
  return mount(PinDialog, {
    props: { visible: true, ...props },
    global: { stubs: { Dialog: DialogStub, AppIcon: true } },
  })
}

describe('the PIN wait clock', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(0)
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  /** The composable calls onBeforeUnmount, so it needs a real setup scope. */
  function mountWait() {
    let wait!: ReturnType<typeof usePinWait>
    mount({
      setup() {
        wait = usePinWait()
        return () => null
      },
    })
    return wait
  }

  it('leaves the field live when the service sends a zero wait', () => {
    const wait = mountWait()
    // The first three misses: a wrong PIN with tries left is an error state and
    // is not a wait. Treating 0 as "waiting" locks the sheet on the first typo.
    wait.engage(0)
    expect(wait.seconds.value).toBe(0)
    expect(wait.waiting.value).toBe(false)
    vi.advanceTimersByTime(5000)
    expect(wait.waiting.value).toBe(false)
  })

  it('counts a real wait down and frees the field when it ends', () => {
    const wait = mountWait()
    wait.engage(30)
    expect(wait.seconds.value).toBe(30)
    expect(wait.waiting.value).toBe(true)
    expect(wait.expired.value).toBe(false)
    vi.advanceTimersByTime(1000)
    expect(wait.seconds.value).toBe(29)
    vi.advanceTimersByTime(29_000)
    expect(wait.seconds.value).toBe(0)
    expect(wait.waiting.value).toBe(false)
    // Ran out, rather than cleared: the sheet owes a word about the field.
    expect(wait.expired.value).toBe(true)
  })

  it('engages from the refusal body, and only from a number it carries', () => {
    const wait = mountWait()
    // The 429 lockout: a sentence and `retry_after`, no `attempts_left`.
    wait.engageFrom(new ApiError('Too many tries. Wait 30 seconds before trying again.', 429, { retry_after: 30 }))
    expect(wait.seconds.value).toBe(30)
    wait.clear()
    // The 401 that starts the lockout still names the wait.
    wait.engageFrom(new ApiError('Wrong PIN. Wait 30 seconds before trying again.', 401, { retry_after: 30 }))
    expect(wait.waiting.value).toBe(true)
    wait.clear()
    // Nothing to spend: an ordinary error must not disable the keypad.
    wait.engageFrom(new ApiError('Wrong PIN. 2 tries left.', 401, { attempts_left: 2 }))
    expect(wait.waiting.value).toBe(false)
  })

  it('clears the expired fact on a fresh attempt', () => {
    const wait = mountWait()
    wait.engage(5)
    vi.advanceTimersByTime(5_000)
    expect(wait.expired.value).toBe(true)
    wait.clear()
    expect(wait.expired.value).toBe(false)
  })

  it('replaces a running wait rather than adding to it', () => {
    const wait = mountWait()
    wait.engage(120)
    vi.advanceTimersByTime(10_000)
    expect(wait.seconds.value).toBe(110)
    wait.engage(30)
    expect(wait.seconds.value).toBe(30)
  })
})

describe('the PIN sheet under a lockout', () => {
  const SENTENCE = 'Too many tries. Wait 30 seconds before trying again.'

  it('disables every key and the submit, and shows the seconds left', async () => {
    const wrapper = mountSheet({ wait: 30, refusal: SENTENCE })
    const keys = wrapper.findAll('.pin-key')
    expect(keys).toHaveLength(12)
    expect(keys.every((key) => key.attributes('disabled') !== undefined)).toBe(true)
    const submit = wrapper.find('.btn.primary')
    expect(submit.attributes('disabled')).toBeDefined()
    expect(submit.text()).toContain('30s')
    // The name contains what the eye reads, so voice control can say "30s".
    expect(submit.attributes('aria-label')).toBe('30s, try again in 30 seconds')
  })

  it('renders the service sentence verbatim, as the alert it is', async () => {
    const wrapper = mountSheet({ wait: 30, refusal: SENTENCE })
    const refusal = wrapper.find('.refusal')
    expect(refusal.attributes('role')).toBe('alert')
    expect(refusal.text()).toBe(SENTENCE)
    // No second composer: the sheet must not add its own attempts copy beside
    // the sentence the server built from the same numbers.
    expect(wrapper.text()).not.toContain('tries left')
  })

  it('states the field, not the expired wait, once the clock is done', async () => {
    const wrapper = mountSheet({ wait: 0, refusal: SENTENCE, available: true })
    const line = wrapper.find('.available')
    expect(line.attributes('role')).toBe('status')
    expect(line.text()).toBe('You can try again.')
    // One line, never two: the alarm is gone with the state it described.
    expect(wrapper.find('.refusal').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Wait 30 seconds')
  })

  it('keeps the service sentence while a refusal has no wait to outlive', async () => {
    // A wrong PIN with tries left: `available` is only set when a clock ran out.
    const wrapper = mountSheet({ wait: 0, refusal: 'Wrong PIN. 2 tries left.', available: false })
    expect(wrapper.find('.refusal').attributes('role')).toBe('alert')
    expect(wrapper.find('.available').exists()).toBe(false)
  })

  it('puts the visible seconds in the submit accessible name', async () => {
    const thirty = mountSheet({ wait: 30 })
    expect(thirty.find('.btn.primary').attributes('aria-label'))
      .toBe('30s, try again in 30 seconds')
    const one = mountSheet({ wait: 1 })
    expect(one.find('.btn.primary').text()).toContain('1s')
    expect(one.find('.btn.primary').attributes('aria-label'))
      .toBe('1s, try again in 1 second')
  })

  it('accepts no input while the wait runs', async () => {
    const wrapper = mountSheet({ wait: 12, refusal: SENTENCE })
    await wrapper.findAll('.pin-key').at(0)?.trigger('click')
    await wrapper.find('.pin-sheet').trigger('keydown', { key: '7' })
    expect(wrapper.findAll('.pin-dot.filled')).toHaveLength(0)
    await wrapper.find('.btn.primary').trigger('click')
    expect(wrapper.emitted('submit')).toBeUndefined()
  })

  it('stays a working sheet when the wait is zero, and submits as before', async () => {
    const wrapper = mountSheet({ wait: 0, refusal: 'Wrong PIN. 2 tries left.' })
    const keys = wrapper.findAll('.pin-key')
    expect(keys.every((key) => key.attributes('disabled') === undefined)).toBe(true)
    expect(wrapper.find('.btn.primary').text()).toContain('Unlock')
    for (const digit of ['1', '2', '3', '4']) {
      const key = keys.find((candidate) => candidate.text() === digit)
      await key?.trigger('click')
    }
    await nextTick()
    expect(wrapper.findAll('.pin-dot.filled')).toHaveLength(4)
    await wrapper.find('.btn.primary').trigger('click')
    expect(wrapper.emitted('submit')?.[0]).toEqual(['1234'])
  })

  it('leaves Enter alone on a control that owns it', async () => {
    const wrapper = mountSheet({ wait: 0 })
    for (const digit of ['1', '2', '3', '4']) {
      await wrapper.findAll('.pin-key').find((key) => key.text() === digit)?.trigger('click')
    }
    const sheet = wrapper.get('.pin-sheet').element
    const press = (target: Element): KeyboardEvent => {
      const event = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
      target.dispatchEvent(event)
      return event
    }

    // On the sheet itself Enter is the submit.
    const own = press(sheet)
    expect(own.defaultPrevented).toBe(true)
    expect(wrapper.emitted('submit')?.[0]).toEqual(['1234'])

    // On a control, Enter belongs to that control. Swallowing it here is why
    // Enter did nothing on Cancel and on every digit (#351).
    const cancel = wrapper.get('.btn.ghost').element
    expect(press(cancel).defaultPrevented).toBe(false)
    const key = wrapper.findAll('.pin-key').at(0)?.element as Element
    expect(press(key).defaultPrevented).toBe(false)
  })
})
