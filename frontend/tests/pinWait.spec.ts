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
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { ApiError } from '@/api/client'
import { usePinWait } from '@/composables/usePinWait'
import PinDialog from '@/components/settings/PinDialog.vue'

/** The sheet's own dialog, without PrimeVue's portal: the pad is the subject.
 * The two slots are separate shells so a row can tell the scrolling content
 * from the pinned footer (#353). */
const DialogStub = {
  name: 'Dialog',
  props: ['visible', 'header', 'modal', 'draggable', 'style', 'closable'],
  emits: ['update:visible'],
  template:
    '<div v-if="visible" class="dialog-stub" v-bind="$attrs">'
    + '<div class="dialog-header"><slot name="header" /></div>'
    + '<div class="dialog-content"><slot /></div>'
    + '<div class="dialog-footer"><slot name="footer" /></div></div>',
}

function mountSheet(props: Record<string, unknown> = {}) {
  return mount(PinDialog, {
    props: { visible: true, ...props },
    global: {
      stubs: {
        Dialog: DialogStub,
        AppIcon: { props: ['name'], template: '<i class="icon" :data-name="name" />' },
      },
    },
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
    expect(submit.attributes('aria-label')).toBe('30s, try again when the countdown ends')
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
      .toBe('30s, try again when the countdown ends')
    const one = mountSheet({ wait: 1 })
    expect(one.find('.btn.primary').text()).toContain('1s')
    expect(one.find('.btn.primary').attributes('aria-label'))
      .toBe('1s, try again when the countdown ends')
  })

  it('accepts no input while the wait runs', async () => {
    const wrapper = mountSheet({ wait: 12, refusal: SENTENCE })
    await wrapper.findAll('.pin-key').at(0)?.trigger('click')
    await wrapper.find('.pin-sheet').trigger('keydown', { key: '7' })
    expect(wrapper.findAll('.pin-dot.on')).toHaveLength(0)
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
    expect(wrapper.findAll('.pin-dot.on')).toHaveLength(4)
    await wrapper.find('.btn.primary').trigger('click')
    expect(wrapper.emitted('submit')?.[0]).toEqual(['1234'])
  })

  it('uses the caller verb and keeps it while the request is busy', async () => {
    const wrapper = mountSheet({ wait: 0, submitLabel: 'Turn on', busyLabel: 'Turning on…' })
    expect(wrapper.get('.btn.primary').text()).toBe('Turn on')
    await wrapper.setProps({ busy: true })
    expect(wrapper.get('.btn.primary').text()).toBe('Turning on…')
    await wrapper.setProps({ busy: false })
    expect(wrapper.get('.btn.primary').text()).toBe('Turn on')
  })

  it('renders the backspace key as a filled delete glyph named Delete', () => {
    const wrapper = mountSheet({ wait: 0 })
    const back = wrapper.findAll('.pin-key').at(-1)
    expect(back?.attributes('aria-label')).toBe('Delete')
    expect(back?.attributes('type')).toBe('button')
    expect(back?.find('.icon[data-name="backspace"]').exists()).toBe(true)
    expect(back?.find('.icon[data-name="close"]').exists()).toBe(false)
  })

  it('clears a refused PIN so the next digit lands and a second press cannot resend it', async () => {
    const wrapper = mountSheet({ wait: 0 })
    const keys = wrapper.findAll('.pin-key')
    for (const digit of ['1', '2', '3', '4']) {
      await keys.find((key) => key.text() === digit)?.trigger('click')
    }
    expect(wrapper.findAll('.pin-dot.on')).toHaveLength(4)
    await wrapper.setProps({ busy: true })
    await wrapper.setProps({ busy: false, refusal: 'Wrong PIN. 2 tries left.' })
    await nextTick()
    expect(wrapper.findAll('.pin-dot.on')).toHaveLength(0)
    expect(wrapper.get('.btn.primary').attributes('disabled')).toBeDefined()
    await keys.find((key) => key.text() === '7')?.trigger('click')
    expect(wrapper.findAll('.pin-dot.on')).toHaveLength(1)
    await wrapper.get('.btn.primary').trigger('click')
    expect(wrapper.emitted('submit')).toBeUndefined()
  })

  it('clears the field when the flow advances to another step', async () => {
    const wrapper = mountSheet({ wait: 0, resetKey: 'change-current' })
    for (const digit of ['1', '2', '3', '4']) {
      await wrapper.findAll('.pin-key').find((key) => key.text() === digit)?.trigger('click')
    }
    expect(wrapper.findAll('.pin-dot.on')).toHaveLength(4)
    await wrapper.setProps({ resetKey: 'change-new' })
    expect(wrapper.findAll('.pin-dot.on')).toHaveLength(0)
    expect(wrapper.get('.btn.primary').attributes('disabled')).toBeDefined()
  })

  it('announces the entered count without exposing the digits', async () => {
    const wrapper = mountSheet({ wait: 0 })
    const count = wrapper.get('.sr-only')
    expect(count.attributes('role')).toBe('status')
    expect(count.attributes('aria-live')).toBe('polite')
    expect(count.text()).toBe('0 of 4 digits entered')
    expect(wrapper.get('.pin-display').attributes('aria-hidden')).toBe('true')
    expect(wrapper.findAll('.pin-dot').every((dot) => dot.attributes('aria-hidden') === 'true')).toBe(true)
    await wrapper.findAll('.pin-key').find((key) => key.text() === '7')?.trigger('click')
    expect(count.text()).toBe('1 of 4 digits entered')
    expect(count.text()).not.toContain('7')
  })

  it('keeps the count silent while a refusal speaks and asks to clear it on the first key', async () => {
    const wrapper = mountSheet({ wait: 0, refusal: 'Wrong PIN. 2 tries left.' })
    expect(wrapper.get('.sr-only').text()).toBe('')
    await wrapper.findAll('.pin-key').find((key) => key.text() === '5')?.trigger('click')
    expect(wrapper.emitted('clear-refusal')).toHaveLength(1)
  })

  it('leaves the refusal untouched while a wait runs', async () => {
    const wrapper = mountSheet({ wait: 30, refusal: 'Too many tries. Wait 30 seconds before trying again.' })
    await wrapper.get('.pin-sheet').trigger('keydown', { key: '7' })
    expect(wrapper.emitted('clear-refusal')).toBeUndefined()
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

  it('puts the countdown in its own readout, sized for the cabinet', async () => {
    const lockedSheet = mountSheet({ wait: 30 })
    const readout = lockedSheet.find('.wait-readout')
    expect(readout.exists()).toBe(true)
    expect(readout.text()).toBe('30s')
    // Unlocked, there is no readout to hold a width: the button is a button.
    const openSheet = mountSheet({ wait: 0 })
    expect(openSheet.find('.wait-readout').exists()).toBe(false)
    expect(openSheet.find('.btn.primary').text()).toContain('Unlock')
  })

  it('declares both halves of the width rule, in one block', async () => {
    // jsdom has no layout (every rect is 0x0), so the width equality itself is
    // a live measurement. What can be gated here is the declaration: dropping
    // either half leaves the readout moving and looks identical from the DOM.
    const source = readFileSync(resolve(process.cwd(), 'src/components/settings/PinDialog.vue'), 'utf8')
    const rule = source.match(/\.wait-readout\s*\{([^}]*)\}/)?.[1] ?? ''
    // The value, not the property name: the ladder ends at 1800 s, which is
    // five glyphs, and `3ch` held only the `9s` against `30s` step. A row
    // pinning `min-width:` alone let `3ch -> 1ch` through.
    expect(rule).toContain('min-width: 5ch')
    expect(rule).toContain('font-variant-numeric: tabular-nums')
    // And the ten-foot sizes, which is the finding: 15 px was invisible in a
    // DOM dump and obvious three metres from the screen.
    expect(source).toContain('[data-density="ten-foot"] .wait-readout { font-size: 22px; font-weight: 700; }')
    expect(source).toContain('[data-density="ten-foot"] .pin-sheet .btn { font-size: 20px; }')
  })

  it('keeps the action row out of the scrolling content', async () => {
    // #353: at 720p the sheet overflowed and the countdown button was the
    // element below the fold, on a screen with no way to scroll to it.
    const wrapper = mountSheet({ wait: 30 })
    expect(wrapper.find('.dialog-content .pin-key').exists()).toBe(true)
    expect(wrapper.find('.dialog-content .btn.primary').exists()).toBe(false)
    const footer = wrapper.find('.dialog-footer .btn.primary')
    expect(footer.exists()).toBe(true)
    expect(footer.text()).toContain('30s')
    expect(wrapper.find('.dialog-footer .btn.ghost').exists()).toBe(true)
  })


  it('renders the refusal above the scrolling content box and owns its label id (#359)', () => {
    const wrapper = mountSheet({ busy: false, wait: 30, refusal: 'Too many wrong PINs. Try again in 30 seconds.' })
    const dialog = wrapper.get('.dialog-stub')
    // The dialog's accessible name resolves to an element this component renders.
    expect(dialog.attributes('aria-labelledby')).toBe('pin-sheet-title')
    const title = wrapper.get('#pin-sheet-title')
    expect(title.text()).toBe('Enter the PIN')
    // The refusal is in the header, outside .dialog-content, so the keypad is
    // not pushed past the fold by a sentence about the countdown.
    const header = wrapper.get('.dialog-header')
    expect(header.get('[role="alert"]').text()).toBe('Too many wrong PINs. Try again in 30 seconds.')
    expect(wrapper.find('.dialog-content .refusal').exists()).toBe(false)
    expect(wrapper.find('.dialog-content .available').exists()).toBe(false)
    expect(wrapper.findAll('.dialog-content .pin-key').length).toBe(12)
  })

  it('states the field is live again in the header once the wait expires (#359)', () => {
    const wrapper = mountSheet({ wait: 0, available: true, refusal: 'Too many wrong PINs. Try again in 30 seconds.' })
    const header = wrapper.get('.dialog-header')
    expect(header.get('[role="status"]').text()).toBe('You can try again.')
    expect(wrapper.find('.dialog-content .available').exists()).toBe(false)
  })


  it('renders m:ss past a minute and keeps one figure in the accessible name (#354)', () => {
    const five = mountSheet({ wait: 327 })
    expect(five.get('.wait-readout').text()).toBe('5:27')
    const submit = five.get('.btn.primary')
    expect(submit.attributes('aria-label')).toBe('5:27, try again when the countdown ends')
    expect(submit.attributes('aria-label')).not.toContain('327')

    const half = mountSheet({ wait: 1800 })
    expect(half.get('.wait-readout').text()).toBe('30:00')
    expect(half.get('.btn.primary').attributes('aria-label')).toBe('30:00, try again when the countdown ends')

    // Under 60 s nothing changes.
    const under = mountSheet({ wait: 45 })
    expect(under.get('.wait-readout').text()).toBe('45s')
    expect(under.get('.btn.primary').attributes('aria-label')).toBe('45s, try again when the countdown ends')
  })


  it('shows the clock glyph while locked and the check glyph when idle (#409)', () => {
    const lockedSheet = mountSheet({ wait: 30 })
    expect(lockedSheet.find('.btn.primary .icon[data-name="clock"]').exists()).toBe(true)
    expect(lockedSheet.find('.btn.primary .icon[data-name="check"]').exists()).toBe(false)
    expect(lockedSheet.get('.btn.primary .wait-readout').text()).toBe('30s')

    const idle = mountSheet({ wait: 0 })
    expect(idle.find('.btn.primary .icon[data-name="check"]').exists()).toBe(true)
    expect(idle.find('.btn.primary .icon[data-name="clock"]').exists()).toBe(false)
    expect(idle.get('.btn.primary').text()).toContain('Unlock')
  })


  it('declares the short-height 1024x600 rules and marks the dialog for them (#359)', () => {
    const wrapper = mountSheet({ wait: 1800, refusal: 'Too many tries. Wait 30 minutes before trying again.' })
    // The dialog carries the hook class main.css needs to reach PrimeVue's
    // teleported header/content padding.
    expect(wrapper.get('.dialog-stub').classes()).toContain('pin-dialog')
    const sheet = readFileSync(resolve(process.cwd(), 'src/components/settings/PinDialog.vue'), 'utf8')
    const shortRule = sheet.slice(sheet.indexOf('@media (max-height: 700px)'))
    expect(shortRule).toContain('font-size: 18px; line-height: 1.3;')
    const mainCss = readFileSync(resolve(process.cwd(), 'src/styles/main.css'), 'utf8')
    expect(mainCss).toContain('html[data-density="ten-foot"] .pin-dialog .p-dialog-header { padding-top: 12px; padding-bottom: 12px; }')
    expect(mainCss).toContain('html[data-density="ten-foot"] .pin-dialog .p-dialog-content { padding-bottom: 12px; }')
  })
})
