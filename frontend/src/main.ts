import { VueQueryPlugin } from '@tanstack/vue-query'
import PrimeVue from 'primevue/config'
import ConfirmationService from 'primevue/confirmationservice'
import ToastService from 'primevue/toastservice'
import Tooltip from 'primevue/tooltip'
import { createApp } from 'vue'
import App from './App.vue'
import router, { preloadPages } from './router'
import { createQueryClient } from './api/queryClient'
import { RomMArcadePreset } from './theme'
import { restoreAppTheme } from './lib/appTheme'
import { startTvBack } from './lib/tvBack'
import './styles/main.css'

/**
 * The webview's native right-click menu is never part of this UI: cards and
 * rows open RomMArcade's own action menu, and everywhere else a stray browser
 * menu looks like a devtools leak.  Components with a custom menu still call
 * preventDefault themselves, so their handlers keep running.
 */
document.addEventListener('contextmenu', (event) => event.preventDefault())

restoreAppTheme()

const queryClient = createQueryClient()

const app = createApp(App)
app.use(router)
app.use(VueQueryPlugin, { queryClient })
app.use(PrimeVue, {
  theme: {
    preset: RomMArcadePreset,
    options: {
      darkModeSelector: '.dark',
      cssLayer: false,
    },
  },
  ripple: false,
})
app.use(ConfirmationService)
app.use(ToastService)
app.directive('tooltip', Tooltip)
app.mount('#app')
void startTvBack()

void router.isReady().then(() => setTimeout(preloadPages, 1500))
