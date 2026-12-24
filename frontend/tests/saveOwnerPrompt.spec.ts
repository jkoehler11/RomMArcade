import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const h = vi.hoisted(() => ({ play: vi.fn(), require: vi.fn(), toast: vi.fn() }))
vi.mock('@/api/client', () => ({
  api: { play: h.play },
  ApiError: class ApiError extends Error {
    constructor(message: string, public payload: Record<string, unknown>) { super(message) }
  },
}))
vi.mock('@tanstack/vue-query', () => ({ useQueryClient: () => ({ invalidateQueries: vi.fn() }) }))
vi.mock('@/composables/useDownloads', () => ({ useDownloadsStore: () => ({ onJobDone: vi.fn(), refresh: vi.fn() }) }))
vi.mock('@/composables/useToasts', () => ({ toast: h.toast }))
vi.mock('primevue/useconfirm', () => ({ useConfirm: () => ({ require: h.require }) }))

import { ApiError } from '@/api/client'
import SaveOwnerPrompt from '@/components/game/SaveOwnerPrompt.vue'
import { useRomActions } from '@/composables/useRomActions'

const refusal = () => new (ApiError as unknown as new (m: string, p: object) => Error)(
  "The save for Mario on this machine is alice's.",
  { save_sync: { status: 'other_account' }, save_conflict: false, save_owner: { name: 'alice', me: 'bob' } },
)

describe("another account's save (#679)", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useRomActions().saveOwnerPrompt.value = null
    useRomActions().playError.value = null
  })

  it('asks, and plays on with the save only when told to', async () => {
    mount(SaveOwnerPrompt)
    const actions = useRomActions()
    h.play.mockRejectedValueOnce(refusal())
    await actions.playRom(7)
    await flushPromises()
    expect(actions.playError.value).toBeNull()
    expect(h.require).toHaveBeenCalledTimes(1)
    const asked = h.require.mock.calls[0]![0]
    expect(asked.header).toBe("Use alice's save?")
    expect(asked.message).toContain("bob's RomM account")
    expect(h.play.mock.calls[0]![5]).toBe(false)

    h.play.mockResolvedValueOnce({ saves: { uploaded: 1 } })
    asked.accept()
    await flushPromises()
    expect(h.play).toHaveBeenCalledTimes(2)
    expect(h.play.mock.calls[1]![5]).toBe(true)
    expect(actions.saveOwnerPrompt.value).toBeNull()
  })

  it('starts nothing when the answer is no, and asks again next time', async () => {
    mount(SaveOwnerPrompt)
    const actions = useRomActions()
    for (const times of [1, 2]) {
      h.play.mockRejectedValueOnce(refusal())
      await actions.playRom(7)
      await flushPromises()
      expect(h.require).toHaveBeenCalledTimes(times)
      h.require.mock.calls[times - 1]![0].reject()
    }
    expect(h.play).toHaveBeenCalledTimes(2)
  })
})
