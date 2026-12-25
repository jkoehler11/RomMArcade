<script setup lang="ts">
/**
 * Games sent here from RomM's own page ("Install on device"): the switch, and
 * whether RomM can send any to this machine.
 */
import { computed, ref, watch } from 'vue'
import ToggleSwitch from 'primevue/toggleswitch'
import { api } from '@/api/client'
import type { RemoteInstallStatus } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { isPhone } from '@/lib/tauri'
import AppIcon from '../ui/AppIcon.vue'

const props = defineProps<{
  /** Changes when the server or its sign-in does, which asks again. */
  signIn: string
}>()
defineEmits<{ pair: [] }>()

const status = useStatusStore()
const toasts = useToasts()
const here = isPhone() ? 'this phone' : 'this machine'

const enabled = computed(() => status.config.value?.downloads?.from_romm !== false)
const answer = ref<RemoteInstallStatus | null>(null)
const loading = ref(true)
const failed = ref('')
const saving = ref(false)

let asked = 0
async function load(): Promise<void> {
  const mine = ++asked
  loading.value = true
  failed.value = ''
  try {
    const next = await api.remoteInstalls()
    if (mine === asked) answer.value = next
  } catch (error) {
    if (mine === asked) failed.value = error instanceof Error ? error.message : String(error)
  } finally {
    if (mine === asked) loading.value = false
  }
}
watch(() => props.signIn, load, { immediate: true })

async function toggle(value: boolean): Promise<void> {
  saving.value = true
  try {
    await status.saveConfig({ downloads: { from_romm: value } })
    await load()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    saving.value = false
  }
}

const state = computed(() => answer.value?.state)
const note = computed<{ text: string; tone: '' | 'good' | 'bad' }>(() => {
  switch (state.value) {
    case 'on':
      return { text: `Ready. RomM lists ${here} as ${answer.value?.device || 'an unnamed device'}.`, tone: 'good' }
    case 'pair':
      return { text: `RomM only sends games to a device that was paired with it, and ${here} isn't signed in that way. Pair it, and approve it in RomM.`, tone: '' }
    case 'old':
      return { text: "This RomM server can't send games to a device. It needs RomM 5.4.0 or newer.", tone: '' }
    case 'disabled':
      return { text: 'Installing on devices is turned off on this RomM server. Its admin can turn it on with DEVICE_INSTALL_ENABLED.', tone: '' }
    case 'storage':
      return { text: "RomMArcade can't save games on this device yet. Install any game here once, and allow the access Android asks for.", tone: '' }
    case 'offline':
      return { text: "RomM didn't answer, so RomMArcade can't tell if games were sent here. It asks again in 30 seconds.", tone: 'bad' }
    default:
      return { text: 'RomM has not been asked yet. RomMArcade asks again in 30 seconds.', tone: '' }
  }
})
</script>

<template>
  <div class="card remote-installs">
    <div class="card-head">
      <div class="grow">
        <h3>Installs from RomM</h3>
        <p class="sub">Choose Install on device in a game's menu in RomM, and it downloads here. RomMArcade has to be running{{ isPhone() ? ' and open' : '; its window can be closed to the tray' }}.</p>
      </div>
    </div>
    <label class="remote-toggle">
      <ToggleSwitch :model-value="enabled" :disabled="saving" data-test="remote-installs" @update:model-value="(value) => toggle(Boolean(value))" />
      <span>Accept games sent from RomM</span>
    </label>
    <template v-if="enabled">
      <p v-if="loading" class="hint" role="status">Asking RomM…</p>
      <p v-else-if="failed" class="hint bad" data-test="remote-state">{{ failed }}</p>
      <template v-else>
        <p class="hint" :class="note.tone" data-test="remote-state">{{ note.text }}</p>
        <div v-if="state === 'pair'" class="row end remote-pair">
          <button class="btn" type="button" data-test="remote-pair" @click="$emit('pair')"><AppIcon name="server" /> Pair with RomM</button>
        </div>
      </template>
    </template>
  </div>
</template>

<style scoped>
.remote-toggle { display: flex; align-items: center; gap: 10px; margin: 14px 0 10px; font-size: 14px; }
.remote-pair { margin-top: 12px; }
</style>
