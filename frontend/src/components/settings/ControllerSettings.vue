<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import Select from 'primevue/select'
import ToggleSwitch from 'primevue/toggleswitch'
import { api } from '@/api/client'
import type { ControllerStatus } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { CONTROLLER_PROFILE_NAMES, mappingRows } from '@/lib/controllerProfile'
import { isTv } from '@/lib/tauri'
import AppIcon from '../ui/AppIcon.vue'
import InputHint from '../ui/InputHint.vue'

const status = useStatusStore()
const toasts = useToasts()

const info = ref<ControllerStatus | null>(null)
const loading = ref(true)
const error = ref('')
const saving = ref(false)

const profileOptions = computed(() => info.value?.profiles?.length
  ? info.value.profiles
  : [
    { id: 'auto', label: 'Detect automatically' },
    { id: 'xbox', label: 'Xbox controller' },
    { id: 'playstation', label: 'PlayStation controller' },
    { id: 'nintendo', label: 'Nintendo Switch controller' },
    { id: 'arcade', label: 'Arcade joystick' },
    { id: 'keyboard', label: 'Keyboard' },
  ])
const selectedProfile = computed(() => info.value?.override || 'auto')
const activeProfile = computed(() => info.value?.profile || 'keyboard')
/** A TV's remote is a keyboard to the app, which has no names for its keys. */
const remote = computed(() => isTv() && activeProfile.value === 'keyboard')
const activeLabel = computed(() => (remote.value ? 'Remote' : info.value?.profile_label)
  || CONTROLLER_PROFILE_NAMES[activeProfile.value as keyof typeof CONTROLLER_PROFILE_NAMES]
  || activeProfile.value)
const controllers = computed(() => info.value?.controllers || [])
const rows = computed(() => info.value?.mappings?.length && !remote.value
  ? info.value.mappings
  : mappingRows(activeProfile.value))
const startExitsGame = computed(() => info.value?.start_exits_game !== false)

async function load(fresh = false): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    info.value = await api.controllers(fresh)
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function saveProfile(profile: string): Promise<void> {
  if (saving.value) return
  saving.value = true
  try {
    await api.saveConfig({ controller: { profile } })
    await status.refreshConfig()
    await load(true)
    toasts.toast(profile === 'auto' ? 'Controller profile is detected automatically' : `Controller profile set to ${CONTROLLER_PROFILE_NAMES[profile as keyof typeof CONTROLLER_PROFILE_NAMES] || profile}`, 'good')
  } catch (err) {
    toasts.toast(err instanceof Error ? err.message : String(err), 'bad')
  } finally {
    saving.value = false
  }
}

async function toggleStartExit(value: boolean): Promise<void> {
  if (saving.value) return
  saving.value = true
  try {
    await api.saveConfig({ controller: { start_exits_game: Boolean(value) } })
    await status.refreshConfig()
    await load(true)
    toasts.toast(value ? 'Start exits the running game' : 'Start is left to the emulator', 'good')
  } catch (err) {
    toasts.toast(err instanceof Error ? err.message : String(err), 'bad')
  } finally {
    saving.value = false
  }
}

onMounted(() => { void load() })
</script>

