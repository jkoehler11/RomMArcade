/**
 * #279: the cabinet's platform list used to express "everything" as an empty
 * multi-select, which is the widest possible setting reached by clearing the
 * last box.  It is an explicit choice now, and clearing the last tick is
 * refused in words rather than silently meaning "all".
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { computed, ref } from 'vue'

const state = vi.hoisted(() => ({
  platforms: null as unknown as { value: unknown[] },
  saveConfig: null as unknown as ReturnType<typeof vi.fn>,
  status: null as unknown as { value: Record<string, unknown> },
}))

const saveConfig = vi.fn(async (_body: unknown) => ({}))
const kioskDisable = vi.fn(async (_pin: string) => ({}))

vi.mock('@/composables/queries', () => ({ usePlatformsQuery: () => state }))
// `ApiError` travels with the api: the sheet's wait clock reads the refusal's
// `retry_after` through `instanceof`, so a mock without the class would make
// every refusal path throw a TypeError instead of showing a sentence.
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
    get attemptsLeft(): number | undefined {
      const value = this.payload.attempts_left
      return typeof value === 'number' ? value : undefined
    }
    get retryAfter(): number | undefined {
      const value = this.payload.retry_after
      return typeof value === 'number' ? value : undefined
    }
  }
  return {
    ApiError,
    api: {
      saveConfig: (body: unknown) => saveConfig(body),
      kioskDisable: (pin: string) => kioskDisable(pin),
      kiosk: async () => ({
        lock: { enabled: true, has_pin: true, unlock_minutes: 10, idle_seconds: 120 },
        kiosk: { enabled: true, has_pin: true, unlock_minutes: 10, idle_seconds: 120 },
        authorized: true,
      }),
    },
  }
})
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: state.status,
    config: ref({}),
    refreshStatus: async () => {},
  }),
}))
vi.mock('@/api/keys', () => ({ keys: { platforms: ['platforms'] } }))

import KioskSettings from '@/components/settings/KioskSettings.vue'

function mountView(kiosk: Record<string, unknown>) {
  state.status = ref({ kiosk })
  state.platforms = ref([
    { id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 4 },
    { id: 2, fs_slug: 'gba', display_name: 'Game Boy Advance', game_count: 2 },
  ])
  const queryClient = new QueryClient()
  return mount(KioskSettings, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { ToggleSwitch: true, PinDialog: true, LockTimingCard: true, MachineSettings: true, BigPictureTheme: true, BigPictureVideo: true, BigPictureScreensaver: true },
    },
  })
}

beforeEach(() => {
  saveConfig.mockClear()
  kioskDisable.mockClear()
  kioskDisable.mockImplementation(async () => ({}))
})

describe('Big Picture settings', () => {
  it('names the screen Big Picture and offers the wide state as a choice', () => {
    const wrapper = mountView({ enabled: true, has_pin: true, platforms: ['snes'] })
    expect(wrapper.text()).toContain('Big Picture')
    expect(wrapper.text()).toContain('All platforms')
    // The cabinet curates the RomM library, not the machine: "device" sent an
    // operator looking at the wrong box.
    expect(wrapper.text()).toContain('show every platform in your RomM library')
    // Checked state is derived from the empty allowlist, not a second setting.
    const toggles = wrapper.findAllComponents({ name: 'ToggleSwitch' })
    expect(toggles.at(0)?.props('modelValue')).toBe(false)
  })

  it('shows All platforms as on when the allowlist is empty', () => {
    const wrapper = mountView({ enabled: true, has_pin: true, platforms: [] })
    const toggles = wrapper.findAllComponents({ name: 'ToggleSwitch' })
    expect(toggles.at(0)?.props('modelValue')).toBe(true)
  })

  it('refuses to empty the list in words, and saves nothing', async () => {
    const wrapper = mountView({ enabled: true, has_pin: true, platforms: ['gba'] })
    const toggles = wrapper.findAllComponents({ name: 'ToggleSwitch' })
    // Untick the only allowed platform (GBA, the second row): that would mean
    // "everything", so it is refused in words instead.
    await toggles.at(2)?.vm.$emit('update:modelValue', false)
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('Tick All platforms to show everything, or pick at least one.')
    expect(saveConfig).not.toHaveBeenCalled()
  })

  it('turning All platforms on writes the empty allowlist', async () => {
    const wrapper = mountView({ enabled: true, has_pin: true, platforms: ['gba'] })
    const all = wrapper.findAllComponents({ name: 'ToggleSwitch' }).at(0)
    await all?.vm.$emit('update:modelValue', true)
    expect(saveConfig).toHaveBeenCalledWith({ lock: { platforms: [] } })
  })

  it('puts the refusal and the wait it names onto the sheet itself', async () => {
    const wrapper = mountView({ enabled: true, has_pin: true, platforms: [] })
    // Turn off (PIN) is the one control that submits a PIN in this state.
    const off = wrapper.findAll('button').find((button) => button.text().includes('Turn off'))
    await off?.trigger('click')
    const sheet = wrapper.findComponent({ name: 'PinDialog' })
    expect(sheet.props('visible')).toBe(true)

    const { ApiError } = await import('@/api/client')
    const sentence = 'Wrong PIN. Wait 30 seconds before trying again.'
    kioskDisable.mockImplementation(async () => {
      throw new ApiError(sentence, 401, { attempts: 3, retry_after: 30 })
    })
    sheet.vm.$emit('submit', '9999')
    await flushPromises()

    // The sentence is the service's; the wait is the number beside it. Both
    // reach the widget that disables the keypad, which is the half #298 left
    // unbuilt: a toast alone left a live keypad on a refused attempt.
    expect(sheet.props('refusal')).toBe(sentence)
    expect(sheet.props('wait')).toBe(30)
    expect(sheet.props('visible')).toBe(true)
  })

  it('leaves the keypad live on a refusal that names no wait', async () => {
    const wrapper = mountView({ enabled: true, has_pin: true, platforms: [] })
    const off = wrapper.findAll('button').find((button) => button.text().includes('Turn off'))
    await off?.trigger('click')
    const sheet = wrapper.findComponent({ name: 'PinDialog' })

    const { ApiError } = await import('@/api/client')
    const sentence = 'Wrong PIN. 2 tries left.'
    kioskDisable.mockImplementation(async () => {
      throw new ApiError(sentence, 401, { attempts: 1, retry_after: 0, attempts_left: 2 })
    })
    sheet.vm.$emit('submit', '9999')
    await flushPromises()

    expect(sheet.props('refusal')).toBe(sentence)
    // `retry_after: 0` is a number, not an absence: the first three misses
    // must not lock the sheet.
    expect(sheet.props('wait')).toBe(0)
  })

  it('dismisses a live refusal on the first key but keeps one that started a wait', async () => {
    const wrapper = mountView({ enabled: true, has_pin: true, platforms: [] })
    const off = wrapper.findAll('button').find((button) => button.text().includes('Turn off'))
    await off?.trigger('click')
    const sheet = wrapper.findComponent({ name: 'PinDialog' })
    const { ApiError } = await import('@/api/client')
    kioskDisable.mockImplementation(async () => {
      throw new ApiError('Wrong PIN. 30 seconds before trying again.', 401, { attempts: 4, retry_after: 30 })
    })
    sheet.vm.$emit('submit', '9999')
    await flushPromises()
    expect(sheet.props('wait')).toBe(30)
    sheet.vm.$emit('clear-refusal')
    await flushPromises()
    expect(sheet.props('refusal')).toBe('Wrong PIN. 30 seconds before trying again.')
    expect(sheet.props('wait')).toBe(30)

    const live = mountView({ enabled: true, has_pin: true, platforms: [] })
    const offLive = live.findAll('button').find((button) => button.text().includes('Turn off'))
    await offLive?.trigger('click')
    const liveSheet = live.findComponent({ name: 'PinDialog' })
    kioskDisable.mockImplementation(async () => {
      throw new ApiError('Wrong PIN. 2 tries left.', 401, { attempts: 1, retry_after: 0, attempts_left: 2 })
    })
    liveSheet.vm.$emit('submit', '9999')
    await flushPromises()
    expect(liveSheet.props('refusal')).toBe('Wrong PIN. 2 tries left.')
    liveSheet.vm.$emit('clear-refusal')
    await flushPromises()
    expect(liveSheet.props('refusal')).toBe('')
    expect(liveSheet.props('wait')).toBe(0)
  })
  it('gives every kiosk PIN path its own title, verb and busy label', async () => {
    const noPin = mountView({ enabled: false, has_pin: false, platforms: [] })
    await noPin.findAll('button').find((button) => button.text().includes('Set a PIN'))?.trigger('click')
    let sheet = noPin.findComponent({ name: 'PinDialog' })
    expect(sheet.props('title')).toBe('Choose a kiosk PIN')
    expect(sheet.props('submitLabel')).toBe('Set PIN')
    expect(sheet.props('busyLabel')).toBe('Setting PIN…')

    const hasPin = mountView({ enabled: false, has_pin: true, platforms: [] })
    await hasPin.findAll('button').find((button) => button.text().includes('Change PIN'))?.trigger('click')
    sheet = hasPin.findComponent({ name: 'PinDialog' })
    expect(sheet.props('title')).toBe('Enter the current PIN')
    expect(sheet.props('submitLabel')).toBe('Continue')
    expect(sheet.props('busyLabel')).toBe('Continue')
    expect(sheet.props('resetKey')).toBe('change-current')
    sheet.vm.$emit('submit', '1234')
    await flushPromises()
    expect(sheet.props('title')).toBe('Set PIN')
    expect(sheet.props('submitLabel')).toBe('Set PIN')
    expect(sheet.props('busyLabel')).toBe('Setting PIN…')
    expect(sheet.props('resetKey')).toBe('change-new')

    await hasPin.findAll('button').find((button) => button.text().includes('Turn on'))?.trigger('click')
    sheet = hasPin.findComponent({ name: 'PinDialog' })
    expect(sheet.props('title')).toBe('Turn on kiosk mode')
    expect(sheet.props('submitLabel')).toBe('Turn on')
    expect(sheet.props('busyLabel')).toBe('Turning on…')

    const on = mountView({ enabled: true, has_pin: true, platforms: [] })
    await on.findAll('button').find((button) => button.text().includes('Turn off'))?.trigger('click')
    sheet = on.findComponent({ name: 'PinDialog' })
    expect(sheet.props('title')).toBe('Turn off kiosk mode')
    expect(sheet.props('submitLabel')).toBe('Turn off')
    expect(sheet.props('busyLabel')).toBe('Turning off…')
  })
})
