/**
 * #291: the lock timing card.  The server clamps silently (`unlock_minutes`
 * to 1-240, `idle_seconds` to 0-3600) and a non-integer is refused only by
 * the client, so the rows below drive the wire: what was PUT, what the field
 * settled on, and what the save's own answer (including `authorized: false`
 * after a lowering save) paints without a reload.  The later rows cover the
 * deltas ux raised against the first merge: focus kept while saving (D1) and
 * a 403 gate refusal that keeps the dirty draft (D2).
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'

const state = vi.hoisted(() => ({
  kiosk: null as unknown as () => Promise<unknown>,
  toasts: [] as string[],
  cabinet: false,
}))

const saveConfig = vi.fn()
const kioskUnlock = vi.fn()

vi.mock('@/api/client', () => {
  class ApiError extends Error {
    status: number
    payload: Record<string, unknown>
    kiosk: boolean
    constructor(message: string, status = 0, payload: Record<string, unknown> = {}) {
      super(message)
      this.name = 'ApiError'
      this.status = status
      this.payload = payload
      this.kiosk = Boolean(payload.kiosk)
    }
    get retryAfter(): number | undefined {
      const value = this.payload.retry_after
      return typeof value === 'number' ? value : undefined
    }
  }
  return {
    ApiError,
    api: {
      kiosk: () => state.kiosk(),
      saveConfig: (body: unknown) => saveConfig(body),
      kioskUnlock: (pin: string) => kioskUnlock(pin),
    },
  }
})

vi.mock('@/composables/useToasts', () => ({
  useToasts: () => ({
    toast: (message: string) => { state.toasts.push(message) },
  }),
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    refreshStatus: async () => {},
    get kioskCabinet() { return { value: state.cabinet } },
  }),
}))

import LockTimingCard from '@/components/settings/LockTimingCard.vue'
import { takeMessage } from '@/lib/handoff'

function lock(over: Record<string, unknown> = {}) {
  return { enabled: true, has_pin: true, unlock_minutes: 10, idle_seconds: 120, ...over }
}

/** `GET /api/kiosk`: the session fact is at the top level. */
function kioskAnswer(over: Record<string, unknown> = {}, authorized = true) {
  const body = lock(over)
  return { lock: body, kiosk: body, authorized }
}

/** `PUT /api/config`: the lock state the write produced, nested like `/api/status`. */
function saveResponse(over: Record<string, unknown> = {}, authorized = true) {
  return {
    config: {},
    status: {},
    lock: lock({ ...over, authorized }),
    kiosk: lock({ ...over, authorized }),
  }
}

const PinDialogStub = {
  name: 'PinDialog',
  props: ['visible', 'title', 'note', 'busy', 'wait', 'refusal', 'available'],
  emits: ['submit', 'update:visible'],
  template: '<div class="pin-dialog-stub" :data-visible="String(visible)" />',
}

function mountCard(kioskImpl: () => Promise<unknown>, attach = false) {
  state.kiosk = kioskImpl
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return mount(LockTimingCard, {
    ...(attach ? { attachTo: document.body } : {}),
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { AppIcon: true, PinDialog: PinDialogStub },
    },
  })
}

function saveButton(wrapper: ReturnType<typeof mountCard>) {
  return wrapper.findAll('button').find((button) => {
    const label = button.text().trim()
    return label === 'Save' || label.includes('Saving')
  })!
}

beforeEach(() => {
  saveConfig.mockReset()
  kioskUnlock.mockReset()
  state.toasts = []
  state.cabinet = false
  sessionStorage.clear()
})

