<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useQueryClient } from '@tanstack/vue-query'
import Select from 'primevue/select'
import ToggleSwitch from 'primevue/toggleswitch'
import { api } from '@/api/client'
import { usePlatformsQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import AppIcon from '../ui/AppIcon.vue'
import EmulatorNameIcon from '../ui/EmulatorNameIcon.vue'

interface DisplayRow {
  name: string
  label?: string
  primary?: boolean
  width?: number
  height?: number
}

const status = useStatusStore()
const toasts = useToasts()
const queryClient = useQueryClient()
const platformsQuery = usePlatformsQuery()
const displays = ref<DisplayRow[]>([])
const currentDisplay = ref('')
const displayOptions = computed(() => [
  { label: 'Automatic (the emulator decides)', value: 'auto' },
  ...displays.value.map((entry) => ({
    label: `${entry.label || entry.name}${entry.primary ? ' · primary' : ''}${entry.width ? ` · ${entry.width}×${entry.height}` : ''}`,
    value: entry.name,
  })),
])

const emulation = computed(() => status.status.value?.emulation)
const library = computed(() => emulation.value?.emulibrary)
const statesOn = computed(() => status.config.value?.save_sync?.states_enabled !== false)

const emulators = computed(() => {
  const seen = new Map<string, { id: string; name: string; flag: boolean }>()
  for (const platform of platformsQuery.platforms.value) {
    const local = platform.local || {}
    const rows = local.emulators?.length
      ? local.emulators
      : [{ id: local.launcher, name: local.launcher_name, fullscreen_flag: local.fullscreen_flag }]
    for (const row of rows) {
      const id = String(row.id || '').trim()
      if (!id || seen.has(id)) continue
      seen.set(id, {
        id,
        name: row.name || id,
        flag: row.fullscreen_flag !== undefined ? Boolean(row.fullscreen_flag) : Boolean(local.fullscreen_flag),
      })
    }
  }
  return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name))
})

const fullscreenTable = computed(() => ({ ...(status.config.value?.launch?.fullscreen || {}) }))
const fullscreenOn = (id: string): boolean => fullscreenTable.value[id] !== false

async function changeDisplay(value: string): Promise<void> {
  try {
    const chosen = value === 'auto' ? '' : value
    await api.saveConfig({ launch: { display: chosen } })
    await status.refreshConfig()
    currentDisplay.value = value
    toasts.toast(chosen ? `New games are asked to open on ${chosen}` : 'Games use the emulator\'s own display', 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}

async function toggleFullscreen(id: string, value: boolean): Promise<void> {
  try {
    const table = { ...fullscreenTable.value, [id]: value }
    await api.saveConfig({ launch: { fullscreen: table } })
    await status.refreshConfig()
    const row = emulators.value.find((entry) => entry.id === id)
    toasts.toast(`${row?.name || id} opens ${value ? 'fullscreen' : 'in a window'}`, 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}

async function toggleStates(value: boolean): Promise<void> {
  try {
    await api.saveConfig({ save_sync: { states_enabled: value } })
    await status.refreshConfig()
    toasts.toast(value ? 'Save-state tab shown' : 'Save-state tab hidden', 'good')
    await queryClient.invalidateQueries()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}

onMounted(async () => {
  try {
    const result = await api.displays() as unknown as { displays?: DisplayRow[]; current?: string }
    displays.value = result.displays || []
    currentDisplay.value = result.current || status.config.value?.launch?.display || 'auto'
  } catch {
    displays.value = []
    currentDisplay.value = status.config.value?.launch?.display || 'auto'
  }
})
</script>

<template>
  <div class="settings-emulators">
    <div class="card">
      <div class="card-head">
        <div class="grow">
          <h3>Emulators</h3>
          <p class="sub">EmuLibrary owns emulator inventory, installs, BIOS, saves, game folders and launching.</p>
        </div>
        <RouterLink class="btn small" to="/emulators"><AppIcon name="cart" /> Open Emulators</RouterLink>
      </div>
      <div v-if="library?.available" class="emu-status">
        <div class="glyph"><AppIcon name="cart" :size="22" /></div>
        <div class="txt">
          <div class="t">EmuLibrary {{ library.version }}</div>
          <div class="s">{{ library.layout?.preset ? `Layout ${library.layout.preset} · ` : '' }}{{ library.layout?.roms_root || 'No layout yet' }}</div>
        </div>
        <span class="badge local">Ready</span>
      </div>
      <p v-else class="hint">EmuLibrary is not installed. Set EMULIBRARY_PATH to a checkout, or install the package.</p>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-head">
        <div class="grow">
          <h3>Game display</h3>
          <p class="sub">Which monitor a game should open on. One setting for every system.</p>
        </div>
      </div>
      <div class="field">
        <label for="launchDisplay">Display</label>
        <Select id="launchDisplay" :model-value="currentDisplay" :options="displayOptions" option-label="label" option-value="value" @update:model-value="changeDisplay" />
        <div class="hint">
          {{ displays.length
            ? 'RetroArch is asked for this monitor, SDL-based emulators get the display hint, and Ryujinx\'s window is placed on it before launch. The desktop compositor still owns the final placement, so on Wayland an emulator can open where it likes.'
            : 'No displays were reported. A headless service cannot see this screen\'s monitors.' }}
        </div>
      </div>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-head">
        <div class="grow">
          <h3>Fullscreen</h3>
          <p class="sub">Every emulator opens fullscreen unless you turn it off here. The flag goes to the emulator itself, so the game never starts in a window.</p>
        </div>
      </div>
      <div v-if="emulators.length" class="plat-list" style="margin-top:12px">
        <div v-for="emulator in emulators" :key="emulator.id" class="plat-row">
          <div class="grow">
            <div class="nm name-line"><EmulatorNameIcon :id="emulator.id" :name="emulator.name" :size="20" /><span>{{ emulator.name }}</span></div>
            <div class="sub">{{ emulator.flag ? 'Asked for fullscreen on launch' : 'No fullscreen option, so it keeps its own window' }}</div>
          </div>
          <label class="plat-toggle">
            <ToggleSwitch :model-value="fullscreenOn(emulator.id)" :disabled="!emulator.flag" @update:model-value="(value) => toggleFullscreen(emulator.id, Boolean(value))" />
            Fullscreen
          </label>
        </div>
      </div>
      <p v-else class="note">No launcher is mapped yet.</p>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-head">
        <div class="grow">
          <h3>Save states</h3>
          <p class="sub">Show save-state management on game pages. Turning it off hides the States tab and leaves every state file untouched.</p>
        </div>
        <ToggleSwitch :model-value="statesOn" @update:model-value="(value) => toggleStates(Boolean(value))" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.settings-emulators { display: grid; gap: 0; }
.emu-status { display: flex; align-items: center; gap: 14px; padding: 12px 14px; border: 1px solid var(--line-soft); border-radius: 12px; background: rgba(10,13,24,.35); }
.emu-status .glyph { width: 42px; height: 42px; border-radius: 12px; display: grid; place-items: center; background: rgba(57,230,255,.08); color: var(--cyan); }
.emu-status .t { font-weight: 650; }
.emu-status .s { color: var(--muted); font-size: 13px; }
</style>