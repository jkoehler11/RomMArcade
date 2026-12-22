<script setup lang="ts">
/**
 * How this machine is played (#623), chosen on the first screen and changed
 * here.  Changing it only flips "Open in Big Picture when RomMArcade starts";
 * the setting can also be flipped on its own.
 */
import { computed, ref } from 'vue'
import ToggleSwitch from 'primevue/toggleswitch'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { isTv } from '@/lib/tauri'

type Machine = 'arcade' | 'desktop'

const status = useStatusStore()
const toasts = useToasts()
const busy = ref(false)
// A TV is always an arcade; only where it opens is a choice.
const tv = isTv()

const machine = computed<Machine | ''>(() => status.config.value?.setup?.machine || '')
const startBigPicture = computed(() => Boolean(status.config.value?.ui?.start_big_picture))

async function save(patch: Record<string, unknown>, done: string): Promise<void> {
  busy.value = true
  try {
    await status.saveConfig(patch)
    toasts.toast(done, 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = false
  }
}

function choose(choice: Machine): void {
  if (choice === machine.value) return
  void save(
    { setup: { machine: choice }, ui: { start_big_picture: choice === 'arcade' } },
    choice === 'arcade' ? 'Arcade: RomMArcade opens in Big Picture from the next start.' : 'Desktop: RomMArcade opens in its window from the next start.',
  )
}

function setStart(on: boolean): void {
  void save({ ui: { start_big_picture: on } }, on ? 'Big Picture opens when RomMArcade starts.' : 'RomMArcade opens in its window when it starts.')
}
</script>

<template>
  <div class="card machine-settings">
    <div class="card-head">
      <div class="grow">
        <h3>How this machine is played</h3>
        <p v-if="tv" class="sub">A TV opens in Big Picture, without a PIN lock. Turn it off to open on the library.</p>
        <p v-else class="sub">Arcade opens in Big Picture every time, without a PIN lock. Desktop opens the window.</p>
      </div>
    </div>
    <div v-if="!tv" class="machine-choice" role="radiogroup" aria-label="How this machine is played">
      <button
        v-for="choice in (['arcade', 'desktop'] as const)"
        :key="choice"
        type="button"
        role="radio"
        class="btn"
        :class="{ primary: machine === choice }"
        :aria-checked="machine === choice"
        :data-machine="choice"
        :disabled="busy"
        @click="choose(choice)"
      >
        {{ choice === 'arcade' ? 'Arcade' : 'Desktop' }}
      </button>
    </div>
    <label class="start-toggle">
      <ToggleSwitch :model-value="startBigPicture" :disabled="busy" data-test="start-big-picture" @update:model-value="(value) => setStart(Boolean(value))" />
      <span>Open in Big Picture when RomMArcade starts</span>
    </label>
  </div>
</template>

<style scoped>
.machine-settings { margin-bottom: 16px; }
.machine-choice { display: flex; gap: 10px; margin-top: 12px; flex-wrap: wrap; }
.start-toggle { display: flex; align-items: center; gap: 10px; margin-top: 14px; font-size: 14px; }
</style>
