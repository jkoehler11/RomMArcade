<script setup lang="ts">
import { computed, ref } from 'vue'
import ToggleSwitch from 'primevue/toggleswitch'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import { usePlatformsQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { usePinWait } from '@/composables/usePinWait'
import AppIcon from '../ui/AppIcon.vue'
import PlatformNameIcon from '../ui/PlatformNameIcon.vue'
import PinDialog from './PinDialog.vue'
import LockTimingCard from './LockTimingCard.vue'
import MachineSettings from './MachineSettings.vue'
import BigPictureTheme from './BigPictureTheme.vue'
import BigPictureVideo from './BigPictureVideo.vue'
import BigPictureScreensaver from './BigPictureScreensaver.vue'
import { isPhone } from '@/lib/tauri'

const phone = isPhone()

const status = useStatusStore()
const toasts = useToasts()
const queryClient = useQueryClient()
const platformsQuery = usePlatformsQuery()
const pinOpen = ref(false)
const pinMode = ref<'set' | 'change-current' | 'change-new' | 'enable' | 'disable'>('set')
const pinBusy = ref(false)
const newPin = ref('')
// The refusal belongs on the sheet, not in a toast: it is a state that stays
// true while the person is looking at the keypad, and the countdown beside it
// is what stops the next press from re-arming the wait (#298).
const pinRefusal = ref('')
const {
  seconds: pinWaitSeconds,
  expired: pinWaitExpired,
  engageFrom: engagePinWait,
  clear: clearPinWait,
} = usePinWait()

const kiosk = computed(() => status.status.value?.lock ?? status.status.value?.kiosk ?? { enabled: false })
const enabled = computed(() => Boolean(kiosk.value.enabled))
const hasPin = computed(() => Boolean(kiosk.value.has_pin))
const allow = computed(() => new Set(kiosk.value.platforms || []))
const platforms = computed(() => platformsQuery.platforms.value.filter((platform) => platform.is_game_platform !== false))

const pinTitle = computed(() => {
  switch (pinMode.value) {
    case 'enable': return 'Turn on kiosk mode'
    case 'disable': return 'Turn off kiosk mode'
    case 'change-current': return 'Enter the current PIN'
    case 'change-new': return 'Set PIN'
    default: return 'Choose a kiosk PIN'
  }
})
const pinSubmitLabel = computed(() => {
  switch (pinMode.value) {
    case 'enable': return 'Turn on'
    case 'disable': return 'Turn off'
    case 'change-current': return 'Continue'
    default: return 'Set PIN'
  }
})
// The busy state keeps the verb of the action it is running: a generic
// "Checking…" collapsed the modes back into one anonymous wait. change-current
// advances synchronously (no request to await), so it keeps its visible verb.
const pinBusyLabel = computed(() => {
  switch (pinMode.value) {
    case 'enable': return 'Turning on…'
    case 'disable': return 'Turning off…'
    case 'change-current': return 'Continue'
    default: return 'Setting PIN…'
  }
})
const pinNote = computed(() => {
  switch (pinMode.value) {
    case 'enable': return 'Enter the PIN to confirm. This window becomes fullscreen and locked.'
    case 'disable': return 'Enter the PIN to unlock this machine.'
    case 'change-current': return 'The current PIN proves this is the operator.'
    case 'change-new': return 'Four digits. Write it down: it is the only way out of Big Picture.'
    default: return 'Four digits. Write it down: it is the only way out of Big Picture.'
  }
})

function openPin(mode: typeof pinMode.value): void {
  pinMode.value = mode
  // The refusal is kept: closing the sheet does not end the wait, so reopening
  // mid-wait must show why the keypad is still dead instead of a blank sheet.
  pinOpen.value = true
}

async function submitPin(pin: string): Promise<void> {
  pinBusy.value = true
  pinRefusal.value = ''
  try {
    if (pinMode.value === 'set') {
      await api.kioskSetPin('', pin)
      await status.refreshStatus()
      clearPinWait()
      pinRefusal.value = ''
      pinOpen.value = false
      toasts.toast('PIN saved', 'good')
    } else if (pinMode.value === 'change-current') {
      newPin.value = pin
      pinMode.value = 'change-new'
    } else if (pinMode.value === 'change-new') {
      await api.kioskSetPin(newPin.value, pin)
      await status.refreshStatus()
      clearPinWait()
      pinRefusal.value = ''
      pinOpen.value = false
      toasts.toast('PIN changed', 'good')
    } else if (pinMode.value === 'enable') {
      await api.kioskEnable(pin)
      await status.refreshStatus()
      clearPinWait()
      pinRefusal.value = ''
      pinOpen.value = false
      toasts.toast('Kiosk mode is on. Leaving Big Picture needs the PIN.', 'good')
      window.location.assign('/bigpicture')
    } else if (pinMode.value === 'disable') {
      await api.kioskDisable(pin)
      await status.refreshStatus()
      clearPinWait()
      pinRefusal.value = ''
      pinOpen.value = false
      toasts.toast('Kiosk mode is off', 'good')
    }
  } catch (error) {
    // One refusal, one place: the sentence the service composed sits on the
    // sheet, and `retry_after` disables the keypad for exactly as long.
    pinRefusal.value = error instanceof Error ? error.message : String(error)
    engagePinWait(error)
  } finally {
    pinBusy.value = false
  }
}

function openCabinet(): void {
  window.location.assign('/bigpicture')
}

function clearPinRefusal(): void {
  // The keypad only emits this when its field is live; the guard repeats the
  // rule here so a future caller cannot wipe a running wait's explanation.
  if (pinWaitSeconds.value > 0) return
  pinRefusal.value = ''
  clearPinWait()
}

// An empty allowlist means "everything", so clearing the last tick used to be
// the widest possible setting arrived at by accident.  It is now a choice.
const CHOOSE_ONE = 'Tick All platforms to show everything, or pick at least one.'
const allRefused = ref(false)

async function setAllPlatforms(value: boolean): Promise<void> {
  allRefused.value = false
  if (value) {
    await savePlatforms([])
    return
  }
  // Unchecking "all" cannot leave the list empty: that *is* "all".
  if (allow.value.size === 0) {
    allRefused.value = true
  }
}

async function togglePlatform(slug: string, value: boolean): Promise<void> {
  const next = new Set(allow.value)
  if (value) next.add(slug)
  else next.delete(slug)
  if (!next.size) {
    // Emptying the list is not "nothing": it is "everything" (#279).
    allRefused.value = true
    return
  }
  allRefused.value = false
  await savePlatforms([...next])
}

async function savePlatforms(next: string[]): Promise<void> {
  try {
    await api.saveConfig({ lock: { platforms: next } })
    await status.refreshStatus()
    await queryClient.invalidateQueries({ queryKey: keys.platforms })
    toasts.toast(
      next.length
        ? `Big Picture shows ${next.length} platform${next.length === 1 ? '' : 's'}`
        : 'Big Picture shows every platform',
      'good',
    )
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}
</script>

<template>
  <div class="kiosk-settings">
    <MachineSettings v-if="!phone" />
    <BigPictureTheme v-if="!phone" />
    <BigPictureVideo v-if="!phone" />
    <BigPictureScreensaver v-if="!phone" />
    <div class="card">
      <div class="card-head">
        <div class="grow">
          <h3>Kiosk mode</h3>
          <p class="sub">{{ enabled
            ? 'On: locked to Big Picture, with only the platform wall and Play. Changing anything needs the PIN.'
            : 'Off: the full app, and Big Picture is free to open. Turning Kiosk mode on locks this machine to Big Picture with a PIN.' }}</p>
        </div>
        <span class="chip" :class="enabled ? 'ok' : ''">{{ enabled ? 'On' : 'Off' }}</span>
      </div>
      <p class="hint">
        For cabinets and kiosks: full-screen and controller-first, with a PIN keeping Big Picture from
        being left or changed without you. It is not a security boundary: anyone with this computer's
        files can still edit the config.
      </p>
      <div class="row" style="margin-top:14px;gap:10px;flex-wrap:wrap">
        <template v-if="!enabled">
          <button class="btn primary" type="button" @click="openPin(hasPin ? 'change-current' : 'set')">
            <AppIcon name="settings" /> {{ hasPin ? 'Change PIN' : 'Set a PIN' }}
          </button>
          <button v-if="hasPin" class="btn" type="button" @click="openPin('enable')">
            <AppIcon name="play" /> Turn on Kiosk mode
          </button>
        </template>
        <template v-else>
          <button class="btn" type="button" @click="openCabinet">
            <AppIcon name="play" /> Open Big Picture
          </button>
          <button class="btn ghost" type="button" @click="openPin('disable')">
            <AppIcon name="close" /> Turn off (PIN)
          </button>
        </template>
      </div>
      <p v-if="!hasPin" class="note">Kiosk mode cannot be turned on without a PIN.</p>
    </div>

    <LockTimingCard />

    <div class="card" style="margin-top:16px">
      <div class="card-head">
        <div class="grow">
          <h3>Platforms on this screen</h3>
          <p class="sub">Choose All platforms, or tick the ones this screen shows.</p>
        </div>
      </div>
      <label class="plat-toggle plat-all" style="margin-top:12px;justify-content:flex-start;gap:10px">
        <ToggleSwitch :model-value="allow.size === 0" @update:model-value="(value) => setAllPlatforms(Boolean(value))" />
        <span><strong>All platforms</strong>: show every platform in your RomM library</span>
      </label>
      <p v-if="allRefused" class="note">{{ CHOOSE_ONE }}</p>
      <div class="plat-list" style="margin-top:12px">
        <div v-for="platform in platforms" :key="platform.id" class="plat-row">
          <div class="grow">
            <div class="nm name-line"><PlatformNameIcon :platform="platform" :size="20" /><span>{{ platform.display_name || platform.name || platform.fs_slug }}</span></div>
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
      :submit-label="pinSubmitLabel"
      :busy-label="pinBusyLabel"
      :reset-key="pinMode"
      :wait="pinWaitSeconds"
      :refusal="pinRefusal"
      :available="pinWaitExpired"
      @clear-refusal="clearPinRefusal"
      @submit="submitPin"
    />
  </div>
</template>