<script setup lang="ts">
import { ref } from 'vue'
import Dialog from 'primevue/dialog'
import { api } from '@/api/client'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import UpdateCard from './UpdateCard.vue'
import AppIcon from '../ui/AppIcon.vue'

const status = useStatusStore()
const toasts = useToasts()
const logOpen = ref(false)
const linkOpen = ref(false)
const logLines = ref<string[]>([])
const logLoading = ref(false)

async function showLog(): Promise<void> {
  logOpen.value = true
  logLoading.value = true
  try {
    logLines.value = (await api.log(250)).lines || []
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
    logLines.value = []
  } finally {
    logLoading.value = false
  }
}
</script>

<template>
  <div class="about-settings">
    <UpdateCard />

    <div class="card" style="margin-top:16px">
      <div class="card-head">
        <div class="grow">
          <h3>RomMArcade</h3>
          <p class="sub">{{ status.status.value?.tagline || 'Your RomM library, in an arcade shell.' }}</p>
        </div>
      </div>
      <div class="facts">
        <div class="fact"><div class="k">Version</div><div class="v">{{ status.status.value?.version || '—' }}<span v-if="status.status.value?.build" class="mono muted"> ({{ status.status.value.build }})</span></div></div>
        <div class="fact"><div class="k">Server</div><div class="v mono">{{ status.status.value?.server?.url || 'Not configured' }}</div></div>
        <div class="fact"><div class="k">Emulators</div><div class="v">{{ status.status.value?.emulation?.emulibrary?.version ? `EmuLibrary ${status.status.value.emulation.emulibrary.version}` : 'EmuLibrary unavailable' }}</div></div>
        <div class="fact"><div class="k">Data</div><div class="v mono">~/.local/share/rommarcade</div></div>
      </div>
      <div class="row" style="margin-top:16px">
        <a class="btn small" href="https://github.com/jkoehler11/RomMArcade" target="_blank" rel="noreferrer">Source <AppIcon name="external" :size="13" /></a>
        <button class="btn small" type="button" @click="showLog"><AppIcon name="folder" /> Service log</button>
        <button class="btn small" type="button" @click="linkOpen = true"><AppIcon name="external" /> URL scheme</button>
      </div>
    </div>

    <div class="card" style="margin-top:16px">
      <h3>How the pieces fit</h3>
      <p class="sub" style="margin-top:8px;line-height:1.65">
        RomMArcade is a local service and this web UI. It reads your RomM library over HTTP, installs
        games into the active provider's folders, and launches through that provider. Saves, BIOS and
        emulator settings stay with the provider, not RomMArcade.
      </p>
    </div>

    <Dialog v-model:visible="logOpen" modal header="Service log" :style="{ width: 'min(760px, calc(100vw - 28px))' }" :draggable="false">
      <p v-if="logLoading" class="note"><span class="spinner" /> Reading the log…</p>
      <pre v-else class="log-view">{{ logLines.join('\n') || 'Empty.' }}</pre>
    </Dialog>

    <Dialog v-model:visible="linkOpen" modal header="rommarcade:// links" :style="{ width: 'min(560px, calc(100vw - 28px))' }" :draggable="false">
      <div class="stack">
        <p>Registering the URL handler lets RomM, a desktop shortcut or a script open a game here. The service consumes the target once, so a reload does not navigate again.</p>
        <pre class="log-view">rommarcade://open?rom=168&amp;platform=nes&amp;name=1942
rommarcade://open?rom=168&amp;play=1</pre>
        <p class="hint">Install the handler with packaging/rommarcade-open and packaging/rommarcade-url.desktop, then approve the button in RomM.</p>
        <div class="row end"><button class="btn" type="button" @click="linkOpen = false">Close</button></div>
      </div>
    </Dialog>
  </div>
</template>

<style scoped>
.log-view { max-height: 60vh; overflow: auto; white-space: pre-wrap; font-family: var(--mono); font-size: 10.5px; line-height: 1.5; color: var(--muted); background: #0a0d1a; border: 1px solid var(--line); border-radius: 9px; padding: 12px; margin: 0; }
.stack { display: grid; gap: 12px; }
</style>
