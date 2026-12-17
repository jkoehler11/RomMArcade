/**
 * #291: the lock timing card.  The server clamps silently (`idle_seconds`
 * 500 -> 240) and a non-integer is refused only by the client, so the rows
 * below drive the wire: what was PUT, what the field settled on, and what the
 * save's own answer (including `authorized: false` after a lowering save)
 * paints without a reload.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'

const state = vi.hoisted(() => ({
  kiosk: null as unknown as () => Promise<unknown>,
  toasts: [] as string[],
}))

const saveConfig = vi.fn()
const kioskUnlock = vi.fn()

vi.mock('@/api/client', () => {
  class ApiError extends Error {
    status: number
    payload: Record<string, unknown>
    constructor(message: string, status = 0, payload: Record<string, unknown> = {}) {
      super(message)
      this.name = 'ApiError'
      this.status = status
      this.payload = payload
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
  useStatusStore: () => ({ refreshStatus: async () => {} }),
}))

import LockTimingCard from '@/components/settings/LockTimingCard.vue'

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

function mountCard(kioskImpl: () => Promise<unknown>) {
  state.kiosk = kioskImpl
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return mount(LockTimingCard, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { AppIcon: true, PinDialog: PinDialogStub },
    },
  })
}

function saveButton(wrapper: ReturnType<typeof mountCard>) {
  return wrapper.findAll('button').find((button) => button.text().includes('Save'))!
}

beforeEach(() => {
  saveConfig.mockReset()
  kioskUnlock.mockReset()
  state.toasts = []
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
    expect(saveButton(wrapper).attributes('disabled')).toBeDefined()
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
    expect(saveButton(wrapper).attributes('disabled')).toBeDefined()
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
    expect(saveButton(wrapper).attributes('disabled')).toBeUndefined()
    await saveButton(wrapper).trigger('click')
    await flushPromises()
    expect(saveConfig).toHaveBeenCalledWith({ lock: { idle_seconds: 500, unlock_minutes: 10 } })
    expect((wrapper.get('#lockIdleSeconds').element as HTMLInputElement).value).toBe('240')
    expect(state.toasts).toContain('Cabinet timing saved')
    expect(saveButton(wrapper).attributes('disabled')).toBeDefined()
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

  it('shows the server refusal inline and echoes the stored value after a refused save', async () => {
    const { ApiError } = await import('@/api/client')
    saveConfig.mockRejectedValue(
      new ApiError('Big Picture is locked. Enter the PIN in Settings → Big Picture, then try again.', 403, { kiosk: true }),
    )
    let lockedNow = false
    const wrapper = mountCard(async () => kioskAnswer({}, !lockedNow))
    await flushPromises()
    await wrapper.get('#lockIdleSeconds').setValue('500')
    lockedNow = true
    await saveButton(wrapper).trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Big Picture is locked. Enter the PIN in Settings → Big Picture, then try again.')
    expect((wrapper.get('#lockIdleSeconds').element as HTMLInputElement).value).toBe('120')
    expect(state.toasts).not.toContain('Cabinet timing saved')
  })
})