describe('Lock timing card', () => {
  it('holds an em dash and disabled fields until /api/kiosk answers, with nothing prefilled', async () => {
    const wrapper = mountCard(() => new Promise(() => {}))
    await flushPromises()
    const idle = wrapper.get('#lockIdleSeconds').element as HTMLInputElement
    const unlock = wrapper.get('#lockUnlockMinutes').element as HTMLInputElement
    expect(idle.value).toBe('—')
    expect(unlock.value).toBe('—')
    expect(idle.disabled).toBe(true)
    expect(unlock.disabled).toBe(true)
    expect(saveButton(wrapper).attributes('aria-disabled')).toBe('true')
    // No 10 or 120 on screen: a default a save could write over a real 240.
    expect(wrapper.text()).not.toMatch(/\b(10|120)\b/)
  })

  it('renders the stored values with their units and both labels once loaded', async () => {
    const wrapper = mountCard(async () => kioskAnswer())
    await flushPromises()
    await wrapper.vm.$nextTick()
    const idle = wrapper.get('#lockIdleSeconds').element as HTMLInputElement
    const unlock = wrapper.get('#lockUnlockMinutes').element as HTMLInputElement
    expect(idle.value).toBe('120')
    expect(unlock.value).toBe('10')
    expect(idle.disabled).toBe(false)
    expect(unlock.disabled).toBe(false)
    expect(wrapper.text()).toContain('Return to the shelf after')
    expect(wrapper.text()).toContain('Operator unlock lasts')
    expect(wrapper.text()).toContain('The PIN is asked for again when you do.')
    expect(wrapper.text()).toContain('After this, changing anything needs the PIN again. Nothing you changed is lost.')
    // The unit lives inside the field; the stored unit is never converted.
    expect(wrapper.get('#lockIdleSeconds').element.parentElement?.textContent).toContain('seconds')
    expect(wrapper.get('#lockUnlockMinutes').element.parentElement?.textContent).toContain('minutes')
    expect(saveButton(wrapper).attributes('aria-disabled')).toBe('true')
    // A clean Save is aria-disabled, never a native disabled node: focus can
    // still rest on it when the draft goes clean after a click-save (D1).
    expect((saveButton(wrapper).element as HTMLButtonElement).disabled).toBe(false)
  })

  it('says 0 turns the timer off and warns when a draft lowers the unlock window', async () => {
    const wrapper = mountCard(async () => kioskAnswer())
    await flushPromises()
    await wrapper.get('#lockIdleSeconds').setValue('0')
    expect(wrapper.text()).toContain('0 turns the timer off; an untouched cabinet stays unlocked.')
    // Raising the window keeps the current unlock; the help line stays plain.
    await wrapper.get('#lockUnlockMinutes').setValue('30')
    expect(wrapper.text()).not.toContain('Saving this ends your current unlock now.')
    // Lowering it revokes the live token on save, so the draft says so.
    await wrapper.get('#lockUnlockMinutes').setValue('3')
    expect(wrapper.text()).toContain('Saving this ends your current unlock now.')
  })

  it('saves the pair, settles on the clamped server value and toasts once', async () => {
    saveConfig.mockResolvedValue(saveResponse({ idle_seconds: 240 }))
    const wrapper = mountCard(async () => kioskAnswer())
    await flushPromises()
    await wrapper.get('#lockIdleSeconds').setValue('500')
    expect(saveButton(wrapper).attributes('aria-disabled')).toBeUndefined()
    await saveButton(wrapper).trigger('click')
    await flushPromises()
    expect(saveConfig).toHaveBeenCalledWith({ lock: { idle_seconds: 500, unlock_minutes: 10 } })
    expect((wrapper.get('#lockIdleSeconds').element as HTMLInputElement).value).toBe('240')
    expect(state.toasts).toContain('Cabinet timing saved')
    expect(saveButton(wrapper).attributes('aria-disabled')).toBe('true')
  })

  it('saves when Enter is pressed in a field', async () => {
    saveConfig.mockResolvedValue(saveResponse())
    const wrapper = mountCard(async () => kioskAnswer())
    await flushPromises()
    await wrapper.get('#lockIdleSeconds').setValue('30')
    await wrapper.get('#lockIdleSeconds').trigger('keydown.enter')
    await flushPromises()
    expect(saveConfig).toHaveBeenCalledWith({ lock: { idle_seconds: 30, unlock_minutes: 10 } })
  })

  it('refuses a non-integer inline with no PUT and echoes the saved value', async () => {
    const wrapper = mountCard(async () => kioskAnswer())
    await flushPromises()
    await wrapper.get('#lockIdleSeconds').setValue('7.5')
    await saveButton(wrapper).trigger('click')
    await flushPromises()
    expect(saveConfig).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Whole numbers only. The cabinet is still set to 120 seconds.')
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)
  })

  it('reads locked from a lowering save answer with no reload and offers the PIN sheet', async () => {
    saveConfig.mockResolvedValue(saveResponse({ unlock_minutes: 3 }, false))
    const server = { unlock_minutes: 10 }
    const wrapper = mountCard(async () => kioskAnswer(server, true))
    await flushPromises()
    await wrapper.get('#lockUnlockMinutes').setValue('3')
    await saveButton(wrapper).trigger('click')
    await flushPromises()
    const idle = wrapper.get('#lockIdleSeconds').element as HTMLInputElement
    expect(idle.readOnly).toBe(true)
    expect(wrapper.text()).toContain('Big Picture is locked. Enter the PIN to change these settings.')
    const pinButton = wrapper.findAll('button').find((button) => button.text().includes('Enter PIN to change'))
    expect(pinButton).toBeTruthy()
    expect(saveConfig).toHaveBeenCalledTimes(1)
    // Enter PIN to change opens the sheet rather than sending a write.
    await pinButton!.trigger('click')
    const sheet = wrapper.findComponent({ name: 'PinDialog' })
    expect(sheet.props('visible')).toBe(true)
    expect(saveConfig).toHaveBeenCalledTimes(1)

    // The PIN unlocks through the same route, then the card re-reads the lock
    // state from the server and is editable again.
    kioskUnlock.mockResolvedValue({})
    server.unlock_minutes = 3
    sheet.vm.$emit('submit', '1234')
    await flushPromises()
    expect(kioskUnlock).toHaveBeenCalledWith('1234')
    expect(sheet.props('visible')).toBe(false)
    expect((wrapper.get('#lockIdleSeconds').element as HTMLInputElement).readOnly).toBe(false)
    expect((wrapper.get('#lockUnlockMinutes').element as HTMLInputElement).value).toBe('3')
    expect(saveButton(wrapper)).toBeTruthy()
  })

  it('leaves its confirmation to the cabinet that replaces the page, once (#501)', async () => {
    const wrapper = mountCard(async () => kioskAnswer())
    await flushPromises()
    saveConfig.mockResolvedValue(saveResponse({ unlock_minutes: 3 }, false))
    state.cabinet = true
    await wrapper.get('#lockUnlockMinutes').setValue('3')
    await saveButton(wrapper).trigger('click')
    await flushPromises()
    expect(state.toasts).toEqual([])
    expect(takeMessage()).toBe('Cabinet timing saved')
    expect(takeMessage()).toBe('')
  })

  it('locks by itself when the unlock runs out, and keeps the draft (#500)', async () => {
    vi.useFakeTimers()
    try {
      let authorized = true
      const asked = vi.fn(async () => kioskAnswer({}, authorized))
      const wrapper = mountCard(asked)
      await vi.advanceTimersByTimeAsync(10)
      await wrapper.get('#lockIdleSeconds').setValue('45')
      authorized = false
      await vi.advanceTimersByTimeAsync(10_000)
      expect(wrapper.text()).toContain('Big Picture is locked')
      const idle = wrapper.get('#lockIdleSeconds').element as HTMLInputElement
      expect(idle.readOnly).toBe(true)
      expect(idle.value).toBe('45')
      expect(saveConfig).not.toHaveBeenCalled()
      // Nothing left to watch for.
      const calls = asked.mock.calls.length
      await vi.advanceTimersByTimeAsync(60_000)
      expect(asked).toHaveBeenCalledTimes(calls)
      wrapper.unmount()
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps a non-gate refusal inline and echoes the stored value', async () => {
    const { ApiError } = await import('@/api/client')
    saveConfig.mockRejectedValue(new ApiError('Request failed (500)', 500))
    let lockedNow = false
    const wrapper = mountCard(async () => kioskAnswer({}, !lockedNow))
    await flushPromises()
    await wrapper.get('#lockIdleSeconds').setValue('500')
    lockedNow = true
    await saveButton(wrapper).trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Request failed (500)')
    expect((wrapper.get('#lockIdleSeconds').element as HTMLInputElement).value).toBe('120')
    expect(state.toasts).not.toContain('Cabinet timing saved')
  })

  it('paints the locked card from a 403 gate refusal, keeps the draft, and re-enables Save after the PIN (D2)', async () => {
    const { ApiError } = await import('@/api/client')
    saveConfig.mockRejectedValueOnce(
      new ApiError('Big Picture is locked. Enter the PIN in Settings → Big Picture, then try again.', 403, { kiosk: true }),
    )
    const server = { unlock_minutes: 10, idle_seconds: 120 }
    const wrapper = mountCard(async () => kioskAnswer(server, true))
    await flushPromises()
    await wrapper.get('#lockIdleSeconds').setValue('45')
    await saveButton(wrapper).trigger('click')
    await flushPromises()
    // Locked from the refusal itself; the server's sentence is not printed
    // under the card's own, and the typed value is not reseeded away.
    expect(wrapper.text()).toContain('Big Picture is locked. Enter the PIN to change these settings.')
    expect(wrapper.text()).not.toContain('Enter the PIN in Settings → Big Picture')
    expect((wrapper.get('#lockIdleSeconds').element as HTMLInputElement).value).toBe('45')
    expect((wrapper.get('#lockIdleSeconds').element as HTMLInputElement).readOnly).toBe(true)
    expect(saveConfig).toHaveBeenCalledTimes(1)
    expect(state.toasts).not.toContain('Cabinet timing saved')

    const pinButton = wrapper.findAll('button').find((button) => button.text().includes('Enter PIN to change'))!
    await pinButton.trigger('click')
    const sheet = wrapper.findComponent({ name: 'PinDialog' })
    kioskUnlock.mockResolvedValue({})
    sheet.vm.$emit('submit', '1234')
    await flushPromises()
    expect(kioskUnlock).toHaveBeenCalledWith('1234')

    // After the PIN: still the typed draft, editable again, Save live.
    const field = wrapper.get('#lockIdleSeconds').element as HTMLInputElement
    expect(field.readOnly).toBe(false)
    expect(field.value).toBe('45')
    const save = saveButton(wrapper)
    expect(save.attributes('aria-disabled')).toBeUndefined()
    saveConfig.mockResolvedValueOnce(saveResponse({ idle_seconds: 45 }))
    await save.trigger('click')
    await flushPromises()
    expect(saveConfig).toHaveBeenLastCalledWith({ lock: { idle_seconds: 45, unlock_minutes: 10 } })
    expect((wrapper.get('#lockIdleSeconds').element as HTMLInputElement).value).toBe('45')
    expect(state.toasts).toContain('Cabinet timing saved')
  })

  it('keeps the focused field enabled and focused while Enter-save is in flight (D1)', async () => {
    let resolveSave: (value: unknown) => void = () => {}
    saveConfig.mockImplementation(() => new Promise((resolve) => { resolveSave = resolve }))
    const wrapper = mountCard(async () => kioskAnswer(), true)
    await flushPromises()
    const input = wrapper.get('#lockIdleSeconds')
    await input.setValue('30')
    ;(input.element as HTMLInputElement).focus()
    expect(document.activeElement).toBe(input.element)
    await input.trigger('keydown.enter')
    await flushPromises()
    expect(saveConfig).toHaveBeenCalledTimes(1)
    // In flight: no native disabled on the focused node, busy is announced.
    expect((input.element as HTMLInputElement).disabled).toBe(false)
    expect(input.attributes('aria-busy')).toBe('true')
    const button = saveButton(wrapper)
    expect((button.element as HTMLButtonElement).disabled).toBe(false)
    expect(button.attributes('aria-disabled')).toBe('true')
    expect(button.attributes('aria-busy')).toBe('true')
    expect(button.classes()).toContain('installing')
    expect(button.text()).toContain('Saving…')
    expect(document.activeElement).toBe(input.element)
    // A second Enter while the first PUT is open is refused at the guard.
    await input.trigger('keydown.enter')
    expect(saveConfig).toHaveBeenCalledTimes(1)

    resolveSave(saveResponse({ idle_seconds: 30 }))
    await flushPromises()
    expect(document.activeElement).toBe(input.element)
    expect(button.classes()).not.toContain('installing')
    expect(button.attributes('aria-busy')).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps focus on Save after a click-save settles (D1)', async () => {
    let resolveSave: (value: unknown) => void = () => {}
    saveConfig.mockImplementation(() => new Promise((resolve) => { resolveSave = resolve }))
    const wrapper = mountCard(async () => kioskAnswer(), true)
    await flushPromises()
    await wrapper.get('#lockIdleSeconds').setValue('30')
    const button = saveButton(wrapper)
    ;(button.element as HTMLButtonElement).focus()
    await button.trigger('click')
    await flushPromises()
    expect(button.attributes('aria-busy')).toBe('true')
    expect(document.activeElement).toBe(button.element)
    resolveSave(saveResponse({ idle_seconds: 30 }))
    await flushPromises()
    expect(document.activeElement).toBe(button.element)
    // Clean again, so Save is aria-disabled but still a focusable node.
    expect(button.attributes('aria-disabled')).toBe('true')
    expect((button.element as HTMLButtonElement).disabled).toBe(false)
    wrapper.unmount()
  })

  it('sizes Save and Saving… to one measured box so the button does not jump', () => {
    const source = readFileSync(resolve(process.cwd(), 'src/components/settings/LockTimingCard.vue'), 'utf8')
    expect(source).toContain('.timing-save { min-width: 167px; }')
  })
})