<template>
  <div class="controller-settings">
    <div class="card">
      <div class="card-head">
        <div class="grow">
          <h3>Controller</h3>
          <p class="sub">
            {{ loading
              ? 'Looking for controllers…'
              : controllers.length
                ? `${controllers.length} controller${controllers.length === 1 ? '' : 's'} detected · using ${activeLabel}`
                : `No controller detected · using ${activeLabel}` }}
          </p>
        </div>
        <span class="chip ok">{{ activeLabel }}</span>
        <button class="btn small" type="button" :disabled="loading" @click="load(true)">
          <AppIcon name="refresh" /> Refresh
        </button>
      </div>
      <p v-if="error" class="note" role="alert">{{ error }}</p>
      <div v-else-if="!loading && controllers.length" class="controller-list">
        <div v-for="row in controllers" :key="`${row.path || row.source}-${row.name}`" class="controller-row">
          <div class="grow">
            <div class="nm">{{ row.name }}</div>
            <div class="sub">
              {{ row.kind_label || CONTROLLER_PROFILE_NAMES[row.kind as keyof typeof CONTROLLER_PROFILE_NAMES] || row.kind }}
              <template v-if="row.path"> · {{ row.path }}</template>
              <template v-if="row.vendor || row.product"> · {{ row.vendor }}:{{ row.product }}</template>
            </div>
            <div v-if="row.capabilities?.length" class="caps">
              <span v-for="cap in row.capabilities" :key="cap" class="cap">{{ cap }}</span>
            </div>
          </div>
          <span class="chip">Connected</span>
        </div>
      </div>
      <p v-else-if="!loading" class="note">
        <template v-if="remote">
          No controller detected. Big Picture uses the remote: arrows move, OK plays, Back goes back.
          An Xbox, PlayStation or Switch controller is detected when you pair it with the TV or plug it in.
        </template>
        <template v-else>
          No controller detected. Big Picture uses the keyboard: arrows move, Enter plays, Esc goes back.
          An Xbox, PlayStation, Switch, arcade stick or keyboard encoder is detected when you plug it in.
        </template>
      </p>

      <div class="field" style="margin-top:16px">
        <label for="controllerProfile">Controller layout</label>
        <Select
          id="controllerProfile"
          :model-value="selectedProfile"
          :options="profileOptions"
          option-label="label"
          option-value="id"
          :disabled="saving || loading"
          @update:model-value="(value) => saveProfile(String(value))"
        />
        <div class="hint">
          Automatic follows the controller that is plugged in. Choose a layout to tell Big Picture
          what its buttons mean when the hardware is not recognised, such as an arcade joystick.
        </div>
      </div>

      <div class="row start-exit">
        <div class="grow">
          <div class="nm">Start exits the running game</div>
          <div class="sub">While a game launched here runs, pressing Start ends the emulator and returns to Big Picture.</div>
        </div>
        <ToggleSwitch
          :model-value="startExitsGame"
          :disabled="saving || loading"
          aria-label="Start exits the running game"
          @update:model-value="(value) => toggleStartExit(Boolean(value))"
        />
      </div>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-head">
        <div class="grow">
          <h3>Controls</h3>
          <p class="sub">What each button does with the {{ activeLabel.toLowerCase() }} layout.</p>
        </div>
      </div>
      <div class="mapping-list">
        <div v-for="row in rows" :key="row.action" class="mapping-row">
          <span class="mapping-action">{{ row.action }}</span>
          <InputHint :input="row.input" />
        </div>
      </div>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-head">
        <div class="grow">
          <h3>Emulator controllers</h3>
          <p class="sub">Emulators keep their own controller settings. RomMArcade binds Azahar's pad automatically before launch.</p>
        </div>
        <RouterLink class="btn small" to="/settings/emulators"><AppIcon name="cart" /> Emulators</RouterLink>
      </div>
    </div>
  </div>
</template>

<style scoped>
.controller-settings { display: grid; gap: 0; }
.controller-list, .mapping-list { display: grid; gap: 10px; margin-top: 14px; }
.controller-row, .mapping-row {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 12px 14px;
  border: 1px solid var(--line-soft);
  border-radius: 12px;
  background: color-mix(in srgb, var(--bg) 35%, transparent);
}
.controller-row .nm { font-weight: 650; }
.controller-row .sub, .start-exit .sub { color: var(--muted); font-size: 13px; }
.caps { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.cap {
  font-family: var(--mono);
  font-size: 11px;
  color: var(--muted);
  border: 1px solid var(--line);
  border-radius: 999px;
  padding: 2px 8px;
}
.start-exit { margin-top: 16px; }
.mapping-row { justify-content: space-between; }
.mapping-action { font-weight: 600; }
</style>
