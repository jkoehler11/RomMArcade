/**
 * #76: an idle Library page re-fetched `/api/platforms`, `/api/installs` and
 * `/api/roms` every 5 s.  The install pulse invalidated those keys on *every*
 * empty answer once it had been primed, so the queries' own 60 s
 * `refetchInterval` never got to matter.  Only the pulse that empties a
 * non-empty queue means "the install finished".
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const pulse = vi.hoisted(() => ({
  jobs: [] as Record<string, unknown>[],
  phones: [] as Record<string, unknown>[],
  requests: [] as Record<string, unknown>[],
  calls: 0,
}))
const tauri = vi.hoisted(() => ({
  active: false,
  lookups: 0,
  target: null as null | { rom: number; platform: string; name: string; play: boolean; server: string; at: string },
}))
const invalidated = vi.hoisted(() => ({ keys: [] as unknown[][] }))
const said = vi.hoisted(() => ({ toasts: [] as string[] }))

vi.mock('@/lib/tauri', () => ({ isTauri: () => tauri.active }))
vi.mock('@tanstack/vue-query', () => ({
  useQueryClient: () => ({
    invalidateQueries: (arg: { queryKey: unknown[] }) => {
      invalidated.keys.push(arg.queryKey)
    },
  }),
}))
vi.mock('@/api/client', () => ({
  api: {
    pulse: async () => {
      pulse.calls += 1
      return { downloads: pulse.jobs, phones: pulse.phones.splice(0), requests: pulse.requests.splice(0) }
    },
    deeplink: async () => {
      tauri.lookups += 1
      return { target: tauri.target }
    },
    downloads: async () => ({ downloads: pulse.jobs }),
    cancelDownload: async () => ({}),
  },
}))
vi.mock('@/composables/useToasts', () => ({
  toast: (message: string) => { said.toasts.push(message) },
}))

import { useDownloadsStore } from '@/composables/useDownloads'

describe('the install pulse', () => {
  beforeEach(() => {
    pulse.jobs = []
    pulse.calls = 0
    invalidated.keys = []
    said.toasts = []
    tauri.active = false
    tauri.lookups = 0
    tauri.target = null
  })

  it('says when a phone uninstalled a game here, once, and refreshes the lists', async () => {
    const store = useDownloadsStore()
    pulse.phones = [{ action: 'uninstall', phone: 'Pixel', game: 'Zelda' }]
    await store.pollPulse()
    await store.pollPulse()
    expect(said.toasts).toEqual(['Zelda was uninstalled from Pixel'])
    expect(invalidated.keys.length).toBeGreaterThan(0)
  })

  it('says once what RomM sent here, and why something cannot be installed', async () => {
    const store = useDownloadsStore()
    pulse.requests = [
      { action: 'install', game: 'Zelda', reason: '' },
      { action: 'refused', game: '', reason: 'No game folder is set for Xbox.' },
    ]
    await store.pollPulse()
    await store.pollPulse()
    expect(said.toasts).toEqual([
      'Zelda was sent from RomM and is downloading',
      "A game was sent from RomM, but it can't be installed here. No game folder is set for Xbox.",
    ])
  })

  it('invalidates the library when the queue empties, not on every idle pulse', async () => {
    const store = useDownloadsStore()

    // A finished job arrives; its completion invalidates the library once.
    pulse.jobs = [{ id: 'job-1', name: 'Game', status: 'done' }]
    await store.pollPulse()
    const afterDone = invalidated.keys.length
    expect(afterDone).toBe(4)

    // The queue is now empty: that transition invalidates once more.
    pulse.jobs = []
    await store.pollPulse()
    const afterEmptying = invalidated.keys.length
    expect(afterEmptying).toBe(afterDone + 4)

    // A tray that stays empty is the normal state.  Further pulses must not
    // touch the library: that is what the queries' 60 s timer is for.
    await store.pollPulse()
    await store.pollPulse()
    expect(invalidated.keys.length).toBe(afterEmptying)
    expect(pulse.calls).toBe(4)
  })

  it('announces a canceled job once and never again on later pulses', async () => {
    const store = useDownloadsStore()
    pulse.jobs = [{ id: 'job-cancel-a', name: 'Contra', status: 'downloading' }]
    await store.pollPulse()
    said.toasts = []

    pulse.jobs = [{ id: 'job-cancel-a', name: 'Contra', status: 'canceled' }]
    await store.pollPulse()
    await store.pollPulse()
    await store.pollPulse()
    expect(said.toasts.filter((line) => line.includes('Contra cancelled'))).toEqual(['Contra cancelled'])
  })

  it('cancel() toasts once even though the refresh returns the canceled row', async () => {
    const store = useDownloadsStore()
    pulse.jobs = [{ id: 'job-cancel-b', name: 'ActRaiser', status: 'downloading' }]
    await store.pollPulse()
    said.toasts = []

    pulse.jobs = [{ id: 'job-cancel-b', name: 'ActRaiser', status: 'canceled' }]
    await store.cancel('job-cancel-b')
    await store.pollPulse()
    await store.pollPulse()
    expect(said.toasts.filter((line) => line.includes('cancelled'))).toEqual(['ActRaiser cancelled'])
  })

  it('asks the desktop shell\'s deeplink queue only in a Tauri window and hands a target off once', async () => {
    const store = useDownloadsStore()
    const seen: unknown[] = []
    tauri.active = true
    tauri.target = {
      rom: 180,
      platform: '',
      name: '1942',
      play: true,
      server: '',
      at: '2026-12-18T16:00:00+0000',
    }
    await store.pollPulse((target) => seen.push(target))
    expect(seen).toEqual([tauri.target])
    expect(tauri.lookups).toBe(1)

    tauri.target = null
    await store.pollPulse((target) => seen.push(target))
    expect(seen).toHaveLength(1)
    expect(tauri.lookups).toBe(2)

    tauri.active = false
    await store.pollPulse((target) => seen.push(target))
    expect(tauri.lookups).toBe(2)
  })
})
