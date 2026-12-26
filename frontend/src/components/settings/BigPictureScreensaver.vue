<script setup lang="ts">
/** What Big Picture's screensaver shows, and how long it waits. */
import { computed, ref } from 'vue'
import Select from 'primevue/select'
import type { ScreensaverKind } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { screensaverChoice, SCREENSAVERS, screensaverWaits } from '@/lib/screensaver'

const status = useStatusStore()
const toasts = useToasts()
const busy = ref(false)
const ui = computed(() => status.config.value?.ui)
const choice = computed(() => screensaverChoice(ui.value))
const shows = computed(() => choice.value.shows)
const minutes = computed(() => choice.value.minutes)
const times = computed(() => screensaverWaits(minutes.value))
const note = computed(() => {
  if (shows.value !== 'videos') return ''
  if (status.jukebox.value.video === false) return 'This computer can\'t play videos yet, so the screensaver shows game art until it can.'
  return ui.value?.big_picture_video_sound
    ? 'It plays with sound, because Play their sound is on above.'
    : 'It plays without sound. Play their sound, above, turns it on.'
})

async function save(change: { big_picture_screensaver?: ScreensaverKind; big_picture_screensaver_minutes?: number }): Promise<void> {
  busy.value = true
  try {
    await status.saveConfig({ ui: change })
    toasts.toast('Saved. Big Picture uses it the next time it opens.', 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="card bp-saver-card">
    <div class="card-head">
      <div class="grow">
        <h3>Screensaver</h3>
        <p class="sub">Big Picture goes through your installed games when nobody has touched it for a while. Any button, key or mouse movement brings it back.</p>
      </div>
    </div>
    <div class="saver-fields">
      <div class="field">
        <label for="bpSaverShows">Show</label>
        <Select id="bpSaverShows" :model-value="shows" :options="[...SCREENSAVERS]" option-label="label" option-value="value" :disabled="busy" data-test="screensaver-shows" @update:model-value="(value: ScreensaverKind) => save({ big_picture_screensaver: value })" />
      </div>
      <div class="field">
        <label for="bpSaverAfter">Start after</label>
        <Select id="bpSaverAfter" :model-value="minutes" :options="times" option-label="label" option-value="value" :disabled="busy || shows === 'off'" data-test="screensaver-minutes" @update:model-value="(value: number) => save({ big_picture_screensaver_minutes: value })" />
      </div>
    </div>
    <p v-if="note" class="hint">{{ note }}</p>
  </div>
</template>

<style scoped>
.bp-saver-card { margin-bottom: 16px; }
.saver-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; margin-top: 14px; }
.saver-fields > .field + .field { margin-top: 0; }
.hint { margin-top: 14px; }
</style>
