import { createGlobalState } from '@vueuse/core'
import { computed, ref } from 'vue'
import { useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { useStatusStore } from '@/composables/useStatus'
import type { ServerAccount } from '@/api/types'

/** The RomM accounts signed in on the active server, and which one plays (#679). */
export const useAccounts = createGlobalState(() => {
  const status = useStatusStore()
  const queryClient = useQueryClient()
  const switching = ref(false)

  const server = computed(() => {
    const config = status.config?.value
    return config?.servers?.find((entry) => entry.id === config.active_server)
  })
  const accounts = computed<ServerAccount[]>(() => server.value?.accounts ?? [])
  const current = computed(() => accounts.value.find((entry) => entry.id === server.value?.account))

  /** Everything on screen was the last player's. */
  async function refresh(): Promise<void> {
    await status.load()
    await queryClient.resetQueries()
  }

  async function use(id: number): Promise<void> {
    if (switching.value || id === current.value?.id) return
    switching.value = true
    try {
      await api.useAccount(id)
      await refresh()
    } finally {
      switching.value = false
    }
  }

  return { accounts, current, switching, use, refresh }
})
