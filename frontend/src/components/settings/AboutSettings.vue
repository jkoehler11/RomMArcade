<script setup lang="ts">
import { computed, ref } from 'vue'
import Dialog from 'primevue/dialog'
import { api } from '@/api/client'
import { versionLine } from '@/lib/format'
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

/**
 * The URL-handler facts as the payload that owns them reports them (#467):
 * `app_status` in the Tauri window (the shell registers the scheme itself),
 * `/api/status` on the Python service path (the handler is a `.desktop` file).
 * Install type is the payload's `runtime`, never sniffed here.
 */
const linkState = computed<{ registered: boolean; error: string; desktop: boolean } | null>(() => {
  const shell = status.shellStatus?.value
  if (shell?.deeplink) {
    return {
      registered: Boolean(shell.deeplink.registered),
      error: shell.deeplink.error || '',
      desktop: shell.runtime === 'tauri',
    }
  }
  const service = status.status?.value
  if (service?.deeplink) {
    return {
      registered: Boolean(service.deeplink.registered),
      error: service.deeplink.error || '',
      desktop: service.runtime === 'tauri',
    }
  }
  return null
})

/** One sentence, split by install type and by whether the shell named a cause. */
const linkHint = computed(() => {
  const state = linkState.value
  if (!state) return ''
  if (state.desktop) {
    if (state.registered) return 'The desktop app registers the handler itself on launch; no action is needed.'
    const cause = state.error ? ` (${state.error})` : ''
    return `Reopen RomMArcade once to retry registration${cause}; if links still don't open, use the Python handler files instead.`
  }
  if (state.registered) return 'Registered with packaging/rommarcade-url.desktop.'
  return 'Install the handler with packaging/rommarcade-url.desktop, then approve the button in RomM.'
})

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
        <div class="fact"><div class="k">Version</div><div class="v">{{ versionLine(status.status.value?.version, status.status.value?.build) }}</div></div>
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
        <template v-if="linkState">
          <p class="link-status" :class="linkState.registered ? 'ok' : 'bad'">
            <AppIcon :name="linkState.registered ? 'check' : 'alert'" :size="14" />
            <span v-if="linkState.registered">URL handler: Registered</span>
            <span v-else>URL handler: Not registered. Links from RomM won't open the app.</span>
          </p>
          <p v-if="!linkState.registered" class="hint">Opening games from inside RomMArcade still works.</p>
          <p class="hint">{{ linkHint }}</p>
        </template>
        <div class="row end"><button class="btn" type="button" @click="linkOpen = false">Close</button></div>
      </div>
    </Dialog>
  </div>
</template>

<style scoped>
.log-view { max-height: 60vh; overflow: auto; white-space: pre-wrap; font-family: var(--mono); font-size: 11px; line-height: 1.5; color: var(--muted); background: #08101c; border: 1px solid var(--line); border-radius: 8px; padding: 12px; margin: 0; }
.stack { display: grid; gap: 12px; }
.link-status { display: flex; align-items: center; gap: 6px; margin: 0; font-size: 13px; }
.link-status.ok { color: var(--muted); }
.link-status.bad { color: #f0b34a; }
.hint { margin: 0; }
</style>
