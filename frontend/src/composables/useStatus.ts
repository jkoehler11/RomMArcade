import { createGlobalState } from '@vueuse/core'
import { computed, ref } from 'vue'
import { api } from '@/api/client'
import { isTauri, isEmbeddedOrigin, tauriAppStatus, tauriBackendRetry } from '@/lib/tauri'
import type { TauriAppStatus } from '@/lib/tauri'
import type { AppConfig, JukeboxStatus, ServerStatus, Status } from '@/api/types'
import { toast } from '@/composables/useToasts'

/**
 * Which first screen this window shows (#461):
 *
 * - `checking`: asking `app_status`; nothing painted yet (Tauri only)
 * - `absent`: the build has no service -> State A, zero `/api/*` requests
 * - `failed`: the build has a service and its supervisor reported an error ->
 *   State B
 * - `starting`: bundled, no error yet, still on the embedded bundle (whose
 *   origin has no API): boot overlay, poll `app_status` only
 * - `app`: a service to talk to; the ordinary `/api/status` boot runs
 */
export type ShellGate = 'checking' | 'absent' | 'failed' | 'starting' | 'app'

/** How often the embedded bundle re-reads `app_status` while still starting. */
const SHELL_POLL_MS = 400

/**
 * The service's view of itself: which server is connected, whether the
 * emulation provider is usable, and whether this window is a cabinet.
 *
 * It is deliberately not cached in TanStack Query: the status is the app's
 * spine (nav, pills, route guards) and is refreshed on a timer, not on user
 * intent.  Data that a view owns lives in queries instead.
 */
