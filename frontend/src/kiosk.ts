import './styles/main.css'
import './kiosk/kiosk.css'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createApp } from 'vue'
import PrimeVue from 'primevue/config'
import { createQueryClient } from './api/queryClient'
import { RomMArcadePreset } from './theme'
import KioskApp from './kiosk/KioskApp.vue'
import { startTvBack } from './lib/tvBack'

// Hide the webview's native right-click menu on the cabinet too; the shelf's
// own action menus call preventDefault themselves and stay unaffected.
document.addEventListener('contextmenu', (event) => event.preventDefault())

/**
 * A cabinet boots its own page: this entry never imports the library, the
 * settings or the download tray.  A Pi should not parse the whole shelf to
 * start a game.  It still needs the same query cache because the wall is a
 * query like any other.
 */
const app = createApp(KioskApp)
app.use(VueQueryPlugin, { queryClient: createQueryClient() })
app.use(PrimeVue, {
  theme: { preset: RomMArcadePreset, options: { darkModeSelector: '.dark', cssLayer: false } },
  ripple: false,
})
app.mount('#app')
void startTvBack()
