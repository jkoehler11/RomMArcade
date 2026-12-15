import { describe, expect, it, vi } from 'vitest'
import type { Ref } from 'vue'
import type { UpdateInfo } from '@/api/types'

// The store reads one snapshot: the status payload's `update` field. The ref is
// created inside the mock so it is stable across calls, and the tests write to
// it directly: `createGlobalState` builds the store once per suite, so a
// per-test mock object would be invisible to the already-created computeds.
vi.mock('@/composables/useStatus', async () => {
  const { ref } = await import('vue')
  const status = ref<Record<string, unknown> | null>(null)
  return { useStatusStore: () => ({ status }) }
})

vi.mock('@/composables/useToasts', () => ({ toast: vi.fn() }))

vi.mock('@/api/client', () => ({
  api: {
    status: vi.fn(async () => ({})),
    updateInfo: vi.fn(async () => ({ checked_at: '' })),
    emulatorUpdates: vi.fn(async () => ({ updates: [], manual: [], system: [] })),
  },
}))

import { useUpdatesStore } from '@/composables/useUpdates'
import { useStatusStore } from '@/composables/useStatus'

const status = useStatusStore().status as Ref<Record<string, unknown> | null>

function titleFor(update: Partial<UpdateInfo>): string {
  status.value = { update: { current: '0.19.1', latest: '0.19.1', available: false, ...update } }
  return useUpdatesStore().title.value
}

describe('the update tooltip', () => {
  it('says how long ago the check ran, not the raw ISO timestamp', () => {
    const checkedAt = new Date(Date.now() - 3 * 3600_000).toISOString()
    const title = titleFor({ checked_at: checkedAt })
    expect(title).toBe('RomMArcade 0.19.1 is the newest release. Checked 3 hours ago. Click to check again.')
    // updates.py hands the front end ISO-8601; the tooltip must not print it.
    expect(title).not.toContain(checkedAt)
  })

  it('does not double the full stop when the error already ends in one', () => {
    const title = titleFor({ checked_at: '', error: 'GitHub could not be reached.' })
    expect(title).toBe('GitHub could not be reached. Click to try again.')
  })

  it('counts the app update and emulator updates for the Updates badge', () => {
    status.value = {
      update: { current: '0.19.1', latest: '0.20.0', available: true, checked_at: '' },
      emulator_updates: { checked: true, count: 2, checked_at: '2026-01-01T00:00:00Z' },
    }
    const store = useUpdatesStore()
    expect(store.availableCount.value).toBe(3)
    expect(store.badgeTitle.value).toBe('RomMArcade 0.20.0 update · 2 emulator updates')
  })
})