export const useStatusStore = createGlobalState(() => {
  const status = ref<Status | null>(null)
  const config = ref<AppConfig | null>(null)
  const ready = ref(false)
  const fatal = ref('')
  // Whether the desktop window is fullscreen: seeded from `/api/status`, set
  // from the window hook's answer and the browser document's own state.
  const fullscreen = ref(false)

  function setFullscreen(next: boolean): void {
    fullscreen.value = Boolean(next)
  }

  // The shell's own answer (`app_status`) and the gate it decides.  A browser
  // or the Python desktop shell has no `app_status`; it starts on `app` so the
  // existing boot path is unchanged there.
  const shellStatus = ref<TauriAppStatus | null>(null)
  const gate = ref<ShellGate>(isTauri() ? 'checking' : 'app')
  let shellPoll: ReturnType<typeof setTimeout> | undefined

  /**
   * Boot had no upper bound.  A server that answers 503 fails fast and the
   * error state shows in half a second; a server that answers *slowly* held the
   * boot overlay for as long as the chain of calls took - measured at 23s
   * through an 8s-per-call backend - and one that hangs never resolves at all.
   * There is no cancel in fetch here, so the race just stops waiting: the
   * overlay leaves, the error state renders, and a retry starts clean.
   */
  const BOOT_DEADLINE_MS = 10_000

  function withDeadline<T>(start: (signal: AbortSignal) => Promise<T>, label: string): Promise<T> {
    const controller = new AbortController()
    return new Promise<T>((resolve, reject) => {
      const timer = setTimeout(() => {
        // Abort, do not merely stop waiting: the fetch wrapper takes a signal,
        // so the deadline can cancel the request instead of leaving it to
        // resolve into a caller that has already given up.
        controller.abort()
        reject(new Error(`${label} did not answer within ${BOOT_DEADLINE_MS / 1000}s`))
      }, BOOT_DEADLINE_MS)
      start(controller.signal).then(
        (value) => {
          clearTimeout(timer)
          resolve(value)
        },
        (error) => {
          clearTimeout(timer)
          reject(error)
        },
      )
    })
  }

  /**
   * `?window=preview` draws the titlebar in a browser, for measuring the strip
   * without a native window.
   *
   * It is read from the page-load query and nowhere else — not from config,
   * not from a store — so it cannot become a second answer to "is this window
   * framed".  The controls still post to routes that answer 409 in a browser,
   * which is the same path a real shell takes when it has no window.
   */
  const previewQuery = ref(false)
  // A cabinet outranks the preview: a leaked strip on a kiosk is the worst
  // place for one, so it is impossible by construction rather than untested.
  const windowPreview = computed(() => previewQuery.value && !kioskCabinet.value)

  function readWindowPreview(): void {
    try {
      previewQuery.value = new URLSearchParams(window.location.search).get('window') === 'preview'
    } catch {
      previewQuery.value = false
    }
  }

  function stopShellPoll(): void {
    if (shellPoll !== undefined) {
      clearTimeout(shellPoll)
      shellPoll = undefined
    }
  }

  function scheduleShellPoll(): void {
    if (shellPoll !== undefined) return
    shellPoll = setTimeout(async () => {
      shellPoll = undefined
      if (gate.value !== 'starting') return
      try {
        const info = await tauriAppStatus()
        if (gate.value === 'starting') applyShellStatus(info)
      } catch {
        // The shell did not answer its own status command; keep polling, the
        // supervisor still owns the readiness deadline.
      }
      if (gate.value === 'starting') scheduleShellPoll()
    }, SHELL_POLL_MS)
  }

  /** Decide the gate from one `app_status` answer. */
  function applyShellStatus(info: TauriAppStatus): ShellGate {
    shellStatus.value = info
    if (info.backend === 'absent') {
      stopShellPoll()
      gate.value = 'absent'
      return 'absent'
    }
    if (info.backend === 'bundled' && info.backend_error != null) {
      stopShellPoll()
      gate.value = 'failed'
      return 'failed'
    }
    if (info.backend === 'bundled' && isEmbeddedOrigin()) {
      gate.value = 'starting'
      scheduleShellPoll()
      return 'starting'
    }
    // The sidecar origin (or an answer this frontend does not know): `/api/*`
    // is served here, so the ordinary boot owns the rest.
    stopShellPoll()
    gate.value = 'app'
    return 'app'
  }

  async function loadService(): Promise<void> {
    // Both calls go out together: they were sequential, so a slow server paid
    // for each one in turn.
    const statusCall = withDeadline((signal) => api.status({ signal }), 'The RomMArcade service')
    const configCall = withDeadline((signal) => api.config({ signal }), 'The RomMArcade config')
      .then((answer) => answer.config)
      .catch(() => null)
    try {
      status.value = await statusCall
      fullscreen.value = Boolean(status.value?.window?.fullscreen)
    } catch (error) {
      fatal.value = error instanceof Error ? error.message : String(error)
      ready.value = true
      void configCall
      return
    }
    config.value = await configCall
    ready.value = true
  }

  async function load(): Promise<void> {
    readWindowPreview()
    if (!isTauri()) {
      gate.value = 'app'
      await loadService()
      return
    }
    // The shell answers its own build stamp and backend state first: the
    // embedded bundle's origin serves no API, so asking `/api/*` before this
    // would paint the wrong screen on every launch.
    gate.value = 'checking'
    let decided: ShellGate
    try {
      const info = await tauriAppStatus()
      console.info(`RomMArcade ${info.version} (${info.build}) · ${info.runtime}`)
      decided = applyShellStatus(info)
    } catch (error) {
      // Nothing can be said about the sidecar when the shell itself does not
      // answer; fall through to the service boot, which lands on the shared
      // fatal copy if `/api/status` cannot answer either.
      console.warn(
        `rommarcade: app_status failed: ${error instanceof Error ? error.message : String(error)}`,
      )
      gate.value = 'app'
      await loadService()
      return
    }
    if (decided === 'app') await loadService()
  }

  /**
   * Respawn the sidecar from State B and apply the shell's answer.  Pending
   * lasts as long as the supervisor's probe (~10 s against a hanging payload);
   * there is no synthetic minimum here.  A rejection (the command itself could
   * not complete) leaves the gate on `failed` — the caller appends it.
   */
  async function retryBackend(): Promise<TauriAppStatus> {
    const info = await tauriBackendRetry()
    applyShellStatus(info)
    if (gate.value === 'app' && !ready.value) await loadService()
    return info
  }

  async function refreshStatus(fresh = false): Promise<void> {
    try {
      status.value = await api.status(undefined, fresh)
      fullscreen.value = Boolean(status.value?.window?.fullscreen)
    } catch {
      /* the service is restarting; the next poll owns it */
    }
  }

  async function refreshConfig(): Promise<void> {
    try {
      config.value = (await api.config()).config
    } catch {
      /* keep the last known config */
    }
  }

  async function saveConfig(next: AppConfig): Promise<AppConfig> {
    const response = await api.saveConfig(next)
    config.value = response.config
    return response.config
  }

  const server = computed<ServerStatus>(() => status.value?.server ?? { configured: false })
  const jukebox = computed<JukeboxStatus>(() => status.value?.jukebox ?? { ready: true })
  const jukeboxReady = computed(() => jukebox.value.ready !== false)
  const emulation = computed(() => status.value?.emulation ?? null)
  const emulationReady = computed(() => {
    const provider = emulation.value?.provider
    if (provider) return provider !== 'off' && provider !== 'unavailable'
    return Boolean(emulation.value?.enabled)
  })
  const kioskOn = computed(() => Boolean((status.value?.lock ?? status.value?.kiosk)?.enabled))
  const kioskCabinet = computed(() => {
    const lock = status.value?.lock ?? status.value?.kiosk
    return Boolean(lock?.enabled) && !lock?.authorized
  })
  const patcherExtensions = computed(() => status.value?.patcher?.extensions ?? [])
  const serverLabel = computed(() => {
    if (!server.value.configured) return 'No server'
    if (!server.value.reachable) return 'Offline'
    return server.value.name || server.value.url || 'Server'
  })

  /**
   * Display settings are applied as data attributes on <html> so a Pi can drop
   * the blur pass without any component knowing about it.
   */
  function applyDisplayMode(): void {
    const ui = config.value?.ui ?? {}
    const lowEnd = (navigator.hardwareConcurrency || 8) <= 4
      || /arm|aarch64|raspberry/i.test(navigator.userAgent || '')
    const perf = ui.perf === 'low' || ui.perf === 'high' ? ui.perf : lowEnd ? 'low' : 'high'
    document.documentElement.dataset.perf = perf
    if (ui.density === 'ten-foot') document.documentElement.dataset.density = 'ten-foot'
    else delete document.documentElement.dataset.density
  }

  function notifyFatal(message: string): void {
    fatal.value = message
    toast(message, 'bad', 8000)
  }

  return {
    status,
    config,
    ready,
    fatal,
    fullscreen,
    setFullscreen,
    shellStatus,
    gate,
    retryBackend,
    stopShellPoll,
    server,
    jukebox,
    jukeboxReady,
    emulation,
    emulationReady,
    kioskOn,
    kioskCabinet,
    patcherExtensions,
    serverLabel,
    windowPreview,
    readWindowPreview,
    load,
    refreshStatus,
    refreshConfig,
    saveConfig,
    applyDisplayMode,
    notifyFatal,
  }
})
