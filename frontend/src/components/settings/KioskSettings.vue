<script setup lang="ts">
import { computed, ref } from 'vue'
import ToggleSwitch from 'primevue/toggleswitch'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import { usePlatformsQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import AppIcon from '../ui/AppIcon.vue'
import PinDialog from './PinDialog.vue'

const status = useStatusStore()
const toasts = useToasts()
const queryClient = useQueryClient()
const platformsQuery = usePlatformsQuery()
const pinOpen = ref(false)
const pinMode = ref<'set' | 'change-current' | 'change-new' | 'enable' | 'disable'>('set')
const pinBusy = ref(false)
const newPin = ref('')

const kiosk = computed(() => status.status.value?.kiosk || { enabled: false })
const enabled = computed(() => Boolean(kiosk.value.enabled))
const hasPin = computed(() => Boolean(kiosk.value.has_pin))
const allow = computed(() => new Set(kiosk.value.platforms || []))
const platforms = computed(() => platformsQuery.platforms.value.filter((platform) => platform.is_game_platform !== false))

const pinTitle = computed(() => {
  switch (pinMode.value) {
    case 'enable': return 'Turn on kiosk mode'
    case 'disable': return 'Turn off kiosk mode'
    case 'change-current': return 'Enter the current PIN'
    case 'change-new': return 'Choose a new PIN'
    default: return 'Choose a kiosk PIN'
  }
})
const pinNote = computed(() => {
  switch (pinMode.value) {
    case 'enable': return 'Enter the PIN to confirm. This window becomes fullscreen and locked.'
    case 'disable': return 'Enter the PIN to unlock this machine.'
    case 'change-current': return 'The current PIN proves this is the operator.'
    case 'change-new': return 'Four digits. Write it down: it is the only way out of kiosk mode.'
    default: return 'Four digits. Write it down: it is the only way out of kiosk mode.'
  }
})

function openPin(mode: typeof pinMode.value): void {
  pinMode.value = mode
  pinOpen.value = true
}

async function submitPin(pin: string): Promise<void> {
  pinBusy.value = true
  try {
    if (pinMode.value === 'set') {
      await api.kioskSetPin('', pin)
      await status.refreshStatus()
      pinOpen.value = false
      toasts.toast('Kiosk PIN saved', 'good')
    } else if (pinMode.value === 'change-current') {
      newPin.value = pin
      pinMode.value = 'change-new'
    } else if (pinMode.value === 'change-new') {
      await api.kioskSetPin(newPin.value, pin)
      await status.refreshStatus()
      pinOpen.value = false
      toasts.toast('Kiosk PIN changed', 'good')
    } else if (pinMode.value === 'enable') {
      await api.kioskEnable(pin)
      await status.refreshStatus()
      pinOpen.value = false
      toasts.toast('Kiosk mode is on — the Exit button needs the PIN', 'good')
      window.location.assign('/kiosk')
    } else if (pinMode.value === 'disable') {
      await api.kioskDisable(pin)
      await status.refreshStatus()
      pinOpen.value = false
      toasts.toast('Kiosk mode is off', 'good')
    }
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad', 6000)
  } finally {
    pinBusy.value = false
  }
}

function openCabinet(): void {
  window.location.assign('/kiosk')
}

async function togglePlatform(slug: string, value: boolean): Promise<void> {
  const next = new Set(allow.value)
  if (value) next.add(slug)
  else next.delete(slug)
  try {
    await api.saveConfig({ kiosk: { platforms: [...next] } })
    await status.refreshStatus()
    await queryClient.invalidateQueries({ queryKey: keys.platforms })
    toasts.toast(next.size ? `Cabinet shows ${next.size} platform${next.size === 1 ? '' : 's'}` : 'Cabinet shows every platform', 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}
</script>

<template>
  <div class="kiosk-settings">
    <div class="card">
      <div class="card-head">
        <div class="grow">
          <h3>Kiosk mode</h3>
          <p class="sub">{{ enabled
            ? 'On: only the platform wall and Play. Changing anything needs the PIN.'
            : 'Off: the full app. Turning it on locks this machine to the game shelf.' }}</p>
        </div>
        <span class="chip" :class="enabled ? 'ok' : ''">{{ enabled ? 'On' : 'Off' }}</span>
      </div>
      <p class="hint">
        Kiosk mode is a front-door lock for a cabinet: the PIN turns it off and exits it. It is not a
        security boundary — anyone with this computer's files can still edit the config.
      </p>
      <div class="row" style="margin-top:14px;gap:10px;flex-wrap:wrap">
        <template v-if="!enabled">
          <button class="btn primary" type="button" @click="openPin(hasPin ? 'change-current' : 'set')">
            <AppIcon name="settings" /> {{ hasPin ? 'Change PIN' : 'Set a 4-digit PIN' }}
          </button>
          <button v-if="hasPin" class="btn" type="button" @click="openPin('enable')">
            <AppIcon name="play" /> Turn on kiosk mode
          </button>
        </template>
        <template v-else>
          <button class="btn" type="button" @click="openCabinet">
            <AppIcon name="play" /> Open the cabinet view
          </button>
          <button class="btn ghost" type="button" @click="openPin('disable')">
            <AppIcon name="close" /> Turn off (PIN)
          </button>
        </template>
      </div>
      <p v-if="!hasPin" class="note">Kiosk mode cannot be turned on without a PIN.</p>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-head">
        <div class="grow">
          <h3>Cabinet platforms</h3>
          <p class="sub">An empty list means every platform this device shows. Picking some makes it an allowlist.</p>
        </div>
      </div>
      <div class="plat-list" style="margin-top:12px">
        <div v-for="platform in platforms" :key="platform.id" class="plat-row">
          <div class="grow">
            <div class="nm">{{ platform.display_name || platform.name || platform.fs_slug }}</div>
            <div class="sub">{{ Number(platform.game_count ?? platform.rom_count) || 0 }} games</div>
          </div>
          <label class="plat-toggle">
            <ToggleSwitch :model-value="allow.has(platform.fs_slug || platform.slug)" @update:model-value="(value) => togglePlatform(platform.fs_slug || platform.slug, Boolean(value))" />
            Show
          </label>
        </div>
      </div>
    </div>

    <PinDialog
      v-model:visible="pinOpen"
      :title="pinTitle"
      :note="pinNote"
      :busy="pinBusy"
      @submit="submitPin"
    />
  </div>
</template>
