import { createGlobalState } from '@vueuse/core'
import { computed, ref } from 'vue'
import { api } from '@/api/client'
import type { AppConfig, ServerStatus, Status } from '@/api/types'
import { toast } from '@/composables/useToasts'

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

  async function load(): Promise<void> {
    try {
      status.value = await api.status()
    } catch (error) {
      fatal.value = error instanceof Error ? error.message : String(error)
      ready.value = true
      return
    }
    try {
      config.value = (await api.config()).config
    } catch {
      config.value = null
    }
    ready.value = true
  }

  async function refreshStatus(): Promise<void> {
    try {
      status.value = await api.status()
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
  const emulation = computed(() => status.value?.emulation ?? null)
  const emulationReady = computed(() => {
    const provider = emulation.value?.provider
    if (provider) return provider !== 'off' && provider !== 'unavailable'
    return Boolean(emulation.value?.enabled)
  })
  const kioskOn = computed(() => Boolean(status.value?.kiosk?.enabled))
  const kioskCabinet = computed(() => Boolean(status.value?.kiosk?.enabled) && !status.value?.kiosk?.authorized)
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
    server,
    emulation,
    emulationReady,
    kioskOn,
    kioskCabinet,
    patcherExtensions,
    serverLabel,
    load,
    refreshStatus,
    refreshConfig,
    saveConfig,
    applyDisplayMode,
    notifyFatal,
  }
})
