/**
 * #279: the cabinet's allowlist is a scope, and a scope has three states that
 * used to paint the same: not asked yet, scoped to nothing, and genuinely
 * empty.  The first two must not render a full library on a ten-foot screen,
 * and the middle one has to say why it is empty.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const lock = vi.hoisted(() => ({ calls: 0 }))

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
  fatal: null as unknown as { value: string },
  platforms: null as unknown as { value: unknown },
  roms: null as unknown as { value: unknown },
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: state.status,
    fatal: state.fatal,
    config: ref({}),
    load: async () => {},
    refreshStatus: async () => {
      refresh.calls += 1
      if (apiMock.refreshFails) throw new TypeError('Failed to fetch')
      // The real store refetches: after a failed lock the server still says the
      // session is live, which is the fact the guard has to see.
      if (apiMock.refreshAuthorized !== undefined) {
        state.status.value = {
          configured: true,
          lock: { enabled: true, platforms: [], idle_seconds: 2, authorized: apiMock.refreshAuthorized },
        }
      }
    },
  }),
}))
const seenToast = vi.hoisted(() => ({ messages: [] as string[] }))
vi.mock('@/composables/useToasts', () => ({
  useToasts: () => ({ toast: (message: string) => { seenToast.messages.push(message) } }),
}))
vi.mock('@/api/client', () => ({
  api: {
    platforms: async () => ({ platforms: [] }),
    roms: async () => ({ items: [] }),
    kioskDisable: async () => ({}),
    kioskLock: async () => {
      lock.calls += 1
      if (apiMock.lockRejects) throw new TypeError('Failed to fetch')
      return {
        lock: { enabled: true, authorized: false },
        kiosk: { enabled: true, authorized: false },
      }
    },
    kioskUnlock: async () => ({}),
  },
}))
vi.mock('@tanstack/vue-query', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('@tanstack/vue-query')
  return {
    ...actual,
    // The two reads are stubbed so each state can be set exactly.
    useQuery: (options: { queryKey: unknown }) => {
      const isRoms = Array.isArray(options.queryKey) && options.queryKey.includes('roms')
      return isRoms
        ? { data: state.roms, isPending: ref(false), isSuccess: ref(true), isError: ref(false), refetch: vi.fn() }
        : { data: state.platforms, isPending: ref(false), isSuccess: ref(true), isError: ref(false), refetch: vi.fn() }
    },
  }
})

import KioskApp from '@/kiosk/KioskApp.vue'

type ApiMock = { lockRejects: boolean; refreshFails?: boolean; refreshAuthorized?: boolean }
const apiMock = vi.hoisted(() => ({ lockRejects: false, refreshAuthorized: undefined }) as unknown as ApiMock)
const refresh = vi.hoisted(() => ({ calls: 0 }))

const PLATFORMS = [
  { id: 1, fs_slug: 'snes', display_name: 'SNES', game_count: 4, local: { installed_count: 3 } },
  { id: 2, fs_slug: 'gba', display_name: 'Game Boy Advance', game_count: 2, local: { installed_count: 1 } },
]

function mountApp() {
  const queryClient = new QueryClient()
  return mount(KioskApp, {
    attachTo: document.body,
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: { PlatformArt: true, CoverImage: true, PinDialog: true, ToastStack: true },
    },
  })
}

beforeEach(() => {
  if (typeof location !== 'undefined') location.hash = ''
  state.fatal = ref('')
})

describe('Big Picture scope', () => {
  it('paints no platform before the status payload arrives', async () => {
    state.status = ref(null)
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 30))
    // An absent allowlist reads as empty, and empty admits everything.
    expect(wrapper.findAll('[data-kiosk-item]')).toHaveLength(0)
    expect(wrapper.text()).toContain('Reading the shelves')
  })

  it('says why a scoped cabinet is empty instead of blaming the library', async () => {
    state.status = ref({ lock: { enabled: true, platforms: ['n64'] } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 30))
    expect(wrapper.findAll('[data-kiosk-item]')).toHaveLength(0)
    expect(wrapper.text()).toContain('limited to platforms your RomM library no longer has')
    expect(wrapper.text()).toContain('Change it in Settings on the desktop.')
    // Not the empty-library sentence, which would send the operator to the wrong problem.
    expect(wrapper.text()).not.toContain('no games installed yet')
  })

  it('still honours the old key the alias exists for', async () => {
    state.status = ref({ kiosk: { enabled: true, platforms: ['snes'] } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 30))
    const tiles = wrapper.findAll('[data-kiosk-item]')
    expect(tiles).toHaveLength(1)
    expect(wrapper.get('.kiosk-title').text()).toBe('SNES')
    expect(wrapper.findAll('.bp-console')).toHaveLength(1)
  })

  it('shows the whole library when the allowlist is empty', async () => {
    state.status = ref({ lock: { enabled: true, platforms: [] } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 30))
    expect(wrapper.findAll('.bp-console')).toHaveLength(2)
  })
})

describe('Big Picture connection states', () => {
  function mountWith(statusPayload: Record<string, unknown> | null) {
    state.status = ref(statusPayload)
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    return mountApp()
  }

  it('stays in the cabinet when the payload has not answered', async () => {
    const replace = vi.fn()
    vi.stubGlobal('location', { hash: '', replace, assign: vi.fn() })
    try {
      const wrapper = mountWith(null)
      await new Promise((resolve) => setTimeout(resolve, 60))
      // A null payload is not "the mode is off": bouncing here lands the 10-foot
      // screen on the desktop UI, which is the escape hatch this screen removes.
      expect(replace).not.toHaveBeenCalled()
      expect(wrapper.text()).toContain('Reading the shelves')
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('redirects only when the payload answered and says the mode is off', async () => {
    const replace = vi.fn()
    vi.stubGlobal('location', { hash: '', replace, assign: vi.fn() })
    try {
      mountWith({ configured: true, lock: { enabled: false } })
      await new Promise((resolve) => setTimeout(resolve, 60))
      expect(replace).toHaveBeenCalledWith('/')
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('names the connection in the cabinet, with Retry only where retrying helps', async () => {
    const offline = mountWith({ configured: true, lock: { enabled: true, platforms: [] }, server: { cause: 'offline' } })
    await new Promise((resolve) => setTimeout(resolve, 40))
    expect(offline.text()).toContain('The RomM server did not answer.')
    expect(offline.text()).toContain('Your games are still on the server.')
    expect(offline.text()).toContain('Retry')

    const auth = mountWith({ configured: true, lock: { enabled: true, platforms: [] }, server: { cause: 'auth' } })
    await new Promise((resolve) => setTimeout(resolve, 40))
    expect(auth.text()).toContain('The RomM server rejected the saved token.')
    expect(auth.text()).toContain('Fix it in Settings on the desktop.')
    // Retrying a 401 answers the same way twice, so there is no button.
    expect(auth.text()).not.toContain('Retry')

    const unset = mountWith({ configured: true, lock: { enabled: true, platforms: [] }, server: { cause: 'not_configured' } })
    await new Promise((resolve) => setTimeout(resolve, 40))
    expect(unset.text()).toContain('This cabinet has no RomM server set up.')
    expect(unset.text()).not.toContain('Retry')
    // #328: the sentence's remedy is the only one on this screen, and the
    // chord that normally leaves is unadvertised — so the exit is visible.
    expect(unset.findAll('button').map((button) => button.text())).toEqual(['Exit'])
  })

  it('names the missing server when there is no cause to read (#328)', async () => {
    // A home with no server reports `configured: false` and no `server.cause`,
    // so keying the table on the cause alone left this state showing "no games
    // installed" — the empty-shelf sentence for a cabinet with no server.
    const wrapper = mountWith({ configured: false, lock: { enabled: true, platforms: [] }, server: { cause: null } })
    await new Promise((resolve) => setTimeout(resolve, 60))
    expect(wrapper.text()).toContain('This cabinet has no RomM server set up.')
    expect(wrapper.findAll('button').map((button) => button.text())).toEqual(['Exit'])
    expect(wrapper.text()).not.toContain('no games installed')
    // No legend where no key acts, and exactly one exit on the screen (#333).
    expect(wrapper.find('.kiosk-hint').exists()).toBe(false)
    expect(wrapper.findAll('button').map((button) => button.text())).toEqual(['Exit'])
  })

  it('renders the unconfigured cabinet instead of bouncing to the desktop (#328)', async () => {
    // The mount guard treated `!configured` as "not a cabinet", which made the
    // sentence above dead code: `/kiosk` left before the branch could render.
    const replaced: string[] = []
    vi.spyOn(window.location, 'replace').mockImplementation(((url: string) => { replaced.push(url) }) as never)
    const unset = mountWith({
      configured: false,
      lock: { enabled: true, platforms: [], has_pin: true },
      server: { cause: 'not_configured' },
    })
    await new Promise((resolve) => setTimeout(resolve, 60))
    expect(unset.text()).toContain('This cabinet has no RomM server set up.')
    expect(replaced).toEqual([])
  })

  it('still leaves when Big Picture itself is off', async () => {
    // The half of the guard that has to survive: mode off is not a cabinet.
    const replaced: string[] = []
    vi.spyOn(window.location, 'replace').mockImplementation(((url: string) => { replaced.push(url) }) as never)
    mountWith({ configured: true, lock: { enabled: false, platforms: [] } })
    await new Promise((resolve) => setTimeout(resolve, 60))
    expect(replaced).toEqual(['/'])
  })
})

describe('one exit per screen (#333)', () => {
  it('keeps an exit on every connection state, and only `offline` also retries', async () => {
    for (const cause of ['offline', 'auth', 'not_configured']) {
      state.status = ref({ configured: true, previous_version: '', lock: { enabled: true, platforms: [], has_pin: true }, server: { cause } })
      const wrapper = mountApp()
      await new Promise((resolve) => setTimeout(resolve, 180))
      const labels = wrapper.findAll('button').map((button) => button.text())
      // `offline` is the state a person reaches after ten seconds of waiting,
      // and it used to be the only cause with no way out at all.
      expect(labels.filter((label) => label === 'Exit'), cause).toHaveLength(1)
      expect(labels.includes('Retry'), cause).toBe(cause === 'offline')
      expect(labels.includes('Leave Big Picture'), cause).toBe(false)
      wrapper.unmount()
    }
  })

  it('puts the pad on the remedy, so `A` is not a click on BODY', async () => {
    state.status = ref({ configured: true, previous_version: '', lock: { enabled: true, platforms: [], has_pin: true }, server: { cause: 'offline' } })
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 180))
    // `Retry` is the primary control on offline, so focus goes there; every
    // other state focuses the exit.
    expect(document.activeElement?.textContent?.trim()).toBe('Retry')
    wrapper.unmount()

    state.status = ref({ configured: false, previous_version: '', lock: { enabled: true, platforms: [], has_pin: true }, server: { cause: null } })
    const second = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 180))
    expect(document.activeElement?.textContent?.trim()).toBe('Exit')
    second.unmount()
  })
})

describe('the waiting state has a phase (#330)', () => {
  it('adds a second line at four seconds and never a Retry while asking', async () => {
    // The deadline is the app's own `BOOT_DEADLINE_MS`; this is one sentence
    // inside one state, not a second timer.
    vi.useFakeTimers()
    try {
      state.status = ref(null)
      state.fatal = ref('')
      const wrapper = mountApp()
      await vi.advanceTimersByTimeAsync(3000)
      expect(wrapper.text()).toContain('Reading the shelves')
      expect(wrapper.text()).not.toContain('Taking longer than usual')
      expect(wrapper.text()).not.toContain('Retry')

      await vi.advanceTimersByTimeAsync(2000)
      expect(wrapper.text()).toContain('Taking longer than usual')
      // Retry belongs to the fatal sentence only: a button offered while the
      // request is in flight competes with it.
      expect(wrapper.text()).not.toContain('Retry')
      expect(wrapper.find('.kiosk-empty').attributes('data-boot-elapsed')).toBe('5')
      expect(wrapper.find('.kiosk-empty').attributes('data-fatal')).toBe('empty')
    } finally {
      vi.useRealTimers()
    }
  })

  it('names the fatal branch in the DOM so the next report can tell them apart', async () => {
    state.status = ref(null)
    state.fatal = ref('RomMArcade did not answer in time. Is the service running?')
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 40))
    // serviceDown renders its own block, which is the half a screenshot of
    // "Reading the shelves…" could not distinguish.
    expect(wrapper.text()).toContain('The RomMArcade service is not answering.')
    expect(wrapper.text()).toContain('Retry')
  })
})

describe('Big Picture service state', () => {
  it('says the service is not answering instead of loading forever', async () => {
    state.status = ref(null)
    state.fatal = ref('RomMArcade did not answer in time. Is the service running?')
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 40))
    // The store has already given up; the cabinet used to show the same
    // loading line pending or failed, so being down looked like a slow start.
    expect(wrapper.text()).toContain('The RomMArcade service is not answering.')
    expect(wrapper.text()).toContain('Retry')
    expect(wrapper.text()).not.toContain('Reading the shelves')
    // Not the desktop's card: this is a ten-foot screen.
    expect(wrapper.text()).not.toContain("can't start")
  })

  it('renders the loading line only while it is still asking', async () => {
    state.status = ref(null)
    state.fatal = ref('')
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 40))
    expect(wrapper.text()).toContain('Reading the shelves')
    expect(wrapper.text()).not.toContain('Retry')
  })
})

describe('Big Picture idle lock (#287)', () => {
  it('revokes the operator unlock when the idle timer returns to the shelf', async () => {
    vi.useFakeTimers()
    lock.calls = 0
    state.status = ref({ configured: true, lock: { enabled: true, platforms: [], idle_seconds: 2 } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    location.hash = '#/snes'
    const wrapper = mountApp()
    await vi.runOnlyPendingTimersAsync()
    lock.calls = 0
    // An input event arms the timer.
    document.dispatchEvent(new Event('pointerdown'))
    await vi.advanceTimersByTimeAsync(2100)
    // Returning to the shelf is not locking: the cookie outlives the navigation,
    // so the cabinet used to look locked while still accepting writes.
    expect(lock.calls).toBe(1)
    vi.useRealTimers()
  })

  it('arms the timer when the payload arrives after mount', async () => {
    vi.useFakeTimers()
    lock.calls = 0
    state.status = ref(null)
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await vi.runOnlyPendingTimersAsync()
    // Mount happened with no payload, so idle_seconds was 0 and nothing armed.
    state.status.value = { configured: true, lock: { enabled: true, platforms: [], idle_seconds: 2 } }
    await vi.runOnlyPendingTimersAsync()
    await vi.advanceTimersByTimeAsync(2100)
    expect(lock.calls).toBe(1)
    vi.useRealTimers()
  })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('Big Picture lock gate (#287)', () => {
  function failLock() {
    apiMock.lockRejects = true
  }

  it('does not trust a payload fetched before the attempt', async () => {
    vi.useFakeTimers()
    // The session is live when the timer fires and the lock call fails: the
    // answer has to come from after the attempt, not from the payload that
    // was cached before it (#292).
    apiMock.lockRejects = true
    apiMock.refreshAuthorized = true
    refresh.calls = 0
    state.status = ref({ configured: true, lock: { enabled: true, platforms: [], idle_seconds: 2, authorized: true } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    location.hash = '#/snes'
    const wrapper = mountApp()
    await vi.runOnlyPendingTimersAsync()
    document.dispatchEvent(new Event('pointerdown'))
    await vi.advanceTimersByTimeAsync(2100)
    await vi.runOnlyPendingTimersAsync()
    // The refresh runs even when the call throws: skipping it read the payload
    // from before the unlock and called a live session "locked".
    expect(refresh.calls).toBeGreaterThan(0)
    expect(wrapper.text()).not.toContain('Big Picture locked after inactivity.')
    expect(wrapper.text()).toContain('Locking did not go through.')
    apiMock.lockRejects = false
    apiMock.refreshAuthorized = undefined
    vi.useRealTimers()
  })

  it('stays put and warns when the lock call fails', async () => {
    vi.useFakeTimers()
    failLock()
    state.status = ref({ configured: true, lock: { enabled: true, platforms: [], idle_seconds: 2, authorized: true } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    location.hash = '#/snes'
    const wrapper = mountApp()
    await vi.runOnlyPendingTimersAsync()
    document.dispatchEvent(new Event('pointerdown'))
    await vi.advanceTimersByTimeAsync(2100)
    // A failed revoke leaves the cookie live: showing the shelf would be the
    // screen claiming "locked" over a session that can still write.
    expect(wrapper.text()).toContain('Locking did not go through. The PIN is still active.')
    expect(wrapper.text()).toContain('Try again')
    apiMock.lockRejects = false
    vi.useRealTimers()
  })

  it('leaves the shelf only when the session is actually gone', async () => {
    vi.useFakeTimers()
    lock.calls = 0
    apiMock.lockRejects = false
    state.status = ref({ configured: true, lock: { enabled: true, platforms: [], idle_seconds: 2, authorized: true } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    location.hash = '#/snes'
    const wrapper = mountApp()
    await vi.runOnlyPendingTimersAsync()
    // The mount-armed clock already fired once above; this input arms a new one.
    lock.calls = 0
    document.dispatchEvent(new Event('pointerdown'))
    await vi.advanceTimersByTimeAsync(2100)
    expect(lock.calls).toBe(1)
    expect(wrapper.text()).not.toContain('Locking did not go through.')
    vi.useRealTimers()
  })

  it('dismisses the Exit dialog on idle instead of cancelling the lock', async () => {
    vi.useFakeTimers()
    apiMock.lockRejects = false
    // `has_pin` is what decides whether the exit asks: a keyless home leaves
    // without a sheet it could not fill (#333).
    state.status = ref({ configured: true, lock: { enabled: true, platforms: [], idle_seconds: 2, authorized: false, has_pin: true } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await vi.runOnlyPendingTimersAsync()
    await wrapper.find('.kiosk-exit').trigger('click')
    expect(wrapper.findComponent({ name: 'PinDialog' }).props('visible')).toBe(true)
    expect(wrapper.findComponent({ name: 'PinDialog' }).props('submitLabel')).toBe('Turn off')
    expect(wrapper.findComponent({ name: 'PinDialog' }).props('busyLabel')).toBe('Turning off…')
    await vi.advanceTimersByTimeAsync(2100)
    // The dialog that disables the lock is the one being read when someone
    // decides to walk away, so it must not cancel the timer.
    expect(wrapper.findComponent({ name: 'PinDialog' }).props('visible')).toBe(false)
    vi.useRealTimers()
  })

  it('closes the Exit dialog on Escape instead of swallowing the key', async () => {
    apiMock.lockRejects = false
    state.status = ref({ configured: true, lock: { enabled: true, platforms: [], idle_seconds: 0, authorized: false } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    const wrapper = mountApp()
    await new Promise((resolve) => setTimeout(resolve, 40))
    await wrapper.find('.kiosk-exit').trigger('click')
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(wrapper.findComponent({ name: 'PinDialog' }).props('visible')).toBe(false)
  })
})

describe('Big Picture lock answer level (#295)', () => {
  it('gates on the answer its own call returned when the refresh fails', async () => {
    vi.useFakeTimers()
    apiMock.lockRejects = false
    apiMock.refreshFails = true
    apiMock.refreshAuthorized = undefined
    // Stale cache says "unlocked": only the route's answer can settle this.
    state.status = ref({ configured: true, lock: { enabled: true, platforms: [], idle_seconds: 2, authorized: true } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    location.hash = '#/snes'
    const wrapper = mountApp()
    await vi.runOnlyPendingTimersAsync()
    document.dispatchEvent(new Event('pointerdown'))
    await vi.advanceTimersByTimeAsync(2100)
    await vi.runOnlyPendingTimersAsync()
    // The route said `lock.authorized: false`; a top-level read of the same
    // body is undefined, so this row fails if the consumer points one level up.
    // Read the queue rather than the DOM: the toaster teleports, and the point
    // is which branch decided, not where it painted.
    expect(seenToast.messages).toContain('Big Picture locked after inactivity.')
    expect(wrapper.text()).not.toContain('Locking did not go through.')
    apiMock.refreshFails = false
    vi.useRealTimers()
  })
})


describe('Big Picture idle relock (#551)', () => {
  const LOCKED_TOAST = 'Big Picture locked after inactivity.'

  it('stays quiet on an already-locked shelf across two more idle windows', async () => {
    vi.useFakeTimers()
    lock.calls = 0
    seenToast.messages.length = 0
    apiMock.lockRejects = false
    apiMock.refreshAuthorized = false
    // A live session: the one relock that happens here is a real transition
    // and its refresh answers authorized: false.
    state.status = ref({ configured: true, lock: { enabled: true, platforms: [], idle_seconds: 2, authorized: true } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    location.hash = '#/snes'
    const wrapper = mountApp()
    await vi.runOnlyPendingTimersAsync()
    document.dispatchEvent(new Event('pointerdown'))
    await vi.advanceTimersByTimeAsync(2100)
    await vi.runOnlyPendingTimersAsync()
    expect(lock.calls).toBe(1)
    expect(seenToast.messages.filter((message) => message === LOCKED_TOAST)).toHaveLength(1)
    // The cabinet is locked now: two idle windows with no input must neither
    // POST /api/kiosk/lock nor toast again.
    await vi.advanceTimersByTimeAsync(2100)
    await vi.runOnlyPendingTimersAsync()
    await vi.advanceTimersByTimeAsync(2100)
    await vi.runOnlyPendingTimersAsync()
    expect(lock.calls).toBe(1)
    expect(seenToast.messages.filter((message) => message === LOCKED_TOAST)).toHaveLength(1)
    apiMock.refreshAuthorized = undefined
    vi.useRealTimers()
  })

  it('re-arms on the false to true unlock through the status watch with no input', async () => {
    vi.useFakeTimers()
    lock.calls = 0
    seenToast.messages.length = 0
    apiMock.lockRejects = false
    apiMock.refreshAuthorized = false
    state.status = ref({ configured: true, lock: { enabled: true, platforms: [], idle_seconds: 2, authorized: false } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    location.hash = '#/snes'
    const wrapper = mountApp()
    await vi.runOnlyPendingTimersAsync()
    // Locked cabinet: no timer armed, so no idle window does anything.
    await vi.advanceTimersByTimeAsync(2100)
    await vi.runOnlyPendingTimersAsync()
    expect(lock.calls).toBe(0)
    // The operator unlocks: the refreshed status says authorized: true and the
    // watch arms the clock with no extra key press or pointer event.
    state.status.value = {
      configured: true,
      lock: { enabled: true, platforms: [], idle_seconds: 2, authorized: true },
    }
    await vi.runOnlyPendingTimersAsync()
    await vi.advanceTimersByTimeAsync(2100)
    await vi.runOnlyPendingTimersAsync()
    expect(lock.calls).toBe(1)
    apiMock.refreshAuthorized = undefined
    vi.useRealTimers()
  })

  it('skips the POST and the toast when the cabinet is locked by the time the timer fires', async () => {
    vi.useFakeTimers()
    lock.calls = 0
    seenToast.messages.length = 0
    apiMock.lockRejects = false
    apiMock.refreshAuthorized = undefined
    state.status = ref({ configured: true, lock: { enabled: true, platforms: [], idle_seconds: 2, authorized: true } })
    state.platforms = ref({ platforms: PLATFORMS })
    state.roms = ref({ items: [] })
    location.hash = '#/snes'
    const wrapper = mountApp()
    // Another path locked the cabinet after the mount-armed clock was set; the
    // payload now says locked in place, so the pending timer is the late one.
    ;(state.status.value as { lock: { authorized: boolean } }).lock.authorized = false
    await vi.advanceTimersByTimeAsync(2100)
    await vi.runOnlyPendingTimersAsync()
    expect(lock.calls).toBe(0)
    expect(seenToast.messages).not.toContain(LOCKED_TOAST)
    expect(wrapper.text()).not.toContain('Locking did not go through.')
    vi.useRealTimers()
  })
})
