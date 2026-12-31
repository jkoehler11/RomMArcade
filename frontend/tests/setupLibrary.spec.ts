/**
 * The setup's library step (#268): how far the read is, and what an empty, a
 * failed and a slow one say.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'

const api = vi.hoisted(() => ({ readLibrary: vi.fn(), libraryProgress: vi.fn() }))
const { ApiError } = vi.hoisted(() => ({
  ApiError: class ApiError extends Error {
    constructor(message: string, readonly status = 0) { super(message) }
  },
}))
vi.mock('@/api/client', () => ({ api, ApiError }))

import LibraryStep from '@/components/setup/LibraryStep.vue'

let step: VueWrapper
const text = (name: string) => step.find(`[data-test="${name}"]`)
const settle = (ms = 0) => vi.advanceTimersByTimeAsync(ms)

async function open(): Promise<void> {
  step = mount(LibraryStep, { global: { stubs: { AppIcon: true } } })
  await settle()
}

describe('the library step', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    api.libraryProgress.mockResolvedValue({ reading: true, read: 0, total: 0 })
  })
  afterEach(() => {
    step.unmount()
    vi.useRealTimers()
    vi.resetAllMocks()
  })

  it('shows how much was read, then what is there', async () => {
    let finish = (_: unknown) => {}
    api.readLibrary.mockReturnValue(new Promise((resolve) => { finish = resolve }))
    await open()
    const bar = () => step.get('[role="progressbar"]').attributes()
    expect(text('library-line').text()).toBe('Asking RomM what it has…')
    expect(bar()['aria-valuenow']).toBeUndefined()
    expect(text('library-next').attributes('disabled')).toBeDefined()
    api.libraryProgress.mockResolvedValue({ reading: true, read: 500, total: 2000 })
    await settle(400)
    expect(text('library-line').text()).toBe('Read 500 of 2,000 entries')
    expect(bar()['aria-valuenow']).toBe('25')
    finish({ games: 1, platforms: 1 })
    await settle()
    expect(text('library-total').text()).toBe('1 game on 1 platform')
    const asked = api.libraryProgress.mock.calls.length
    await settle(5000)
    expect(api.libraryProgress).toHaveBeenCalledTimes(asked)
    await text('library-next').trigger('click')
    expect(step.emitted('next')).toHaveLength(1)
  })

  it('an empty library is said to be empty, and does not stop the setup', async () => {
    api.readLibrary.mockResolvedValue({ games: 0, platforms: 0 })
    await open()
    expect(text('empty-library').text()).toContain('it has no games yet')
    expect(text('library-next').attributes('disabled')).toBeUndefined()
  })

  it('a failed read is not an empty library: try again, or go on', async () => {
    api.readLibrary.mockRejectedValueOnce(new ApiError("RomM didn't answer", 502))
    await open()
    expect(text('library-problem').text()).toContain("RomM didn't answer. The library isn't loaded yet.")
    expect(text('empty-library').exists()).toBe(false)
    expect(text('library-skip').exists()).toBe(true)
    api.readLibrary.mockResolvedValue({ games: 4, platforms: 2 })
    await text('library-retry').trigger('click')
    await settle()
    expect(text('library-total').text()).toBe('4 games on 2 platforms')
  })

  it('a refused sign-in leads back to signing in', async () => {
    api.readLibrary.mockRejectedValue(new ApiError('RomM refused the token.', 401))
    await open()
    expect(text('library-problem').text()).toContain('Go back and sign in again.')
    expect(text('library-back').text()).toBe('Sign in again')
    await text('library-back').trigger('click')
    expect(step.emitted('back')).toHaveLength(1)
  })

  it('a slow read says so and can be left running', async () => {
    api.readLibrary.mockReturnValue(new Promise(() => {}))
    await open()
    expect(text('library-slow').exists()).toBe(false)
    await settle(12_000)
    expect(text('library-slow').text()).toContain('taking a while')
    await text('library-skip').trigger('click')
    expect(step.emitted('next')).toHaveLength(1)
  })
})
