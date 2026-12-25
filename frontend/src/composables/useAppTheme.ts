import { watch } from 'vue'
import { api } from '@/api/client'
import { useStatusStore } from '@/composables/useStatus'
import { applyAppTheme, resolveAppTheme } from '@/lib/appTheme'

/** Keep the app in the theme the settings name. */
export function useAppTheme(): void {
  const status = useStatusStore()
  watch(() => status.config.value?.ui?.app_theme, async (id) => {
    // Settings that aren't read yet say nothing about the theme.
    if (id === undefined) return
    if (!id) return applyAppTheme(resolveAppTheme())
    try {
      const { themes } = await api.themes()
      if (status.config.value?.ui?.app_theme !== id) return
      applyAppTheme(resolveAppTheme(themes.find((entry) => entry.id === id)))
    } catch {
      /* what the app had on when it closed is still on */
    }
  }, { immediate: true })
}
