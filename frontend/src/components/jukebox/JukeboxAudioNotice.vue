<script setup lang="ts">
/**
 * The Jukebox's Linux audio requirement, shown on the Jukebox page and a
 * game's Soundtrack tab: a banner that stays after the message box is closed
 * and a dialog that names the packages to install.  Play controls read
 * `jukeboxReady` from the same store and stay disabled while this is showing,
 * because starting playback without the GStreamer plugins locks the window.
 */
import { computed, ref, watch } from 'vue'
import Dialog from 'primevue/dialog'
import Banner from '@/components/ui/Banner.vue'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'

const props = withDefaults(defineProps<{
  /** Open the message box by itself the first time the Jukebox is blocked. */
  autoOpen?: boolean
  compact?: boolean
}>(), { autoOpen: false, compact: false })

const status = useStatusStore()
const toasts = useToasts()
const open = ref(false)
const checking = ref(false)

const blocked = computed(() => !status.jukeboxReady.value)
const info = computed(() => status.jukebox.value)
const packages = computed(() => info.value.missing_packages || [])
const elements = computed(() => info.value.missing_elements || [])
const command = computed(() => info.value.install_command || '')
const summary = computed(() => packages.value.length
  ? `Install ${packages.value.join(', ')} to play soundtracks on this computer.`
  : 'Install the GStreamer plugins for your distribution to play soundtracks on this computer.')

const visible = computed({
  get: () => open.value && blocked.value,
  set: (value: boolean) => { open.value = value },
})

watch(blocked, (now) => {
  if (now && props.autoOpen) open.value = true
  if (!now) open.value = false
}, { immediate: true })

async function checkAgain(): Promise<void> {
  checking.value = true
  try {
    await status.refreshStatus(true)
    if (status.jukeboxReady.value) {
      open.value = false
      toasts.toast('Jukebox audio is ready', 'good')
    }
  } finally {
    checking.value = false
  }
}
</script>

<template>
  <Banner
    v-if="blocked"
    tone="warn"
    :compact="compact"
    title="Jukebox needs GStreamer plugins"
    :text="summary"
  >
    <template #action>
      <button class="btn small" type="button" data-testid="jukebox-audio-details" @click="open = true">
        Details
      </button>
    </template>
  </Banner>

  <Dialog
    v-model:visible="visible"
    modal
    header="Jukebox needs GStreamer plugins"
    :style="{ width: 'min(560px, calc(100vw - 28px))' }"
    :draggable="false"
    class="jukebox-audio-dialog"
  >
    <div class="jukebox-audio-body" data-testid="jukebox-audio-dialog">
      <p>
        WebKitGTK plays audio through GStreamer, and this computer is missing plugins it needs.
        Pressing Play without them locks up this window, so Play stays disabled until they are installed.
      </p>
      <p v-if="packages.length">
        Install <b>{{ packages.join(', ') }}</b> with your package manager.
      </p>
      <p v-else>
        Install the GStreamer base, good and libav plugin packages for your distribution.
      </p>
      <pre v-if="command" class="command"><code>{{ command }}</code></pre>
      <p v-if="elements.length" class="hint">
        Missing GStreamer pieces: {{ elements.join(', ') }}.
      </p>
      <p class="hint">After installing, press Check again.</p>
    </div>
    <template #footer>
      <button class="btn ghost" type="button" @click="open = false">Close</button>
      <button class="btn primary" type="button" :disabled="checking" @click="checkAgain">
        {{ checking ? 'Checking…' : 'Check again' }}
      </button>
    </template>
  </Dialog>
</template>

<style scoped>
.jukebox-audio-body { display: grid; gap: 12px; font-size: 14.5px; line-height: 1.5; }
.jukebox-audio-body p { margin: 0; }
.jukebox-audio-body .command {
  margin: 0; padding: 10px 12px; border-radius: 8px; border: 1px solid var(--line-soft);
  background: var(--bg-soft); overflow-x: auto; font-family: var(--mono); font-size: 13px;
}
.jukebox-audio-body .hint { color: var(--muted); font-size: 13px; }
</style>
